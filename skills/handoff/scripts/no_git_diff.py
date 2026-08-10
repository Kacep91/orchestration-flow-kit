#!/usr/bin/env python3
"""Capture and publish deterministic unified diffs for declared no-Git text files."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import difflib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from typing import Any, Iterable, Sequence


FORMAT = "codex-no-git-baseline"
VERSION = 1


class NoGitDiffError(ValueError):
    """Raised when a baseline, target declaration, or publication is invalid."""


@dataclass(frozen=True)
class BaselineEntry:
    path: str
    exists: bool
    content: str | None


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise NoGitDiffError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise NoGitDiffError(f"invalid JSON constant: {value}")


def _validate_path_text(value: Any, *, label: str = "path") -> str:
    if not isinstance(value, str) or not value:
        raise NoGitDiffError(f"{label} must be a non-empty string")
    if "\x00" in value:
        raise NoGitDiffError(f"{label} contains NUL")
    try:
        Path(value)
    except (OSError, ValueError) as exc:
        raise NoGitDiffError(f"invalid {label}: {value!r}") from exc
    return value


def validate_paths(paths: Iterable[str]) -> tuple[str, ...]:
    """Validate declarations and retain each exact path string."""

    declared = tuple(paths)
    if not declared:
        raise NoGitDiffError("target list must not be empty")

    seen: set[str] = set()
    physical_seen: set[str] = set()
    for value in declared:
        path = _validate_path_text(value, label="target path")
        physical_path = _physical_path(Path(path))
        if path in seen or physical_path in physical_seen:
            raise NoGitDiffError(f"duplicate target path: {path}")
        seen.add(path)
        physical_seen.add(physical_path)
    return declared


def _physical_path(path: Path) -> str:
    return os.path.realpath(os.path.abspath(os.fspath(path)))


def _reject_publication_collisions(paths: Sequence[str], destinations: Sequence[Path]) -> None:
    target_paths = {_physical_path(Path(path)) for path in paths}
    destination_paths = [_physical_path(path) for path in destinations]
    if len(set(destination_paths)) != len(destination_paths):
        raise NoGitDiffError("baseline and diff output paths must be different")
    for destination in destination_paths:
        if destination in target_paths:
            raise NoGitDiffError("publication path must not overwrite a declared target")


def _validate_destination(path: Path, *, allow_existing: bool) -> None:
    if path.is_symlink():
        raise NoGitDiffError(f"publication path must not be a symlink: {path}")
    if path.exists():
        if path.is_dir():
            raise NoGitDiffError(f"publication path is a directory: {path}")
        if not path.is_file():
            raise NoGitDiffError(f"publication path is not a regular file: {path}")
        if not allow_existing:
            raise NoGitDiffError(f"baseline already exists: {path}")


def _decode_text(data: bytes, *, label: str) -> str:
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NoGitDiffError(f"{label} is not UTF-8") from exc
    if any(
        (ord(character) < 32 and character not in "\t\n\r") or ord(character) == 127
        for character in content
    ):
        raise NoGitDiffError(f"{label} is binary")
    return content


def _read_target(path_text: str) -> tuple[bool, str | None]:
    path = Path(path_text)
    if path.is_symlink():
        raise NoGitDiffError(f"target path must not be a symlink: {path_text}")
    try:
        metadata = path.stat()
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        raise NoGitDiffError(f"cannot inspect target: {path_text}") from exc

    if not stat.S_ISREG(metadata.st_mode):
        if stat.S_ISDIR(metadata.st_mode):
            raise NoGitDiffError(f"target path is a directory: {path_text}")
        raise NoGitDiffError(f"target path is not a regular file: {path_text}")

    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        raise NoGitDiffError(f"cannot read target: {path_text}") from exc
    content = _decode_text(data, label=f"target path {path_text}")
    return True, content


def _serialize_baseline(entries: Sequence[BaselineEntry]) -> bytes:
    payload = {
        "format": FORMAT,
        "version": VERSION,
        "targets": [
            {"path": entry.path, "exists": entry.exists, "content": entry.content}
            for entry in entries
        ],
    }
    try:
        return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise NoGitDiffError("baseline contains invalid Unicode") from exc


def _read_baseline(path: Path) -> tuple[BaselineEntry, ...]:
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise NoGitDiffError(f"baseline not found: {path}") from exc
    except OSError as exc:
        raise NoGitDiffError(f"cannot read baseline: {path}") from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NoGitDiffError(f"baseline is not UTF-8: {path}") from exc
    try:
        value = json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_constant=_reject_json_constant,
        )
    except json.JSONDecodeError as exc:
        raise NoGitDiffError(f"malformed baseline: {exc.msg}") from exc
    except NoGitDiffError:
        raise
    except (TypeError, ValueError) as exc:
        raise NoGitDiffError(f"malformed baseline: {exc}") from exc

    if not isinstance(value, dict) or set(value) != {"format", "version", "targets"}:
        raise NoGitDiffError("malformed baseline: invalid top-level schema")
    if (
        value["format"] != FORMAT
        or not isinstance(value["version"], int)
        or isinstance(value["version"], bool)
        or value["version"] != VERSION
    ):
        raise NoGitDiffError("malformed baseline: unsupported format or version")
    raw_targets = value["targets"]
    if not isinstance(raw_targets, list) or not raw_targets:
        raise NoGitDiffError("malformed baseline: target list must not be empty")

    entries: list[BaselineEntry] = []
    paths: list[str] = []
    for index, raw_entry in enumerate(raw_targets):
        if not isinstance(raw_entry, dict) or set(raw_entry) != {"path", "exists", "content"}:
            raise NoGitDiffError(f"malformed baseline: invalid target entry {index}")
        path_text = _validate_path_text(raw_entry["path"], label="baseline path")
        exists = raw_entry["exists"]
        content = raw_entry["content"]
        if not isinstance(exists, bool):
            raise NoGitDiffError(f"malformed baseline: invalid exists value for {path_text}")
        if exists and not isinstance(content, str):
            raise NoGitDiffError(f"malformed baseline: missing content for {path_text}")
        if not exists and content is not None:
            raise NoGitDiffError(f"malformed baseline: missing target has content: {path_text}")
        if isinstance(content, str):
            try:
                encoded = content.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise NoGitDiffError(f"malformed baseline: invalid Unicode for {path_text}") from exc
            _decode_text(encoded, label=f"malformed baseline content for {path_text}")
        paths.append(path_text)
        entries.append(BaselineEntry(path_text, exists, content))
    validate_paths(paths)
    return tuple(entries)


def _atomic_publish(path: Path, data: bytes) -> None:
    _validate_destination(path, allow_existing=True)
    parent = path.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise NoGitDiffError(f"cannot prepare publication directory: {parent}") from exc
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=parent)
    temporary = Path(temporary_name)
    descriptor_open = True
    try:
        with os.fdopen(descriptor, "wb") as stream:
            descriptor_open = False
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise NoGitDiffError(f"cannot publish output: {path}") from exc
    finally:
        if descriptor_open:
            try:
                os.close(descriptor)
            except OSError:
                pass
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def capture_baseline(paths: Sequence[str], baseline_path: Path) -> None:
    declared = validate_paths(paths)
    _reject_publication_collisions(declared, (baseline_path,))
    _validate_destination(baseline_path, allow_existing=False)

    entries: list[BaselineEntry] = []
    for path_text in sorted(declared):
        exists, content = _read_target(path_text)
        entries.append(BaselineEntry(path_text, exists, content))
    _atomic_publish(baseline_path, _serialize_baseline(entries))


def _unified_file_diff(
    path_text: str,
    before_exists: bool,
    before: str | None,
    after_exists: bool,
    after: str | None,
) -> str:
    if before_exists == after_exists and before == after:
        return ""

    before_lines = [] if not before_exists else before.splitlines(keepends=True)
    after_lines = [] if not after_exists else after.splitlines(keepends=True)
    fromfile = f"a/{path_text}" if before_exists else "/dev/null"
    tofile = f"b/{path_text}" if after_exists else "/dev/null"
    if (before_exists and before == "" and not after_exists) or (
        not before_exists and after_exists and after == ""
    ):
        return f"--- {fromfile}\n+++ {tofile}\n@@ -0,0 +0,0 @@\n"
    pieces = difflib.unified_diff(
        before_lines,
        after_lines,
        fromfile=fromfile,
        tofile=tofile,
        lineterm="\n",
    )
    rendered: list[str] = []
    for piece in pieces:
        rendered.append(piece)
        if piece[:1] in {" ", "+", "-"} and not piece.endswith(("\n", "\r")):
            rendered.append("\n\\ No newline at end of file\n")
    return "".join(rendered)


def render_diff(entries: Sequence[BaselineEntry], current: dict[str, tuple[bool, str | None]]) -> bytes:
    blocks: list[str] = []
    for entry in sorted(entries, key=lambda item: item.path):
        after_exists, after = current[entry.path]
        file_diff = _unified_file_diff(entry.path, entry.exists, entry.content, after_exists, after)
        if file_diff:
            blocks.append(file_diff)
    try:
        return "".join(blocks).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise NoGitDiffError("diff contains invalid Unicode") from exc


def build_diff(paths: Sequence[str], baseline_path: Path, output_path: Path) -> None:
    declared = validate_paths(paths)
    _reject_publication_collisions(declared, (baseline_path, output_path))
    _validate_destination(baseline_path, allow_existing=True)
    _validate_destination(output_path, allow_existing=True)
    entries = _read_baseline(baseline_path)
    baseline_paths = {entry.path for entry in entries}
    declared_paths = set(declared)
    if baseline_paths != declared_paths:
        missing = ", ".join(sorted(declared_paths - baseline_paths))
        extra = ", ".join(sorted(baseline_paths - declared_paths))
        details = []
        if missing:
            details.append(f"missing from baseline: {missing}")
        if extra:
            details.append(f"not declared: {extra}")
        raise NoGitDiffError("target path-set drift (" + "; ".join(details) + ")")

    current: dict[str, tuple[bool, str | None]] = {}
    for path_text in declared:
        current[path_text] = _read_target(path_text)
    _atomic_publish(output_path, render_diff(entries, current))


def build_changed_files(
    paths: Sequence[str], baseline_path: Path, output_path: Path
) -> None:
    """Publish the baseline-derived, NUL-delimited actual changed inventory."""

    declared = validate_paths(paths)
    _reject_publication_collisions(declared, (baseline_path, output_path))
    _validate_destination(baseline_path, allow_existing=True)
    _validate_destination(output_path, allow_existing=True)
    entries = _read_baseline(baseline_path)
    baseline_paths = {entry.path for entry in entries}
    if baseline_paths != set(declared):
        raise NoGitDiffError("target path-set drift while building changed inventory")
    changed: list[str] = []
    for entry in entries:
        exists, content = _read_target(entry.path)
        if exists != entry.exists or content != entry.content:
            changed.append(entry.path)
    data = "".join(f"{path}\0" for path in sorted(changed)).encode("utf-8")
    _atomic_publish(output_path, data)


def _add_target_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--target",
        dest="target_values",
        action="append",
        default=[],
        metavar="PATH",
        help="explicit target path; repeat for each target",
    )
    parser.add_argument(
        "--targets",
        dest="target_groups",
        action="append",
        nargs="+",
        default=[],
        metavar="PATH",
        help="one or more explicit target paths",
    )
    parser.add_argument("paths", nargs="*", metavar="TARGET")


def _declared_targets(args: argparse.Namespace) -> list[str]:
    paths = list(args.target_values)
    for group in args.target_groups:
        paths.extend(group)
    paths.extend(args.paths)
    return paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="operation", required=True)

    capture = subparsers.add_parser("capture", help="capture a pre-edit baseline")
    capture.add_argument("--baseline", required=True, metavar="PATH")
    _add_target_arguments(capture)

    build = subparsers.add_parser("build", aliases=["diff"], help="build a unified diff")
    build.add_argument("--baseline", required=True, metavar="PATH")
    build.add_argument("--output", "--out", required=True, metavar="PATH")
    build.add_argument(
        "--changed-files0",
        "--actual-changed-files0",
        dest="changed_files0",
        metavar="PATH",
        help="publish the NUL-delimited baseline-derived changed-file inventory",
    )
    _add_target_arguments(build)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        paths = _declared_targets(args)
        if args.operation == "capture":
            capture_baseline(paths, Path(args.baseline))
        else:
            if args.changed_files0 and _physical_path(Path(args.output)) == _physical_path(Path(args.changed_files0)):
                raise NoGitDiffError("diff output and changed-files0 output must be different")
            build_diff(paths, Path(args.baseline), Path(args.output))
            if args.changed_files0:
                build_changed_files(paths, Path(args.baseline), Path(args.changed_files0))
    except (NoGitDiffError, OSError, UnicodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
