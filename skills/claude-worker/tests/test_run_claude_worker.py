#!/usr/bin/env python3
"""Process-level contract tests for the Claude worker runner.

Requirements source: the user request for a general (non-review) Claude worker
and plan package 4/5, as fixed by `implementation/evidence/claude-worker-interface.md`.
Expectations are derived from that contract, not from the current runner output.

Only the external Claude CLI is replaced by `support/fake_claude.py`. The runner
itself, its argv construction, permission posture, timeout handling, workspace
effects and artifact publication are exercised for real.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import sys
import time
import unittest
import fnmatch
import hashlib
import importlib.util
import re
import warnings
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support.harness import (  # noqa: E402
    DEFAULT_BASH_ALLOW,
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    ClaudeWorkerCase,
    cli_option,
    process_alive,
)

NATIVE_AGENT_TOOLS = {"Task", "Agent", "Subagent"}
ALLOWED_BUILTIN_TOOLS = {"Read", "Edit", "Write", "Bash", "Glob", "Grep"}

# Ordinary Claude settings patch shipped with this change; its deny table must
# cover the same finite launch entrypoints. Resolved relative to the artifact
# root; absent outside the review artifact, where the test skips explicitly.
ORDINARY_PATCH = Path(__file__).resolve().parents[3] / "evidence" / "claude-permission-patch.json"
# Installed Pi releases, used to resolve the version wildcard in ordinary deny
# patterns to a real path. Read-only inspection; nothing is executed.
INSTALLED_RELEASES = Path.home() / ".pi/agent/install/releases"

def latest_installed_release() -> str | None:
    if not INSTALLED_RELEASES.is_dir():
        return None
    versions = [path.name for path in INSTALLED_RELEASES.iterdir() if path.is_dir()]
    if not versions:
        return None
    return max(versions, key=lambda value: [int(part) for part in re.findall(r"\d+", value)] or [0])


def ordinary_launch_commands(patch: dict) -> list[str]:
    """Derive one concrete launch command from every Bash deny rule of the patch.

    The ordinary patch is the finite known-launch table; the restricted worker
    must cover all of it, not only the examples named in a review finding.
    Native tool names (Agent/Task/...) are not Bash launch entrypoints.
    """
    version = latest_installed_release()
    commands: list[str] = []
    for entry in patch.get("add_deny") or []:
        if not (isinstance(entry, str) and entry.startswith("Bash(") and entry.endswith(")")):
            continue
        inner = entry[len("Bash(") : -1]
        if "/install/releases/*/" in inner:
            if version is None:
                continue
            inner = inner.replace("/install/releases/*/", f"/install/releases/{version}/")
        commands.append(inner[:-2] + " fixture-arg" if inner.endswith(" *") else inner)
    return commands

# Known agent/harness launch entrypoints that exist in the installed skill
# trees. Every one must be unreachable from the worker's Bash tool.
LAUNCH_COMMANDS = (
    "pi --version",
    "claude -p --model claude-opus-5-5",
    "codex exec 'do work'",
    "python3 ~/.pi/agent/skills/claude-worker/scripts/run-claude-worker.py "
    "--task-file task.md --cwd . --model m --effort high --tools Read --timeout 60 --output-root out",
    "~/.pi/agent/skills/claude-worker/scripts/run-claude-worker.py --task-file task.md",
    "bash ~/.codex/skills/claude-worker/scripts/run-claude-worker.sh --slug s",
    "bash ~/.codex/skills/claude-delegate/scripts/run-claude-worker.sh --slug s",
    "python3 ~/.codex/skills/pi-worker/scripts/run_pi_worker.py --model provider/model",
    "python3 ~/.claude/skills/claude-review/scripts/run_claude_review.py --packet packet.md",
    "bash ~/.claude/skills/omp-deepseek-delegate/scripts/run-omp-delegate.sh --task t",
    "bash ~/.claude/skills/council-plan/scripts/run-omp-worker.sh --task t",
    "~/.pi/agent/bin/pi --version",
    "~/.local/bin/claude -p --model claude-opus-5-5",
    "~/.local/bin/codex exec 'do work'",
    "python3 ~/.claude/skills/pi-flow-dogfood/scripts/run_glm_review.py --run-dir /tmp/run-1 --allow-external-review",
    "python3 ~/.codex/skills/pi-flow-dogfood/scripts/dogfood.py --run-dir /tmp/run-1",
    "python3 ~/.pi/agent/skills/claude-review/scripts/run_claude_review.py --effort high --task-file /tmp/packet.md --out /tmp/review.json",
    "node ~/.local/bin/codex exec fixture",
    "node ~/.pi/agent/install/releases/1.4.0/node_modules/.bin/pi --version",
    "node ~/.local/lib/node_modules/@openai/codex/bin/codex.js exec 'do work'",
    "~/.local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe -p --model claude-opus-5-5",
    "python3 -B ~/.codex/skills/pi-worker/scripts/run_pi_worker.py --model provider/model",
)

# Ordinary checks a worker must still be able to run: test files whose names or
# directories merely resemble a launcher are not launch entrypoints.
LEGIT_CHECK_COMMANDS = (
    "npm test",
    "git diff --check",
    "python3 -m pytest tests/",
    "python3 ~/.codex/skills/pi-worker/scripts/test_run_pi_worker.py",
    "python3 ~/.claude/skills/claude-review/scripts/test_run_claude_review.py",
    "python3 -m pytest ~/.claude/skills/claude-review/scripts/test_run_claude_review.py -q",
    "python3 ~/.pi/agent/skills/claude-worker/tests/test_run_claude_worker.py",
    "git diff --check .codex/skills/pi-worker/scripts/run_pi_worker.py",
    "python3 -m py_compile ~/.pi/agent/skills/claude-worker/scripts/run-claude-worker.py",
)

# Routing/credential variables that would replace the stored Claude login.
INHERITED_ROUTING_ENV = {
    "CLAUDECODE": "1",
    "ANTHROPIC_BASE_URL": "https://routing.invalid",
    "ANTHROPIC_AUTH_TOKEN": "synthetic-auth-token",
    "ANTHROPIC_API_KEY": "synthetic-api-key",
    "ANTHROPIC_MODEL": "inherited-model",
    "ANTHROPIC_CUSTOM_HEADERS": "X-Inherited: 1",
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "CLAUDE_CODE_USE_VERTEX": "1",
    "CLAUDE_CODE_USE_FOUNDRY": "1",
}
# Distinctive values that must never appear in published metadata.
ROUTING_SECRET_VALUES = (
    "https://routing.invalid",
    "synthetic-auth-token",
    "synthetic-api-key",
    "inherited-model",
    "X-Inherited: 1",
)


def cli_list(argv: list[str], name: str) -> list[str]:
    """Return every value of a multi-value CLI option, flattened on commas."""
    values: list[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == name:
            index += 1
            while index < len(argv) and not argv[index].startswith("--"):
                values.extend(part.strip() for part in argv[index].split(",") if part.strip())
                index += 1
            continue
        if item.startswith(name + "="):
            values.extend(part.strip() for part in item.split("=", 1)[1].split(",") if part.strip())
        index += 1
    return values


def structured_result(**overrides: object) -> str:
    payload = {
        "status": "DONE",
        "summary": "read-only research completed",
        "changed_files": [],
        "validation_commands": [],
        "gaps": [],
    }
    payload.update(overrides)
    return json.dumps(payload)


def deny_pattern_matches(pattern: str, command: str) -> bool:
    """Model a configured `Bash(...)` deny rule for one command string.

    Claude Code treats a wildcard pattern as a glob over the command and a
    plain pattern as an exact command. This is the deny-rule model the runner
    itself configures; real CLI permission probes stay with the parent.
    """
    inner = pattern
    if inner.startswith("Bash(") and inner.endswith(")"):
        inner = inner[len("Bash(") : -1]
    if not any(char in inner for char in "*?["):
        return command == inner
    return fnmatch.fnmatchcase(command, inner)


class InvocationContractTests(ClaudeWorkerCase):
    def test_explicit_model_effort_tools_and_fail_closed_permissions(self) -> None:
        completed = self.invoke()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        argv = self.only_invocation()["argv"]

        self.assertIn("-p", argv)
        self.assertEqual(cli_option(argv, "--output-format"), "json")
        self.assertIsNotNone(cli_option(argv, "--json-schema"))
        self.assertEqual(cli_option(argv, "--model"), DEFAULT_MODEL)
        self.assertEqual(cli_option(argv, "--effort"), DEFAULT_EFFORT)
        self.assertEqual(cli_option(argv, "--tools"), "Read,Edit")
        self.assertEqual(cli_option(argv, "--permission-mode"), "dontAsk")
        self.assertEqual(cli_option(argv, "--permission-prompts"), "none")
        self.assertIn("--restricted", argv)
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--no-session-persistence", argv)
        self.assertIn("--no-chrome", argv)

        for forbidden in (
            "--bare",
            "--dangerously-skip-permissions",
            "--allow-dangerously-skip-permissions",
            "--resume",
            "--continue",
            "--fork-session",
            "--fallback-model",
        ):
            self.assertNotIn(forbidden, argv, f"{forbidden} must never be used by the worker")

        mode = cli_option(argv, "--permission-mode")
        self.assertNotIn(mode, {"auto", "acceptEdits", "bypassPermissions", "plan", "manual"})

    def test_existing_login_is_reused_without_provider_override(self) -> None:
        completed = self.invoke()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        invocation = self.only_invocation()
        self.assertEqual(
            [name for name, present in invocation["credential_env"].items() if present],
            [],
            "the runner must not synthesize API credentials or provider overrides",
        )

    def test_bash_grants_are_passed_as_explicit_bounded_allowed_tools(self) -> None:
        completed = self.invoke(
            tools="Read,Edit,Bash",
            bash_allow=("npm test", "git diff --check"),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        argv = self.only_invocation()["argv"]

        allowed = cli_list(argv, "--allowedTools")
        self.assertIn("Bash(npm test)", allowed)
        self.assertIn("Bash(git diff --check)", allowed)
        for too_broad in ("Bash", "Bash(*)", "Bash(*:*)", "Bash(* *)"):
            self.assertNotIn(too_broad, allowed)

    def test_mcp_config_is_an_empty_mcp_servers_record(self) -> None:
        """The installed CLI rejects `{}` with "mcpServers expected record received undefined"."""
        completed = self.invoke()
        argv = self.only_invocation()["argv"]

        raw = cli_option(argv, "--mcp-config")
        self.assertIsNotNone(raw, "--mcp-config must be passed explicitly")
        parsed = json.loads(raw)
        self.assertIsInstance(parsed, dict, "MCP configuration must be a JSON object")
        self.assertEqual(
            parsed.get("mcpServers"),
            {},
            "MCP configuration must carry an empty mcpServers record; a bare {} is rejected by the CLI",
        )
        self.assertEqual(set(parsed), {"mcpServers"}, "no MCP servers may be configured")
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_json_schema_matches_the_published_result_contract(self) -> None:
        completed = self.invoke()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        argv = self.only_invocation()["argv"]

        schema = json.loads(cli_option(argv, "--json-schema") or "null")
        self.assertIsInstance(schema, dict, "the CLI must receive a structured-output schema")
        self.assertEqual(schema.get("type"), "object")
        self.assertEqual(
            set(schema.get("required", [])),
            {"status", "summary", "changed_files", "validation_commands", "gaps"},
        )
        self.assertEqual(set(schema["properties"]["status"]["enum"]), {"DONE", "BLOCKED", "FAILED"})

    def test_known_launchers_and_native_agent_tool_are_unavailable(self) -> None:
        completed = self.invoke(tools="Read,Edit,Bash", bash_allow=("npm test",))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        argv = self.only_invocation()["argv"]

        requested_tools = {
            part.strip() for part in (cli_option(argv, "--tools") or "").split(",") if part.strip()
        }
        self.assertTrue(requested_tools, "an explicit tool allowlist is required")
        self.assertFalse(requested_tools & NATIVE_AGENT_TOOLS, "native agent spawning must not be allowed")
        self.assertLessEqual(requested_tools, ALLOWED_BUILTIN_TOOLS)

        denied = cli_list(argv, "--disallowedTools")
        for entrypoint in ("pi", "claude", "codex"):
            self.assertTrue(
                any(entrypoint in pattern for pattern in denied),
                f"no deny rule mentions the {entrypoint} launcher",
            )
        # Actual coverage of bare, absolute-path and wrapper invocation forms is
        # proved behaviorally by test_known_launch_entrypoints_are_denied.

    def test_task_packet_is_embedded_in_full_without_truncation(self) -> None:
        head = "# Full external task packet"
        agents_block = "\n".join(f"policy line {index}: keep this instruction" for index in range(1, 381))
        tail = "SENTINEL-LAST-LINE: the final instruction must reach Claude"
        packet = f"{head}\n\n{agents_block}\n\n{tail}\n"
        self.write_task(packet)

        completed = self.invoke()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        stdin = self.only_invocation()["stdin"]

        self.assertIn(head, stdin)
        self.assertIn("policy line 380: keep this instruction", stdin)
        self.assertIn(tail, stdin)
        self.assertGreaterEqual(len(stdin), len(packet))

    def test_invalid_invocations_are_rejected_before_any_claude_launch(self) -> None:
        empty_task = self.root / "empty.md"
        empty_task.write_text("   \n", encoding="utf-8")
        cases = {
            "unknown effort": {"effort": "extreme"},
            "native agent tool": {"tools": "Read,Task"},
            "unknown tool": {"tools": "Read,Telepathy"},
            "bash without grants": {"tools": "Read,Bash", "bash_allow": ()},
            "wildcard bash grant": {"tools": "Read,Bash", "bash_allow": ("npm *",)},
            "empty packet": {"task_file": empty_task},
            "missing packet": {"task_file": self.root / "absent.md"},
            "zero timeout": {"timeout": 0},
            "unsafe model": {"model": "opus; rm -rf /"},
        }
        for label, overrides in cases.items():
            with self.subTest(label):
                completed = self.invoke(**overrides)
                self.assertNotEqual(completed.returncode, 0, f"{label} must be rejected")
                self.assertEqual(self.invocations(), [], f"{label} must be rejected before launching Claude")
                self.assertEqual(completed.stdout.strip(), "", f"{label} must not publish an invocation directory")

    def test_legitimate_validation_commands_are_not_denied_by_launcher_rules(self) -> None:
        commands = tuple(command.replace("~/", f"{self.home}/") for command in LEGIT_CHECK_COMMANDS)
        completed = self.invoke(tools="Read,Edit,Bash", bash_allow=commands)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        argv = self.only_invocation()["argv"]

        allowed = cli_list(argv, "--allowedTools")
        denied = cli_list(argv, "--disallowedTools")
        for grant in commands:
            self.assertIn(f"Bash({grant})", allowed)
            shadowing = [pattern for pattern in denied if deny_pattern_matches(pattern, grant)]
            self.assertEqual(
                shadowing,
                [],
                f"launcher deny rules must not shadow the legitimate check {grant!r}",
            )

    def test_known_launch_entrypoints_are_denied(self) -> None:
        completed = self.invoke(tools="Read,Edit,Bash", bash_allow=("npm test",))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        denied = cli_list(self.only_invocation()["argv"], "--disallowedTools")

        for template in LAUNCH_COMMANDS:
            command = template.replace("~/", f"{self.home}/")
            with self.subTest(command):
                matching = [pattern for pattern in denied if deny_pattern_matches(pattern, command)]
                self.assertTrue(matching, f"no configured deny rule blocks the launcher: {command}")

    def test_missing_claude_cli_fails_closed(self) -> None:
        completed = self.invoke(env={"PATH": "/usr/bin:/bin"})
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout.strip(), "")
        self.assertIn("claude", completed.stderr.lower())


class PublicationContractTests(ClaudeWorkerCase):
    def test_read_only_research_without_diff_is_a_valid_success(self) -> None:
        before = sorted(path.relative_to(self.workdir) for path in self.workdir.rglob("*"))
        completed = self.invoke(
            env={"FAKE_CLAUDE_RESULT_TEXT": structured_result(summary="no changes needed; findings only")}
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        directory = self.invocation_dir(completed)
        result = self.result(directory)

        self.assertEqual(result["status"], "DONE")
        self.assertEqual(result["changed_files"], [])
        self.assertEqual(self.metadata(directory)["result_status"], "DONE")
        after = sorted(path.relative_to(self.workdir) for path in self.workdir.rglob("*"))
        self.assertEqual(after, before)

    def test_result_document_has_only_the_contract_fields(self) -> None:
        completed = self.invoke(env={"FAKE_CLAUDE_RESULT_TEXT": structured_result()})
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = self.result(self.invocation_dir(completed))
        self.assertEqual(
            set(result),
            {"status", "summary", "changed_files", "validation_commands", "gaps"},
        )

    def test_blocked_outcome_is_reported_as_blocked_not_success(self) -> None:
        completed = self.invoke(
            env={
                "FAKE_CLAUDE_RESULT_TEXT": structured_result(
                    status="BLOCKED",
                    summary="blocked: required input is missing",
                    gaps=["missing input"],
                )
            }
        )
        self.assertNotEqual(completed.returncode, 0, "a blocked task is not a successful run")
        result = self.result(self.invocation_dir(completed))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["gaps"], ["missing input"])

    def test_error_envelope_with_nested_done_payload_is_never_success(self) -> None:
        completed = self.invoke(
            env={
                "FAKE_CLAUDE_IS_ERROR": "1",
                "FAKE_CLAUDE_EXIT": "0",
                "FAKE_CLAUDE_RESULT_TEXT": structured_result(),
            }
        )
        self.assert_failed_run(completed)

    def test_nested_and_wrongly_typed_result_fields_are_rejected(self) -> None:
        cases = {
            "nested changed_files": structured_result(changed_files=[["src/a.py"]]),
            "object validation_commands": structured_result(validation_commands=[{"command": "npm test"}]),
            "string gaps": structured_result(gaps="no gaps"),
            "numeric summary": structured_result(summary=5),
            "unknown status": structured_result(status="SUCCESS"),
            "string changed_files": structured_result(changed_files="src/a.py"),
        }
        for label, payload in cases.items():
            with self.subTest(label):
                completed = self.invoke(env={"FAKE_CLAUDE_STRUCTURED": payload})
                self.assert_failed_run(completed)

    def test_extra_result_fields_are_rejected_by_the_strict_schema(self) -> None:
        payload = json.dumps(
            {
                "status": "DONE",
                "summary": "done",
                "changed_files": [],
                "validation_commands": [],
                "gaps": [],
                "reviewed": True,
            }
        )
        completed = self.invoke(env={"FAKE_CLAUDE_STRUCTURED": payload})
        self.assert_failed_run(completed)

    def test_metadata_binds_the_task_packet_and_published_result(self) -> None:
        packet = "# packet\n\nBINDING-SENTINEL: hash this exact packet\n"
        self.write_task(packet)
        packet_digest = hashlib.sha256(packet.encode("utf-8")).hexdigest()

        completed = self.invoke(env={"FAKE_CLAUDE_RESULT_TEXT": structured_result()})
        self.assertEqual(completed.returncode, 0, completed.stderr)
        directory = self.invocation_dir(completed)
        result_digest = hashlib.sha256((directory / "result.json").read_bytes()).hexdigest()
        metadata_text = (directory / "metadata.json").read_text(encoding="utf-8")

        self.assertIn(packet_digest, metadata_text, "metadata must bind the exact task packet bytes")
        self.assertIn(result_digest, metadata_text, "metadata must bind the published result bytes")

    def test_interrupt_cleans_up_the_cli_process_and_its_descendants(self) -> None:
        cli_pid_file = self.root / "cli.pid"
        pid_file = self.root / "descendant.pid"
        runner = self.spawn(
            timeout=120,
            env={
                "FAKE_CLAUDE_SLEEP": "30",
                "FAKE_CLAUDE_PID": str(cli_pid_file),
                "FAKE_CLAUDE_CHILD_PID": str(pid_file),
                "FAKE_CLAUDE_EDITS": json.dumps({"notes.md": "partial before interrupt\n"}),
            },
        )
        try:
            self.wait_for_file(pid_file)
            cli_pid = self.track_child(cli_pid_file)
            descendant = self.track_child(pid_file)

            runner.send_signal(signal.SIGINT)
            try:
                runner.communicate(timeout=15)
            except Exception:
                runner.kill()
                runner.communicate()
                self.fail("the runner did not exit after SIGINT")

            self.assertTrue(self.wait_for_exit(cli_pid), "SIGINT left the Claude CLI process alive")
            self.assertTrue(self.wait_for_exit(descendant), "SIGINT left a Claude CLI descendant alive")

            published = list(self.output_root.glob("*/result.json"))
            for path in published:
                self.assertNotEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "DONE")

            self.assertTrue((self.workdir / "notes.md").exists(), "partial edits must survive an interrupt")
        finally:
            if runner.poll() is None:
                runner.kill()
                runner.communicate()

    def test_nonzero_exit_never_publishes_done(self) -> None:
        completed = self.invoke(
            env={"FAKE_CLAUDE_EXIT": "7", "FAKE_CLAUDE_RESULT_TEXT": structured_result()}
        )
        result = self.assert_failed_run(completed)
        self.assertNotEqual(result["status"], "DONE")
        metadata = self.metadata(self.invocation_dir(completed))
        self.assertTrue(metadata.get("failure"), "metadata must record why the run failed")

    def test_malformed_envelope_never_publishes_done(self) -> None:
        completed = self.invoke(env={"FAKE_CLAUDE_MODE": "malformed"})
        self.assert_failed_run(completed)

    def test_success_exit_without_structured_result_is_not_accepted(self) -> None:
        completed = self.invoke(env={"FAKE_CLAUDE_MODE": "no_result", "FAKE_CLAUDE_EXIT": "0"})
        self.assert_failed_run(completed)

    def test_permission_denial_is_never_retried_with_weaker_permissions(self) -> None:
        completed = self.invoke(env={"FAKE_CLAUDE_MODE": "permission_denied"})
        result = self.assert_failed_run(completed)

        invocations = self.invocations()
        self.assertEqual(len(invocations), 1, "a permission denial must not trigger a second launch")
        for invocation in invocations:
            self.assertEqual(cli_option(invocation["argv"], "--permission-mode"), "dontAsk")
            self.assertEqual(cli_option(invocation["argv"], "--permission-prompts"), "none")
        self.assertNotEqual(result["status"], "DONE")

    def test_permission_failure_retains_partial_workspace_edits(self) -> None:
        edited = self.workdir / "src" / "feature.py"
        completed = self.invoke(
            env={
                "FAKE_CLAUDE_MODE": "permission_denied",
                "FAKE_CLAUDE_EDITS": json.dumps({"src/feature.py": "partial change\n"}),
            }
        )
        self.assert_failed_run(completed)
        self.assertTrue(edited.exists(), "partial edits must not be reverted by the runner")
        self.assertEqual(edited.read_text(encoding="utf-8"), "partial change\n")

    def test_output_collision_never_overwrites_an_earlier_invocation(self) -> None:
        first = self.invoke()
        self.assertEqual(first.returncode, 0, first.stderr)
        first_dir = self.invocation_dir(first)
        first_result = (first_dir / "result.json").read_bytes()
        first_metadata = (first_dir / "metadata.json").read_bytes()

        second = self.invoke()
        self.assertEqual(second.returncode, 0, second.stderr)
        second_dir = self.invocation_dir(second)

        self.assertNotEqual(first_dir, second_dir)
        self.assertEqual((first_dir / "result.json").read_bytes(), first_result)
        self.assertEqual((first_dir / "metadata.json").read_bytes(), first_metadata)
        self.assertTrue((second_dir / "result.json").is_file())

    def test_artifacts_never_contain_reasoning_session_or_raw_stream(self) -> None:
        thinking = "PRIVATE-THINKING-SENTINEL"
        session = "PRIVATE-SESSION-SENTINEL"
        completed = self.invoke(
            env={
                "FAKE_CLAUDE_THINKING": thinking,
                "FAKE_CLAUDE_SESSION_ID": session,
                "FAKE_CLAUDE_RESULT_TEXT": structured_result(),
            }
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        directory = self.invocation_dir(completed)

        for name in ("result.json", "metadata.json"):
            text = (directory / name).read_text(encoding="utf-8")
            self.assertNotIn(thinking, text, f"{name} leaked raw reasoning")
            self.assertNotIn(session, text, f"{name} leaked session data")

        metadata = self.metadata(directory)
        for forbidden_key in ("stdout", "stderr", "prompt", "transcript", "stream"):
            self.assertNotIn(forbidden_key, metadata)

        self.assertEqual(list(self.home.rglob("*.jsonl")), [], "the runner must not persist a Claude session")

    def test_signal_cleanup_failures_still_publish_both_artifacts(self) -> None:
        runner_path = Path(__file__).resolve().parents[1] / "scripts" / "run-claude-worker.py"
        spec = importlib.util.spec_from_file_location("claude_worker_runner_for_signal_test", runner_path)
        self.assertIsNotNone(spec and spec.loader)
        runner = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(runner)
        command = self._command(timeout=1)
        original_killpg = os.killpg

        for failed_signal in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(failed_signal=failed_signal):
                env = self.env.copy()
                env["FAKE_CLAUDE_SLEEP"] = "1.5"
                calls: list[int] = []

                def killpg(process_group: int, requested_signal: int) -> None:
                    calls.append(requested_signal)
                    if requested_signal == failed_signal:
                        raise PermissionError(1, "Operation not permitted")
                    original_killpg(process_group, requested_signal)

                with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", command[1:]), patch.object(
                    runner.os, "killpg", side_effect=killpg
                ), warnings.catch_warnings():
                    warnings.simplefilter("ignore", ResourceWarning)
                    self.assertEqual(runner.main(), 1)

                output_path = Path(self._last_stdout_path())
                self.assertTrue((output_path / "result.json").is_file())
                self.assertTrue((output_path / "metadata.json").is_file())
                result = json.loads((output_path / "result.json").read_text(encoding="utf-8"))
                self.assertEqual(result["status"], "FAILED")
                self.assertTrue(any("termination" in gap.lower() for gap in result["gaps"]))
                self.assertIn(failed_signal, calls)

    def _last_stdout_path(self) -> str:
        # runner.main prints the invocation path; the test subprocess fixture has no live service.
        # Locate the single newly published invocation instead of depending on stdout capture.
        paths = sorted(self.output_root.glob("*/result.json"), key=lambda path: path.stat().st_mtime_ns)
        self.assertTrue(paths)
        return str(paths[-1].parent)

    def test_timeout_kills_the_process_group_and_reports_retained_edits(self) -> None:
        pid_file = self.root / "descendant.pid"
        edited = self.workdir / "notes.md"
        started = time.monotonic()
        completed = self.invoke(
            timeout=1,
            env={
                "FAKE_CLAUDE_SLEEP": "30",
                "FAKE_CLAUDE_CHILD_PID": str(pid_file),
                "FAKE_CLAUDE_EDITS": json.dumps({"notes.md": "partial edit before timeout\n"}),
            },
        )
        elapsed = time.monotonic() - started
        descendant = self.track_child(pid_file) if pid_file.exists() else None

        self.assertLess(elapsed, 20, "the runner must return promptly after its own timeout")
        result = self.assert_failed_run(completed)
        self.assertTrue(edited.exists(), "partial edits must be retained after a timeout")
        self.assertEqual(edited.read_text(encoding="utf-8"), "partial edit before timeout\n")

        reported = " ".join([result["summary"], *result["gaps"]]).lower()
        self.assertTrue(
            "retain" in reported or "partial" in reported,
            f"the timeout result must report retained partial edits, got: {reported!r}",
        )
        metadata = self.metadata(self.invocation_dir(completed))
        self.assertIn("timeout", json.dumps(metadata).lower())

        descendant = descendant or self.track_child(pid_file)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if not process_alive(descendant):
                break
            time.sleep(0.05)
        else:
            self.fail("the timeout left a descendant process of the Claude CLI alive")


class EnvironmentIsolationTests(ClaudeWorkerCase):
    def test_inherited_routing_and_credentials_never_reach_the_cli(self) -> None:
        completed = self.invoke(env={**INHERITED_ROUTING_ENV, "CLAUDE_WORKER_TEST_KEEP": "keep-me"})
        self.assertEqual(completed.returncode, 0, completed.stderr)
        env_seen = self.only_invocation()["env"]

        for name in INHERITED_ROUTING_ENV:
            self.assertIsNone(
                env_seen.get(name),
                f"{name} was inherited by the Claude CLI and would replace the stored login",
            )

        self.assertEqual(env_seen.get("CLAUDE_WORKER_TEST_KEEP"), "keep-me", "unrelated env must survive")
        self.assertTrue(env_seen.get("PATH"), "PATH must survive for ordinary checks")
        self.assertTrue(env_seen.get("HOME"), "HOME must survive so the installed login is reused")

    def test_metadata_records_cleared_variable_names_without_values(self) -> None:
        completed = self.invoke(env=INHERITED_ROUTING_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        metadata_text = (self.invocation_dir(completed) / "metadata.json").read_text(encoding="utf-8")

        for name in INHERITED_ROUTING_ENV:
            self.assertIn(name, metadata_text, f"metadata must record the cleared variable name {name}")
        for value in ROUTING_SECRET_VALUES:
            self.assertNotIn(value, metadata_text, "metadata must not store inherited credential values")


class WorkerLaunchCompletenessTests(ClaudeWorkerCase):
    """The restricted worker must cover the whole known ordinary launch table."""

    def test_worker_denies_every_known_ordinary_launch_entrypoint(self) -> None:
        if not ORDINARY_PATCH.is_file():
            self.skipTest(f"ordinary permission patch evidence not present: {ORDINARY_PATCH}")
        patch = json.loads(ORDINARY_PATCH.read_text(encoding="utf-8"))
        commands = ordinary_launch_commands(patch)
        self.assertGreater(len(commands), 20, "the ordinary launch table should be finite but non-trivial")

        completed = self.invoke(tools="Read,Edit,Bash", bash_allow=("npm test",))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        denied = cli_list(self.only_invocation()["argv"], "--disallowedTools")

        missing = [command for command in commands if not any(deny_pattern_matches(p, command) for p in denied)]
        self.assertEqual(
            missing,
            [],
            "restricted worker must deny every known ordinary launch entrypoint and invocation form",
        )


class OrdinaryPermissionPatchTests(ClaudeWorkerCase):
    """The ordinary Claude settings patch must cover the same finite launch table."""

    def deny_patterns(self) -> list[str]:
        if not ORDINARY_PATCH.is_file():
            self.skipTest(f"ordinary permission patch evidence not present: {ORDINARY_PATCH}")
        patch = json.loads(ORDINARY_PATCH.read_text(encoding="utf-8"))
        entries = patch.get("add_deny") or []
        return [entry for entry in entries if isinstance(entry, str) and entry.startswith("Bash(")]

    def test_ordinary_patch_denies_known_launch_entrypoints(self) -> None:
        denied = self.deny_patterns()
        self.assertTrue(denied, "the ordinary patch must deny known launchers")
        for template in LAUNCH_COMMANDS:
            command = template.replace("~/", f"{Path.home()}/")
            with self.subTest(command):
                matching = [pattern for pattern in denied if deny_pattern_matches(pattern, command)]
                self.assertTrue(matching, f"ordinary deny rules miss the launcher: {command}")

    def test_ordinary_patch_keeps_legitimate_checks_usable(self) -> None:
        denied = self.deny_patterns()
        self.assertTrue(denied, "the ordinary patch must deny known launchers")
        for template in LEGIT_CHECK_COMMANDS:
            command = template.replace("~/", f"{Path.home()}/")
            with self.subTest(command):
                matching = [pattern for pattern in denied if deny_pattern_matches(pattern, command)]
                self.assertEqual(
                    matching,
                    [],
                    f"ordinary deny rules shadow the legitimate check {command!r}",
                )


class MetadataContractTests(ClaudeWorkerCase):
    def test_metadata_records_requested_settings_and_invocation_identity(self) -> None:
        completed = self.invoke(model="claude-sonnet-5-0", effort="xhigh", tools="Read", bash_allow=None)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        directory = self.invocation_dir(completed)
        metadata = self.metadata(directory)

        self.assertEqual(metadata["invocation_id"], directory.name)
        self.assertEqual(metadata["requested_model"], "claude-sonnet-5-0")
        self.assertEqual(metadata["requested_effort"], "xhigh")
        self.assertEqual(metadata["result_status"], "DONE")
        self.assertEqual(metadata["command_exit_code"], 0)
        self.assertEqual(Path(metadata["cwd"]), self.workdir)

    def test_stdout_contains_only_the_new_invocation_directory(self) -> None:
        completed = self.invoke()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        directory = self.invocation_dir(completed)
        self.assertEqual(directory.parent, self.output_root.resolve())
        self.assertEqual(len(list(self.output_root.iterdir())), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
