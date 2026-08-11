#!/usr/bin/env python3
"""Focused transport and isolation tests for the Pi worker."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPT = Path(__file__).with_name("run_pi_worker.py").resolve()


def _usage() -> dict[str, object]:
    return {
        "input": 1,
        "output": 1,
        "cacheRead": 0,
        "cacheWrite": 0,
        "totalTokens": 2,
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0},
    }


def _event(text: str, *, model: str = "resolved-model", provider: str = "provider") -> str:
    message = {
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "api": "pi-messages",
        "provider": provider,
        "model": model,
        "usage": _usage(),
        "stopReason": "stop",
    }
    return json.dumps({"type": "message_end", "message": message}) + "\n"


class PiWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="pi-worker-test-"))
        self.workdir = self.root / "workdir"
        self.workdir.mkdir()
        self.task_file = self.workdir / "task.md"
        self.task_file.write_text("# packet\n", encoding="utf-8")
        self.output = self.root / "result.json"
        self.log_file = self.root / "pi-log.json"
        self.fake_pi = self.root / "fake-pi"
        self.fake_pi.write_text(
            f"#!{sys.executable}\n"
            "import os, pathlib, subprocess, sys, time\n"
            "pathlib.Path(os.environ['FAKE_PI_LOG']).write_text(' '.join(sys.argv[1:]))\n"
            "if os.environ.get('FAKE_PI_CHILD_PID'):\n"
            "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            "    pathlib.Path(os.environ['FAKE_PI_CHILD_PID']).write_text(str(child.pid))\n"
            "time.sleep(float(os.environ.get('FAKE_PI_SLEEP', '0')))\n"
            "sys.stdout.write(os.environ.get('FAKE_PI_OUTPUT', ''))\n"
            "sys.exit(int(os.environ.get('FAKE_PI_EXIT', '0')))\n",
            encoding="utf-8",
        )
        self.fake_pi.chmod(self.fake_pi.stat().st_mode | stat.S_IXUSR)
        self.env = os.environ.copy()
        self.env.update(
            {
                "PI_WORKER_BIN": str(self.fake_pi),
                "FAKE_PI_LOG": str(self.log_file),
                "FAKE_PI_OUTPUT": _event('{"accepted":true}'),
                "FAKE_PI_EXIT": "0",
                "FAKE_PI_SLEEP": "0",
            }
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.root)

    def invoke(self, *extra: str, output: Path | None = None, env: dict[str, str] | None = None):
        target = output or self.output
        command = [
            sys.executable,
            str(SCRIPT),
            "--model",
            "provider/arbitrary-model",
            "--thinking",
            "max",
            "--cwd",
            str(self.workdir),
            "--task-file",
            str(self.task_file),
            "--out",
            str(target),
            "--timeout",
            "2",
            *extra,
        ]
        merged = self.env.copy()
        if env:
            merged.update(env)
        return subprocess.run(command, env=merged, text=True, capture_output=True, check=False)

    def test_raw_json_is_published_with_native_metadata(self) -> None:
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), '{"accepted":true}\n')
        metadata = json.loads(Path(f"{self.output}.meta.json").read_text(encoding="utf-8"))
        self.assertTrue(metadata["output_published"])
        self.assertEqual(metadata["response"]["stopReason"], "stop")

    def test_one_outer_json_fence_publishes_same_inner_bytes(self) -> None:
        raw = self.invoke(output=self.root / "raw.json")
        fenced = self.invoke(
            output=self.root / "fenced.json",
            env={"FAKE_PI_OUTPUT": _event("```json\n{\"accepted\":true}\n```")},
        )
        self.assertEqual(raw.returncode, 0, raw.stderr)
        self.assertEqual(fenced.returncode, 0, fenced.stderr)
        self.assertEqual(
            (self.root / "raw.json").read_bytes(),
            (self.root / "fenced.json").read_bytes(),
        )

    def test_prose_multiple_fences_non_json_and_invalid_json_fail_closed(self) -> None:
        cases = (
            "prose {\"accepted\":true}",
            "```json\n{\"accepted\":true}\n```\n```json\n{}\n```",
            "```markdown\n{\"accepted\":true}\n```",
            "```json\nnot json\n```",
        )
        for index, text in enumerate(cases):
            output = self.root / f"bad-{index}.json"
            result = self.invoke(output=output, env={"FAKE_PI_OUTPUT": _event(text)})
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())

    def test_duplicate_keys_and_arrays_are_rejected(self) -> None:
        for text in ('{"a":1,"a":2}', '[1,2]'):
            result = self.invoke(env={"FAKE_PI_OUTPUT": _event(text)})
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.output.exists())

    def test_transport_failure_never_replaces_existing_output(self) -> None:
        self.output.write_text('{"old":true}\n', encoding="utf-8")
        result = self.invoke(env={"FAKE_PI_OUTPUT": _event("not json")})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), '{"old":true}\n')

    def test_dry_run_keeps_pi_unstarted_and_tools_disabled(self) -> None:
        result = self.invoke("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log_file.exists())
        command = shlex.split(result.stdout)
        self.assertIn("--mode", command)
        self.assertIn("--no-tools", command)
        self.assertIn(f"@{self.task_file.resolve()}", command)

    def test_nonzero_exit_and_timeout_do_not_publish(self) -> None:
        failed = self.invoke(env={"FAKE_PI_EXIT": "7"})
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse(self.output.exists())
        timed = self.invoke("--timeout", "0.1", output=self.root / "timed.json", env={"FAKE_PI_SLEEP": "1"})
        self.assertNotEqual(timed.returncode, 0)

    def test_timeout_terminates_descendant_process_group_and_preserves_metadata(self) -> None:
        child_pid_path = self.root / "child.pid"
        output = self.root / "timed-tree.json"
        output.write_text('{"old":true}\n', encoding="utf-8")
        result = self.invoke(
            "--timeout",
            "0.5",
            output=output,
            env={"FAKE_PI_SLEEP": "1", "FAKE_PI_CHILD_PID": str(child_pid_path)},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(output.read_text(encoding="utf-8"), '{"old":true}\n')
        metadata = json.loads(Path(f"{output}.meta.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["status"], "timeout")
        self.assertIsNone(metadata["exit_code"])
        self.assertFalse(metadata["output_published"])
        child_pid = int(child_pid_path.read_text(encoding="utf-8"))
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)
        else:
            self.fail("Pi timeout left a descendant process alive")


if __name__ == "__main__":
    unittest.main(verbosity=2)
