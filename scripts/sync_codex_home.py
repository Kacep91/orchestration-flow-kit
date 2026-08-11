#!/usr/bin/env python3
"""Check or apply the repository's public Codex overlay to CODEX_HOME."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CODEX_HOME = Path.home() / ".codex"


class SyncError(RuntimeError):
    """Raised when the public overlay cannot be read or safely synchronized."""


def _load_manifest(repo_root: Path) -> tuple[list[str], list[str]]:
    try:
        manifest = json.loads((repo_root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SyncError("cannot read manifest.json") from exc
    if not isinstance(manifest, dict):
        raise SyncError("manifest.json must contain an object")

    names: list[set[str]] = []
    for kind in ("agents", "skills"):
        categories = manifest.get(kind)
        if not isinstance(categories, dict):
            raise SyncError(f"manifest.{kind} must contain categories")
        collected: set[str] = set()
        for category, values in categories.items():
            if not isinstance(category, str) or not isinstance(values, list):
                raise SyncError(f"manifest.{kind} contains malformed category")
            if not all(isinstance(value, str) and value for value in values):
                raise SyncError(f"manifest.{kind} contains malformed names")
            collected.update(values)
        names.append(collected)
    return sorted(names[0]), sorted(names[1])


def _public_files(repo_root: Path) -> list[tuple[Path, Path]]:
    agent_names, skill_names = _load_manifest(repo_root)
    files: list[tuple[Path, Path]] = [(repo_root / "AGENTS.md", Path("AGENTS.md"))]

    for name in agent_names:
        files.append((repo_root / ".codex" / "agents" / f"{name}.toml", Path("agents") / f"{name}.toml"))

    for name in skill_names:
        source_root = repo_root / "skills" / name
        if not source_root.is_dir():
            raise SyncError(f"public skill is missing: {source_root}")
        for source in sorted(path for path in source_root.rglob("*") if path.is_file()):
            files.append((source, Path("skills") / name / source.relative_to(source_root)))

    return files


def _check_source(source: Path) -> None:
    if source.is_symlink() or not source.is_file():
        raise SyncError(f"public source is not a regular file: {source}")


def _destination(home: Path, relative: Path) -> Path:
    current = home
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise SyncError(f"refusing to follow host symlink: {current}")
    return current


def _drift(files: Iterable[tuple[Path, Path]], home: Path) -> list[str]:
    changed: list[str] = []
    for source, relative in files:
        _check_source(source)
        target = _destination(home, relative)
        if not target.is_file() or target.read_bytes() != source.read_bytes():
            changed.append(relative.as_posix())
    return changed


def _apply(files: Iterable[tuple[Path, Path]], home: Path) -> list[str]:
    changed: list[str] = []
    for source, relative in files:
        _check_source(source)
        target = _destination(home, relative)
        if target.is_file() and target.read_bytes() == source.read_bytes():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        changed.append(relative.as_posix())
    return changed


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="report public overlay drift")
    mode.add_argument("--apply", action="store_true", help="copy public overlay files")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=None,
        help="host CODEX_HOME (default: CODEX_HOME or ~/.codex)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo_root = args.repo_root.expanduser().resolve()
    configured_home = args.codex_home or Path(os.environ.get("CODEX_HOME", DEFAULT_CODEX_HOME))
    home = configured_home.expanduser().resolve()

    try:
        files = _public_files(repo_root)
        if args.check:
            changed = _drift(files, home)
            if changed:
                print("drift:")
                print("\n".join(changed))
                return 1
            print("Codex public overlay is in sync")
            return 0

        changed = _apply(files, home)
        print(f"updated {len(changed)} public Codex files")
        return 0
    except (OSError, SyncError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
