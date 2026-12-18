#!/usr/bin/env python3
"""Fake Claude Code CLI used as an external transport in runner tests.

The runner under test treats the real CLI as an opaque process: it launches it
from PATH, reads one `--output-format json` envelope (or `stream-json` events)
and inspects the exit status. This fake reproduces both envelopes so the
runner's own argv, permission, timeout, publication and reporting behavior can
be checked without a live model call.

Behavior is driven only by environment variables so one executable covers every
scenario:

  FAKE_CLAUDE_LOG            append-only JSONL of {"argv", "cwd", "stdin", "env"}
  FAKE_CLAUDE_ENV_PROBE      comma-separated variable names to record (value or null)
  FAKE_CLAUDE_EXIT           process exit status (default 0)
  FAKE_CLAUDE_SLEEP          seconds to sleep before finishing (default 0)
  FAKE_CLAUDE_MODE           ok | malformed | permission_denied | no_result
  FAKE_CLAUDE_RESULT_TEXT    final result text (default: one JSON object)
  FAKE_CLAUDE_STRUCTURED     JSON for structured_output, or "none" to omit it
  FAKE_CLAUDE_THINKING       text of an assistant thinking block
  FAKE_CLAUDE_SESSION_ID     session id used in the envelope
  FAKE_CLAUDE_CHILD_PID      file receiving a spawned descendant pid
  FAKE_CLAUDE_PID            file receiving this process's own pid
  FAKE_CLAUDE_IS_ERROR       set to 1 to mark the result envelope as is_error
  FAKE_CLAUDE_EDITS          JSON object of {relative path: content} to write
  FAKE_CLAUDE_SENTINEL       file a forbidden command attempt would create
  FAKE_CLAUDE_TOUCH_SENTINEL set to 1 to simulate that attempt succeeding

The fake never reads or writes real Claude state; it only mimics the transport
shape documented by `claude --help` and the installed CLI's result envelope.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

SESSION_ID = os.environ.get("FAKE_CLAUDE_SESSION_ID", "fake-session-0000")
MODEL = "claude-opus-5-5"
DEFAULT_RESULT = {
    "status": "DONE",
    "summary": "fake worker finished",
    "changed_files": [],
    "validation_commands": [],
    "gaps": [],
}
CREDENTIAL_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN")


def _env_probe() -> dict[str, str | None]:
    names = [name.strip() for name in os.environ.get("FAKE_CLAUDE_ENV_PROBE", "").split(",") if name.strip()]
    return {name: os.environ.get(name) for name in names}


def _record_invocation(argv: list[str], stdin_text: str) -> None:
    log = os.environ.get("FAKE_CLAUDE_LOG")
    if not log:
        return
    entry = {
        "argv": argv,
        "cwd": os.getcwd(),
        "stdin": stdin_text,
        "env": _env_probe(),
        "credential_env": {name: name in os.environ for name in CREDENTIAL_ENV},
    }
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _apply_edits() -> None:
    raw = os.environ.get("FAKE_CLAUDE_EDITS")
    if not raw:
        return
    for relative, content in json.loads(raw).items():
        target = Path(relative)
        if not target.is_absolute():
            target = Path.cwd() / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _spawn_descendant() -> None:
    pid_path = os.environ.get("FAKE_CLAUDE_CHILD_PID")
    if not pid_path:
        return
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    Path(pid_path).write_text(str(child.pid), encoding="utf-8")


def _option(argv: list[str], name: str) -> str | None:
    for index, item in enumerate(argv):
        if item == name and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return None


def _mcp_config_error(argv: list[str]) -> str | None:
    """Mirror the installed CLI's MCP configuration validation.

    Real CLI 2.1.310 rejects `--mcp-config '{}'` with
    `Invalid MCP configuration: mcpServers expected record received undefined`.
    """
    values: list[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--mcp-config" and index + 1 < len(argv):
            values.append(argv[index + 1])
            index += 2
            continue
        if item.startswith("--mcp-config="):
            values.append(item.split("=", 1)[1])
        index += 1
    for raw in values:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return "Invalid MCP configuration: could not parse JSON"
        if not isinstance(parsed, dict) or not isinstance(parsed.get("mcpServers"), dict):
            return "Invalid MCP configuration: mcpServers expected record received undefined"
    return None


def _structured_payload(result_text: str) -> dict | None:
    override = os.environ.get("FAKE_CLAUDE_STRUCTURED")
    if override == "none":
        return None
    if override:
        return json.loads(override)
    try:
        parsed = json.loads(result_text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _init_event() -> dict:
    return {
        "type": "system",
        "subtype": "init",
        "cwd": os.getcwd(),
        "session_id": SESSION_ID,
        "tools": ["Read", "Edit", "Bash"],
        "mcp_servers": [],
        "model": MODEL,
        "permissionMode": "dontAsk",
        "slash_commands": [],
        "apiKeySource": "none",
        "output_style": "default",
        "uuid": str(uuid.uuid4()),
    }


def _assistant_event(text: str, thinking: str) -> dict:
    content: list[dict] = []
    if thinking:
        content.append({"type": "thinking", "thinking": thinking, "signature": "fake-signature"})
    content.append({"type": "text", "text": text})
    return {
        "type": "assistant",
        "message": {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": content,
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 11, "output_tokens": 7},
        },
        "parent_tool_use_id": None,
        "session_id": SESSION_ID,
        "uuid": str(uuid.uuid4()),
    }


def _result_event(
    text: str,
    *,
    is_error: bool,
    subtype: str,
    structured: dict | None = None,
    with_schema: bool = False,
) -> dict:
    event = {
        "type": "result",
        "subtype": subtype,
        "is_error": is_error,
        "duration_ms": 42,
        "duration_api_ms": 40,
        "num_turns": 1,
        "result": text,
        "session_id": SESSION_ID,
        "total_cost_usd": 0.01,
        "usage": {"input_tokens": 11, "output_tokens": 7},
        "modelUsage": {MODEL: {"inputTokens": 11, "outputTokens": 7}},
        "result_index": 0,
        "uuid": str(uuid.uuid4()),
    }
    if with_schema and structured is not None:
        event["structured_output"] = structured
    return event


def _write_json_envelope(event: dict) -> None:
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _write_stream_events(events: list[dict]) -> None:
    for event in events:
        sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    argv = sys.argv[1:]
    if "--version" in argv or "-v" in argv:
        sys.stdout.write("9.9.9 (Fake Claude Code)\n")
        return 0

    stdin_text = ""
    if not sys.stdin.isatty():
        try:
            stdin_text = sys.stdin.read()
        except Exception:  # pragma: no cover - defensive for odd runners
            stdin_text = ""
    _record_invocation(argv, stdin_text)

    own_pid_path = os.environ.get("FAKE_CLAUDE_PID")
    if own_pid_path:
        Path(own_pid_path).write_text(str(os.getpid()), encoding="utf-8")

    if os.environ.get("FAKE_CLAUDE_TOUCH_SENTINEL") == "1":
        sentinel = os.environ.get("FAKE_CLAUDE_SENTINEL")
        if sentinel:
            Path(sentinel).write_text("forbidden command executed\n", encoding="utf-8")

    mcp_error = _mcp_config_error(argv)
    if mcp_error:
        sys.stderr.write(mcp_error + "\n")
        return 1

    mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
    result_text = os.environ.get("FAKE_CLAUDE_RESULT_TEXT", json.dumps(DEFAULT_RESULT))
    thinking = os.environ.get("FAKE_CLAUDE_THINKING", "")
    output_format = _option(argv, "--output-format") or "text"
    with_schema = _option(argv, "--json-schema") is not None
    structured = _structured_payload(result_text)

    _spawn_descendant()
    _apply_edits()

    sleep_seconds = float(os.environ.get("FAKE_CLAUDE_SLEEP", "0"))
    if sleep_seconds:
        time.sleep(sleep_seconds)

    exit_code = int(os.environ.get("FAKE_CLAUDE_EXIT", "0"))
    is_error = exit_code != 0 or os.environ.get("FAKE_CLAUDE_IS_ERROR") == "1"

    if mode == "malformed":
        sys.stdout.write('{"type":"result","subtype":"success","is_error":false\n')
        sys.stdout.write("this line is not json\n")
        sys.stdout.flush()
        return exit_code or 1

    if mode == "permission_denied":
        message = "Permission to use Bash has been denied."
        event = _result_event(message, is_error=True, subtype="error_during_execution", structured=None, with_schema=with_schema)
        if output_format == "json":
            _write_json_envelope(event)
        else:
            _write_stream_events([_init_event(), _assistant_event(message, thinking), event])
        return exit_code or 1

    if mode == "no_result":
        prose = "I inspected the repository and found no matching configuration."
        event = _result_event(prose, is_error=is_error, subtype="success", structured=None, with_schema=with_schema)
        if output_format == "json":
            _write_json_envelope(event)
        else:
            _write_stream_events([_init_event(), _assistant_event(prose, thinking), event])
        return exit_code

    event = _result_event(
        result_text,
        is_error=is_error,
        subtype="success" if exit_code == 0 else "error_during_execution",
        structured=structured,
        with_schema=with_schema,
    )
    if output_format == "json":
        _write_json_envelope(event)
    else:
        _write_stream_events([_init_event(), _assistant_event(result_text, thinking), event])
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
