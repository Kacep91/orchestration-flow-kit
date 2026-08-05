#!/usr/bin/env python3
"""Focused subprocess tests for run_pi_worker.py using a fake Pi executable."""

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
import unittest


SCRIPT = Path(__file__).with_name("run_pi_worker.py").resolve()


class PiWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="pi-worker-test-"))
        self.workdir = self.root / "workdir"
        self.workdir.mkdir()
        self.task_file = self.workdir / "task.md"
        self.task_file.write_text("# packet\nDo the bounded task.\n", encoding="utf-8")
        self.output = self.root / "result.md"
        self.log_file = self.root / "pi-log.json"
        self.fake_pi = self.root / "fake-pi"
        self.fake_pi.write_text(
            f"""#!{sys.executable}
import json
import os
from pathlib import Path
import sys
import time

Path(os.environ["FAKE_PI_LOG"]).write_text(
    json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd()}}), encoding="utf-8"
)
time.sleep(float(os.environ.get("FAKE_PI_SLEEP", "0")))
sys.stdout.write(os.environ.get("FAKE_PI_OUTPUT", ""))
sys.stderr.write(os.environ.get("FAKE_PI_STDERR", ""))
sys.exit(int(os.environ.get("FAKE_PI_EXIT", "0")))
""",
            encoding="utf-8",
        )
        self.fake_pi.chmod(self.fake_pi.stat().st_mode | stat.S_IXUSR)
        self.base_env = os.environ.copy()
        self.base_env.update(
            {
                "PI_WORKER_BIN": str(self.fake_pi),
                "FAKE_PI_LOG": str(self.log_file),
                "FAKE_PI_OUTPUT": "accepted output\n",
                "FAKE_PI_EXIT": "0",
                "FAKE_PI_SLEEP": "0",
                "FAKE_PI_STDERR": "",
            }
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.root)

    def invoke(
        self,
        *extra: str,
        model: str = "provider/arbitrary-model",
        thinking: str = "max",
        env_updates: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = self.base_env.copy()
        if env_updates:
            env.update(env_updates)
        command = [
            sys.executable,
            str(SCRIPT),
            "--model",
            model,
            "--thinking",
            thinking,
            "--cwd",
            str(self.workdir),
            "--task-file",
            str(self.task_file),
            "--out",
            str(self.output),
            "--timeout",
            "2",
            *extra,
        ]
        return subprocess.run(command, env=env, text=True, capture_output=True, check=False)

    def read_log(self) -> dict[str, object]:
        return json.loads(self.log_file.read_text(encoding="utf-8"))

    def read_metadata(self) -> dict[str, object]:
        return json.loads(Path(f"{self.output}.meta.json").read_text(encoding="utf-8"))

    def test_dry_run_exposes_command_without_starting_pi(self) -> None:
        result = self.invoke("--dry-run", model="opencode-go/deepseek-v4-flash", thinking="max")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log_file.exists())
        self.assertFalse(self.output.exists())
        self.assertFalse(Path(f"{self.output}.meta.json").exists())
        command = shlex.split(result.stdout.strip())
        self.assertEqual(command[0], str(self.fake_pi))
        self.assertIn("-p", command)
        self.assertIn("--model", command)
        self.assertIn("opencode-go/deepseek-v4-flash", command)
        self.assertIn("--thinking", command)
        self.assertIn("max", command)

    def test_command_is_isolated_and_accepts_arbitrary_model(self) -> None:
        result = self.invoke(model="vendor/model.without_local_allowlist", thinking="xhigh")

        self.assertEqual(result.returncode, 0, result.stderr)
        invocation = self.read_log()
        command = invocation["argv"]
        self.assertEqual(invocation["cwd"], str(self.workdir.resolve()))
        self.assertEqual(command[command.index("--model") + 1], "vendor/model.without_local_allowlist")
        self.assertEqual(command[command.index("--thinking") + 1], "xhigh")
        self.assertIn("-p", command)
        self.assertIn("--no-tools", command)
        for flag in (
            "--no-session",
            "--no-context-files",
            "--no-skills",
            "--no-extensions",
            "--no-prompt-templates",
            "--no-themes",
            "--no-approve",
        ):
            self.assertIn(flag, command)
        self.assertNotIn("--tools", command)
        self.assertIn(f"@{self.task_file.resolve()}", command)

    def test_explicit_tools_replace_default_disabled_tools(self) -> None:
        result = self.invoke("--tools", "read,grep")

        self.assertEqual(result.returncode, 0, result.stderr)
        command = self.read_log()["argv"]
        self.assertNotIn("--no-tools", command)
        self.assertEqual(command[command.index("--tools") + 1], "read,grep")

    def test_success_publishes_output_and_metadata(self) -> None:
        result = self.invoke(env_updates={"FAKE_PI_OUTPUT": "fresh result\n"})

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "fresh result\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "success")
        self.assertTrue(metadata["output_published"])
        self.assertGreaterEqual(metadata["duration_ms"], 0)

    def test_metadata_failure_preserves_existing_output(self) -> None:
        self.output.write_text("accepted before metadata failure\n", encoding="utf-8")
        Path(f"{self.output}.meta.json").mkdir()

        result = self.invoke(env_updates={"FAKE_PI_OUTPUT": "unaccepted fresh result\n"})

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            self.output.read_text(encoding="utf-8"),
            "accepted before metadata failure\n",
        )
        self.assertIn("could not write metadata", result.stderr)

    def test_empty_output_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before empty run\n", encoding="utf-8")

        result = self.invoke(env_updates={"FAKE_PI_OUTPUT": " \n\t"})

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before empty run\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "empty_output")
        self.assertFalse(metadata["output_published"])

    def test_nonzero_exit_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before failed run\n", encoding="utf-8")

        result = self.invoke(
            env_updates={"FAKE_PI_EXIT": "17", "FAKE_PI_OUTPUT": "unaccepted output\n"}
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before failed run\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "nonzero_exit")
        self.assertEqual(metadata["exit_code"], 17)
        self.assertFalse(metadata["output_published"])

    def test_timeout_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before timeout\n", encoding="utf-8")

        result = self.invoke(
            "--timeout",
            "0.1",
            env_updates={"FAKE_PI_SLEEP": "1"},
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before timeout\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "timeout")
        self.assertFalse(metadata["output_published"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
