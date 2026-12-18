#!/usr/bin/env python3
"""Fixture helpers for the Claude worker runner's process-level tests.

The runner is exercised as a real subprocess: a fake `claude` executable is
placed first on PATH, the task packet is a real file, the workspace is a real
temporary directory and every assertion reads the published artifacts, the
recorded CLI argv or the workspace itself. Only the external Claude CLI is
faked; the runner's argv construction, permission posture, timeout handling and
publication logic stay real.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

TESTS_DIR = Path(__file__).resolve().parents[1]
SKILL_DIR = TESTS_DIR.parent
RUNNER = SKILL_DIR / "scripts" / "run-claude-worker.py"
FAKE_CLI = TESTS_DIR / "support" / "fake_claude.py"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
DEFAULT_TOOLS = "Read,Edit"
DEFAULT_BASH_ALLOW: tuple[str, ...] = ()
DEFAULT_TIMEOUT = 20

# Credentials and provider overrides must never be synthesized by the runner.
CREDENTIAL_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN")

# Variables the fake CLI reports back, so inheritance can be observed directly.
ENV_PROBE = (
    "CLAUDECODE",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_CUSTOM_HEADERS",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_WORKER_TEST_KEEP",
    "PATH",
    "HOME",
)


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - pid reuse by another user
        return True
    return True


def cli_options(argv: list[str], name: str) -> list[str]:
    """Return every value of a repeatable CLI option in argv order."""
    values: list[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == name and index + 1 < len(argv):
            values.append(argv[index + 1])
            index += 2
            continue
        if item.startswith(name + "="):
            values.append(item.split("=", 1)[1])
        index += 1
    return values


def cli_option(argv: list[str], name: str) -> str | None:
    values = cli_options(argv, name)
    return values[0] if values else None


class ClaudeWorkerCase(unittest.TestCase):
    """Base fixture: fake CLI on PATH, real task packet, real workspace."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="claude-worker-test-")).resolve()
        self.workdir = self.root / "workspace"
        self.workdir.mkdir()
        self.task_file = self.root / "task.md"
        self.task_file.write_text("# task\n\nDo the assigned work.\n", encoding="utf-8")
        self.output_root = self.root / "results"
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.claude = self.bin_dir / "claude"
        self.claude.write_text(f"#!{sys.executable}\n" + FAKE_CLI.read_text(encoding="utf-8"), encoding="utf-8")
        self.claude.chmod(self.claude.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.log_file = self.root / "claude-invocations.jsonl"
        self.home = self.root / "home"
        self.home.mkdir()
        self.child_pids: list[int] = []
        self.env = self._base_env()

    def tearDown(self) -> None:
        for pid in self.child_pids:
            try:
                os.kill(pid, 9)
            except (ProcessLookupError, PermissionError):
                pass
        shutil.rmtree(self.root, ignore_errors=True)

    def _base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        for name in CREDENTIAL_ENV:
            env.pop(name, None)
        env.update(
            {
                "PATH": f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}",
                "HOME": str(self.home),
                "FAKE_CLAUDE_LOG": str(self.log_file),
                "FAKE_CLAUDE_ENV_PROBE": ",".join(ENV_PROBE),
                "FAKE_CLAUDE_SESSION_ID": "fake-session-should-not-leak",
                "FAKE_CLAUDE_MODE": "ok",
                "FAKE_CLAUDE_EXIT": "0",
                "FAKE_CLAUDE_SLEEP": "0",
            }
        )
        return env

    def write_task(self, text: str) -> Path:
        self.task_file.write_text(text, encoding="utf-8")
        return self.task_file

    def _command(
        self,
        *extra: str,
        task_file: Path | None = None,
        cwd: Path | None = None,
        output_root: Path | None = None,
        model: str | None = DEFAULT_MODEL,
        effort: str | None = DEFAULT_EFFORT,
        tools: str | None = DEFAULT_TOOLS,
        bash_allow: tuple[str, ...] | None = DEFAULT_BASH_ALLOW,
        timeout: int | None = DEFAULT_TIMEOUT,
        skip: tuple[str, ...] = (),
    ) -> list[str]:
        command = [sys.executable, str(RUNNER)]
        arguments: dict[str, object] = {
            "--task-file": str(task_file or self.task_file),
            "--cwd": str(cwd or self.workdir),
            "--model": model,
            "--effort": effort,
            "--tools": tools,
            "--timeout": None if timeout is None else str(timeout),
            "--output-root": str(output_root or self.output_root),
        }
        for name, value in arguments.items():
            if value is None or name in skip:
                continue
            command.extend([name, str(value)])
        if bash_allow is not None and "--bash-allow" not in skip:
            for grant in bash_allow:
                command.extend(["--bash-allow", grant])
        command.extend(extra)
        return command

    def invoke(
        self,
        *extra: str,
        env: dict[str, str] | None = None,
        task_file: Path | None = None,
        cwd: Path | None = None,
        output_root: Path | None = None,
        model: str | None = DEFAULT_MODEL,
        effort: str | None = DEFAULT_EFFORT,
        tools: str | None = DEFAULT_TOOLS,
        bash_allow: tuple[str, ...] | None = DEFAULT_BASH_ALLOW,
        timeout: int | None = DEFAULT_TIMEOUT,
        skip: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess:
        command = self._command(
            *extra,
            task_file=task_file,
            cwd=cwd,
            output_root=output_root,
            model=model,
            effort=effort,
            tools=tools,
            bash_allow=bash_allow,
            timeout=timeout,
            skip=skip,
        )
        merged = self.env.copy()
        if env:
            merged.update(env)
        return subprocess.run(
            command,
            cwd=str(self.workdir),
            env=merged,
            text=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=False,
        )

    def spawn(
        self,
        *extra: str,
        env: dict[str, str] | None = None,
        **kwargs: object,
    ) -> subprocess.Popen:
        """Start the runner without waiting, for interruption lifecycle tests."""
        command = self._command(*extra, **kwargs)  # type: ignore[arg-type]
        merged = self.env.copy()
        if env:
            merged.update(env)
        return subprocess.Popen(
            command,
            cwd=str(self.workdir),
            env=merged,
            text=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def wait_for_file(self, path: Path, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists() and path.read_text(encoding="utf-8").strip():
                return
            time.sleep(0.05)
        self.fail(f"timed out waiting for {path}")

    def wait_for_exit(self, pid: int, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not process_alive(pid):
                return True
            time.sleep(0.05)
        return False

    def invocations(self) -> list[dict]:
        if not self.log_file.exists():
            return []
        return [json.loads(line) for line in self.log_file.read_text(encoding="utf-8").splitlines() if line.strip()]

    def only_invocation(self) -> dict:
        invocations = self.invocations()
        self.assertEqual(len(invocations), 1, f"expected exactly one Claude CLI invocation, got {invocations}")
        return invocations[0]

    def invocation_dir(self, completed: subprocess.CompletedProcess) -> Path:
        lines = [line for line in completed.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, f"runner must print only the invocation directory, got: {completed.stdout!r}")
        directory = Path(lines[0].strip())
        self.assertTrue(directory.is_dir(), f"printed invocation directory does not exist: {directory}")
        return directory

    def result(self, directory: Path) -> dict:
        return json.loads((directory / "result.json").read_text(encoding="utf-8"))

    def metadata(self, directory: Path) -> dict:
        return json.loads((directory / "metadata.json").read_text(encoding="utf-8"))

    def assert_failed_run(self, completed: subprocess.CompletedProcess) -> dict:
        self.assertNotEqual(completed.returncode, 0, "a failed Claude run must not report success")
        directory = self.invocation_dir(completed)
        result = self.result(directory)
        self.assertEqual(result["status"], "FAILED")
        return result

    def track_child(self, pid_file: Path) -> int:
        pid = int(pid_file.read_text(encoding="utf-8"))
        self.child_pids.append(pid)
        return pid
