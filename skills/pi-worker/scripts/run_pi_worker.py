#!/usr/bin/env python3
"""Run one isolated Pi task and publish only a successful non-empty result."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any


THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
DEFAULT_TIMEOUT = 1200.0
PROCESS_GROUP_GRACE_SECONDS = 0.5

EXIT_SUCCESS = 0
EXIT_USAGE = 2
EXIT_EMPTY_OUTPUT = 3
EXIT_NONZERO = 4
EXIT_TIMEOUT = 5
EXIT_SPAWN_ERROR = 6
EXIT_PUBLISH_ERROR = 7
EXIT_METADATA_ERROR = 8
EXIT_LOCK_CONTENTION = 9

DOCUMENTED_STOP_REASONS = frozenset(
    ("pending", "stop", "length", "toolUse", "error", "aborted", "deferred")
)
UNRESOLVED_OPERATION_TAG_NAMES = frozenset(("file-ops", "read_file"))
HORIZONTAL_WHITESPACE = " \t"
REQUIRED_USAGE_FIELDS = ("input", "output", "cacheRead", "cacheWrite", "totalTokens")
USAGE_COST_FIELDS = ("input", "output", "cacheRead", "cacheWrite", "total")
OPTIONAL_USAGE_FIELDS = ("cacheWrite1h", "reasoning")


class _PiOutputError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        native_metadata: dict[str, Any] | None = None,
        status: str = "invalid_output",
    ) -> None:
        super().__init__(message)
        self.native_metadata = native_metadata
        self.status = status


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
    if str(output).endswith((".meta.json", ".lock")):
        raise ValueError("output path uses a reserved suffix: .meta.json or .lock")
    if task_file in {output, _metadata_path(output), _lock_path(output)}:
        raise ValueError("output path collides with the task file or its artifact family")
    return cwd, task_file, output


def _pi_binary() -> str:
    # This override keeps tests independent of a real provider or model call.
    return os.environ.get("PI_WORKER_BIN", "pi")


def build_command(args: argparse.Namespace, task_file: Path) -> list[str]:
    command = [
        _pi_binary(),
        "-p",
        "--mode",
        "json",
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


def _lock_path(output: Path) -> Path:
    return Path(f"{output}.lock")


def _timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def _native_usage(usage: Any) -> dict[str, Any]:
    if not isinstance(usage, dict):
        raise ValueError("assistant usage must be an object")
    for field in REQUIRED_USAGE_FIELDS:
        if field not in usage or not _is_number(usage[field]):
            raise ValueError(f"assistant usage is missing numeric field {field}")

    cost = usage.get("cost")
    if not isinstance(cost, dict):
        raise ValueError("assistant usage is missing cost")
    for field in USAGE_COST_FIELDS:
        if field not in cost or not _is_number(cost[field]):
            raise ValueError(f"assistant usage cost is missing numeric field {field}")

    native = {field: usage[field] for field in REQUIRED_USAGE_FIELDS}
    native["cost"] = {field: cost[field] for field in USAGE_COST_FIELDS}
    for field in OPTIONAL_USAGE_FIELDS:
        if field in usage:
            if not _is_number(usage[field]):
                raise ValueError(f"assistant usage field {field} must be numeric")
            native[field] = usage[field]
    return native


def _assistant_metadata(message: dict[str, Any]) -> dict[str, Any]:
    required_fields = ("api", "provider", "model", "stopReason")
    for field in required_fields:
        if not isinstance(message.get(field), str) or not message[field]:
            raise ValueError(f"assistant message is missing string field {field}")
    if message["stopReason"] not in DOCUMENTED_STOP_REASONS:
        raise ValueError(f"assistant message has undocumented stop reason {message['stopReason']}")

    response = {
        "api": message["api"],
        "provider": message["provider"],
        "model": message["model"],
        "stopReason": message["stopReason"],
    }
    for field in ("responseModel", "responseId"):
        if field in message:
            if not isinstance(message[field], str) or not message[field]:
                raise ValueError(f"assistant message field {field} must be a non-empty string")
            response[field] = message[field]

    return {"response": response, "usage": _native_usage(message.get("usage"))}


def _parse_fence_line(line: str) -> tuple[str, int, str] | None:
    leading_spaces = len(line) - len(line.lstrip(" "))
    if leading_spaces > 3:
        return None

    candidate = line[leading_spaces:]
    if not candidate or candidate[0] not in "`~":
        return None

    delimiter = candidate[0]
    delimiter_length = len(candidate) - len(candidate.lstrip(delimiter))
    if delimiter_length < 3:
        return None

    suffix = candidate[delimiter_length:]
    if delimiter == "`" and "`" in suffix:
        return None
    return delimiter, delimiter_length, suffix


def _is_fence_close(line: str, opener: tuple[str, int]) -> bool:
    parsed = _parse_fence_line(line)
    if parsed is None:
        return False
    delimiter, delimiter_length, suffix = parsed
    return (
        delimiter == opener[0]
        and delimiter_length >= opener[1]
        and not suffix.strip(HORIZONTAL_WHITESPACE)
    )


def _line_starts_with_operation(line: str) -> bool:
    candidate = line.lstrip(HORIZONTAL_WHITESPACE)
    if not candidate.startswith("<"):
        return False

    for tag_name in UNRESOLVED_OPERATION_TAG_NAMES:
        prefix = f"<{tag_name}"
        if not candidate.startswith(prefix):
            continue
        boundary = candidate[len(prefix) : len(prefix) + 1]
        if not boundary or boundary in HORIZONTAL_WHITESPACE + "/>":
            return True
    return False


def _has_unresolved_operation_intent(text: str) -> bool:
    active_fence: tuple[str, int] | None = None
    for line in text.splitlines():
        if active_fence is not None:
            if _is_fence_close(line, active_fence):
                active_fence = None
            continue

        parsed_fence = _parse_fence_line(line)
        if parsed_fence is not None:
            active_fence = parsed_fence[:2]
            continue
        if _line_starts_with_operation(line):
            return True

    return active_fence is not None


def _strict_json_object(text: str) -> tuple[str, dict[str, Any]]:
    """Accept raw JSON or one outer lowercase ``json`` fence, and nothing else."""

    candidate = text.strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if len(lines) < 3 or lines[0].strip() != "```json" or lines[-1].strip() != "```":
            raise _PiOutputError("Pi returned prose or a non-json Markdown fence")
        inner = "\n".join(lines[1:-1])
        if not inner.strip() or "```" in inner:
            raise _PiOutputError("Pi returned multiple or malformed JSON fences")
        published = inner + "\n"
        parse_value = inner
    else:
        if "```" in candidate or not candidate:
            raise _PiOutputError("Pi returned prose instead of one JSON object")
        published = text
        parse_value = candidate

    def duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name, value in pairs:
            if name in result:
                raise ValueError(f"duplicate JSON key: {name}")
            result[name] = value
        return result

    try:
        value = json.loads(
            parse_value,
            object_pairs_hook=duplicate,
            parse_constant=_reject_json_constant,
        )
    except (TypeError, ValueError) as exc:
        raise _PiOutputError("Pi returned invalid inner JSON") from exc
    if not isinstance(value, dict):
        raise _PiOutputError("Pi returned a JSON value other than an object")
    return published, value


def _parse_json_output(value: bytes) -> tuple[bytes, dict[str, Any]]:
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _PiOutputError("Pi returned invalid UTF-8 JSONL") from exc

    last_assistant: dict[str, Any] | None = None
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line, parse_constant=_reject_json_constant)
        except (TypeError, ValueError) as exc:
            raise _PiOutputError(f"Pi returned malformed JSONL on line {line_number}") from exc
        if not isinstance(event, dict):
            raise _PiOutputError(f"Pi returned a non-object JSONL event on line {line_number}")
        if event.get("type") != "message_end":
            continue
        message = event.get("message")
        if not isinstance(message, dict):
            raise _PiOutputError("Pi returned a message_end event without an object message")
        if message.get("role") == "assistant":
            last_assistant = message

    if last_assistant is None:
        raise _PiOutputError("Pi returned no assistant message_end event")
    if last_assistant.get("role") != "assistant":
        raise _PiOutputError("Pi returned a non-assistant terminal message")

    try:
        native_metadata = _assistant_metadata(last_assistant)
    except ValueError as exc:
        raise _PiOutputError(str(exc)) from exc

    content = last_assistant.get("content")
    if not isinstance(content, list):
        raise _PiOutputError("assistant content must be an array", native_metadata=native_metadata)

    text_blocks: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            raise _PiOutputError("assistant content contains a non-object block", native_metadata=native_metadata)
        if block.get("type") == "text":
            block_text = block.get("text")
            if not isinstance(block_text, str):
                raise _PiOutputError("assistant text block is missing text", native_metadata=native_metadata)
            text_blocks.append(f"{block_text}\n")

    accepted_text = "".join(text_blocks)
    accepted = accepted_text.encode("utf-8")
    if not accepted.strip():
        if last_assistant["stopReason"] in {"error", "aborted"}:
            raise _PiOutputError(
                f"Pi returned assistant stop reason {last_assistant['stopReason']}",
                native_metadata=native_metadata,
                status="assistant_error",
            )
        raise _PiOutputError(
            "Pi returned no non-whitespace assistant text",
            native_metadata=native_metadata,
            status="empty_output",
        )
    if last_assistant["stopReason"] in {"error", "aborted"}:
        raise _PiOutputError(
            f"Pi returned assistant stop reason {last_assistant['stopReason']}",
            native_metadata=native_metadata,
            status="assistant_error",
        )
    if _has_unresolved_operation_intent(accepted_text):
        raise _PiOutputError(
            "Pi returned unresolved operation intent",
            native_metadata=native_metadata,
        )
    try:
        accepted_text, _ = _strict_json_object(accepted_text)
    except _PiOutputError as exc:
        raise _PiOutputError(str(exc), native_metadata=native_metadata) from exc
    return accepted_text.encode("utf-8"), native_metadata


def _acquire_lock(output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(_lock_path(output), "a+b")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        lock_file.close()
        raise
    return lock_file


def _terminate_process_group(process: subprocess.Popen[bytes]) -> None:
    """Terminate Pi and descendants without changing the timeout contract."""

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return

    try:
        process.wait(timeout=PROCESS_GROUP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait()
    except OSError:
        pass


def _run(args: argparse.Namespace, cwd: Path, task_file: Path, output: Path) -> tuple[int, dict[str, Any], bytes]:
    command = build_command(args, task_file)
    started_at = _timestamp()
    started = time.monotonic()

    try:
        lock_file = _acquire_lock(output)
    except BlockingIOError:
        return (
            EXIT_LOCK_CONTENTION,
            {
                "status": "lock_contention",
                "error": "output path locked by another run",
                "output_published": False,
            },
            b"",
        )
    except OSError as exc:
        return (
            EXIT_PUBLISH_ERROR,
            {
                "status": "lock_error",
                "error": f"could not acquire output lock: {exc}",
                "output_published": False,
            },
            b"",
        )

    stdout = b""
    stderr = b""
    exit_code: int | None = None
    error: str | None = None
    status: str
    native_metadata: dict[str, Any] | None = None

    try:
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                process_stdout, process_stderr = process.communicate(timeout=args.timeout)
                stdout = _as_bytes(process_stdout)
                stderr = _as_bytes(process_stderr)
                exit_code = process.returncode
                if exit_code != 0:
                    status = "nonzero_exit"
                    error = f"Pi exited with code {exit_code}"
                elif not stdout.strip():
                    status = "empty_output"
                    error = "Pi returned empty output"
                else:
                    try:
                        stdout, native_metadata = _parse_json_output(stdout)
                        status = "success"
                    except _PiOutputError as exc:
                        native_metadata = exc.native_metadata
                        status = exc.status
                        error = str(exc)
                    except ValueError as exc:
                        status = "invalid_output"
                        error = str(exc)
            except subprocess.TimeoutExpired as exc:
                _terminate_process_group(process)
                process_stdout, process_stderr = process.communicate()
                stdout = _as_bytes(process_stdout) or _as_bytes(exc.stdout)
                stderr = _as_bytes(process_stderr) or _as_bytes(exc.stderr)
                exit_code = None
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
            "output_published": False,
        }
        if native_metadata is not None:
            metadata.update(native_metadata)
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

            metadata["output_published"] = True
            try:
                metadata_bytes = json.dumps(metadata, indent=2, sort_keys=True).encode("utf-8") + b"\n"
                _atomic_write(_metadata_path(output), metadata_bytes)
            except OSError as exc:
                metadata["status"] = "metadata_error"
                metadata["error"] = f"could not write metadata: {exc}"
                metadata["output_published"] = False
                try:
                    metadata_bytes = json.dumps(metadata, indent=2, sort_keys=True).encode("utf-8") + b"\n"
                    _atomic_write(_metadata_path(output), metadata_bytes)
                except OSError:
                    pass
                return EXIT_METADATA_ERROR, metadata, stderr
            return EXIT_SUCCESS, metadata, stderr
        if status == "empty_output":
            return EXIT_EMPTY_OUTPUT, metadata, stderr
        if status == "assistant_error":
            return EXIT_NONZERO, metadata, stderr
        if status == "nonzero_exit":
            return EXIT_NONZERO, metadata, stderr
        if status == "timeout":
            return EXIT_TIMEOUT, metadata, stderr
        if status == "spawn_error":
            return EXIT_SPAWN_ERROR, metadata, stderr
        return EXIT_EMPTY_OUTPUT, metadata, stderr
    finally:
        lock_file.close()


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
