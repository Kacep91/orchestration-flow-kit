#!/usr/bin/env python3
"""Process-level tests for BB activity reporting from the Claude review runner.

Only the external ``claude`` and ``bb`` executables are faked: the real runner
runs as a subprocess and publishes display-only reports through a fake
``bb activity report`` command that records its argv. Expectations come from the
pinned feature contract: reports are display-only, bounded, suppressed, and they
never change the runner's own result, exit code, metadata or security behavior.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from test_run_claude_review import (  # noqa: E402
    MODEL,
    PACKET_BYTES,
    PACKET_SENTINEL,
    RUNNER,
    SESSION_ID,
    STREAM_SENTINEL,
    RunnerTestCase,
    _FAULT_SITECUSTOMIZE,
    _assistant_event,
    _block_start,
    _envelope_text,
    _init_event,
    _material_finding,
    _review,
    _review_stream,
    _stream_line,
)


RUNNER_OVERRIDE_ENV = "CLAUDE_REVIEW_TEST_RUNNER"
THREAD_ID = "thr_externaltest"
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
REPORT_KEYS = {"id", "title", "model", "reasoning", "intent", "status"}

# Honest stage contract, taken from the approved task requirements, not from
# the runner implementation: execution starts only after a successful spawn,
# validation is announced separately, and publication has its own stage that
# is reported before any result artifact exists.
STAGE_EXECUTING = "Выполняю внешнее ревью Claude"
STAGE_CHECKING = "Проверяю результат ревью"
STAGE_PUBLISHING = "Публикую результат ревью"
TERMINAL_STATUSES = {"completed", "error", "stopped"}


def process_state(pid: int) -> str:
    """Observe an own pid: executing ("alive"), not executing ("zombie"), gone."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        pass
    except OSError:
        return "unknown"
    try:
        observed = subprocess.run(
            ["ps", "-p", str(pid), "-o", "state="],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = observed.stdout.strip()
    if not text:
        return "gone"
    return "zombie" if text.startswith("Z") else "alive"


REQUIRED_META_KEYS = {
    "invocation_id",
    "status",
    "exit_code",
    "output_published",
    "model_requested",
    "effort_requested",
    "packet_sha256",
    "duration_seconds",
}
# Additive measured facts of the external review metrics: the trusted thread
# binding and the subprocess bounds. They extend the approved receipt without
# replacing `duration_seconds`, which stays the whole-invocation duration.
PROCESS_META_KEYS = {
    "thread_id",
    "process_started_at",
    "process_ended_at",
    "process_elapsed_ms",
}
BASELINE_META_KEYS = (
    REQUIRED_META_KEYS | {"output_sha256", "session_id"} | PROCESS_META_KEYS
)
# Approved additive receipt field A: optional non-empty usage carrying only these
# four non-negative integer counters (booleans are not counters).
USAGE_META_KEYS = {
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
}
LIFECYCLE_INTENTS = {STAGE_EXECUTING, STAGE_CHECKING, STAGE_PUBLISHING}


# Injected into the runner interpreter only: the first threading.Thread.start
# (the activity heartbeat) raises RuntimeError, as a best-effort reporter edge.
_THREAD_START_FAULT_SITECUSTOMIZE = '''\
"""One-shot threading.Thread.start failure injected into the activity heartbeat."""
import os
import threading

_MARKER = os.environ.get("CLAUDE_REVIEW_TEST_THREAD_START_MARKER")
_REAL_START = threading.Thread.start
_FIRED = False


def _failing_start(self):
    global _FIRED
    if not _FIRED:
        _FIRED = True
        if _MARKER:
            with open(_MARKER, "w", encoding="utf-8") as handle:
                handle.write(type(self).__name__)
        raise RuntimeError("injected thread start failure")
    return _REAL_START(self)


if os.environ.get("CLAUDE_REVIEW_TEST_FAIL_THREAD_START"):
    threading.Thread.start = _failing_start
'''


# Fake executable: records the report argv and time, then answers (or hangs).
_FAKE_BB_TEMPLATE = """#!{python}
import json
import os
import subprocess
import sys
import time
from pathlib import Path

LOG = Path({log!r})
SPAWN = Path({spawn!r})
BARRIER = Path({barrier!r})
BARRIER_DONE = Path({barrier_done!r})
CLAUDE_PID = Path({claude_pid!r})
TREE_PID = Path({tree_pid!r})
META = Path({meta!r})
RESULT = Path({result!r})
MODE = {mode!r}
SLEEP = {sleep!r}
BARRIER_SLEEP = {barrier_sleep!r}
STDOUT_TEXT = {stdout_text!r}
STDERR_TEXT = {stderr_text!r}
EXIT_CODE = {exit_code!r}


def read_pid(path):
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def meta_status():
    # Snapshot the published metadata status at report time, if any.
    try:
        return json.loads(META.read_text(encoding="utf-8")).get("status")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError):
        return "invalid"


def result_published():
    try:
        return RESULT.is_file()
    except OSError:
        return False


def state(pid):
    if pid is None:
        return "absent"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        pass
    except OSError:
        return "unknown"
    try:
        observed = subprocess.run(["ps", "-p", str(pid), "-o", "state="],
                                  capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = observed.stdout.strip()
    if not text:
        return "gone"
    return "zombie" if text.startswith("Z") else "alive"


first = not LOG.exists()
SPAWN.write_text("spawned", encoding="utf-8")
with LOG.open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "at": time.time(),
                              "child": state(read_pid(CLAUDE_PID)),
                              "descendant": state(read_pid(TREE_PID)),
                              "meta": meta_status(),
                              "result": result_published()}}) + "\\n")
if STDERR_TEXT:
    sys.stderr.write(STDERR_TEXT)
    sys.stderr.flush()
if STDOUT_TEXT:
    sys.stdout.write(STDOUT_TEXT)
    sys.stdout.flush()
if BARRIER_SLEEP and first:
    BARRIER.write_text("blocked", encoding="utf-8")
    time.sleep(BARRIER_SLEEP)
    BARRIER_DONE.write_text("finished", encoding="utf-8")
if MODE == "hang":
    time.sleep(SLEEP)
raise SystemExit(EXIT_CODE)
"""


# Fake executable shaped like the baseline claude fake, adding the ability to
# wait until a running report is visible before the review child exits.
_FAKE_CLAUDE_ACTIVITY_TEMPLATE = """#!{python}
import json
import os
import sys
import time
from pathlib import Path

SPAWN = Path({spawn!r})
ARGV = Path({argv!r})
STDIN = Path({stdin!r})
CWD = Path({cwd!r})
SELF_PID = Path({self_pid!r})
TREE_PID = Path({tree_pid!r})
SPAWN_DESCENDANT = {spawn_descendant!r}
START_NEW_SESSION = {start_new_session!r}
EXIT_MARK = Path({exit_mark!r})
BB_LOG = Path({bb_log!r})
WAIT_FOR_RUNNING = {wait_for_running!r}
SLEEP = {sleep!r}
STDOUT_TEXT = {stdout_text!r}
STDERR_TEXT = {stderr_text!r}
EXIT_CODE = {exit_code!r}

SPAWN.write_text("spawned", encoding="utf-8")
ARGV.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
CWD.write_text(os.getcwd(), encoding="utf-8")
SELF_PID.write_text(str(os.getpid()), encoding="utf-8")
if SPAWN_DESCENDANT:
    import subprocess
    descendant = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(300)"],
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=sys.stderr,
        start_new_session=START_NEW_SESSION,
    )
    TREE_PID.write_text(str(descendant.pid), encoding="utf-8")
STDIN.write_bytes(sys.stdin.buffer.read())
if STDERR_TEXT:
    sys.stderr.write(STDERR_TEXT)
    sys.stderr.flush()


def running_reports():
    if not BB_LOG.exists():
        return 0
    count = 0
    for line in BB_LOG.read_text(encoding="utf-8").splitlines():
        try:
            argv = json.loads(line).get("argv") or []
            index = argv.index("report")
            payload = json.loads(argv[index + 1])
        except (ValueError, IndexError, AttributeError):
            continue
        if payload.get("status") == "running":
            count += 1
    return count


if WAIT_FOR_RUNNING:
    deadline = time.time() + 12
    while time.time() < deadline and running_reports() < WAIT_FOR_RUNNING:
        time.sleep(0.02)
if SLEEP:
    time.sleep(SLEEP)
EXIT_MARK.write_text(
    json.dumps({{"at": time.time(), "running_reports": running_reports()}}),
    encoding="utf-8",
)
if STDOUT_TEXT:
    sys.stdout.write(STDOUT_TEXT)
    sys.stdout.flush()
raise SystemExit(EXIT_CODE)
"""


# Fake executable: writes the child's JSON-lines event stream step by step and,
# between steps, waits until the runner has published the required number of
# distinct running captions. Each wait therefore proves that the caption became
# visible while this child was still working, not after it exited.
_FAKE_CLAUDE_PHASE_TEMPLATE = """#!{python}
import json
import os
import sys
import time
from pathlib import Path

SPAWN = Path({spawn!r})
ARGV = Path({argv!r})
STDIN = Path({stdin!r})
SELF_PID = Path({self_pid!r})
TREE_PID = Path({tree_pid!r})
SPAWN_DESCENDANT = {spawn_descendant!r}
START_NEW_SESSION = {start_new_session!r}
PLAN = Path({plan!r})
MARK = Path({mark!r})
BB_LOG = Path({bb_log!r})
WAIT_LIMIT = {wait_limit!r}
SLEEP_AFTER = {sleep_after!r}
EXIT_CODE = {exit_code!r}
STDERR_TEXT = {stderr_text!r}


def running_intents():
    if not BB_LOG.exists():
        return []
    intents = []
    for line in BB_LOG.read_text(encoding="utf-8").splitlines():
        try:
            argv = json.loads(line).get("argv") or []
            payload = json.loads(argv[argv.index("report") + 1])
        except (ValueError, IndexError, AttributeError):
            continue
        if payload.get("status") == "running":
            intent = payload.get("intent")
            if isinstance(intent, str) and intent not in intents:
                intents.append(intent)
    return intents


SPAWN.write_text("spawned", encoding="utf-8")
ARGV.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
SELF_PID.write_text(str(os.getpid()), encoding="utf-8")
if SPAWN_DESCENDANT:
    import subprocess

    descendant = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(300)"],
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=sys.stderr,
        start_new_session=START_NEW_SESSION,
    )
    TREE_PID.write_text(str(descendant.pid), encoding="utf-8")
sys.stdin.buffer.read()
if STDERR_TEXT:
    sys.stderr.write(STDERR_TEXT)
    sys.stderr.flush()

steps = json.loads(PLAN.read_text(encoding="utf-8"))
waits = []
for step in steps:
    line = step.get("line")
    if line:
        sys.stdout.write(line)
        sys.stdout.flush()
    wanted = step.get("wait_distinct") or 0
    if wanted:
        deadline = time.time() + WAIT_LIMIT
        intents = running_intents()
        while time.time() < deadline and len(intents) < wanted:
            time.sleep(0.02)
            intents = running_intents()
        waits.append({{"after": step.get("name"), "wanted": wanted,
                       "seen": intents, "at": time.time(),
                       "timed_out": len(intents) < wanted}})
        if len(intents) < wanted:
            break
MARK.write_text(json.dumps({{"waits": waits, "intents": running_intents(),
                             "at": time.time()}}), encoding="utf-8")
if SLEEP_AFTER:
    time.sleep(SLEEP_AFTER)
raise SystemExit(EXIT_CODE)
"""


class ExternalActivityTestCase(RunnerTestCase):
    """Shared harness: real runner, fake claude, fake bb, recorded reports."""

    def setUp(self) -> None:
        super().setUp()
        override = os.environ.get(RUNNER_OVERRIDE_ENV)
        self.runner = Path(override).resolve() if override else RUNNER
        self.assertTrue(self.runner.is_file(), f"runner under test is missing: {self.runner}")
        self.bb = self.bin_dir / "bb"
        self.bb_log = self.root / "bb-reports.jsonl"
        self.bb_spawn = self.root / "bb-spawned"
        self.claude_exit_mark = self.root / "claude-exit.json"
        self.claude_self_pid_file = self.root / "claude-self.pid"
        self.tree_pid_file = self.root / "claude-tree.pid"
        self.barrier = self.root / "bb-barrier"
        self.barrier_done = self.root / "bb-barrier-done"
        self.phase_plan = self.root / "phase-plan.json"
        self.phase_mark = self.root / "phase-mark.json"

    # -- fixtures ---------------------------------------------------------

    def install_fake_bb(
        self,
        *,
        target: Path | None = None,
        mode: str = "ok",
        exit_code: int = 0,
        stdout_text: str = "",
        stderr_text: str = "",
        sleep: float = 300.0,
        barrier_sleep: float = 0.0,
    ) -> Path:
        fake = target or self.bb
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text(
            _FAKE_BB_TEMPLATE.format(
                python=sys.executable,
                log=str(self.bb_log),
                spawn=str(self.bb_spawn),
                barrier=str(self.barrier),
                barrier_done=str(self.barrier_done),
                claude_pid=str(self.claude_self_pid_file),
                tree_pid=str(self.tree_pid_file),
                meta=str(self.meta),
                result=str(self.out),
                mode=mode,
                sleep=sleep,
                barrier_sleep=barrier_sleep,
                stdout_text=stdout_text,
                stderr_text=stderr_text,
                exit_code=exit_code,
            ),
            encoding="utf-8",
        )
        fake.chmod(0o755)
        return fake

    def install_active_claude(
        self,
        stdout_text: str = "",
        *,
        wait_for_running: int = 0,
        sleep: float = 0.0,
        exit_code: int = 0,
        stderr_text: str = "",
        spawn_descendant: bool = False,
        escaped_descendant: bool = False,
    ) -> Path:
        script = _FAKE_CLAUDE_ACTIVITY_TEMPLATE.format(
            python=sys.executable,
            spawn=str(self.spawn_marker),
            argv=str(self.argv_file),
            stdin=str(self.stdin_file),
            cwd=str(self.cwd_file),
            self_pid=str(self.claude_self_pid_file),
            tree_pid=str(self.tree_pid_file),
            spawn_descendant=spawn_descendant,
            start_new_session=escaped_descendant,
            exit_mark=str(self.claude_exit_mark),
            bb_log=str(self.bb_log),
            wait_for_running=wait_for_running,
            sleep=sleep,
            stdout_text=stdout_text,
            stderr_text=stderr_text,
            exit_code=exit_code,
        )
        fake = self.bin_dir / "claude"
        fake.write_text(script, encoding="utf-8")
        fake.chmod(0o755)
        return fake

    def reset_reports(self) -> None:
        self.reset_artifacts()
        for path in (self.bb_log, self.bb_spawn, self.claude_exit_mark,
                     self.claude_self_pid_file, self.tree_pid_file,
                     self.barrier, self.barrier_done):
            if path.exists() or path.is_symlink():
                path.unlink()

    # -- runner invocation ------------------------------------------------

    def runner_env(
        self,
        thread_id: str | None = THREAD_ID,
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, str]:
        # The invoking BB agent shell exports BB_THREAD_ID/BB_CLI; strip them so
        # a test can never reach the real bb CLI or another thread.
        env = {key: value for key, value in os.environ.items() if not key.startswith("BB_")}
        env["PATH"] = f"{self.bin_dir}:/usr/bin:/bin"
        env.pop("PYTHONPATH", None)
        if thread_id is not None:
            env["BB_THREAD_ID"] = thread_id
        if extra_env:
            env.update(extra_env)
        return env

    def spawn_runner(
        self,
        *args: str,
        thread_id: str | None = THREAD_ID,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.Popen[str]:
        """Start the runner in its own session so a test can interrupt just it."""
        return subprocess.Popen(
            [sys.executable, "-B", str(self.runner), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=str(self.root),
            env=self.runner_env(thread_id, extra_env),
            start_new_session=True,
        )

    def run_with_reports(
        self,
        *args: str,
        thread_id: str | None = THREAD_ID,
        extra_env: dict[str, str] | None = None,
        timeout: float = 120,
        start_new_session: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(self.runner), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            cwd=str(self.root),
            env=self.runner_env(thread_id, extra_env),
            start_new_session=start_new_session,
        )

    # -- report inspection ------------------------------------------------

    def report_entries(self) -> list[dict[str, object]]:
        if not self.bb_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.bb_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def report_payloads(self) -> list[dict[str, object]]:
        payloads: list[dict[str, object]] = []
        for entry in self.report_entries():
            argv = entry["argv"]
            self.assertIsInstance(argv, list)
            self.assertIn("activity", argv, f"report is not a plugin command: {argv}")
            self.assertIn("report", argv, f"report subcommand is missing: {argv}")
            index = argv.index("report")
            self.assertLess(index + 1, len(argv), f"report payload is missing: {argv}")
            payloads.append(json.loads(argv[index + 1]))
        return payloads

    def assert_no_reports(self) -> None:
        self.assertFalse(self.bb_spawn.exists(), "the runner invoked bb without a valid thread")
        self.assertEqual(self.report_entries(), [])

    def report_records(self) -> list[tuple[dict[str, object], dict[str, object]]]:
        """Reported entries and their payloads, aligned by log line order."""
        entries = self.report_entries()
        payloads = self.report_payloads()
        self.assertEqual(len(entries), len(payloads), "report log is inconsistent")
        return list(zip(entries, payloads))

    def install_phase_claude(
        self,
        steps: list[dict[str, object]],
        *,
        sleep_after: float = 0.0,
        exit_code: int = 0,
        spawn_descendant: bool = False,
        escaped_descendant: bool = False,
        stderr_text: str = "",
        wait_limit: float = 12.0,
    ) -> Path:
        """Install a child that streams events and waits for visible captions."""
        for path in (self.phase_plan, self.phase_mark):
            if path.exists():
                path.unlink()
        self.phase_plan.write_text(json.dumps(steps), encoding="utf-8")
        script = _FAKE_CLAUDE_PHASE_TEMPLATE.format(
            python=sys.executable,
            spawn=str(self.spawn_marker),
            argv=str(self.argv_file),
            stdin=str(self.stdin_file),
            self_pid=str(self.claude_self_pid_file),
            tree_pid=str(self.tree_pid_file),
            spawn_descendant=spawn_descendant,
            start_new_session=escaped_descendant,
            plan=str(self.phase_plan),
            mark=str(self.phase_mark),
            bb_log=str(self.bb_log),
            wait_limit=wait_limit,
            sleep_after=sleep_after,
            exit_code=exit_code,
            stderr_text=stderr_text,
        )
        fake = self.bin_dir / "claude"
        fake.write_text(script, encoding="utf-8")
        fake.chmod(0o755)
        return fake

    def phase_steps(
        self,
        *,
        thinking_text: str = "private reasoning",
        answer_text: str = "private answer",
        review: object = None,
        head: list[dict[str, object]] | None = None,
    ) -> list[dict[str, object]]:
        """Init, one thinking phase, one text phase, then the result record.

        ``wait_distinct`` makes the child block until the runner has published
        that many distinct running captions, so a phase is only skipped when no
        caption was visible during the child's lifetime.
        """
        steps: list[dict[str, object]] = list(head or [])
        steps.append({"name": "init", "line": _stream_line(_init_event())})
        steps.append(
            {
                "name": "thinking",
                "line": _stream_line(_block_start("thinking", thinking="")),
                "wait_distinct": 2,
            }
        )
        steps.append(
            {
                "name": "thinking-delta",
                "line": _stream_line(
                    _assistant_event({"type": "thinking", "thinking": thinking_text})
                ),
            }
        )
        steps.append(
            {
                "name": "text",
                "line": _stream_line(_block_start("text", text="")),
                "wait_distinct": 3,
            }
        )
        steps.append(
            {
                "name": "answer",
                "line": _stream_line(
                    _assistant_event({"type": "text", "text": answer_text})
                ),
            }
        )
        steps.append({"name": "result", "line": _envelope_text(review=review)})
        return steps

    def phase_mark_data(self) -> dict[str, object]:
        self.assertTrue(
            self.phase_mark.is_file(), "the phase child never recorded its waits"
        )
        return json.loads(self.phase_mark.read_text(encoding="utf-8"))

    def wait_for_distinct_intents(self, wanted: int) -> list[str]:
        deadline = time.monotonic() + 30
        intents: list[str] = []
        while time.monotonic() < deadline:
            intents = []
            for payload in self.report_payloads():
                if payload.get("status") != "running":
                    continue
                intent = payload.get("intent")
                if isinstance(intent, str) and intent not in intents:
                    intents.append(intent)
            if len(intents) >= wanted:
                return intents
            time.sleep(0.02)
        self.fail(f"only {len(intents)} distinct running captions appeared: {intents}")

    def collapsed_stage_sequence(self) -> list[tuple[object, object]]:
        """Adjacent identical reports collapse to the phase they repeat."""
        collapsed: list[tuple[object, object]] = []
        for _entry, payload in self.report_records():
            key = (payload["status"], payload["intent"])
            if collapsed and collapsed[-1] == key:
                continue
            collapsed.append(key)
        return collapsed

    def assert_stage_sequence(self, expected: list[tuple[str, str | None]]) -> None:
        """Assert the collapsed stage sequence and that the terminal report wins.

        Adjacent identical reports are the same current phase repeated by the
        heartbeat, so they collapse to one phase. ``None`` accepts any bounded
        non-empty terminal stage text.
        """
        records = self.report_records()
        self.assertTrue(records, "the runner published no activity report")
        collapsed = self.collapsed_stage_sequence()
        observed = [status for status, _ in collapsed]
        self.assertEqual([wanted for wanted, _ in expected], observed,
                         f"unexpected stage sequence: {collapsed}")
        for index, (wanted_status, wanted_intent) in enumerate(expected):
            status, intent = collapsed[index]
            if wanted_intent is None:
                self.assertIn(status, TERMINAL_STATUSES,
                              f"the last stage is not a terminal status: {collapsed}")
                self.assertIsInstance(intent, str, f"missing terminal stage text: {collapsed}")
                self.assertTrue(intent.strip(), f"empty terminal stage text: {collapsed}")
            else:
                self.assertEqual(intent, wanted_intent,
                                 f"wrong stage for {status}: {collapsed}")
        self.assertIn(records[-1][1]["status"], TERMINAL_STATUSES,
                      f"the last report is not terminal: {records[-1][1]}")
        terminal_index = next(
            index for index, (_entry, payload) in enumerate(records)
            if payload["status"] in TERMINAL_STATUSES
        )
        self.assertEqual(terminal_index, len(records) - 1,
                         "a running report was published after the terminal one")

    def record_for_stage(self, stage: str) -> dict[str, object]:
        for entry, payload in self.report_records():
            if payload["intent"] == stage:
                return entry
        self.fail(f"the runner never reported the stage: {stage}")

    def assert_metadata_unchanged(self, meta: dict[str, object]) -> None:
        self.assertLessEqual(
            set(meta), BASELINE_META_KEYS | {"usage"},
            "runner metadata keys differ from the approved receipt key set",
        )
        if "usage" in meta:
            usage = meta["usage"]
            self.assertIsInstance(usage, dict, "usage must be a JSON object")
            self.assertTrue(usage, "usage must be omitted when it would be empty")
            self.assertLessEqual(
                set(usage), USAGE_META_KEYS,
                "usage carries a key outside the approved four counters",
            )
            for key, value in usage.items():
                self.assertIs(type(value), int, f"usage[{key}] is not an integer counter")
                self.assertGreaterEqual(value, 0, f"usage[{key}] is negative")
        for key in REQUIRED_META_KEYS:
            self.assertIn(key, meta)
        self.assertEqual(meta["model_requested"], MODEL)
        self.assertNotIn(
            "model_observed", meta, "a new receipt must not claim observed identity"
        )
        self.assertEqual(
            meta["packet_sha256"], hashlib.sha256(PACKET_BYTES).hexdigest()
        )

    def assert_display_only(
        self, payloads: list[dict[str, object]], meta: dict[str, object], effort: str
    ) -> None:
        self.assertTrue(payloads, "the runner published no activity report")
        for payload in payloads:
            self.assertEqual(set(payload), REPORT_KEYS, f"unexpected report keys: {payload}")
            self.assertEqual(payload["id"], meta["invocation_id"])
            self.assertTrue(UUID_RE.match(str(payload["id"])), "report id is not a UUID")
            self.assertEqual(payload["title"], "Claude Code review")
            self.assertEqual(payload["model"], MODEL)
            self.assertEqual(payload["reasoning"], effort)
            intent = payload["intent"]
            self.assertIsInstance(intent, str)
            self.assertRegex(intent, r"[А-Яа-яЁё]", "stage is not Russian")
            self.assertLessEqual(len(intent), 96, "stage is not bounded")
            serialized = json.dumps(payload, ensure_ascii=False)
            for forbidden in (
                PACKET_SENTINEL,
                str(self.out),
                str(self.packet),
                str(self.out_dir),
                "--print",
                "--system-prompt",
                "--tools",
                "claude-review-",
            ):
                self.assertNotIn(forbidden, serialized, "private data leaked into a report")

    def assert_report_failure(
        self, payloads: list[dict[str, object]], proc: subprocess.CompletedProcess[str]
    ) -> None:
        self.assertTrue(self.bb_spawn.exists(), "failure was never reported to bb")
        self.assertTrue(payloads, "failure produced no reports")
        self.assertEqual(payloads[0]["status"], "running")
        terminal = payloads[-1]["status"]
        self.assertNotIn(
            terminal,
            {"running", "completed"},
            "a failed review left a running or completed row behind",
        )
        self.assertNotIn(PACKET_SENTINEL, proc.stdout + proc.stderr)


class ExternalActivitySuccessTest(ExternalActivityTestCase):
    def test_running_is_visible_before_the_child_exits_and_success_completes(self) -> None:
        for effort in ("high", "xhigh"):
            with self.subTest(effort=effort):
                self.reset_reports()
                review = _review()
                self.install_fake_bb()
                self.install_active_claude(_envelope_text(review=review), wait_for_running=1)

                proc = self.run_with_reports(*self.base_args(effort))

                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "", "activity reporting leaked to runner stdout")
                self.assertEqual(proc.stderr, "", "activity reporting leaked to runner stderr")
                self.assertTrue(self.spawn_marker.exists(), "the runner never spawned claude")
                self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)

                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assertEqual(meta["status"], "success")
                self.assertEqual(meta["effort_requested"], effort)
                self.assertNotIn("model_observed", meta)
                self.assertEqual(meta.get("session_id"), SESSION_ID)
                self.assert_clean_out_dir(["review.json", "review.json.meta.json"])

                payloads = self.report_payloads()
                self.assertGreaterEqual(len(payloads), 2, "running and terminal reports are required")
                self.assertEqual({payload["id"] for payload in payloads}, {meta["invocation_id"]})
                self.assert_display_only(payloads, meta, effort)
                self.assertEqual(payloads[0]["status"], "running")
                self.assertEqual(payloads[-1]["status"], "completed")
                self.assertTrue(
                    all(payload["status"] == "running" for payload in payloads[:-1]),
                    f"unexpected intermediate statuses: {payloads}",
                )

                # The fake child waited for the running row, so the row was
                # visible before the review child exited.
                mark = json.loads(self.claude_exit_mark.read_text(encoding="utf-8"))
                self.assertGreaterEqual(mark["running_reports"], 1)
                first_running = next(
                    entry for entry, payload in zip(self.report_entries(), payloads)
                    if payload["status"] == "running"
                )
                self.assertLessEqual(first_running["at"], mark["at"])

    def test_heartbeat_keeps_a_long_review_running_under_the_same_id(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), wait_for_running=1, sleep=7.0)

        proc = self.run_with_reports(*self.base_args("high"))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        payloads = self.report_payloads()
        running = [payload for payload in payloads if payload["status"] == "running"]
        self.assertGreaterEqual(
            len(running), 2, "a review longer than the heartbeat stayed on a single running report"
        )
        self.assertEqual(
            {payload["id"] for payload in running}, {meta["invocation_id"]},
            "heartbeats must keep the invocation id",
        )
        self.assert_stage_sequence(
            [
                ("running", STAGE_EXECUTING),
                ("running", STAGE_CHECKING),
                ("running", STAGE_PUBLISHING),
                ("completed", None),
            ]
        )
        # The repeated execution row must come from the heartbeat while the
        # child is still working: the current phase is repeated, not invented.
        executions = [
            entry for entry, payload in self.report_records()
            if payload["intent"] == STAGE_EXECUTING
        ]
        self.assertGreaterEqual(
            len(executions), 2,
            "the heartbeat did not repeat the current execution phase",
        )
        mark = json.loads(self.claude_exit_mark.read_text(encoding="utf-8"))
        self.assertLessEqual(
            executions[1]["at"], mark["at"],
            "a repeated execution row appeared only after the child exited",
        )
        self.assertEqual(payloads[-1]["status"], "completed")
        self.assert_display_only(payloads, meta, "high")

    def test_absolute_bb_cli_is_used_when_bb_is_not_on_path(self) -> None:
        custom = self.root / "tools" / "bb"
        self.install_fake_bb(target=custom)
        self.install_active_claude(_envelope_text(), wait_for_running=1)

        proc = self.run_with_reports(
            *self.base_args(), extra_env={"BB_CLI": str(custom)}
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.bb_spawn.exists(), "absolute BB_CLI was ignored")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assert_display_only(self.report_payloads(), meta, "high")

    def test_heartbeat_thread_start_failure_does_not_abort_a_valid_review(self) -> None:
        self.install_fake_bb()
        review = _review()
        self.install_active_claude(_envelope_text(review=review))
        fault_dir = self.root / "thread-fault"
        fault_dir.mkdir()
        (fault_dir / "sitecustomize.py").write_text(
            _THREAD_START_FAULT_SITECUSTOMIZE, encoding="utf-8"
        )
        marker = self.root / "injected-thread-start.txt"

        proc = self.run_with_reports(
            *self.base_args(),
            extra_env={
                "PYTHONPATH": str(fault_dir),
                "CLAUDE_REVIEW_TEST_FAIL_THREAD_START": "1",
                "CLAUDE_REVIEW_TEST_THREAD_START_MARKER": str(marker),
            },
        )

        self.assertTrue(marker.exists(), "injected Thread.start failure never fired")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "reporting leaked to runner stdout")
        self.assertTrue(self.out.exists(), "a reporter edge left no review result")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        self.assertTrue(self.meta.exists(), "a reporter edge left no metadata")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assertNotIn("model_observed", meta)
        self.assertEqual(
            meta["output_sha256"], hashlib.sha256(self.out.read_bytes()).hexdigest()
        )
        self.assert_metadata_unchanged(meta)
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])
        for evidence_text in (
            proc.stdout,
            proc.stderr,
            json.dumps(meta),
            self.bb_log.read_text(encoding="utf-8") if self.bb_log.exists() else "",
        ):
            for leaked in ("RuntimeError", "injected thread start failure", "Traceback"):
                self.assertNotIn(leaked, evidence_text, "raw reporter error leaked")


class ExternalActivityStageTest(ExternalActivityTestCase):
    """Honest phase reporting: execution, validation, publication, terminal."""

    def test_success_reports_execution_then_validation_then_publication_before_completion(
        self,
    ) -> None:
        review = _review()
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(review=review), wait_for_running=1)

        proc = self.run_with_reports(*self.base_args("high"))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "activity reporting leaked to runner stdout")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)

        self.assert_stage_sequence(
            [
                ("running", STAGE_EXECUTING),
                ("running", STAGE_CHECKING),
                ("running", STAGE_PUBLISHING),
                ("completed", None),
            ]
        )
        self.assertEqual(
            {payload["id"] for _entry, payload in self.report_records()},
            {meta["invocation_id"]},
            "the stages did not share one invocation id",
        )
        self.assert_display_only(
            [payload for _entry, payload in self.report_records()], meta, "high"
        )

        # Publication is announced before the result artifact exists, and the
        # completed row is sent only after metadata publication.
        publishing = self.record_for_stage(STAGE_PUBLISHING)
        self.assertIs(publishing["result"], False,
                      "publication was reported after the result was already written")
        self.assertIsNone(publishing["meta"],
                          "publication was reported after the metadata was written")
        completed_entry, completed = self.report_records()[-1]
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed_entry["meta"], "success",
                         "completed was reported before successful metadata publication")
        self.assertIs(completed_entry["result"], True,
                      "completed was reported before the result was published")

    def test_needs_changes_review_is_a_completed_audit_with_the_same_stages(self) -> None:
        review = _review(status="needs_changes", findings=[_material_finding()])
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(review=review), wait_for_running=1)

        proc = self.run_with_reports(*self.base_args("xhigh"))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assert_stage_sequence(
            [
                ("running", STAGE_EXECUTING),
                ("running", STAGE_CHECKING),
                ("running", STAGE_PUBLISHING),
                ("completed", None),
            ]
        )

    def test_invalid_transport_or_review_payload_checks_then_errors_without_publishing(
        self,
    ) -> None:
        cases = {
            "invalid envelope": '{"type":"result","subtype":"success"}',
            "invalid review schema": _envelope_text(
                review=_review(findings=[_material_finding()])
            ),
        }
        for name, stdout_text in cases.items():
            with self.subTest(case=name):
                self.reset_reports()
                self.install_fake_bb()
                self.install_active_claude(stdout_text, wait_for_running=1)

                proc = self.run_with_reports(*self.base_args())

                self.assert_not_published(proc)
                self.assertEqual(proc.stdout, "")
                self.assert_stage_sequence(
                    [
                        ("running", STAGE_EXECUTING),
                        ("running", STAGE_CHECKING),
                        ("error", None),
                    ]
                )
                for entry, payload in self.report_records():
                    self.assertIs(entry["result"], False,
                                  f"{payload['status']} report left a published result")

    def test_nonzero_exit_reports_execution_then_error_without_validation(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), wait_for_running=1, exit_code=2)

        proc = self.run_with_reports(*self.base_args())

        self.assert_not_published(proc)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "nonzero_exit")
        self.assert_stage_sequence(
            [("running", STAGE_EXECUTING), ("error", None)]
        )

    def test_timeout_reports_execution_then_error_without_validation(self) -> None:
        self.install_fake_bb()
        self.install_fake_claude(mode="hang")

        proc = self.run_with_reports(
            *self.base_args(), "--timeout", "1.5", timeout=90, start_new_session=True
        )

        self.assert_not_published(proc)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "timeout")
        self.assert_stage_sequence(
            [("running", STAGE_EXECUTING), ("error", None)]
        )

    def test_publication_failure_reaches_publication_stage_then_errors(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), wait_for_running=1)
        fault_dir = self.root / "fault"
        fault_dir.mkdir()
        (fault_dir / "sitecustomize.py").write_text(_FAULT_SITECUSTOMIZE, encoding="utf-8")

        proc = self.run_with_reports(
            *self.base_args(),
            extra_env={
                "PYTHONPATH": str(fault_dir),
                "CLAUDE_REVIEW_TEST_FAIL_UNLINK": "1",
            },
        )

        self.assert_not_published(proc, allow_publication_temporaries=True)
        self.assert_stage_sequence(
            [
                ("running", STAGE_EXECUTING),
                ("running", STAGE_CHECKING),
                ("running", STAGE_PUBLISHING),
                ("error", None),
            ]
        )
        self.assertEqual(
            json.loads(self.meta.read_text(encoding="utf-8"))["status"],
            "publication_or_io_error",
        )


class ExternalActivityStreamPhaseTest(ExternalActivityTestCase):
    """The current-action caption follows public event kinds, early and safely.

    The caption may only reflect the public kind of a ``content_block_start``
    (thinking/text) through fixed labels: no thinking text, answer text, packet
    or final JSON becomes a caption, and unknown events invent nothing.
    """

    def test_caption_moves_to_public_review_phases_while_the_child_still_runs(
        self,
    ) -> None:
        review = _review()
        self.install_fake_bb()
        self.install_phase_claude(
            self.phase_steps(
                thinking_text=f"hidden reasoning {STREAM_SENTINEL}",
                answer_text=f"hidden answer {STREAM_SENTINEL}",
                review=review,
            )
        )

        proc = self.run_with_reports(*self.base_args("high"))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "activity reporting leaked to runner stdout")
        self.assertEqual(proc.stderr, "", "activity reporting leaked to runner stderr")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)

        # The child blocked until each caption was visible; a skipped phase
        # therefore shows up as its wait timing out, not as a green run.
        mark = self.phase_mark_data()
        waits = mark["waits"]
        self.assertEqual(
            [wait["wanted"] for wait in waits],
            [2, 3],
            f"a phase wait was skipped: {waits}",
        )
        for wait in waits:
            self.assertFalse(
                wait["timed_out"],
                f"the caption never moved on after the {wait['after']} event: {wait}",
            )

        observed = mark["intents"]
        self.assertEqual(observed[0], STAGE_EXECUTING)
        phases = [intent for intent in observed if intent not in LIFECYCLE_INTENTS]
        self.assertGreaterEqual(
            len(phases),
            2,
            f"the caption never showed real public progress: {observed}",
        )
        self.assertEqual(
            len(set(phases)),
            len(phases),
            f"different public event kinds shared one caption: {phases}",
        )

        collapsed = self.collapsed_stage_sequence()
        intents = [intent for _status, intent in collapsed]
        self.assertEqual(intents[0], STAGE_EXECUTING)
        self.assertEqual(
            intents[1:3], phases[:2], "the caption did not follow the public events"
        )
        for status, _intent in collapsed[:3]:
            self.assertEqual(status, "running")
        self.assertEqual(collapsed[-1][0], "completed")
        self.assertTrue(str(collapsed[-1][1]).strip(), "empty terminal caption")
        # Validation/publication captions may be coalesced, but a review phase
        # must never outlive the child that produced it.
        tail = intents[3:-1]
        self.assertIn(
            STAGE_PUBLISHING, tail, f"the lifecycle tail is missing: {collapsed}"
        )
        self.assertTrue(
            set(tail) <= {STAGE_CHECKING, STAGE_PUBLISHING},
            f"a review phase outlived the child: {collapsed}",
        )
        self.assertEqual(
            tail,
            sorted(tail, key=[STAGE_CHECKING, STAGE_PUBLISHING].index),
            f"lifecycle captions went backwards: {collapsed}",
        )

        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assert_metadata_unchanged(meta)
        payloads = self.report_payloads()
        self.assert_display_only(payloads, meta, "high")
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])
        for where, text in {
            "report log": self.bb_log.read_text(encoding="utf-8"),
            "metadata": json.dumps(meta),
            "runner stdout": proc.stdout,
            "runner stderr": proc.stderr,
            "published result": self.out.read_text(encoding="utf-8"),
        }.items():
            self.assertNotIn(
                STREAM_SENTINEL, text, f"private stream content leaked into {where}"
            )

    def test_absent_or_unrecognized_phase_events_add_no_caption(self) -> None:
        unknown_events = "".join(
            [
                _stream_line(_init_event()),
                _stream_line(
                    {"type": "stream_event", "event": {"type": "message_start"}}
                ),
                _stream_line(
                    _block_start("tool_use", id="toolu_01", name="Bash", input={})
                ),
                _stream_line(
                    {
                        "type": "stream_event",
                        "event": {"type": "content_block_start", "index": 0},
                    }
                ),
                _stream_line(
                    {
                        "type": "stream_event",
                        "event": {
                            "type": "content_block_start",
                            "index": 0,
                            "content_block": {},
                        },
                    }
                ),
                _stream_line(
                    {"type": "mystery", "payload": {"content_block": {"type": "thinking"}}}
                ),
                _envelope_text(),
            ]
        )
        cases = {
            "no partial events": _review_stream(partial=False),
            "unrecognized events": unknown_events,
        }
        for name, stdout_text in cases.items():
            with self.subTest(case=name):
                self.reset_reports()
                self.install_fake_bb()
                self.install_phase_claude([{"name": "stream", "line": stdout_text}])

                proc = self.run_with_reports(*self.base_args())

                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(
                    json.loads(self.out.read_text(encoding="utf-8")), _review()
                )
                # No invented stage: only the lifecycle captions remain.
                collapsed = self.collapsed_stage_sequence()
                running_intents = [
                    payload["intent"]
                    for _entry, payload in self.report_records()
                    if payload["status"] == "running"
                ]
                self.assertEqual(running_intents[0], STAGE_EXECUTING)
                self.assertTrue(
                    set(running_intents) <= LIFECYCLE_INTENTS,
                    f"an unrecognized event invented a caption: {collapsed}",
                )
                self.assertIn(
                    STAGE_PUBLISHING,
                    running_intents,
                    f"lifecycle captions are missing: {collapsed}",
                )
                self.assertEqual(
                    collapsed[-1][0], "completed", f"unexpected ending: {collapsed}"
                )
                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assert_metadata_unchanged(meta)
                self.assert_display_only(
                    [payload for _entry, payload in self.report_records()], meta, "high"
                )

    def test_broken_bb_reporting_during_phases_never_changes_the_review(self) -> None:
        review = _review()
        self.install_fake_bb(mode="hang", sleep=300.0)
        self.install_phase_claude(self.phase_steps(review=review))

        started = time.monotonic()
        proc = self.run_with_reports(*self.base_args(), timeout=90)
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 30, "phase reporting made a hung bb unbounded")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "", "bb output leaked to runner stdout")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assert_metadata_unchanged(meta)
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])


class ExternalActivityFailureTest(ExternalActivityTestCase):
    def test_nonzero_child_exit_reports_a_terminal_failure(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), wait_for_running=1, exit_code=2)

        proc = self.run_with_reports(*self.base_args())

        self.assert_not_published(proc)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "nonzero_exit")
        self.assert_report_failure(self.report_payloads(), proc)

    def test_invalid_review_envelope_reports_a_terminal_failure(self) -> None:
        self.install_fake_bb()
        self.install_active_claude('{"type":"result","subtype":"success"}', wait_for_running=1)

        proc = self.run_with_reports(*self.base_args())

        self.assert_not_published(proc)
        self.assert_report_failure(self.report_payloads(), proc)

    def test_timeout_leaves_no_running_row_and_keeps_the_runner_bound(self) -> None:
        self.install_fake_bb()
        self.install_fake_claude(mode="hang")

        started = time.monotonic()
        proc = self.run_with_reports(
            *self.base_args(), "--timeout", "1.5", timeout=90, start_new_session=True
        )
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 30, "reporting made a timed-out run unbounded")
        self.assert_not_published(proc)
        self.assert_report_failure(self.report_payloads(), proc)

    def test_publication_failure_reports_a_terminal_failure(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), wait_for_running=1)
        fault_dir = self.root / "fault"
        fault_dir.mkdir()
        (fault_dir / "sitecustomize.py").write_text(_FAULT_SITECUSTOMIZE, encoding="utf-8")

        proc = self.run_with_reports(
            *self.base_args(),
            extra_env={
                "PYTHONPATH": str(fault_dir),
                "CLAUDE_REVIEW_TEST_FAIL_UNLINK": "1",
            },
        )

        self.assert_not_published(proc, allow_publication_temporaries=True)
        self.assert_report_failure(self.report_payloads(), proc)

    def test_missing_bb_never_changes_the_review_outcome(self) -> None:
        review = _review()
        self.install_active_claude(_envelope_text(review=review))

        proc = self.run_with_reports(*self.base_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assert_metadata_unchanged(meta)
        self.assert_no_reports()

    def test_hanging_or_failing_bb_never_changes_the_review_outcome(self) -> None:
        junk_out = "BB-STDOUT-SENTINEL-4c1e"
        junk_err = "BB-STDERR-SENTINEL-4c1e"
        cases = {
            "hanging bb": {"mode": "hang", "sleep": 300.0},
            "noisy failing bb": {
                "exit_code": 7, "stdout_text": junk_out, "stderr_text": junk_err,
            },
        }
        for name, options in cases.items():
            with self.subTest(case=name):
                self.reset_reports()
                review = _review()
                self.install_fake_bb(**options)
                self.install_active_claude(_envelope_text(review=review))

                started = time.monotonic()
                proc = self.run_with_reports(*self.base_args("xhigh"), timeout=90)
                elapsed = time.monotonic() - started

                self.assertLess(elapsed, 30, f"{name} made the runner unbounded")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "", "bb output leaked to runner stdout")
                self.assertNotIn(junk_err, proc.stderr)
                self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
                meta = json.loads(self.meta.read_text(encoding="utf-8"))
                self.assertEqual(meta["status"], "success")
                self.assertIs(meta["output_published"], True)
                self.assert_metadata_unchanged(meta)
                metadata_text = json.dumps(meta)
                self.assertNotIn(junk_out, metadata_text)
                self.assertNotIn(junk_err, metadata_text)
                self.assertNotIn(PACKET_SENTINEL, metadata_text)


class ExternalActivityGatingTest(ExternalActivityTestCase):
    def test_absent_or_invalid_thread_context_never_reports(self) -> None:
        cases = {
            "no thread": None,
            "uppercase thread": "thr_NotValid",
            "hyphenated thread": "thr_bad-1",
            "unprefixed thread": "external",
            "empty thread": "",
        }
        for name, thread_id in cases.items():
            with self.subTest(case=name):
                self.reset_reports()
                self.install_fake_bb()
                self.install_active_claude(_envelope_text())

                proc = self.run_with_reports(*self.base_args(), thread_id=thread_id)

                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assert_no_reports()

    def test_dry_run_never_reports(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text())

        proc = self.run_with_reports(*self.base_args(), "--dry-run")

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_no_reports()

    def test_failed_spawn_never_leaves_a_running_row(self) -> None:
        self.install_fake_bb()

        proc = self.run_with_reports(*self.base_args())

        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.spawn_marker.exists(), "claude was not supposed to spawn")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "claude_not_found")
        self.assert_metadata_unchanged(meta)
        self.assert_no_reports()

    def test_relative_bb_cli_is_never_executed(self) -> None:
        self.install_fake_bb(target=self.root / "tools" / "bb")
        self.install_active_claude(_envelope_text())

        proc = self.run_with_reports(
            *self.base_args(), extra_env={"BB_CLI": "tools/bb"}
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.bb_spawn.exists(), "a relative BB_CLI was executed")
        self.assertFalse(self.bb_log.exists(), "a relative BB_CLI published activity")

    def test_missing_absolute_bb_cli_is_harmless(self) -> None:
        self.install_active_claude(_envelope_text(), wait_for_running=0)

        proc = self.run_with_reports(
            *self.base_args(), extra_env={"BB_CLI": str(self.root / "missing" / "bb")}
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assert_no_reports()


class ExternalActivityInterruptTest(ExternalActivityTestCase):
    """SIGINT: the runner must not claim a stop while the review tree still runs."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.reap_recorded_processes)

    @staticmethod
    def read_pid(path: Path) -> int | None:
        try:
            return int(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def wait_for_pid(self, path: Path) -> int:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            pid = self.read_pid(path)
            if pid is not None:
                return pid
            time.sleep(0.02)
        self.fail(f"fixture never recorded a pid: {path.name}")

    def wait_for_running_report(self) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if any(payload.get("status") == "running" for payload in self.report_payloads()):
                return
            time.sleep(0.02)
        self.fail("the runner never published a running report")

    def wait_for_barrier(self) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.barrier.exists():
                return
            time.sleep(0.02)
        self.fail("the first bb report never reached its barrier")

    def reap_recorded_processes(self) -> None:
        """Clean only the process groups these fixtures recorded themselves."""
        for pid in (self.read_pid(self.tree_pid_file),
                    self.read_pid(self.claude_self_pid_file)):
            if pid is None or process_state(pid) == "gone":
                continue
            try:
                if os.getpgid(pid) == pid:
                    os.killpg(pid, signal.SIGKILL)
                else:
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def assert_terminal_after_termination(self) -> None:
        entries = self.report_entries()
        payloads = self.report_payloads()
        self.assertTrue(payloads, "the interrupted run published no reports")
        # The original abort contract: a signalled review leaves no receipt, so a
        # masked cleanup error (closed pipe, ValueError/OSError) cannot turn the
        # interrupt into a published "publication_or_io_error" receipt.
        self.assertFalse(
            self.meta.exists(), "an interrupted review published a receipt"
        )
        for entry, payload in zip(entries, payloads):
            if payload["status"] != "stopped":
                continue
            # Unconfirmed cleanup may omit the terminal report; it must not lie.
            for field in ("child", "descendant"):
                self.assertIn(
                    entry[field], {"gone", "zombie"},
                    f"stopped was reported while the {field} was still executing",
                )

    def assert_tree_stopped(self, claude_pid: int, descendant_pid: int) -> None:
        deadline = time.monotonic() + 10
        for pid, name in ((claude_pid, "claude"), (descendant_pid, "descendant")):
            state = process_state(pid)
            while state == "alive" and time.monotonic() < deadline:
                time.sleep(0.02)
                state = process_state(pid)
            self.assertIn(state, {"gone", "zombie"},
                          f"the review {name} is still executing after the runner exited")

    def interrupt_review(self, proc: subprocess.Popen[str]) -> str:
        started = time.monotonic()
        os.kill(proc.pid, signal.SIGINT)
        _stdout, stderr = proc.communicate(timeout=60)
        self.assertLess(time.monotonic() - started, 60, "SIGINT left the runner unbounded")
        return stderr or ""

    def test_sigint_during_the_running_review_kills_the_child_tree_before_stopped(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(_envelope_text(), spawn_descendant=True, sleep=300.0)
        proc = self.spawn_runner(*self.base_args())

        claude_pid = self.wait_for_pid(self.claude_self_pid_file)
        descendant_pid = self.wait_for_pid(self.tree_pid_file)
        self.wait_for_running_report()

        stderr = self.interrupt_review(proc)

        self.assertNotEqual(proc.returncode, 0, f"an interrupted run reported success: {stderr}")
        self.assert_not_published(proc)
        self.assert_terminal_after_termination()
        self.assert_tree_stopped(claude_pid, descendant_pid)

    def test_sigint_during_the_first_report_kills_the_child_tree_before_stopped(self) -> None:
        self.install_fake_bb(barrier_sleep=1.2)
        self.install_active_claude(_envelope_text(), spawn_descendant=True, sleep=300.0)
        proc = self.spawn_runner(*self.base_args())

        claude_pid = self.wait_for_pid(self.claude_self_pid_file)
        descendant_pid = self.wait_for_pid(self.tree_pid_file)
        self.wait_for_barrier()

        stderr = self.interrupt_review(proc)

        self.assertFalse(self.barrier_done.exists(), "SIGINT did not land inside the first report")
        self.assertNotEqual(proc.returncode, 0, f"an interrupted run reported success: {stderr}")
        self.assert_not_published(proc)
        self.assert_terminal_after_termination()
        self.assert_tree_stopped(claude_pid, descendant_pid)

    def test_sigint_during_a_stream_phase_keeps_the_stop_truthful(self) -> None:
        # The caption is now updated from a pipe reader thread: interrupting the
        # review mid-phase must still kill the child tree and never claim a stop
        # that did not happen.
        self.install_fake_bb()
        self.install_phase_claude(
            [
                {"name": "init", "line": _stream_line(_init_event())},
                {
                    "name": "thinking",
                    "line": _stream_line(_block_start("thinking", thinking="")),
                },
            ],
            spawn_descendant=True,
            sleep_after=300.0,
        )
        proc = self.spawn_runner(*self.base_args())

        claude_pid = self.wait_for_pid(self.claude_self_pid_file)
        descendant_pid = self.wait_for_pid(self.tree_pid_file)
        self.wait_for_distinct_intents(2)

        stderr = self.interrupt_review(proc)

        self.assertNotEqual(proc.returncode, 0, f"an interrupted run reported success: {stderr}")
        self.assert_not_published(proc)
        self.assert_terminal_after_termination()
        self.assert_tree_stopped(claude_pid, descendant_pid)

    def test_sigint_before_the_pipe_readers_start_is_not_a_confirmed_stop(self) -> None:
        # SIGINT can land inside the first activity report, before the stdout
        # reader exists. An escaped holder still owns our pipes then, so the
        # cleanup has no way to confirm a stop and must not claim one.
        self.install_fake_bb(barrier_sleep=1.2)
        self.install_active_claude(
            _envelope_text(), spawn_descendant=True, escaped_descendant=True, sleep=300.0,
        )
        proc = self.spawn_runner(*self.base_args())

        self.wait_for_barrier()
        escaped_pid = self.wait_for_pid(self.tree_pid_file)

        stderr = self.interrupt_review(proc)

        self.assertFalse(
            self.barrier_done.exists(), "SIGINT did not land inside the first report"
        )
        self.assertNotEqual(proc.returncode, 0, f"an interrupted run reported success: {stderr}")
        self.assert_not_published(proc)
        self.assertFalse(
            self.meta.exists(), "an interrupted review published a receipt"
        )
        statuses = [payload["status"] for payload in self.report_payloads()]
        self.assertNotIn(
            "stopped", statuses,
            "a false stopped was claimed before any pipe owner could confirm cleanup",
        )
        self.assertEqual(
            process_state(escaped_pid), "alive",
            "the escaped descendant stopped unexpectedly",
        )

    def test_escaped_pipe_holder_leaves_the_lease_unknown_instead_of_stopped(self) -> None:
        self.install_fake_bb()
        self.install_active_claude(
            _envelope_text(), spawn_descendant=True, escaped_descendant=True, sleep=300.0,
        )
        proc = self.spawn_runner(*self.base_args())

        claude_pid = self.wait_for_pid(self.claude_self_pid_file)
        escaped_pid = self.wait_for_pid(self.tree_pid_file)
        self.wait_for_running_report()

        stderr = self.interrupt_review(proc)

        self.assertNotEqual(proc.returncode, 0, f"an interrupted run reported success: {stderr}")
        self.assert_not_published(proc)
        self.assertFalse(
            self.meta.exists(), "an interrupted review published a receipt"
        )
        statuses = [payload["status"] for payload in self.report_payloads()]
        self.assertTrue(statuses, "the interrupted run published no reports")
        self.assertNotIn(
            "stopped", statuses,
            "a false stopped was reported while the cleanup was unconfirmed",
        )
        # The leader is stopped, but the escaped descendant proves that the
        # implementation cannot confirm the stop and must leave the lease unknown.
        self.assertIn(process_state(claude_pid), {"gone", "zombie"},
                      "the review leader is still executing")
        self.assertEqual(process_state(escaped_pid), "alive",
                         "the escaped descendant stopped unexpectedly")


# In-process fixture for the heartbeat regression: the reporter runs in this
# process, but every report is still a real `bb` subprocess invocation.
_FAKE_BB_INPROC_TEMPLATE = """#!{python}
import json
import sys
import time
from pathlib import Path

with Path({log!r}).open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "at": time.time()}}) + "\\n")
"""
INVOCATION_ID = "3f1d9c1e-6f4b-4a52-9c8e-4d5a1b2c3d4e"


class _RecordingWake(threading.Event):
    """A real Event that also reports when a waiter actually blocks on it."""

    def __init__(self) -> None:
        super().__init__()
        self.blocked = threading.Event()
        self.waits = 0

    def wait(self, timeout: float | None = None) -> bool:
        self.waits += 1
        self.blocked.set()
        return super().wait(timeout)


class ExternalHeartbeatFinishTest(unittest.TestCase):
    """A finishing reporter must wake its sleeping heartbeat, not wait it out.

    The heartbeat sleeps between ticks and ``finish()`` signals the stop before
    joining it with a bounded timeout, so an unwoken heartbeat makes every
    published review wait out that join. The fixture instruments the wake event
    only to know when the heartbeat is really asleep; the assertion is on the
    thread's observable state and on the published report sequence.
    """

    def setUp(self) -> None:
        if not RUNNER.is_file():
            self.fail(f"runner under test is missing: {RUNNER}")
        self.root = Path(tempfile.mkdtemp(prefix="claude-review-heartbeat-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.log = self.root / "bb-reports.jsonl"
        self.bb = self.root / "bb"
        self.bb.write_text(
            _FAKE_BB_INPROC_TEMPLATE.format(python=sys.executable, log=str(self.log)),
            encoding="utf-8",
        )
        self.bb.chmod(0o755)
        self.module = self.load_runner_module()

    @staticmethod
    def load_runner_module():
        spec = importlib.util.spec_from_file_location("claude_review_under_test", RUNNER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def payloads(self) -> list[dict[str, object]]:
        if not self.log.exists():
            return []
        return [
            json.loads(json.loads(line)["argv"][-1])
            for line in self.log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_finish_wakes_the_heartbeat_instead_of_waiting_out_its_tick(self) -> None:
        reporter = self.module.ActivityReporter(THREAD_ID, str(self.bb))
        wake = _RecordingWake()
        reporter._wake = wake
        # Late cleanup wakes any heartbeat the regression left asleep.
        self.addCleanup(reporter._stop.set)
        self.addCleanup(reporter._wake.set)

        reporter.start("high", INVOCATION_ID)
        self.assertTrue(
            wake.blocked.wait(10),
            "the heartbeat never went to sleep, so the regression cannot be observed",
        )

        reporter.finish("completed")

        heartbeat = reporter._heartbeat
        self.assertIsNotNone(heartbeat, "finish ran without a heartbeat thread")
        self.assertFalse(
            heartbeat.is_alive(),
            "finish left the heartbeat asleep and only its join timeout bounded the run",
        )
        statuses = [payload["status"] for payload in self.payloads()]
        self.assertEqual(statuses[0], "running")
        self.assertEqual(statuses[-1], "completed")
        self.assertEqual(statuses.count("completed"), 1, f"unexpected reports: {statuses}")
        self.assertNotIn(
            "running",
            statuses[statuses.index("completed"):],
            f"a running report was published after the terminal one: {statuses}",
        )


if __name__ == "__main__":
    unittest.main()
