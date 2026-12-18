#!/usr/bin/env python3
"""Process-level tests for the external Claude review runner.

The only mocked dependency is the external ``claude`` executable: every test
places a fake executable on ``PATH`` and runs the real runner as a subprocess.
Expectations come from the task brief (stable CLI and result contract), not from
the runner implementation. The approved 2026-10-26 contract still configures the
requested model and effort but no longer proves the model that actually ran:
``modelUsage`` is ignored input and no receipt carries observed model identity.

The transport is the documented ``--output-format stream-json`` event stream:
the child writes one JSON object per line and only the single ``result`` record
is the strict final envelope, so the framing, not just the payload, is proven.

Two answer modes share that transport. The default asks the CLI to validate the
review against a JSON schema and publishes ``structured_output``; a missing or
malformed structured answer is a failed review, never a lane failure.
``--text-output`` restores the previous launch and the previous strict parse of
the ``result`` string, including its own error classification.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
RUNNER = SCRIPT_DIR / "run_claude_review.py"

MODEL = "claude-opus-5-5"
OTHER_MODEL = "claude-opus-5-4"
SESSION_ID = "afb473d9-f34a-4754-a5f3-afd6fc82fbdf"
# A missing ``modelUsage`` key is a different input from a JSON ``null`` one.
OMIT_MODEL_USAGE = object()
DEFAULT_MODEL_USAGE = object()
# The schema mode reads ``structured_output``; the plain text mode reads
# ``result``. A missing key is a different input from a JSON ``null`` one.
DEFAULT_STRUCTURED_OUTPUT = object()
OMIT_STRUCTURED_OUTPUT = object()
# The closed review vocabulary every answer has to fit, in either mode.
REVIEW_STATUSES = ("accepted", "needs_changes", "incomplete")
REVIEW_FIELDS = ("status", "findings", "evidence", "residual_risks")
STRUCTURED_TOOL = "StructuredOutput"

# The closed diagnostic vocabulary of a rejected CLI run. It is a fixed token,
# not a message: raw provider text must never leave the runner.
FAILURE_CATEGORIES = frozenset(
    {
        "authentication",
        "rate_limit",
        "context_limit",
        "model_unavailable",
        "cli_usage",
        "service_unavailable",
        "unknown",
    }
)

PACKET_SENTINEL = "PACKET-SENTINEL-7f3a91"
# Private text that only exists inside the child's event stream. It must never
# reach an activity report, the metadata receipt or the runner's own output.
STREAM_SENTINEL = "PRIVATE-STREAM-2f9c11"
PACKET_TEXT = f"""# Review packet: claude-review transport

{PACKET_SENTINEL}

## Intent
Make the Strong review lane use the external Claude harness.

## Criteria
- A result is published only after the transport envelope is validated.
- A rejected run never leaves an accepted result behind.

## Diff
--- a/skills/example/SKILL.md
+++ b/skills/example/SKILL.md
@@
-old lane text
+new lane text
"""
PACKET_BYTES = PACKET_TEXT.encode("utf-8")


def _material_finding() -> dict[str, object]:
    return {
        "id": "CR-001",
        "location": "skills/example/SKILL.md:12",
        "risk": "A rejected transport can still leave an accepted result behind.",
        "first_fix": "Validate the transport envelope before publishing the result.",
    }


def _review(
    *,
    status: str = "accepted",
    findings: object = None,
    evidence: object = None,
    residual_risks: object = None,
) -> dict[str, object]:
    return {
        "status": status,
        "findings": [] if findings is None else findings,
        "evidence": ["skills/example/SKILL.md:12"] if evidence is None else evidence,
        "residual_risks": [] if residual_risks is None else residual_risks,
    }


def _usage_entry(**overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "inputTokens": 2,
        "outputTokens": 20,
        "cacheReadInputTokens": 0,
        "cacheCreationInputTokens": 593,
        "contextWindow": 1000000,
        "thinkingTokens": 0,
        "canonicalModel": MODEL,
        "provider": "firstParty",
        "costUSD": 0.005152,
    }
    entry.update(overrides)
    return entry


def _envelope(
    *,
    review: object = None,
    result_text: str | None = None,
    structured_output: object = DEFAULT_STRUCTURED_OUTPUT,
    model_usage: object = DEFAULT_MODEL_USAGE,
    is_error: bool = False,
    subtype: str = "success",
    envelope_type: str = "result",
    permission_denials: object = (),
    session_id: str = SESSION_ID,
) -> dict[str, object]:
    """Build a transport envelope shaped like the real ``--output-format json``.

    The default is the normal harness ``modelUsage``. ``OMIT_MODEL_USAGE``
    builds an envelope without the key, and every other value is passed through
    verbatim (``{}``, ``None``, a string), so the ignored shapes stay distinct.

    ``structured_output`` defaults to the same review the ``result`` text
    carries, so an ordinary envelope is readable in both modes.
    ``OMIT_STRUCTURED_OUTPUT`` leaves the key out: the CLI printed a textual
    answer only, which the schema mode must refuse.
    """
    if review is None:
        review = _review()
    if result_text is None:
        result_text = json.dumps(review)
    if structured_output is DEFAULT_STRUCTURED_OUTPUT:
        structured_output = review
    if model_usage is DEFAULT_MODEL_USAGE:
        model_usage = {MODEL: _usage_entry()}
    envelope: dict[str, object] = {
        "type": envelope_type,
        "subtype": subtype,
        "is_error": is_error,
        "result": result_text,
        "session_id": session_id,
        "num_turns": 1,
        "duration_ms": 1761,
        "duration_api_ms": 1418,
        "stop_reason": "end_turn",
        "total_cost_usd": 0.005152,
        "usage": {
            "input_tokens": 2,
            "cache_creation_input_tokens": 593,
            "cache_read_input_tokens": 0,
            "output_tokens": 20,
        },
        "permission_denials": list(permission_denials),
        "terminal_reason": "completed",
        "uuid": "8d91d467-e09d-48ba-98d0-4abe561d847f",
    }
    if structured_output is not OMIT_STRUCTURED_OUTPUT:
        envelope["structured_output"] = structured_output
    if model_usage is not OMIT_MODEL_USAGE:
        envelope["modelUsage"] = model_usage
    return envelope


def _envelope_text(**kwargs: object) -> str:
    """The final ``result`` record of the stream, newline terminated."""
    return json.dumps(_envelope(**kwargs)) + "\n"


def _stream_line(event: object) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def _init_event() -> dict[str, object]:
    return {
        "type": "system",
        "subtype": "init",
        "session_id": SESSION_ID,
        "model": MODEL,
        "permissionMode": "dontAsk",
        "tools": [],
        "mcp_servers": [],
        "slash_commands": [],
        "apiKeySource": "none",
    }


def _stream_event(detail: dict[str, object]) -> dict[str, object]:
    return {
        "type": "stream_event",
        "event": detail,
        "session_id": SESSION_ID,
        "parent_tool_use_id": None,
        "uuid": "2b7b3b41-2f2e-4c8d-9d1e-6c2f0f1f1a11",
    }


def _block_start(kind: str, **block: object) -> dict[str, object]:
    return _stream_event(
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": kind, **block},
        }
    )


def _assistant_event(*blocks: dict[str, object]) -> dict[str, object]:
    return {
        "type": "assistant",
        "message": {
            "id": "msg_01StreamRecord",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": list(blocks),
            "stop_reason": None,
            "usage": {"input_tokens": 12, "output_tokens": 8},
        },
        "session_id": SESSION_ID,
        "uuid": "6a41a1de-5a1e-4ad8-9f1e-2e4a8f4c3b22",
    }


def _review_stream(
    *,
    review: object = None,
    thinking_text: str = "private reasoning",
    answer_text: str = "private answer",
    partial: bool = True,
    **envelope_kwargs: object,
) -> str:
    """A realistic event stream: init, partial events, assistant, result.

    ``partial`` adds the public ``content_block_start`` records the stream
    transport emits with ``--include-partial-messages``; the assistant record
    carries the private text that must stay out of every report.
    """
    lines = [_stream_line(_init_event())]
    if partial:
        lines.append(_stream_line(_block_start("thinking", thinking="")))
        lines.append(
            _stream_line(
                _stream_event(
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "thinking_delta", "thinking": thinking_text},
                    }
                )
            )
        )
        lines.append(
            _stream_line(_stream_event({"type": "content_block_stop", "index": 0}))
        )
        lines.append(_stream_line(_block_start("text", text="")))
        lines.append(
            _stream_line(
                _stream_event(
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": answer_text},
                    }
                )
            )
        )
    lines.append(
        _stream_line(
            _assistant_event(
                {"type": "thinking", "thinking": thinking_text, "signature": "sig"},
                {"type": "text", "text": answer_text},
            )
        )
    )
    lines.append(_envelope_text(review=review, **envelope_kwargs))
    return "".join(lines)


# Fake executable: records its invocation evidence, then answers like the
# stream transport (or hangs with a pipe-holding descendant for the timeout
# case). ``CHUNKS`` reproduces the child's real write boundaries, so a test can
# split a JSON record or a multi-byte character across pipe reads.
_FAKE_CLAUDE_TEMPLATE = """#!{python}
import json
import os
import sys
import time
from pathlib import Path

SPAWN = Path({spawn!r})
ARGV = Path({argv!r})
STDIN = Path({stdin!r})
CWD = Path({cwd!r})
CHILD_PID = Path({child_pid!r})
MODE = {mode!r}
STDOUT_TEXT = {stdout_text!r}
CHUNKS = {chunks!r}
STDERR_TEXT = {stderr_text!r}
STDERR_BYTES = {stderr_bytes!r}
STDIN_DELAY = {stdin_delay!r}
EXIT_CODE = {exit_code!r}

SPAWN.write_text("spawned", encoding="utf-8")
ARGV.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
CWD.write_text(os.getcwd(), encoding="utf-8")
if STDERR_BYTES:
    # Fill the stderr pipe before touching stdin: a parent that drains only
    # stdout deadlocks here instead of passing.
    filler = b"E" * 8192
    remaining = STDERR_BYTES
    while remaining > 0:
        sys.stderr.buffer.write(filler[: min(remaining, len(filler))])
        remaining -= len(filler)
    sys.stderr.buffer.flush()
if STDIN_DELAY:
    time.sleep(STDIN_DELAY)
STDIN.write_bytes(sys.stdin.buffer.read())
if STDERR_TEXT:
    sys.stderr.write(STDERR_TEXT)
    sys.stderr.flush()
if MODE == "emit_then_hang":
    sys.stdout.write(STDOUT_TEXT)
    sys.stdout.flush()
    time.sleep(300)
    raise SystemExit(0)
if MODE == "late_bad_after_exit":
    import subprocess

    sys.stdout.write(STDOUT_TEXT)
    sys.stdout.flush()
    subprocess.Popen(
        [sys.executable, "-c",
         "import sys,time; time.sleep(0.3); "
         "sys.stdout.write(chr(123)+'broken'+chr(10)); sys.stdout.flush()"],
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=subprocess.DEVNULL,
    )
    raise SystemExit(0)
if MODE == "hang":
    import subprocess

    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(300)"],
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    CHILD_PID.write_text(str(child.pid), encoding="utf-8")
    sys.stdout.flush()
    time.sleep(300)
    raise SystemExit(0)
if CHUNKS:
    for chunk in CHUNKS:
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        time.sleep(0.01)
else:
    sys.stdout.write(STDOUT_TEXT)
    sys.stdout.flush()
raise SystemExit(EXIT_CODE)
"""


# Injected into the runner interpreter only: the first unlink of a publication
# temporary fails once, so later cleanup can succeed. Used to prove that a
# publication fault never leaves an accepted result artifact behind.
_FAULT_SITECUSTOMIZE = '''\
"""One-shot OS unlink failure injected into the publication path."""
import os

_MARKER = os.environ.get("CLAUDE_REVIEW_TEST_UNLINK_MARKER")
_REAL_UNLINK = os.unlink
_REAL_REMOVE = os.remove
_FIRED = False


def _guarded_unlink(path, *, dir_fd=None):
    global _FIRED
    name = os.fspath(path)
    if (
        not _FIRED
        and isinstance(name, str)
        and name.startswith(".claude-review-")
        and name.endswith(".tmp")
    ):
        _FIRED = True
        if _MARKER:
            with open(_MARKER, "w", encoding="utf-8") as handle:
                handle.write(name)
        raise OSError(1, "injected unlink failure")
    return _REAL_UNLINK(path, dir_fd=dir_fd)


def _guarded_remove(path, *, dir_fd=None):
    return _guarded_unlink(path, dir_fd=dir_fd)


if os.environ.get("CLAUDE_REVIEW_TEST_FAIL_UNLINK"):
    os.unlink = _guarded_unlink
    if _REAL_REMOVE is _REAL_UNLINK:
        os.remove = _guarded_remove
'''


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunnerTestCase(unittest.TestCase):
    """Shared harness: temp workspace, fake ``claude`` on ``PATH``, real runner."""

    def setUp(self) -> None:
        if not RUNNER.is_file():
            self.fail(f"runner under test is missing: {RUNNER}")
        self.root = Path(tempfile.mkdtemp(prefix="claude-review-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.out_dir = self.root / "out"
        self.out_dir.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        self.packet = self.root / "packet.md"
        self.packet.write_bytes(PACKET_BYTES)
        self.out = self.out_dir / "review.json"
        self.meta = self.out_dir / "review.json.meta.json"
        self.spawn_marker = self.root / "claude-spawned"
        self.argv_file = self.root / "claude-argv.json"
        self.stdin_file = self.root / "claude-stdin.txt"
        self.cwd_file = self.root / "claude-cwd.txt"
        self.child_pid_file = self.root / "claude-child.pid"

    # -- fixtures ---------------------------------------------------------

    def install_fake_claude(
        self,
        stdout_text: str = "",
        *,
        chunks: list[bytes] | None = None,
        exit_code: int = 0,
        mode: str = "normal",
        stderr_text: str = "",
        stderr_bytes: int = 0,
        stdin_delay: float = 0.0,
    ) -> Path:
        script = _FAKE_CLAUDE_TEMPLATE.format(
            python=sys.executable,
            spawn=str(self.spawn_marker),
            argv=str(self.argv_file),
            stdin=str(self.stdin_file),
            cwd=str(self.cwd_file),
            child_pid=str(self.child_pid_file),
            mode=mode,
            stdout_text=stdout_text,
            chunks=chunks,
            stderr_text=stderr_text,
            stderr_bytes=stderr_bytes,
            stdin_delay=stdin_delay,
            exit_code=exit_code,
        )
        fake = self.bin_dir / "claude"
        fake.write_text(script, encoding="utf-8")
        fake.chmod(0o755)
        return fake

    def reset_artifacts(self) -> None:
        for path in (
            self.out,
            self.meta,
            self.spawn_marker,
            self.argv_file,
            self.stdin_file,
            self.cwd_file,
            self.child_pid_file,
        ):
            if path.exists() or path.is_symlink():
                path.unlink()

    # -- runner invocation ------------------------------------------------

    def base_args(self, effort: str = "high", *, out: Path | None = None) -> list[str]:
        return [
            "--effort",
            effort,
            "--task-file",
            str(self.packet),
            "--out",
            str(out or self.out),
        ]

    def text_args(self, effort: str = "high", *, out: Path | None = None) -> list[str]:
        """The rollback mode: no schema request, the review comes from ``result``."""
        return [*self.base_args(effort, out=out), "--text-output"]

    def run_runner(
        self,
        *args: str,
        timeout: float = 120,
        start_new_session: bool = False,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        # The invoking BB agent shell exports real BB pointers (BB_THREAD_ID,
        # BB_CLI, ...). A test must never publish activity into a live thread.
        for key in [key for key in env if key.startswith("BB_")]:
            del env[key]
        env["PATH"] = f"{self.bin_dir}:/usr/bin:/bin"
        env.pop("PYTHONPATH", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-B", str(RUNNER), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            cwd=str(self.root),
            env=env,
            start_new_session=start_new_session,
        )

    # -- assertions -------------------------------------------------------

    def assert_launch_argv(self, argv: list[str], effort: str) -> None:
        def value(flag: str) -> str:
            self.assertIn(flag, argv, f"missing launch flag {flag}: {argv}")
            index = argv.index(flag)
            self.assertLess(index + 1, len(argv), f"flag {flag} has no value")
            return argv[index + 1]

        self.assertEqual(value("--model"), MODEL)
        self.assertEqual(value("--effort"), effort)
        # The activity caption needs the public event stream; the strict result
        # contract is unchanged and now validated on the final result record.
        self.assertEqual(value("--output-format"), "stream-json")
        for required_stream_flag in ("--verbose", "--include-partial-messages"):
            self.assertIn(required_stream_flag, argv)
        self.assertEqual(value("--tools"), "")
        # The schema answer comes back through a tool; in dontAsk mode an
        # unlisted tool is denied, so this one has to be granted explicitly.
        self.assertIn("--allowedTools", argv, f"the schema answer tool is denied: {argv}")
        granted = [
            argv[index + 1]
            for index, item in enumerate(argv)
            if item == "--allowedTools"
        ]
        self.assertEqual(granted, [STRUCTURED_TOOL], f"default mode granted {granted}: {argv}")
        self.assertEqual(value("--setting-sources"), "")
        self.assertEqual(value("--permission-mode"), "dontAsk")
        self.assertEqual(value("--permission-prompts"), "none")
        self.assertEqual(json.loads(value("--mcp-config")), {"mcpServers": {}})
        self.assertTrue(value("--system-prompt").strip(), "system prompt is empty")
        # The schema mode asks the CLI to validate the review itself. The
        # document is the runner's choice; the closed review contract is not:
        # the four fields are required and the status vocabulary is fixed.
        schema = json.loads(value("--json-schema"))
        self.assertIsInstance(schema, dict, f"--json-schema is not an object: {argv}")
        self.assertEqual(schema.get("type"), "object")
        self.assertEqual(set(schema.get("required") or ()), set(REVIEW_FIELDS))
        properties = schema.get("properties")
        self.assertIsInstance(properties, dict, f"the schema has no properties: {schema}")
        self.assertEqual(set(properties.get("status", {}).get("enum") or ()), set(REVIEW_STATUSES))
        for key in ("findings", "evidence", "residual_risks"):
            self.assertEqual(properties.get(key, {}).get("type"), "array", f"{key} is not an array")
        for required in (
            "--print",
            "--safe-mode",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--no-chrome",
        ):
            self.assertIn(required, argv)
        for forbidden in (
            "--bare",
            "--continue",
            "--resume",
            "--dangerously-skip-permissions",
        ):
            self.assertNotIn(forbidden, argv)

    def assert_not_published(
        self,
        proc: subprocess.CompletedProcess[str],
        *,
        allow_publication_temporaries: bool = False,
    ) -> dict[str, object] | None:
        self.assertNotEqual(
            proc.returncode,
            0,
            f"runner reported success for a rejected run: stdout={proc.stdout!r}",
        )
        self.assertFalse(self.out.exists(), "rejected run published a review result")
        leftovers = sorted(
            path.name
            for path in self.out_dir.iterdir()
            if path.name != self.meta.name
            # Only the injected failed-unlink case may keep a publication
            # temporary: its unlink is the one failure under test.
            and not (
                allow_publication_temporaries
                and path.name.startswith(".claude-review-")
                and path.name.endswith(".tmp")
            )
        )
        self.assertEqual(
            leftovers, [], "rejected run left artifacts besides failure metadata"
        )
        if not self.meta.exists():
            return None
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertIsInstance(meta, dict)
        self.assertNotEqual(meta.get("status"), "success")
        self.assertFalse(meta.get("output_published"))
        self.assertFalse(meta.get("output_sha256"))
        self.assertNotIn(PACKET_SENTINEL, json.dumps(meta))
        return meta

    def assert_clean_out_dir(self, expected: list[str]) -> None:
        names = sorted(path.name for path in self.out_dir.iterdir())
        self.assertEqual(names, sorted(expected), "unexpected artifacts left in --out directory")


class ClaudeReviewSuccessTest(RunnerTestCase):
    def test_success_publishes_validated_result_and_metadata(self) -> None:
        for effort in ("high", "xhigh"):
            with self.subTest(effort=effort):
                self.reset_artifacts()
                review = _review()
                self.install_fake_claude(_envelope_text(review=review))

                # ACT
                proc = self.run_runner(
                    *self.base_args(effort), "--cwd", str(self.project)
                )

                # ASSERT: external invocation shape
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(self.spawn_marker.exists(), "runner never started claude")
                argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
                self.assert_launch_argv(argv, effort)
                self.assertEqual(
                    Path(self.cwd_file.read_text(encoding="utf-8")).resolve(),
                    self.project,
                )
                stdin_text = self.stdin_file.read_text(encoding="utf-8")
                self.assertIn(PACKET_TEXT, stdin_text, "packet was not passed complete on stdin")
                self.assertNotIn(PACKET_SENTINEL, " ".join(argv), "packet body leaked into argv")

                # ASSERT: published result and metadata
                out_bytes = self.out.read_bytes()
                self.assertEqual(json.loads(out_bytes.decode("utf-8")), review)
                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assertEqual(meta["status"], "success")
                self.assertEqual(meta["exit_code"], 0)
                self.assertIs(meta["output_published"], True)
                self.assertEqual(meta["model_requested"], MODEL)
                self.assertNotIn(
                    "model_observed",
                    meta,
                    "a new receipt must not claim observed runtime model identity",
                )
                self.assertEqual(meta["effort_requested"], effort)
                self.assertEqual(
                    meta["packet_sha256"], hashlib.sha256(PACKET_BYTES).hexdigest()
                )
                self.assertEqual(
                    meta["output_sha256"], hashlib.sha256(out_bytes).hexdigest()
                )
                self.assertIsInstance(meta["invocation_id"], str)
                self.assertTrue(meta["invocation_id"])
                self.assertIsInstance(meta["duration_seconds"], (int, float))
                self.assertGreaterEqual(meta["duration_seconds"], 0)
                self.assertEqual(meta.get("session_id"), SESSION_ID)
                self.assertNotIn(PACKET_SENTINEL, json.dumps(meta))
                self.assert_clean_out_dir(["review.json", "review.json.meta.json"])

    def test_needs_changes_and_incomplete_reviews_publish_with_ok_transport(self) -> None:
        cases = {
            "needs_changes with finding": (
                _review(status="needs_changes", findings=[_material_finding()]),
                "high",
            ),
            "incomplete lane": (
                _review(
                    status="incomplete", evidence=[], residual_risks=["lane unavailable"]
                ),
                "xhigh",
            ),
        }
        for name, (review, effort) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(_envelope_text(review=review))

                proc = self.run_runner(*self.base_args(effort))

                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    json.loads(self.out.read_text(encoding="utf-8")), review
                )
                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assertEqual(meta["status"], "success")
                self.assertIs(meta["output_published"], True)
                self.assertEqual(meta["effort_requested"], effort)

    def test_ignored_model_usage_never_blocks_a_valid_review(self) -> None:
        """Envelope shapes that used to fail the identity gate now transport."""
        cases = {
            "absent model usage key": OMIT_MODEL_USAGE,
            "empty model usage": {},
            "null model usage": None,
            "string model usage": MODEL,
            "other model only": {OTHER_MODEL: _usage_entry(canonicalModel=OTHER_MODEL)},
            "expected plus foreign model": {
                MODEL: _usage_entry(),
                OTHER_MODEL: _usage_entry(canonicalModel=OTHER_MODEL),
            },
            "alias model key": {"opus": _usage_entry()},
            "zero output tokens": {MODEL: _usage_entry(outputTokens=0)},
            "canonical model mismatch": {
                MODEL: _usage_entry(canonicalModel=OTHER_MODEL)
            },
            "non first party provider": {MODEL: _usage_entry(provider="bedrock")},
        }
        for name, model_usage in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                review = _review()
                self.install_fake_claude(
                    _envelope_text(review=review, model_usage=model_usage)
                )

                proc = self.run_runner(*self.base_args())

                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                self.assertEqual(
                    json.loads(self.out.read_text(encoding="utf-8")), review
                )
                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assertEqual(meta["status"], "success")
                self.assertIs(meta["output_published"], True)
                self.assertEqual(meta["model_requested"], MODEL)
                self.assertNotIn("model_observed", meta)
                self.assert_clean_out_dir(["review.json", "review.json.meta.json"])

    def test_dry_run_prints_launch_configuration_without_spawning_or_writing(self) -> None:
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(
            *self.base_args("xhigh"), "--cwd", str(self.project), "--dry-run"
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.spawn_marker.exists(), "dry-run started the claude executable")
        self.assertFalse(self.out.exists(), "dry-run wrote the result file")
        self.assertFalse(self.meta.exists(), "dry-run wrote the metadata file")
        self.assert_clean_out_dir([])
        printed = proc.stdout + proc.stderr
        self.assertIn(MODEL, printed)
        self.assertIn("xhigh", printed)
        self.assertIn(str(self.out), printed, "dry-run did not validate the result path")


class ClaudeReviewStructuredModeTest(RunnerTestCase):
    """The default mode asks for a schema and publishes ``structured_output``.

    ``--text-output`` restores the previous launch and parser. The two modes
    read the same envelope differently, and a failed structured answer is a
    malformed review, never an unavailable lane.
    """

    def published(self) -> object:
        return json.loads(self.out.read_text(encoding="utf-8"))

    def receipt(self) -> dict[str, object]:
        return json.loads(self.meta.read_text(encoding="utf-8"))

    def test_the_same_envelope_is_read_by_the_requested_mode(self) -> None:
        text_review = _review(status="needs_changes", findings=[_material_finding()])
        structured_review = _review(evidence=["the CLI-validated answer"])
        stdout = _envelope_text(
            review=structured_review, result_text=json.dumps(text_review)
        )
        cases = {
            "schema mode": (self.base_args(), structured_review),
            "text mode": (self.text_args(), text_review),
        }
        for name, (args, expected) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(stdout)

                proc = self.run_runner(*args)

                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                self.assertEqual(self.published(), expected, f"{name} published the wrong field")
                self.assertEqual(self.receipt()["status"], "success")
                argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
                if name == "schema mode":
                    self.assert_launch_argv(argv, "high")
                else:
                    # The rollback must not ask for or grant the structured answer.
                    self.assertNotIn("--json-schema", argv, f"text mode asked for a schema: {argv}")
                    self.assertNotIn("--allowedTools", argv, f"text mode granted tools: {argv}")
                    self.assertEqual(argv[argv.index("--tools") + 1], "")
                    self.assertIn("--permission-mode", argv)

    def test_missing_structured_answer_is_a_malformed_review(self) -> None:
        cases = {
            "no key": OMIT_STRUCTURED_OUTPUT,
            "null": None,
            "json text": json.dumps(_review()),
            "list": [_review()],
        }
        for name, value in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(_envelope_text(structured_output=value))

                meta = self.assert_not_published(self.run_runner(*self.base_args()))

                self.assertIsNotNone(meta, f"{name}: a rejected run published no receipt")
                assert meta is not None
                self.assertEqual(meta["status"], "invalid_json", f"{name}: {meta}")
                self.assertEqual(meta["failure_detail"], "structured_output_missing")
                self.assert_clean_out_dir([self.meta.name])

    def test_invalid_structured_content_keeps_the_previous_statuses(self) -> None:
        cases = {
            "findings not a list": (
                {**_review(), "findings": "CR-001 at line 12"},
                "invalid_review_schema",
            ),
            "unknown status": (_review(status="approved"), "invalid_review_schema"),
            "evidence missing": (
                {"status": "accepted", "findings": [], "residual_risks": []},
                "invalid_review_schema",
            ),
            "accepted with findings": (
                _review(findings=[_material_finding()]),
                "conflicting_findings",
            ),
            "needs_changes without findings": (
                _review(status="needs_changes"),
                "conflicting_findings",
            ),
        }
        for name, (review, status) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(_envelope_text(structured_output=review))

                meta = self.assert_not_published(self.run_runner(*self.base_args()))

                self.assertIsNotNone(meta, f"{name}: a rejected run published no receipt")
                assert meta is not None
                self.assertEqual(meta["status"], status, f"{name}: {meta}")
                self.assertNotIn(
                    "failure_detail",
                    meta,
                    f"{name}: an invalid review was reported as a missing structured answer",
                )

    def test_retry_exhaustion_is_a_malformed_review_whatever_the_exit(self) -> None:
        # The CLI reports the exhausted schema attempts as a limit subtype; the
        # model ran, so this is not a failure of the lane.
        stdout = _envelope_text(subtype="error_max_structured_output_retries")
        self.install_fake_claude(stdout, exit_code=1)

        meta = self.assert_not_published(self.run_runner(*self.base_args()))

        self.assertIsNotNone(meta, "the exhausted schema run published no receipt")
        assert meta is not None
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta["failure_detail"], "structured_output_failed")
        self.assertNotIn(
            "failure_category", meta, "the harness classified a failed lane, not a review failure"
        )

        # The rollback requests no schema, so the same envelope keeps the
        # previous nonzero-exit classification.
        self.reset_artifacts()
        self.install_fake_claude(stdout, exit_code=1)
        text_meta = self.assert_not_published(self.run_runner(*self.text_args()))
        self.assertIsNotNone(text_meta, "the text-mode failed run published no receipt")
        assert text_meta is not None
        self.assertEqual(text_meta["status"], "nonzero_exit")


class ClaudeReviewProcessTimingTest(RunnerTestCase):
    """The receipt carries the measured subprocess bounds, not an estimate.

    The external review metrics need the true bounds of the child process and a
    monotonic duration. ``duration_seconds`` keeps its whole-invocation meaning;
    the process fields describe only a spawned subprocess and stay null when
    nothing was started.
    """

    def read_meta(self) -> dict[str, object]:
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertIsInstance(meta, dict)
        return meta

    def assert_measured_process_bounds(
        self, meta: dict[str, object], *, minimum_ms: int
    ) -> None:
        started = meta["process_started_at"]
        ended = meta["process_ended_at"]
        elapsed = meta["process_elapsed_ms"]
        self.assertIsInstance(started, str, "a spawned subprocess has no start bound")
        self.assertIsInstance(ended, str, "a spawned subprocess has no end bound")
        self.assertIsInstance(elapsed, int, "process_elapsed_ms is not an integer")
        start_at = datetime.fromisoformat(started)
        end_at = datetime.fromisoformat(ended)
        # UTC bounds with an explicit offset, ordered like the real process.
        self.assertEqual(start_at.utcoffset(), timedelta(0))
        self.assertEqual(end_at.utcoffset(), timedelta(0))
        self.assertLessEqual(start_at, end_at)
        self.assertGreaterEqual(elapsed, minimum_ms)
        # The full measured span is retained inside the whole invocation: it is
        # never rewritten to a guessed request, turn or review duration.
        self.assertLessEqual(
            elapsed / 1000.0,
            meta["duration_seconds"],
            "the subprocess outlived the whole invocation it was measured inside",
        )
        self.assertLessEqual(abs((end_at - start_at).total_seconds() - elapsed / 1000.0), 1.0)

    def test_success_receipt_records_measured_subprocess_bounds_and_thread(self) -> None:
        # The child sleeps after spawn, so the bounds must contain real time.
        self.install_fake_claude(_envelope_text(), stdin_delay=0.4)

        proc = self.run_runner(*self.base_args(), extra_env={"BB_THREAD_ID": "thr_019a2b3c4d"})

        self.assertEqual(proc.returncode, 0, proc.stderr)
        meta = self.read_meta()
        self.assertEqual(meta["status"], "success")
        self.assertEqual(meta["thread_id"], "thr_019a2b3c4d")
        self.assert_measured_process_bounds(meta, minimum_ms=350)
        # The legacy whole-invocation duration keeps its own semantics.
        self.assertGreaterEqual(meta["duration_seconds"], 0.4)

    def test_failed_transport_keeps_measured_bounds_without_a_result(self) -> None:
        self.install_fake_claude(_envelope_text(), exit_code=2)

        proc = self.run_runner(*self.base_args())

        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta, "a failed transport published no receipt")
        self.assertEqual(meta["status"], "nonzero_exit")
        self.assertFalse(meta["output_published"])
        # No trusted thread context in this run: no attribution is guessed.
        self.assertIsNone(meta["thread_id"])
        self.assert_measured_process_bounds(meta, minimum_ms=0)

    def test_receipt_without_a_spawned_subprocess_keeps_null_bounds(self) -> None:
        # No `claude` on PATH: the runner never spawns anything to measure.
        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()

        proc = self.run_runner(*self.base_args(), extra_env={"PATH": str(empty_bin)})

        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta, "a missing executable published no receipt")
        self.assertEqual(meta["status"], "claude_not_found")
        self.assertIsNone(meta["thread_id"])
        for key in ("process_started_at", "process_ended_at", "process_elapsed_ms"):
            self.assertIsNone(meta[key], f"{key} was recorded without a subprocess")
        self.assertIsInstance(meta["duration_seconds"], (int, float))

    def test_untrusted_thread_names_are_not_attributed(self) -> None:
        for thread_id in ("thr_ABC", "not-a-thread", ""):
            with self.subTest(thread_id=thread_id):
                self.reset_artifacts()
                self.install_fake_claude(_envelope_text(), exit_code=2)
                proc = self.run_runner(
                    *self.base_args(), extra_env={"BB_THREAD_ID": thread_id}
                )
                meta = self.assert_not_published(proc)
                self.assertIsNone(
                    meta["thread_id"], "an unvalidated thread name reached the receipt"
                )


class ClaudeReviewRejectionTest(RunnerTestCase):
    def assert_rejected_midstream(self, stdout_text: str, *, exit_code: int = 0) -> None:
        self.install_fake_claude(stdout_text, exit_code=exit_code)
        self.assert_not_published(self.run_runner(*self.base_args()))
        self.assertTrue(self.spawn_marker.exists(), "claude was not invoked before validation")

    def test_invalid_arguments_are_rejected_before_spawning(self) -> None:
        self.install_fake_claude(_envelope_text())
        cases = {
            "unsupported effort": [
                "--effort",
                "max",
                "--task-file",
                str(self.packet),
                "--out",
                str(self.out),
            ],
            "model override": [*self.base_args(), "--model", OTHER_MODEL],
            "absent task file": [
                "--effort",
                "high",
                "--task-file",
                str(self.root / "absent-packet.md"),
                "--out",
                str(self.out),
            ],
            "missing out": ["--effort", "high", "--task-file", str(self.packet)],
        }
        for name, args in cases.items():
            with self.subTest(case=name):
                proc = self.run_runner(*args)
                self.assert_not_published(proc)
                self.assertFalse(
                    self.spawn_marker.exists(),
                    "arguments were validated only after the claude invocation",
                )
    def test_invalid_review_schema_is_rejected(self) -> None:
        cases = {
            "accepted with findings": _review(findings=[_material_finding()]),
            "needs_changes without findings": _review(status="needs_changes"),
            "unknown status": _review(status="approved"),
            "findings not a list": {**_review(), "findings": "CR-001 at line 12"},
            "evidence missing": {
                "status": "accepted",
                "findings": [],
                "residual_risks": [],
            },
            "residual_risks not a list": {
                **_review(),
                "residual_risks": {"later": "note"},
            },
        }
        for name, review in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.assert_rejected_midstream(_envelope_text(review=review))
    def test_malformed_transport_output_is_rejected(self) -> None:
        cases = {
            "not json": "review accepted, nothing to see",
            "empty stdout": "",
            "stdout not an object": json.dumps([_envelope()]),
            # The ignored field is still part of the envelope: invalid JSON
            # inside it keeps the whole transport invalid.
            "non finite model usage": _envelope_text(model_usage=float("nan")),
        }
        for name, stdout_text in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.assert_rejected_midstream(stdout_text)

    def test_text_mode_still_rejects_a_malformed_review_text(self) -> None:
        """``--text-output`` keeps the old text parser and its statuses.

        The shapes below are malformed *review text*. The schema mode never
        reads that text, so they belong to the rollback mode and fail there.
        """
        cases = {
            "empty result": (_envelope_text(result_text=""), "empty_result"),
            "markdown fence": (
                _envelope_text(result_text="```json\n" + json.dumps(_review()) + "\n```"),
                "invalid_json",
            ),
            "prose around json": (
                _envelope_text(result_text="Here is the review:\n" + json.dumps(_review())),
                "invalid_json",
            ),
            "non object review": (
                _envelope_text(result_text=json.dumps([_review()])),
                "invalid_review_schema",
            ),
            "non finite number": (
                _envelope_text(
                    result_text=(
                        '{"status":"accepted","findings":[],"evidence":[],'
                        '"residual_risks":[],"score":NaN}'
                    )
                ),
                "invalid_json",
            ),
            "duplicate keys": (
                _envelope_text(
                    result_text=(
                        '{"status":"accepted","status":"needs_changes",'
                        '"findings":[],"evidence":[],"residual_risks":[]}'
                    )
                ),
                "invalid_json",
            ),
        }
        for name, (stdout_text, status) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(stdout_text)
                meta = self.assert_not_published(self.run_runner(*self.text_args()))
                self.assertIsNotNone(meta, f"{name}: a rejected run published no receipt")
                assert meta is not None
                self.assertEqual(meta["status"], status, f"{name}: {meta}")
    def test_error_envelopes_and_permission_denials_fail_closed(self) -> None:
        cases = {
            "is_error flag": _envelope_text(
                is_error=True, subtype="error_during_execution"
            ),
            "error subtype": _envelope_text(subtype="error_max_turns"),
            "non result type": _envelope_text(envelope_type="assistant"),
            "permission denial": _envelope_text(
                permission_denials=[{"tool_name": "Bash", "tool_use_id": "toolu_01"}]
            ),
        }
        for name, stdout_text in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.assert_rejected_midstream(stdout_text)
    def test_nonzero_exit_is_rejected_even_with_valid_envelope(self) -> None:
        self.install_fake_claude(_envelope_text(), exit_code=1)

        proc = self.run_runner(*self.base_args())

        self.assert_not_published(proc)
        self.assertTrue(self.spawn_marker.exists())
    def test_missing_claude_executable_fails_without_artifacts(self) -> None:
        proc = self.run_runner(*self.base_args())

        self.assert_not_published(proc)

    def test_failure_metadata_does_not_leak_executable_stderr(self) -> None:
        secret = "sk-ant-SECRET-9f3a2b"
        # A retained transport failure (nonzero exit), not the removed model gate.
        self.install_fake_claude(
            _envelope_text(),
            exit_code=1,
            stderr_text=f"Authorization: Bearer {secret}\n",
        )

        proc = self.run_runner(*self.base_args())

        self.assert_not_published(proc)
        for artifact in self.out_dir.iterdir():
            self.assertNotIn(
                secret,
                artifact.read_text(encoding="utf-8", errors="replace"),
                f"{artifact.name} dumped executable stderr",
            )


class ClaudeReviewFailureCategoryTest(RunnerTestCase):
    """A nonzero CLI exit must explain itself with one fixed, safe category.

    The runner used to report only the fixed ``nonzero_exit`` code, so a caller
    could not tell an unusable login from a rate limit. The reason is additive:
    the status, its stderr wording and the refusal to publish stay unchanged,
    and the category comes from a closed vocabulary derived from bounded
    in-memory error text only -- no raw stderr, result or credential may reach
    the receipt, the runner output or a published artifact.
    """

    def error_envelope_text(
        self, result_text: str, errors: list[str] | None = None
    ) -> str:
        """A failing transport envelope: ``is_error`` with a final result."""
        envelope = _envelope(
            is_error=True,
            subtype="error_during_execution",
            result_text=result_text,
        )
        if errors is not None:
            envelope["errors"] = errors
        return json.dumps(envelope) + "\n"

    def assert_category(
        self,
        expected: str,
        *,
        stdout_text: str = "",
        stderr_text: str = "",
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
        self.install_fake_claude(stdout_text, exit_code=1, stderr_text=stderr_text)

        proc = self.run_runner(*self.base_args())

        self.assertTrue(self.spawn_marker.exists(), "claude was not invoked")
        meta = self.assert_not_published(proc)
        if meta is None:
            self.fail("a rejected run published no failure receipt")
        # The reason is additive: the fixed status and its fixed stderr wording
        # stay, so existing callers keep their contract.
        self.assertEqual(meta["status"], "nonzero_exit")
        self.assertEqual(proc.stderr.strip(), "claude-review: nonzero_exit")
        self.assertIn(meta["failure_category"], FAILURE_CATEGORIES)
        self.assertEqual(meta["failure_category"], expected)
        return proc, meta

    def test_stderr_error_text_maps_to_a_fixed_category(self) -> None:
        cases = {
            "rate limit event": ("API Error: 429 rate_limit_error\n", "rate_limit"),
            "limit reached": (
                "You've hit your limit - resets 3pm\n",
                "rate_limit",
            ),
            "expired auth": (
                "authentication_error: OAuth token has expired\n",
                "authentication",
            ),
            "invalid key": ("Invalid API key - Please run /login\n", "authentication"),
            "prompt too long": (
                "Prompt is too long: 245000 tokens\n",
                "context_limit",
            ),
            "context length": (
                "context_length_exceeded: 245000 > 200000\n",
                "context_limit",
            ),
            "unknown model": (
                "model_not_found: claude-opus-5-5\n",
                "model_unavailable",
            ),
            "bad flag": ("error: unknown option '--effort'\n", "cli_usage"),
            "overloaded": ("API Error: 529 overloaded_error\n", "service_unavailable"),
        }
        for name, (stderr_text, expected) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.assert_category(expected, stderr_text=stderr_text)

    def test_error_envelope_supplies_the_category_of_a_failed_result(self) -> None:
        cases = {
            "result field": (
                self.error_envelope_text("API Error: 429 rate_limit_error"),
                "rate_limit",
            ),
            "errors field": (
                self.error_envelope_text(
                    "the reviewer stopped", errors=["prompt is too long"]
                ),
                "context_limit",
            ),
        }
        for name, (stdout_text, expected) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                # No stderr at all: the reason can only come from the envelope.
                self.assert_category(expected, stdout_text=stdout_text)

    def test_unfamiliar_error_text_is_unknown(self) -> None:
        cases = {
            "stderr prose": (
                {"stderr_text": "The harness closed the connection unexpectedly.\n"},
                "unknown",
            ),
            "envelope prose": (
                {
                    "stdout_text": self.error_envelope_text(
                        "The reviewer stopped without a reason."
                    )
                },
                "unknown",
            ),
        }
        for name, (fake_kwargs, expected) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.assert_category(expected, **fake_kwargs)

    def test_non_error_envelope_fields_never_classify(self) -> None:
        """Only an ``is_error`` envelope contributes text: a payload is data."""
        review = {**_review(), "evidence": ["rate_limit_error in the child log"]}
        envelope = _envelope(is_error=False, review=review)
        envelope["errors"] = ["prompt is too long"]

        self.assert_category("unknown", stdout_text=json.dumps(envelope) + "\n")

    def test_failure_category_is_recorded_only_for_a_rejected_run(self) -> None:
        # A published review carries no failure reason.
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(*self.base_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertNotIn("failure_category", meta)

        # An owner-approved error envelope reported with exit status zero keeps
        # its validation status and exposes the same honest classifier value as
        # a nonzero exit; it is still never published as a review.
        self.reset_artifacts()
        self.install_fake_claude(
            self.error_envelope_text("API Error: 429 rate_limit_error")
        )

        proc = self.run_runner(*self.base_args())

        meta = self.assert_not_published(proc)
        if meta is None:
            self.fail("a rejected run published no failure receipt")
        self.assertEqual(meta["status"], "terminal_error")
        self.assertIn(meta["failure_category"], FAILURE_CATEGORIES)
        self.assertEqual(meta["failure_category"], "rate_limit")

    def test_category_never_carries_the_raw_diagnostic(self) -> None:
        secret = "sk-ant-SECRET-7b21ce"
        marker = "authentication_error"
        stderr_text = f"API Error: 401 {marker} - Authorization: Bearer {secret}\n"

        proc, meta = self.assert_category("authentication", stderr_text=stderr_text)

        evidence = {
            "runner stdout": proc.stdout,
            "runner stderr": proc.stderr,
            "metadata": json.dumps(meta),
        }
        for artifact in self.out_dir.iterdir():
            evidence[artifact.name] = artifact.read_text(
                encoding="utf-8", errors="replace"
            )
        for where, text in evidence.items():
            self.assertNotIn(secret, text, f"a credential leaked into {where}")
            self.assertNotIn(marker, text, f"raw error text leaked into {where}")
            self.assertNotIn("Authorization", text, f"raw error text leaked into {where}")


class ClaudeReviewArtifactSafetyTest(RunnerTestCase):
    def test_existing_result_is_never_overwritten(self) -> None:
        prior = json.dumps(_review()).encode("utf-8")
        self.out.write_bytes(prior)
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(*self.base_args())

        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.out.read_bytes(), prior, "prior result was overwritten")
        self.assertFalse(
            self.spawn_marker.exists(),
            "existing artifacts were checked only after the claude invocation",
        )
        self.assert_clean_out_dir(["review.json"])

    def test_existing_metadata_is_never_overwritten(self) -> None:
        prior = b'{"status":"success","output_published":true}'
        self.meta.write_bytes(prior)
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(*self.base_args())

        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.meta.read_bytes(), prior, "prior metadata was overwritten")
        self.assertFalse(self.out.exists(), "result was published next to prior metadata")
        self.assertFalse(self.spawn_marker.exists())
        self.assert_clean_out_dir(["review.json.meta.json"])

    def test_output_colliding_with_packet_is_refused(self) -> None:
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(*self.base_args(out=self.packet))

        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.packet.read_bytes(), PACKET_BYTES, "review packet was overwritten")
        self.assertFalse((self.root / "packet.md.meta.json").exists())
        self.assertFalse(self.spawn_marker.exists())
        self.assert_clean_out_dir([])

    def test_symlinked_output_is_refused(self) -> None:
        victim = self.root / "victim.json"
        victim.write_bytes(b'{"status":"keep"}')
        self.out.symlink_to(victim)
        self.install_fake_claude(_envelope_text())

        proc = self.run_runner(*self.base_args())

        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(victim.read_bytes(), b'{"status":"keep"}', "symlink target was overwritten")
        self.assertFalse(self.spawn_marker.exists())
        self.assert_clean_out_dir(["review.json"])

    def test_publication_unlink_failure_leaves_no_accepted_result(self) -> None:
        self.install_fake_claude(_envelope_text())
        fault_dir = self.root / "fault"
        fault_dir.mkdir()
        (fault_dir / "sitecustomize.py").write_text(
            _FAULT_SITECUSTOMIZE, encoding="utf-8"
        )
        marker = self.root / "injected-unlink.txt"

        proc = self.run_runner(
            *self.base_args(),
            extra_env={
                "PYTHONPATH": str(fault_dir),
                "CLAUDE_REVIEW_TEST_FAIL_UNLINK": "1",
                "CLAUDE_REVIEW_TEST_UNLINK_MARKER": str(marker),
            },
        )

        self.assertTrue(marker.exists(), "injected unlink failure never reached publish")
        self.assertTrue(marker.read_text(encoding="utf-8").startswith(".claude-review-"))
        self.assert_not_published(proc, allow_publication_temporaries=True)


class ClaudeReviewTimeoutTest(RunnerTestCase):
    def test_timeout_terminates_descendant_holding_pipes(self) -> None:
        # Real pipes, real process group: the reader threads own stdout/stderr
        # while the deadline path reaps the group, so a cleanup fault (closed
        # pipe, ValueError/OSError, unconfirmed reap) changes the receipt here.
        self.install_fake_claude(mode="hang")

        started = time.monotonic()
        proc = self.run_runner(
            *self.base_args(), "--timeout", "2", timeout=90, start_new_session=True
        )
        elapsed = time.monotonic() - started

        self.assertNotEqual(proc.returncode, 0, "timed out run reported success")
        self.assertLess(
            elapsed,
            30,
            "runner waited for the pipe-holding descendant instead of the deadline",
        )
        self.assertFalse(self.out.exists(), "timed out run published a result")
        # The deadline must keep its own failure status and the receipt of the
        # group we killed: a masked cleanup error would relabel this run.
        self.assertTrue(self.meta.exists(), "a timed out run published no receipt")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta.get("status"), "timeout")
        self.assertEqual(meta.get("exit_code"), -signal.SIGKILL)
        self.assertFalse(meta.get("output_published"))
        # A timeout is a measured run: its bounds exist even without a result.
        self.assertIsInstance(meta.get("process_started_at"), str)
        self.assertIsInstance(meta.get("process_ended_at"), str)
        self.assertIsInstance(meta.get("process_elapsed_ms"), int)
        self.assertGreaterEqual(meta.get("process_elapsed_ms"), 1_000)
        self.assertEqual(
            proc.stderr.strip(),
            "claude-review: timeout",
            "the failure path did not report its own transport status",
        )

        self.assertTrue(self.child_pid_file.exists(), "fake claude never started")
        descendant = int(self.child_pid_file.read_text(encoding="utf-8"))
        deadline = time.monotonic() + 5
        try:
            while _is_alive(descendant) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(
                _is_alive(descendant),
                "timeout left the descendant process running",
            )
        finally:
            if _is_alive(descendant):
                os.kill(descendant, signal.SIGKILL)


class ClaudeReviewStreamTransportTest(RunnerTestCase):
    """The child speaks the documented JSON-lines stream, not one blob.

    ``--output-format stream-json --verbose --include-partial-messages`` emits
    one JSON object per line: system/assistant/stream_event records plus exactly
    one final ``result`` record. Only that record is the strict envelope, so the
    framing is part of the contract and a broken frame must fail closed.
    """

    def assert_no_stream_leak(
        self, proc: subprocess.CompletedProcess[str], meta: dict[str, object]
    ) -> None:
        evidence = {
            "runner stdout": proc.stdout,
            "runner stderr": proc.stderr,
            "metadata": json.dumps(meta),
        }
        if self.out.exists():
            evidence["published result"] = self.out.read_text(encoding="utf-8")
        for where, text in evidence.items():
            self.assertNotIn(
                STREAM_SENTINEL, text, f"private stream text leaked into {where}"
            )

    def test_multiline_stream_publishes_only_the_final_result_record(self) -> None:
        review = _review()
        stream = _review_stream(
            review=review,
            thinking_text=f"reasoning {STREAM_SENTINEL}",
            answer_text=f"answer {STREAM_SENTINEL}",
        )
        self.install_fake_claude(stream)

        proc = self.run_runner(*self.base_args(), "--cwd", str(self.project))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "the event stream leaked to runner stdout")
        out_text = self.out.read_text(encoding="utf-8")
        self.assertEqual(json.loads(out_text), review)
        self.assertNotIn(
            '"type": "result"',
            out_text,
            "the transport envelope was published as the review result",
        )
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assertEqual(
            meta["output_sha256"], hashlib.sha256(self.out.read_bytes()).hexdigest()
        )
        self.assertEqual(
            meta["packet_sha256"], hashlib.sha256(PACKET_BYTES).hexdigest()
        )
        self.assertEqual(meta.get("session_id"), SESSION_ID)
        self.assertNotIn("model_observed", meta)
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])
        self.assert_no_stream_leak(proc, meta)

    def test_fragmented_stream_records_and_utf8_are_reassembled(self) -> None:
        review = _review()
        cyrillic = "Черновые размышления"
        data = _review_stream(review=review, thinking_text=cyrillic).encode("utf-8")
        char_start = data.index(cyrillic.encode("utf-8"))
        # Cut in the middle of a multi-byte character and in the middle of a
        # record's key token: both must be reassembled by the reader.
        cuts = sorted(
            {
                char_start + 1,
                data.index(b'"type": "assistant"') + 8,
                data.index(b'"type": "stream_event"') + 12,
                len(data) // 2,
            }
        )
        self.assertEqual(
            data[char_start + 1] & 0xC0,
            0x80,
            "the fixture does not split a multi-byte character after all",
        )
        chunks: list[bytes] = []
        previous = 0
        for cut in cuts:
            chunks.append(data[previous:cut])
            previous = cut
        chunks.append(data[previous:])
        self.assertGreater(len(chunks), 3, "the stream was not fragmented")
        self.install_fake_claude(chunks=chunks)

        proc = self.run_runner(*self.base_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])

    def test_stream_without_a_result_record_is_rejected(self) -> None:
        stream = "".join(
            [
                _stream_line(_init_event()),
                _stream_line(_assistant_event({"type": "text", "text": "partial"})),
            ]
        )
        self.install_fake_claude(stream)

        self.assert_not_published(self.run_runner(*self.base_args()))

    def test_duplicate_result_records_are_rejected(self) -> None:
        # Two authoritative envelopes leave the published verdict ambiguous, so
        # the run must fail closed instead of silently choosing one of them.
        conflicting = _review(status="needs_changes", findings=[_material_finding()])
        stream = "".join(
            [
                _stream_line(_init_event()),
                _envelope_text(),
                _envelope_text(review=conflicting),
            ]
        )
        self.install_fake_claude(stream)

        self.assert_not_published(self.run_runner(*self.base_args()))

    def test_malformed_stream_record_fails_closed(self) -> None:
        # A corrupted record must not be skipped: the reviewer has no way to
        # know whether it carried decision-critical output.
        stream = "".join(
            [
                _stream_line(_init_event()),
                '{"type":"assistant","message":{',
                _envelope_text(),
            ]
        )
        self.install_fake_claude(stream)

        self.assert_not_published(self.run_runner(*self.base_args()))

    def test_large_packet_and_stderr_volume_complete_without_deadlock(self) -> None:
        payload = PACKET_TEXT.encode("utf-8") + b"x" * (2 * 1024 * 1024)
        big_packet = self.root / "big-packet.md"
        big_packet.write_bytes(payload)
        review = _review()
        # The child fills its stderr pipe before reading the 2 MiB packet, so a
        # runner that drains only stdout cannot finish this run.
        self.install_fake_claude(
            _review_stream(review=review),
            stderr_bytes=1024 * 1024,
            stdin_delay=0.5,
        )

        started = time.monotonic()
        proc = self.run_runner(
            "--effort",
            "high",
            "--task-file",
            str(big_packet),
            "--out",
            str(self.out),
            timeout=120,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(proc.returncode, 0, proc.stderr[:2000])
        self.assertLess(elapsed, 60, "stream reading made a large packet unbounded")
        self.assertGreater(
            len(payload), 1_000_000, "the packet does not exceed the pipe capacity"
        )
        self.assertEqual(
            self.stdin_file.read_bytes(), payload, "the packet was not passed complete"
        )
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertEqual(meta["packet_sha256"], hashlib.sha256(payload).hexdigest())
        self.assertNotIn("EEE", json.dumps(meta), "child stderr reached the receipt")


REVIEW_TEXT_SENTINEL = "PRIVATE-REVIEW-TEXT-5d21e0"
DIAGNOSIS_KEYS = ("failure_detail", "review_text_shape")


class ClaudeReviewTextDiagnosisTest(RunnerTestCase):
    """A review text that is not one strict JSON object keeps the closed
    ``invalid_json`` status, and the receipt adds the failed stage plus a
    content-free description of that text.

    This is the rollback mode: ``--text-output`` asks for no schema, the
    envelope carries the model's review as a ``result`` string, and only a
    failed strict parse of that string may add ``failure_detail`` and
    ``review_text_shape``; the text itself is never copied into the receipt.
    """

    def reject_review_text(self, text: str) -> dict[str, object]:
        self.reset_artifacts()
        self.install_fake_claude(_envelope_text(result_text=text))
        meta = self.assert_not_published(self.run_runner(*self.text_args("medium")))
        self.assertIsNotNone(meta, "rejected review text left neither receipt nor result")
        assert meta is not None
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta["failure_detail"], "invalid_review_json")
        self.assertNotIn(REVIEW_TEXT_SENTINEL, json.dumps(meta))
        return meta

    def shape_of(self, text: str) -> dict[str, object]:
        return self.reject_review_text(text)["review_text_shape"]

    def test_non_strict_review_text_is_described_by_form_only(self) -> None:
        review = json.dumps(_review())
        prose = f"Summary {REVIEW_TEXT_SENTINEL}:"
        cases = {
            # The whole answer is one fenced block: no prose around the object.
            "whole fence wrapper": (
                "```json\n" + review + "\n```",
                dict(reason="syntax", fenced=True,
                     text_before_object=False, text_after_object=False)),
            "prose before the object": (
                prose + "\n" + review,
                dict(reason="syntax", fenced=False,
                     text_before_object=True, text_after_object=False)),
            "prose after the object": (
                review + "\n" + prose,
                dict(reason="syntax", fenced=False,
                     text_before_object=False, text_after_object=True)),
            # No object at all: neither boundary exists, so the whole answer is
            # text outside the object on both sides, not a shred of content.
            "prose only, no object": (
                prose,
                dict(reason="syntax", fenced=False,
                     text_before_object=True, text_after_object=True)),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.shape_of(text), {**expected, "chars": len(text)})

    def test_strict_parse_failures_keep_the_cause_not_the_text(self) -> None:
        complete = ('{"status":"accepted","findings":[],"evidence":[],'
                    '"residual_risks":[]')
        cases = {
            # A repeated key is valid JSON for a lenient reader and invalid here.
            "duplicate key": (complete + ',"status":"accepted"}', "duplicate_key"),
            "nan constant": (complete + ',"score":NaN}', "nonfinite_number"),
            # Fits JSON syntax, does not fit a finite JSON number.
            "overflowing number": (complete + ',"score":1e999}', "nonfinite_number"),
        }
        for name, (text, reason) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(
                    self.shape_of(text),
                    {"reason": reason, "chars": len(text), "fenced": False,
                     "text_before_object": False, "text_after_object": False},
                )

    def test_success_and_earlier_rejections_carry_no_review_text_diagnosis(self) -> None:
        self.install_fake_claude(_envelope_text())
        proc = self.run_runner(*self.text_args("medium"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        success = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(success["status"], "success")
        for key in DIAGNOSIS_KEYS:
            self.assertNotIn(key, success, "a valid review was diagnosed as a shape")
        # These fail before, or after, the review text: the transport record is
        # not readable, or it parses strictly and the object has the wrong keys.
        rejected = {
            "stream is not json": (
                "review accepted, nothing to see", "invalid_json"),
            "envelope carries a non finite number": (
                _envelope_text(model_usage=float("nan")), "invalid_json"),
            "strict object of the wrong schema": (
                _envelope_text(result_text=json.dumps({"status": "accepted"})),
                "invalid_review_schema"),
        }
        for name, (stdout_text, status) in rejected.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(stdout_text)
                meta = self.assert_not_published(self.run_runner(*self.text_args("medium")))
                self.assertIsNotNone(meta, f"rejected run {name} left no receipt")
                assert meta is not None
                self.assertEqual(meta["status"], status)
                for key in DIAGNOSIS_KEYS:
                    self.assertNotIn(key, meta, f"{name} was diagnosed as a review text")

    def test_receipt_with_a_review_text_shape_passes_the_round_consumer(self) -> None:
        import importlib.util

        path = SCRIPT_DIR.parent.parent / "handoff" / "scripts" / "review_round.py"
        spec = importlib.util.spec_from_file_location("review_round_contract", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        meta = self.reject_review_text("```json\n" + json.dumps(_review()) + "\n```")
        # The round consumer must accept the receipt and must not read this
        # rejected run as an unavailable lane.
        module.check_metadata(meta, "opus")
        self.assertFalse(module.classified_unavailable(meta))



class ClaudeReviewUsageReceiptTest(RunnerTestCase):
    """A successful run stores only the four allowed counters from result.usage.

    Expectations come from the task contract: the terminal result's numeric
    usage is optional receipt metadata; only input_tokens, output_tokens,
    cache_read_input_tokens and cache_creation_input_tokens are kept when they
    are non-negative integers (booleans are not numbers), zero is preserved and
    an empty selection omits the receipt key. The review verdict, failures and
    publication are unchanged by any usage shape.
    """

    OMIT_USAGE = object()

    def envelope_with_usage(self, usage: object, **kwargs: object) -> str:
        envelope = _envelope(**kwargs)
        if usage is self.OMIT_USAGE:
            envelope.pop("usage", None)
        else:
            envelope["usage"] = usage
        return json.dumps(envelope) + "\n"

    def read_meta(self) -> dict[str, object]:
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertIsInstance(meta, dict)
        return meta

    def run_with_usage(self, usage: object, **kwargs: object) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
        self.install_fake_claude(self.envelope_with_usage(usage, **kwargs))
        proc = self.run_runner(*self.base_args())
        return proc, self.read_meta()

    def test_success_keeps_only_the_four_allowed_counters_and_preserves_zero(self) -> None:
        review = _review()
        proc, meta = self.run_with_usage(
            {
                "input_tokens": 2,
                "output_tokens": 20,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 593,
                "service_tier": "standard",
                "server_tool_use": {"web_search_requests": 3},
                "ephemeral_1h_input_tokens": 17,
            },
            review=review,
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        self.assertEqual(
            meta.get("usage"),
            {
                "input_tokens": 2,
                "output_tokens": 20,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 593,
            },
        )

    def test_zero_only_usage_is_kept_not_treated_as_empty(self) -> None:
        proc, meta = self.run_with_usage({"input_tokens": 0, "output_tokens": 0})

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(meta.get("usage"), {"input_tokens": 0, "output_tokens": 0})

    def test_partial_usage_keeps_present_valid_counters_without_filling_missing_ones(self) -> None:
        cases = {
            "only input": (
                {"input_tokens": 7},
                {"input_tokens": 7},
            ),
            "only cache read": (
                {"cache_read_input_tokens": 0},
                {"cache_read_input_tokens": 0},
            ),
            "invalid siblings are dropped, valid ones stay": (
                {
                    "input_tokens": 7,
                    "output_tokens": True,
                    "cache_read_input_tokens": -1,
                    "cache_creation_input_tokens": "12",
                },
                {"input_tokens": 7},
            ),
        }
        for name, (usage, expected) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                proc, meta = self.run_with_usage(usage)
                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                self.assertEqual(meta.get("usage"), expected, name)

    def test_usage_is_omitted_when_absent_or_no_allowed_counter_is_valid(self) -> None:
        cases = {
            "absent key": self.OMIT_USAGE,
            "null": None,
            "empty object": {},
            "string": "10 tokens",
            "list": [1, 2, 3],
            "all invalid": {
                "input_tokens": -1,
                "output_tokens": True,
                "cache_read_input_tokens": 1.5,
                "cache_creation_input_tokens": "2",
            },
            "false bool is not zero": {"input_tokens": False},
        }
        for name, usage in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(self.envelope_with_usage(usage))
                proc = self.run_runner(*self.base_args())
                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                meta = self.read_meta()
                self.assertEqual(meta["status"], "success", name)
                self.assertNotIn("usage", meta, f"{name}: invalid usage was recorded")

    def test_usage_does_not_change_verdicts_failures_or_publication(self) -> None:
        cases = {
            "needs_changes still publishes": (
                _review(status="needs_changes", findings=[_material_finding()]),
                "success",
                True,
            ),
            "incomplete still publishes": (
                _review(status="incomplete", evidence=[], residual_risks=["lane unavailable"]),
                "success",
                True,
            ),
        }
        usage = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 0}
        for name, (review, status, published) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                proc, meta = self.run_with_usage(usage, review=review)
                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                self.assertEqual(meta["status"], status, name)
                self.assertIs(meta["output_published"], published, name)
                self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review, name)
                self.assertEqual(
                    meta.get("usage"),
                    {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 0},
                )

        self.reset_artifacts()
        self.install_fake_claude(
            self.envelope_with_usage(
                {"input_tokens": 9, "output_tokens": 9},
                structured_output=None,
            )
        )
        proc = self.run_runner(*self.base_args())
        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta["failure_detail"], "structured_output_missing")

        self.reset_artifacts()
        self.install_fake_claude(
            self.envelope_with_usage(
                {"input_tokens": 9, "output_tokens": 9},
                is_error=True,
                subtype="error_during_execution",
            )
        )
        proc = self.run_runner(*self.base_args())
        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["status"], "terminal_error")

    def test_error_terminal_result_keeps_usage_across_exit_codes_and_statuses(self) -> None:
        usage = {"input_tokens": 42, "output_tokens": 7, "cache_read_input_tokens": 0}
        cases = {
            "structured retries exit 0": (
                {"subtype": "error_max_structured_output_retries"}, 0, "invalid_json",
            ),
            "structured retries exit 1": (
                {"subtype": "error_max_structured_output_retries"}, 1, "invalid_json",
            ),
            "error envelope exit 0": (
                {"is_error": True, "subtype": "error_during_execution"}, 0, "terminal_error",
            ),
            "error envelope exit 1": (
                {"is_error": True, "subtype": "error_during_execution"}, 1, "nonzero_exit",
            ),
        }
        for name, (envelope_kwargs, exit_code, status) in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(
                    self.envelope_with_usage(usage, **envelope_kwargs),
                    exit_code=exit_code,
                )
                proc = self.run_runner(*self.base_args())
                meta = self.assert_not_published(proc)
                self.assertIsNotNone(meta, f"{name}: failed run left no receipt")
                assert meta is not None
                self.assertEqual(meta["status"], status, name)
                if status == "invalid_json":
                    self.assertEqual(meta["failure_detail"], "structured_output_failed", name)
                self.assertEqual(meta.get("usage"), usage,
                                 f"{name}: failed attempt lost its allowed usage counters")

    def test_usage_is_omitted_only_when_it_would_push_receipt_over_the_limit(self) -> None:
        import importlib.util

        round_path = SCRIPT_DIR.parent.parent / "handoff" / "scripts" / "review_round.py"
        spec = importlib.util.spec_from_file_location("review_round_limit", round_path)
        assert spec is not None and spec.loader is not None
        review_round = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review_round)
        limit = review_round.MAX_METADATA_BYTES

        # Measure the fixed metadata overhead with a modest session id.
        self.install_fake_claude(
            self.envelope_with_usage(self.OMIT_USAGE, session_id="s" * 1000)
        )
        proc = self.run_runner(*self.base_args())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        overhead = self.meta.stat().st_size - 1000
        session_length = limit - 40 - overhead
        self.assertGreater(session_length, 1000,
                           "fixture did not reach the metadata size boundary")

        self.reset_artifacts()
        usage = {
            "input_tokens": 2,
            "output_tokens": 20,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 593,
        }
        review = _review()
        self.install_fake_claude(
            self.envelope_with_usage(
                usage, review=review, session_id="s" * session_length
            )
        )

        proc = self.run_runner(*self.base_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLessEqual(self.meta.stat().st_size, limit,
                             "receipt exceeded the reader's metadata limit")
        meta = review_round.read_json(self.meta, limit)
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        self.assertNotIn("usage", meta,
                         "optional usage was kept even though it overflowed the receipt limit")

    def test_timeout_after_one_terminal_result_keeps_usage_without_publication(self) -> None:
        usage = {"input_tokens": 11, "output_tokens": 4, "cache_read_input_tokens": 0}
        self.install_fake_claude(
            self.envelope_with_usage(usage),
            mode="emit_then_hang",
        )

        started = time.monotonic()
        proc = self.run_runner(
            *self.base_args(), "--timeout", "2", timeout=90, start_new_session=True
        )
        elapsed = time.monotonic() - started

        self.assertNotEqual(proc.returncode, 0)
        self.assertLess(elapsed, 30, "timeout waited for the hanging child")
        self.assertFalse(self.out.exists(), "timed out run published a result")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "timeout")
        self.assertIs(meta["output_published"], False)
        self.assertEqual(meta.get("usage"), usage,
                         "the single terminal result lost its usage counters on timeout")

    def test_early_stream_error_after_one_terminal_result_keeps_usage(self) -> None:
        usage = {"input_tokens": 21, "output_tokens": 5, "cache_creation_input_tokens": 3}
        self.install_fake_claude(self.envelope_with_usage(usage) + "{broken\n")

        proc = self.run_runner(*self.base_args())

        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta.get("usage"), usage,
                         "the single terminal result lost its usage counters on an early stream error")

    def test_late_error_after_child_exit_keeps_usage_of_the_single_result(self) -> None:
        usage = {"input_tokens": 42}
        self.install_fake_claude(
            self.envelope_with_usage(usage),
            mode="late_bad_after_exit",
        )

        proc = self.run_runner(*self.base_args())

        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta.get("usage"), usage,
                         "the single terminal result lost usage counters on a late read error")

    def test_duplicate_terminal_results_do_not_contribute_usage(self) -> None:
        first = {"input_tokens": 1, "output_tokens": 2}
        second = {"input_tokens": 100, "output_tokens": 200}
        self.install_fake_claude(
            self.envelope_with_usage(first) + self.envelope_with_usage(second)
        )

        proc = self.run_runner(*self.base_args())

        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta["status"], "duplicate_result")
        self.assertNotIn("usage", meta,
                         "duplicate terminal results were counted as one attempt")


if __name__ == "__main__":
    unittest.main()
