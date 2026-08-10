#!/usr/bin/env python3
"""Focused subprocess tests for run_pi_worker.py using a fake Pi executable."""

from __future__ import annotations

import argparse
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
from unittest import mock


SCRIPT = Path(__file__).with_name("run_pi_worker.py").resolve()
sys.path.insert(0, str(SCRIPT.parent))
import run_pi_worker  # noqa: E402


def _usage(*, optional: bool = False) -> dict[str, object]:
    usage: dict[str, object] = {
        "input": 10,
        "output": 20,
        "cacheRead": 3,
        "cacheWrite": 4,
        "totalTokens": 37,
        "cost": {
            "input": 0.1,
            "output": 0.2,
            "cacheRead": 0.03,
            "cacheWrite": 0.04,
            "total": 0.37,
        },
    }
    if optional:
        usage.update({"cacheWrite1h": 2, "reasoning": 5})
    return usage


def _assistant_message(
    text: str,
    *,
    stop_reason: str = "stop",
    model: str = "resolved-model",
    provider: str = "provider",
    response_model: str | None = None,
    response_id: str | None = None,
    optional_usage: bool = False,
) -> dict[str, object]:
    message: dict[str, object] = {
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "api": "pi-messages",
        "provider": provider,
        "model": model,
        "usage": _usage(optional=optional_usage),
        "stopReason": stop_reason,
    }
    if response_model is not None:
        message["responseModel"] = response_model
    if response_id is not None:
        message["responseId"] = response_id
    return message


def _jsonl(*events: dict[str, object]) -> str:
    return "".join(json.dumps(event, separators=(",", ":")) + "\n" for event in events)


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
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message("accepted output")}
                ),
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
        output: Path | None = None,
        model: str = "provider/arbitrary-model",
        thinking: str = "max",
        env_updates: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = self.base_env.copy()
        if env_updates:
            env.update(env_updates)
        target = output or self.output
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
            str(target),
            "--timeout",
            "2",
            *extra,
        ]
        return subprocess.run(command, env=env, text=True, capture_output=True, check=False)

    def read_log(self) -> dict[str, object]:
        return json.loads(self.log_file.read_text(encoding="utf-8"))

    def read_metadata(self, output: Path | None = None) -> dict[str, object]:
        target = output or self.output
        return json.loads(Path(f"{target}.meta.json").read_text(encoding="utf-8"))

    def test_dry_run_exposes_command_without_starting_pi(self) -> None:
        result = self.invoke("--dry-run", model="opencode-go/deepseek-v4-flash", thinking="max")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log_file.exists())
        self.assertFalse(self.output.exists())
        self.assertFalse(Path(f"{self.output}.meta.json").exists())
        self.assertFalse(Path(f"{self.output}.lock").exists())
        command = shlex.split(result.stdout.strip())
        self.assertEqual(command[0], str(self.fake_pi))
        self.assertIn("-p", command)
        self.assertIn("--mode", command)
        self.assertEqual(command[command.index("--mode") + 1], "json")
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
        self.assertEqual(command[command.index("--mode") + 1], "json")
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

    def test_success_publishes_output_and_native_metadata(self) -> None:
        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {
                        "type": "message_end",
                        "message": _assistant_message(
                            "fresh result",
                            model="resolved-success-model",
                            response_model="provider-native-model",
                            response_id="response-1",
                            optional_usage=True,
                        ),
                    }
                )
            }
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "fresh result\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "success")
        self.assertTrue(metadata["output_published"])
        self.assertEqual(metadata["model"], "provider/arbitrary-model")
        self.assertEqual(metadata["thinking"], "max")
        self.assertEqual(
            metadata["response"],
            {
                "api": "pi-messages",
                "provider": "provider",
                "model": "resolved-success-model",
                "responseModel": "provider-native-model",
                "responseId": "response-1",
                "stopReason": "stop",
            },
        )
        self.assertEqual(metadata["usage"]["totalTokens"], 37)
        self.assertEqual(metadata["usage"]["cacheWrite1h"], 2)
        self.assertEqual(metadata["usage"]["reasoning"], 5)
        self.assertGreaterEqual(metadata["duration_ms"], 0)

    def test_multiple_assistant_turns_use_last_message_end(self) -> None:
        output = self.root / "last-turn.md"
        result = self.invoke(
            output=output,
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "session", "version": 1},
                    {
                        "type": "message_end",
                        "message": _assistant_message("earlier", model="first-model"),
                    },
                    {"type": "message_end", "message": {"role": "toolResult", "content": []}},
                    {"type": "turn_end", "turnIndex": 1},
                    {
                        "type": "message_end",
                        "message": _assistant_message(
                            "authoritative", model="last-model", response_id="last-response"
                        ),
                    },
                )
            },
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_text(encoding="utf-8"), "authoritative\n")
        response = self.read_metadata(output)["response"]
        self.assertEqual(response["model"], "last-model")
        self.assertEqual(response["responseId"], "last-response")

    def test_all_documented_stop_reasons_follow_text_mode_rules(self) -> None:
        successful_reasons = ("pending", "stop", "length", "toolUse", "deferred")
        for index, reason in enumerate(successful_reasons):
            output = self.root / f"success-{index}.md"
            result = self.invoke(
                output=output,
                env_updates={
                    "FAKE_PI_OUTPUT": _jsonl(
                        {"type": "message_end", "message": _assistant_message(reason, stop_reason=reason)}
                    )
                },
            )
            self.assertEqual(result.returncode, 0, f"{reason}: {result.stderr}")
            self.assertEqual(output.read_text(encoding="utf-8"), f"{reason}\n")

        for index, reason in enumerate(("error", "aborted")):
            output = self.root / f"failure-{index}.md"
            result = self.invoke(
                output=output,
                env_updates={
                    "FAKE_PI_OUTPUT": _jsonl(
                        {"type": "message_end", "message": _assistant_message(reason, stop_reason=reason)}
                    )
                },
            )
            self.assertNotEqual(result.returncode, 0, reason)
            self.assertFalse(output.exists())
            metadata = self.read_metadata(output)
            self.assertEqual(metadata["status"], "assistant_error")
            self.assertFalse(metadata["output_published"])
            self.assertEqual(metadata["response"]["stopReason"], reason)

    def test_optional_native_fields_stay_absent_when_pi_omits_them(self) -> None:
        result = self.invoke()

        self.assertEqual(result.returncode, 0, result.stderr)
        metadata = self.read_metadata()
        self.assertNotIn("responseModel", metadata["response"])
        self.assertNotIn("responseId", metadata["response"])
        self.assertNotIn("cacheWrite1h", metadata["usage"])
        self.assertNotIn("reasoning", metadata["usage"])

    def test_offline_transport_to_gate_accepts_complete_group(self) -> None:
        task_id = "offline-gate"

        def report(lane: str) -> dict[str, object]:
            return {
                "schema": "ofk.review-lane-result.v1",
                "kind": "code_review",
                "task_id": task_id,
                "revision": 1,
                "round": 1,
                "mode": "ordinary",
                "lane": lane,
                "findings": [],
                "verdict": "APPROVED",
            }

        sol_output = self.root / "sol-report.json"
        sol_result = self.invoke(
            output=sol_output,
            model="gpt-5.6-sol",
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {
                        "type": "message_end",
                        "message": _assistant_message(
                            json.dumps(report("sol")),
                            model="gpt-5.6-sol",
                            provider="gpt-5.6-sol",
                        ),
                    }
                )
            },
        )
        self.assertEqual(sol_result.returncode, run_pi_worker.EXIT_SUCCESS, sol_result.stderr)
        self.assertTrue(self.read_metadata(sol_output)["output_published"])

        deepseek_output = self.root / "deepseek-report.json"
        deepseek_model = "opencode-go/deepseek-v4-pro"
        deepseek_result = self.invoke(
            output=deepseek_output,
            model=deepseek_model,
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {
                        "type": "message_end",
                        "message": _assistant_message(
                            json.dumps(report("deepseek")),
                            model="deepseek-v4-pro",
                            provider="opencode-go",
                        ),
                    }
                )
            },
        )
        self.assertEqual(
            deepseek_result.returncode,
            run_pi_worker.EXIT_SUCCESS,
            deepseek_result.stderr,
        )
        self.assertTrue(self.read_metadata(deepseek_output)["output_published"])

        validator_script = SCRIPT.parents[2] / "code-reviewer" / "scripts" / "validate_review_lane_result.py"
        gate = subprocess.run(
            [
                sys.executable,
                str(validator_script),
                "group",
                "--gate",
                "--task-id",
                task_id,
                "--revision",
                "1",
                "--round",
                "1",
                "--mode",
                "ordinary",
                "--route",
                "opencode",
                "--report",
                f"sol={sol_output}",
                "--report",
                f"deepseek={deepseek_output}",
                "--metadata",
                f"deepseek={deepseek_output}.meta.json",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(gate.returncode, 0, gate.stderr)
        self.assertEqual(json.loads(gate.stdout)["verdict"], "APPROVED")
        self.assertEqual(gate.stderr, "")

    def test_exponent_overflow_usage_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before overflow\n", encoding="utf-8")
        message = _assistant_message("unaccepted overflow result")
        event = json.dumps(
            {"type": "message_end", "message": message}, separators=(",", ":")
        ).replace('"input":10', '"input":1e999', 1)
        self.assertIn('"input":1e999', event)

        result = self.invoke(env_updates={"FAKE_PI_OUTPUT": f"{event}\n"})

        self.assertEqual(result.returncode, run_pi_worker.EXIT_EMPTY_OUTPUT)
        self.assertEqual(
            self.output.read_text(encoding="utf-8"),
            "accepted before overflow\n",
        )
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "invalid_output")
        self.assertFalse(metadata["output_published"])

    def test_malformed_jsonl_and_terminal_events_fail_closed(self) -> None:
        cases = (
            "not json\n",
            _jsonl({"type": "message_end", "message": {"role": "assistant"}}),
            _jsonl({"type": "session", "version": 1}),
        )
        for index, fake_output in enumerate(cases):
            output = self.root / f"malformed-{index}.md"
            result = self.invoke(output=output, env_updates={"FAKE_PI_OUTPUT": fake_output})
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            metadata = self.read_metadata(output)
            self.assertFalse(metadata["output_published"])
            self.assertIn(metadata["status"], {"invalid_output", "empty_output"})

    def test_reserved_output_paths_and_task_collision_are_rejected(self) -> None:
        for suffix in (".meta.json", ".lock"):
            result = self.invoke(output=self.root / f"reserved{suffix}")
            self.assertEqual(result.returncode, 2)
            self.assertIn("reserved suffix", result.stderr)

        result = self.invoke(output=self.task_file)
        self.assertEqual(result.returncode, 2)
        self.assertIn("collides with the task file", result.stderr)

    def test_lock_contention_is_non_blocking_and_does_not_start_pi(self) -> None:
        lock_path = Path(f"{self.output}.lock")
        ready = self.root / "lock-ready"
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import fcntl, pathlib, sys, time; "
                    "lock = open(sys.argv[1], 'a+b'); "
                    "fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB); "
                    "pathlib.Path(sys.argv[2]).write_text('ready'); time.sleep(5)"
                ),
                str(lock_path),
                str(ready),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(100):
                if ready.exists():
                    break
                time.sleep(0.01)
            self.assertTrue(ready.exists())
            result = self.invoke()
        finally:
            holder.terminate()
            holder.wait(timeout=2)

        self.assertEqual(result.returncode, run_pi_worker.EXIT_LOCK_CONTENTION)
        self.assertEqual(result.stderr.strip(), "pi-worker: output path locked by another run")
        self.assertFalse(self.log_file.exists())
        self.assertFalse(self.output.exists())

    def test_metadata_failure_preserves_existing_output(self) -> None:
        self.output.write_text("accepted before metadata failure\n", encoding="utf-8")
        Path(f"{self.output}.meta.json").mkdir()

        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message("unaccepted fresh result")}
                )
            }
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_METADATA_ERROR)
        self.assertEqual(
            self.output.read_text(encoding="utf-8"),
            "accepted before metadata failure\n",
        )
        self.assertIn("could not write metadata", result.stderr)

    def test_output_failure_keeps_metadata_false(self) -> None:
        output = self.root / "output-directory"
        output.mkdir()

        result = self.invoke(output=output)

        self.assertEqual(result.returncode, run_pi_worker.EXIT_PUBLISH_ERROR)
        metadata = self.read_metadata(output)
        self.assertEqual(metadata["status"], "publish_error")
        self.assertFalse(metadata["output_published"])

    def test_final_metadata_failure_keeps_accepted_output_and_false_metadata(self) -> None:
        metadata_path = Path(f"{self.output.resolve()}.meta.json")
        real_atomic_write = run_pi_worker._atomic_write
        metadata_attempts = [0]
        publication_states: list[bool | None] = []

        def fail_final_metadata(path: Path, content: bytes) -> None:
            if path == metadata_path:
                metadata_attempts[0] += 1
                publication_states.append(json.loads(content)["output_published"])
                if metadata_attempts[0] == 2:
                    raise OSError("simulated final metadata failure")
            else:
                publication_states.append(None)
            real_atomic_write(path, content)

        args = argparse.Namespace(
            model="provider/arbitrary-model",
            thinking="max",
            tools=None,
            timeout=2.0,
        )
        with mock.patch.dict(os.environ, self.base_env, clear=False):
            with mock.patch.object(run_pi_worker, "_atomic_write", side_effect=fail_final_metadata):
                result, metadata, _ = run_pi_worker._run(
                    args,
                    self.workdir.resolve(),
                    self.task_file.resolve(),
                    self.output.resolve(),
                )

        self.assertEqual(result, run_pi_worker.EXIT_METADATA_ERROR)
        self.assertEqual(metadata["status"], "metadata_error")
        self.assertFalse(metadata["output_published"])
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted output\n")
        self.assertEqual(publication_states, [False, None, True, False])
        actual_metadata = self.read_metadata()
        self.assertEqual(actual_metadata["status"], "metadata_error")
        self.assertFalse(actual_metadata["output_published"])

    def test_empty_output_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before empty run\n", encoding="utf-8")

        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message(" \n\t")}
                )
            }
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_EMPTY_OUTPUT)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before empty run\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "empty_output")
        self.assertFalse(metadata["output_published"])

    def test_operation_detector_boundary_and_fence_matrix(self) -> None:
        cases: list[tuple[str, str, bool]] = [
            ("inline marker prose", "The <file-ops> marker is explanatory prose.", False),
            ("blockquoted marker prose", "> <file-ops> is quoted prose.", False),
            ("inline read file prose", "See <read_file path=\"example.md\" /> in the guide.", False),
            ("wrapper name extension", "<file-ops-extra>", False),
            ("read file name extension", "<read_file_backup />", False),
            ("closing wrapper tag", "</file-ops>", False),
            ("bare read file tag", "<read_file/>", True),
            ("spaced read file tag", "<read_file />", True),
            ("attributed read file tag", "<read_file path=\"AGENTS.md\" />", True),
            ("multiline read file tag", "<read_file\n  path=\"AGENTS.md\"\n/>", True),
            ("unterminated read file tag", "<read_file path=\"AGENTS.md\"", True),
            ("tab-indented operation", "\t\t<read_file />", True),
            ("backtick fence", "```\n<file-ops>\n<read_file />\n```", False),
            (
                "three-space tilde fence with longer close",
                "   ~~~markdown\n   <read_file />\n   ~~~~",
                False,
            ),
            ("shorter close remains content", "````\n```\n<read_file />\n````", False),
            ("opposite close remains content", "~~~\n```\n<read_file />\n~~~", False),
            ("content-bearing close remains content", "```\n```info\n<read_file />\n```", False),
            ("four-space pseudo-fence", "    ```\n<read_file />", True),
            ("unclosed fence fails closed", "```\nplain prose", True),
        ]
        for indentation in range(5):
            cases.append(
                (
                    f"wrapper indentation {indentation}",
                    f"{' ' * indentation}<file-ops>",
                    True,
                )
            )

        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(run_pi_worker._has_unresolved_operation_intent(text), expected)

    def test_marker_prose_remains_publishable(self) -> None:
        report = "The <file-ops> marker appears in prose.\n> <file-ops> is quoted prose."

        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message(report)}
                )
            }
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_SUCCESS, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), f"{report}\n")

    def test_unresolved_tool_intent_does_not_publish(self) -> None:
        self.output.write_text("accepted before tool intent\n", encoding="utf-8")
        tool_intent = "<file-ops>\n<read_file path=\"AGENTS.md\" />\n</file-ops>"

        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message(tool_intent)}
                )
            }
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_EMPTY_OUTPUT)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before tool intent\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "invalid_output")
        self.assertEqual(metadata["error"], "Pi returned unresolved operation intent")
        self.assertFalse(metadata["output_published"])

    def test_direct_unresolved_operation_tags_do_not_publish(self) -> None:
        output = self.root / "direct-tool-intent.md"
        output.write_text("accepted before direct tool intent\n", encoding="utf-8")
        tool_intent = (
            "Let me start by reading the current policy.\n\n"
            "<read_file path=\"AGENTS.md\" />\n"
            "<read_file path=\"AGENTS.proposed.md\" />"
        )

        result = self.invoke(
            output=output,
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message(tool_intent)}
                )
            },
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_EMPTY_OUTPUT)
        self.assertEqual(output.read_text(encoding="utf-8"), "accepted before direct tool intent\n")
        metadata = self.read_metadata(output)
        self.assertEqual(metadata["status"], "invalid_output")
        self.assertEqual(metadata["error"], "Pi returned unresolved operation intent")
        self.assertFalse(metadata["output_published"])

    def test_ordinary_xml_and_fenced_code_remain_publishable(self) -> None:
        report = (
            "Findings include this XML note: <note>ordinary content</note>.\n\n"
            "```xml\n"
            "<read_file path=\"example.md\" />\n"
            "```"
        )
        result = self.invoke(
            env_updates={
                "FAKE_PI_OUTPUT": _jsonl(
                    {"type": "message_end", "message": _assistant_message(report)}
                )
            }
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_SUCCESS, result.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), f"{report}\n")

    def test_nonzero_exit_does_not_replace_existing_output(self) -> None:
        self.output.write_text("accepted before failed run\n", encoding="utf-8")

        result = self.invoke(
            env_updates={"FAKE_PI_EXIT": "17", "FAKE_PI_OUTPUT": self.base_env["FAKE_PI_OUTPUT"]}
        )

        self.assertEqual(result.returncode, run_pi_worker.EXIT_NONZERO)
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

        self.assertEqual(result.returncode, run_pi_worker.EXIT_TIMEOUT)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "accepted before timeout\n")
        metadata = self.read_metadata()
        self.assertEqual(metadata["status"], "timeout")
        self.assertFalse(metadata["output_published"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
