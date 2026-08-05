#!/usr/bin/env python3
"""Run one isolated Pi task and publish only a successful non-empty result."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
from typing import Any


THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
DEFAULT_TIMEOUT = 1200.0

EXIT_SUCCESS = 0
EXIT_USAGE = 2
EXIT_EMPTY_OUTPUT = 3
EXIT_NONZERO = 4
EXIT_TIMEOUT = 5
EXIT_SPAWN_ERROR = 6
EXIT_PUBLISH_ERROR = 7
EXIT_METADATA_ERROR = 8


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a positive number") from exc
    if timeout <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive number")
    return timeout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run an isolated Pi task packet and atomically publish its output."
    )
    parser.add_argument("--model", required=True, help="Pi model ID; passed through unchanged")
    parser.add_argument(
        "--thinking",
        choices=THINKING_LEVELS,
        default="medium",
        help="Pi thinking level (default: medium)",
    )
    parser.add_argument("--cwd", default=".", help="Working directory for Pi (default: current directory)")
    parser.add_argument("--task-file", required=True, help="Task packet file passed to Pi as an @file")
    parser.add_argument("--out", required=True, help="Accepted output path")
    parser.add_argument(
        "--timeout",
        "--timeout-seconds",
        dest="timeout",
        type=_positive_timeout,
        default=DEFAULT_TIMEOUT,
        help="Hard worker timeout in seconds (default: 1200)",
    )
    parser.add_argument(
        "--tools",
        default=None,
        help="Explicit comma-separated Pi tool allowlist; tools are otherwise disabled",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the exact Pi command without starting Pi or writing artifacts",
    )
    return parser


def _absolute_path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def _prepare_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    cwd = _absolute_path(args.cwd)
    if not cwd.is_dir():
        raise ValueError(f"cwd is not a directory: {cwd}")

    task_file = _absolute_path(args.task_file)
    if not task_file.is_file():
        raise ValueError(f"task file is not a file: {task_file}")

    output = _absolute_path(args.out)
    return cwd, task_file, output


def _pi_binary() -> str:
    # This override keeps tests independent of a real provider or model call.
    return os.environ.get("PI_WORKER_BIN", "pi")


def build_command(args: argparse.Namespace, task_file: Path) -> list[str]:
    command = [
        _pi_binary(),
        "-p",
        "--model",
        args.model,
        "--thinking",
        args.thinking,
    ]
    if args.tools is None:
        command.append("--no-tools")
    else:
        command.extend(("--tools", args.tools))
    command.extend(
        (
            "--no-session",
            "--no-context-files",
            "--no-skills",
            "--no-extensions",
            "--no-prompt-templates",
            "--no-themes",
            "--no-approve",
            f"@{task_file}",
        )
    )
    return command


def _as_bytes(value: bytes | str | None) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8", errors="replace")


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as temporary:
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _metadata_path(output: Path) -> Path:
    return Path(f"{output}.meta.json")


def _timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _run(args: argparse.Namespace, cwd: Path, task_file: Path, output: Path) -> tuple[int, dict[str, Any], bytes]:
    command = build_command(args, task_file)
    started_at = _timestamp()
    started = time.monotonic()
    stdout = b""
    stderr = b""
    exit_code: int | None = None
    error: str | None = None
    status: str

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=args.timeout,
            check=False,
        )
        stdout = _as_bytes(completed.stdout)
        stderr = _as_bytes(completed.stderr)
        exit_code = completed.returncode
        if exit_code != 0:
            status = "nonzero_exit"
            error = f"Pi exited with code {exit_code}"
        elif not stdout.strip():
            status = "empty_output"
            error = "Pi returned empty output"
        else:
            status = "success"
    except subprocess.TimeoutExpired as exc:
        stdout = _as_bytes(exc.stdout)
        stderr = _as_bytes(exc.stderr)
        status = "timeout"
        error = f"Pi exceeded timeout of {args.timeout:g} seconds"
    except OSError as exc:
        status = "spawn_error"
        error = str(exc)

    finished_at = _timestamp()
    metadata: dict[str, Any] = {
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": max(0, int(round((time.monotonic() - started) * 1000))),
        "model": args.model,
        "thinking": args.thinking,
        "cwd": str(cwd),
        "task_file": str(task_file),
        "output": str(output),
        "command": command,
        "exit_code": exit_code,
        "output_published": status == "success",
    }
    if error is not None:
        metadata["error"] = error

    try:
        metadata_bytes = json.dumps(metadata, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        _atomic_write(_metadata_path(output), metadata_bytes)
    except OSError as exc:
        metadata["status"] = "metadata_error"
        metadata["error"] = f"could not write metadata: {exc}"
        metadata["output_published"] = False
        return EXIT_METADATA_ERROR, metadata, stderr

    if status == "success":
        try:
            _atomic_write(output, stdout)
        except OSError as exc:
            metadata["status"] = "publish_error"
            metadata["error"] = str(exc)
            metadata["output_published"] = False
            try:
                metadata_bytes = json.dumps(metadata, indent=2, sort_keys=True).encode("utf-8") + b"\n"
                _atomic_write(_metadata_path(output), metadata_bytes)
            except OSError:
                pass
            return EXIT_PUBLISH_ERROR, metadata, stderr
        return EXIT_SUCCESS, metadata, stderr
    if status == "empty_output":
        return EXIT_EMPTY_OUTPUT, metadata, stderr
    if status == "nonzero_exit":
        return EXIT_NONZERO, metadata, stderr
    if status == "timeout":
        return EXIT_TIMEOUT, metadata, stderr
    if status == "spawn_error":
        return EXIT_SPAWN_ERROR, metadata, stderr
    return EXIT_PUBLISH_ERROR, metadata, stderr


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cwd, task_file, output = _prepare_paths(args)
    except ValueError as exc:
        parser.error(str(exc))

    command = build_command(args, task_file)
    if args.dry_run:
        print(shlex.join(command))
        return EXIT_SUCCESS

    result, metadata, stderr = _run(args, cwd, task_file, output)
    if result != EXIT_SUCCESS:
        message = metadata.get("error", metadata["status"])
        print(f"pi-worker: {message}", file=sys.stderr)
        if stderr:
            print(stderr.decode("utf-8", errors="replace").rstrip(), file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
