#!/usr/bin/env python3
"""Process-level tests for the opt-in reviewer-tools mode of the Claude runner.

The only mocked dependency is the external ``claude`` executable: the shared
harness in ``test_run_claude_review`` puts a fake executable on ``PATH`` and runs
the real runner as a subprocess. Expectations come from the owner's contract for
the new mode, not from the runner implementation:

* the default invocation stays the old tools-off one and keeps its strict
  envelope checks, including ``permission_denials == []``;
* the default answer is the CLI-validated ``structured_output``; a run that
  printed no such object fails closed instead of falling back to the text;
* ``--tools-enabled`` is opt-in and requires an explicit ``--cwd`` and
  ``--scratch-dir`` that already exist as absolute, physical (symlink-free)
  directories, and it never clobbers an existing result or receipt;
* the tools mode grants Read, Glob, Grep, Bash, Edit, Write, WebFetch and
  WebSearch plus local access to those directories and ``--restricted``, while
  keeping hooks, global MCP, Chrome and delegation off; Bash is a trusted broad
  command tool, not an OS sandbox;
* a nonempty structured ``permission_denials`` list is non-fatal and recorded in
  the metadata, while a malformed denial field still fails in every mode;
* a valid ``is_error: true`` envelope with exit code 0 is never accepted and
  exposes the same honest ``failure_category`` as the nonzero-exit path.

A green run proves this transport and result contract only. It does not prove
review quality, an OS-level sandbox, or that the reviewed project tree is
unmodified: shell access is an instructional scope and the parent verifies
original-file drift itself.

Usage:

    python3 -B test_review_tools.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from test_run_claude_review import (  # noqa: E402
    MODEL,
    PACKET_BYTES,
    STRUCTURED_TOOL,
    RunnerTestCase,
)


EFFORT = "medium"
REVIEW_TOOLS = (
    "Read",
    "Glob",
    "Grep",
    "Bash",
    "Edit",
    "Write",
    "WebFetch",
    "WebSearch",
)
REVIEW_SENTINEL = "FINDING-SENTINEL-91ac"
# Denial payloads carry exactly the raw material that must never reach a
# receipt: commands, file paths and tool-use identity.
DENIAL_RAW = (
    "rm -rf DENIAL-CMD-7c31",
    "/outside/DENIAL-PATH-2f8a",
    "toolu_DENIAL-ID-4d05",
)
EXPECTED_DENIALS = [
    {"tool_name": "Bash", "tool_use_id": DENIAL_RAW[2], "tool_input": {"command": DENIAL_RAW[0]}},
    {"tool_name": "Write", "tool_use_id": "toolu_02", "tool_input": {"file_path": DENIAL_RAW[1]}},
]


def review(**overrides: object) -> dict[str, object]:
    """A valid review payload; the transport must not change it."""
    payload: dict[str, object] = {
        "status": "accepted",
        "findings": [],
        "evidence": ["Static boundary of the reviewer-tools transport only"],
        "residual_risks": [],
    }
    payload.update(overrides)
    return payload


DEFAULT_ANSWER = object()
OMIT_ANSWER = object()


def envelope(
    *,
    review_payload: dict[str, object] | None = None,
    structured_output: object = DEFAULT_ANSWER,
    result_text: str | None = None,
    denials: object = None,
    is_error: bool = False,
) -> dict[str, object]:
    """One terminal ``type: result`` record as the CLI prints it.

    ``structured_output`` defaults to the same payload the ``result`` text
    carries, so the default envelope is readable by the schema mode. ``OMIT_ANSWER``
    leaves it out: a textual answer only, which the schema mode must refuse.
    """
    payload = review() if review_payload is None else review_payload
    record: dict[str, object] = {
        "type": "result",
        "subtype": "success",
        "is_error": is_error,
        "session_id": "6f0d8c31-48b2-4e0b-9f1e-2b3a4c5d6e7f",
        "result": json.dumps(payload) if result_text is None else result_text,
        "permission_denials": [] if denials is None else denials,
    }
    if structured_output is DEFAULT_ANSWER:
        structured_output = payload
    if structured_output is not OMIT_ANSWER:
        record["structured_output"] = structured_output
    return record


def sdk_result_record(**overrides: object) -> dict[str, object]:
    """One terminal ``type: result`` record shaped like the published SDK union.

    ``SDKResultMessage`` (Claude Agent SDK TypeScript typings, `sdk.d.ts`) has
    two arms and they are not interchangeable:

    * ``subtype: "success"`` carries a ``result`` string. An API failure is
      reported in *this* arm with ``is_error: true`` and the provider error text
      as ``result``; the text is not a review object.
    * the ``error_*`` arms carry no ``result`` field; ``error_during_execution``
      carries ``errors: string[]`` instead.

    ``error_max_turns``, ``error_max_budget_usd`` and
    ``error_max_structured_output_retries`` are limit outcomes in that same arm,
    not evidence that the lane was unavailable. This fixture is built from the
    published type, not from the runner's validator.
    """
    record: dict[str, object] = {
        "type": "result",
        "subtype": "success",
        "uuid": "b1d0c9a8-7f6e-4d5c-9b4a-3f2e1d0c9b8a",
        "session_id": "6f0d8c31-48b2-4e0b-9f1e-2b3a4c5d6e7f",
        "duration_ms": 4321,
        "duration_api_ms": 3900,
        "is_error": False,
        "num_turns": 3,
        "stop_reason": None,
        "total_cost_usd": 0.0123,
        "usage": {"input_tokens": 120, "output_tokens": 45},
        "modelUsage": {"claude-opus-5-5": {"inputTokens": 120, "outputTokens": 45}},
        "permission_denials": [],
    }
    record.update(overrides)
    return record


def envelope_text(record: dict[str, object]) -> str:
    return json.dumps(record, ensure_ascii=False) + "\n"


class ToolsModeCase(RunnerTestCase):
    """Shared harness plus the reviewer-tools fixtures."""

    def setUp(self) -> None:
        super().setUp()
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()

    # -- fixtures ---------------------------------------------------------

    def install_envelope(
        self, record: dict[str, object], *, exit_code: int = 0, stderr_text: str = ""
    ) -> None:
        self.install_fake_claude(
            envelope_text(record), exit_code=exit_code, stderr_text=stderr_text
        )

    # -- runner invocation ------------------------------------------------

    def tools_args(
        self,
        *,
        cwd: str | None = None,
        scratch: str | None = None,
        out: Path | None = None,
    ) -> list[str]:
        args = self.base_args(EFFORT, out=out)
        args.append("--tools-enabled")
        if cwd is not None:
            args.extend(["--cwd", cwd])
        if scratch is not None:
            args.extend(["--scratch-dir", scratch])
        return args

    def default_tools_args(self, *, out: Path | None = None) -> list[str]:
        return self.tools_args(
            cwd=str(self.project), scratch=str(self.scratch), out=out
        )

    # -- observation ------------------------------------------------------

    def launch_argv(self) -> list[str]:
        self.assertTrue(
            self.spawn_marker.exists(), "the runner never spawned the fake CLI"
        )
        argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
        self.assertIsInstance(argv, list)
        return argv

    def launch_stdin(self) -> bytes:
        return self.stdin_file.read_bytes()

    def launch_cwd(self) -> str:
        return self.cwd_file.read_text(encoding="utf-8")

    def metadata(self) -> dict[str, object]:
        self.assertTrue(self.meta.exists(), "the runner published no metadata receipt")
        return json.loads(self.meta.read_text(encoding="utf-8"))

    def assert_refused_before_spawn(self, proc) -> None:
        """A rejected launch must fail fast: no child, no result artifact."""
        self.assertNotEqual(proc.returncode, 0, "an unsafe launch was accepted")
        self.assertFalse(
            self.spawn_marker.exists(), "the runner spawned the CLI for an invalid launch"
        )
        self.assertFalse(self.out.exists(), "an invalid launch published a result")
        if self.meta.exists():
            self.assertNotEqual(self.metadata().get("status"), "success")
        self.assertTrue(proc.stderr.strip(), "a refused launch reported no diagnostic")

    # -- contract assertions ---------------------------------------------

    def flag_value(self, argv: list[str], flag: str) -> str:
        self.assertIn(flag, argv, f"missing launch flag {flag}: {argv}")
        index = argv.index(flag)
        self.assertLess(index + 1, len(argv), f"flag {flag} has no value")
        return argv[index + 1]

    def assert_tools_mode_available(self) -> None:
        """Control run: the control must actually reach the new mode.

        Without it, a refusal test would also "pass" on a runner that simply
        rejects the ``--tools-enabled`` flag, proving nothing.
        """
        self.reset_artifacts()
        self.install_envelope(envelope())
        proc = self.run_runner(*self.default_tools_args())
        self.assertEqual(
            proc.returncode,
            0,
            f"reviewer-tools mode is not available yet: {proc.stderr.strip()}",
        )
        self.assertTrue(self.out.exists(), "the control run published no result")

    def allowed_tools(self, argv: list[str]) -> list[str]:
        """Every value of ``--allowedTools``, which grants tools one by one here."""
        granted: list[str] = []
        for index, item in enumerate(argv):
            if item != "--allowedTools":
                continue
            for value in argv[index + 1 :]:
                if value.startswith("--"):
                    break
                granted.append(value)
        return granted

    def grant_argv(self, argv: list[str]) -> str:
        """Launch arguments without the system-prompt payload.

        The prompt names the tools as prose, so scanning the whole argv would
        accept a run that grants nothing.
        """
        try:
            index = argv.index("--system-prompt")
        except ValueError:
            return "\n".join(argv)
        return "\n".join(argv[:index] + argv[index + 2 :])

    def assert_launch_grants_reviewer_tools(self, argv: list[str]) -> None:
        granted = self.grant_argv(argv)
        for tool in REVIEW_TOOLS:
            self.assertIn(tool, granted, f"tools mode does not grant {tool}: {argv}")
        # The schema answer comes back through a tool: in dontAsk mode it must
        # be granted explicitly, but the static tool selection stays unchanged.
        allowed = self.allowed_tools(argv)
        self.assertIn(
            STRUCTURED_TOOL, allowed, f"tools mode denies the schema answer tool: {argv}"
        )
        self.assertEqual(
            set(self.flag_value(argv, "--tools").split(",")),
            set(REVIEW_TOOLS),
            f"tools mode changed the static tool selection: {argv}",
        )
        self.assertNotIn("Task", granted, "tools mode must not grant delegation")
        self.assertIn("--restricted", argv, f"tools mode must pass --restricted: {argv}")
        self.assertIn(str(self.project), granted, "the reviewer cannot reach --cwd")
        self.assertIn(str(self.scratch), granted, "the reviewer cannot reach --scratch-dir")
        self.assertTrue(
            self.flag_value(argv, "--system-prompt").strip(),
            "tools mode must send the tools system prompt",
        )

    def assert_launch_keeps_isolation(self, argv: list[str]) -> None:
        def value(flag: str) -> str:
            return self.flag_value(argv, flag)

        self.assertEqual(value("--model"), MODEL)
        self.assertEqual(value("--effort"), EFFORT)
        self.assertEqual(json.loads(value("--mcp-config")), {"mcpServers": {}})
        self.assertEqual(
            json.loads(value("--settings")),
            {"disableAllHooks": True},
            "hooks must stay disabled in every mode",
        )
        self.assertEqual(value("--setting-sources"), "")
        for required in (
            "--print",
            "--safe-mode",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--no-chrome",
        ):
            self.assertIn(required, argv, f"tools mode dropped {required}: {argv}")
        for forbidden in ("--bare", "--continue", "--resume", "--dangerously-skip-permissions"):
            self.assertNotIn(forbidden, argv)

    def tools_flag_recorded(self, meta: dict[str, object]) -> bool:
        return any(
            meta.get(key) is True for key in ("tools_enabled", "tools_mode", "tools")
        )


# Prohibitions that belong to the tools-off contract only: with tools enabled
# the reviewer is supposed to inspect the project instead of the packet alone.
TOOLS_OFF_PREAMBLE = (
    "no tools",
    "must be in the supplied packet",
    "must not claim to have inspected",
)


class ToolsModeSuccessTest(ToolsModeCase):
    def test_tools_mode_grants_read_local_write_and_keeps_isolation(self) -> None:
        self.install_envelope(envelope())

        proc = self.run_runner(*self.default_tools_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.launch_argv()
        self.assert_launch_grants_reviewer_tools(argv)
        self.assert_launch_keeps_isolation(argv)
        self.assertEqual(
            self.launch_cwd(),
            str(self.project),
            "the child must run in the explicit --cwd",
        )
        self.assertEqual(
            self.launch_stdin(),
            PACKET_BYTES,
            "tools mode must still receive the exact packet",
        )

        meta = self.metadata()
        self.assertEqual(meta.get("status"), "success")
        self.assertTrue(meta.get("output_published"))
        self.assertEqual(meta.get("model_requested"), MODEL)
        self.assertEqual(meta.get("effort_requested"), EFFORT)
        self.assertEqual(meta.get("exit_code"), 0)
        published = self.out.read_bytes()
        self.assertEqual(
            meta.get("output_sha256"), hashlib.sha256(published).hexdigest()
        )
        self.assertEqual(json.loads(published), review())

    def test_tools_mode_records_bounded_count_without_raw_denials(self) -> None:
        self.install_envelope(envelope(denials=EXPECTED_DENIALS))

        proc = self.run_runner(*self.default_tools_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.out.exists(), "a recorded denial must stay non-fatal")
        meta = self.metadata()
        self.assertEqual(meta.get("status"), "success")

        # Config fields are expected in the receipt; denial payloads are not.
        serialized = json.dumps(meta)
        self.assertIn(str(self.scratch), serialized, "metadata must record the scratch dir")
        self.assertIn(str(self.project), serialized, "metadata must record the review cwd")
        self.assertTrue(
            self.tools_flag_recorded(meta),
            f"metadata must record that reviewer tools were enabled: {sorted(meta)}",
        )
        self.assertEqual(
            meta.get("permission_denial_count"),
            len(EXPECTED_DENIALS),
            f"metadata must record only a bounded denial count: {sorted(meta)}",
        )
        for raw in DENIAL_RAW:
            self.assertNotIn(
                raw,
                serialized,
                "raw denial commands/paths/identities must never reach the receipt",
            )

    def test_tools_mode_reads_the_structured_answer(self) -> None:
        # The tools-enabled run uses the same answer path: the text is not a
        # review, the structured answer is, and only that one is published.
        answer = review(evidence=["structured answer of the tools run"])
        self.install_envelope(
            envelope(
                review_payload=answer,
                result_text=json.dumps(review(status="needs_changes")),
            )
        )

        proc = self.run_runner(*self.default_tools_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), answer)
        self.assertEqual(self.metadata()["status"], "success")

    def test_tools_mode_missing_structured_answer_fails_closed(self) -> None:
        self.install_envelope(envelope(structured_output=OMIT_ANSWER))

        proc = self.run_runner(*self.default_tools_args())

        self.assertTrue(self.spawn_marker.exists(), "claude was not invoked before validation")
        self.assertNotEqual(proc.returncode, 0, "a run without a structured answer was accepted")
        self.assertFalse(self.out.exists(), "a run without a structured answer published a result")
        meta = self.metadata()
        self.assertEqual(meta["status"], "invalid_json")
        self.assertEqual(meta["failure_detail"], "structured_output_missing")

    def test_default_mode_stays_tools_off(self) -> None:
        self.install_envelope(envelope())

        proc = self.run_runner(*self.base_args(EFFORT))

        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.launch_argv()
        self.assert_launch_argv(argv, EFFORT)
        self.assertNotIn("--restricted", argv)
        self.assertEqual(
            set(argv) & set(REVIEW_TOOLS),
            set(),
            f"default mode must not grant reviewer tools: {argv}",
        )
        self.assertNotIn(str(self.project), argv)
        self.assertNotIn(str(self.scratch), argv)
        self.assertFalse(
            self.tools_flag_recorded(self.metadata()),
            "default mode must not claim reviewer tools",
        )


class SystemPromptModeTest(ToolsModeCase):
    """The tools-mode preamble must not inherit the tools-off prohibitions."""

    def system_prompt(self, *args: str) -> str:
        self.install_envelope(envelope())
        proc = self.run_runner(*args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        prompt = self.flag_value(self.launch_argv(), "--system-prompt")
        return " ".join(prompt.split()).lower()

    def test_tools_mode_prompt_permits_local_investigation(self) -> None:
        prompt = self.system_prompt(*self.default_tools_args())

        for prohibited in TOOLS_OFF_PREAMBLE:
            self.assertNotIn(
                prohibited,
                prompt,
                "tools mode inherited the tools-off preamble, so the reviewer is "
                f"told to have no tools or packet-only evidence: {prohibited!r}",
            )

    def test_default_mode_prompt_keeps_the_tools_off_prohibition(self) -> None:
        prompt = self.system_prompt(*self.base_args(EFFORT))

        for required in ("no tools", "must be in the supplied packet"):
            self.assertIn(
                required,
                prompt,
                f"the tools-off prompt lost its packet-only contract: {required!r}",
            )


class ToolsModeLaunchValidationTest(ToolsModeCase):
    def test_tools_mode_requires_explicit_cwd(self) -> None:
        self.assert_tools_mode_available()
        self.reset_artifacts()

        proc = self.run_runner(*self.tools_args(scratch=str(self.scratch)))

        self.assert_refused_before_spawn(proc)
        self.assertIn("cwd", proc.stderr.lower())

    def test_tools_mode_requires_explicit_scratch_dir(self) -> None:
        self.assert_tools_mode_available()
        self.reset_artifacts()

        proc = self.run_runner(*self.tools_args(cwd=str(self.project)))

        self.assert_refused_before_spawn(proc)
        self.assertIn("scratch", proc.stderr.lower())

    def test_missing_cwd_directory_is_refused(self) -> None:
        self.assert_tools_mode_available()
        self.reset_artifacts()
        absent = self.root / "absent-project"

        proc = self.run_runner(*self.tools_args(cwd=str(absent), scratch=str(self.scratch)))

        self.assertFalse(absent.exists())
        self.assert_refused_before_spawn(proc)

    def test_missing_scratch_directory_is_refused(self) -> None:
        self.assert_tools_mode_available()
        self.reset_artifacts()
        absent = self.root / "absent-scratch"

        proc = self.run_runner(*self.tools_args(cwd=str(self.project), scratch=str(absent)))

        self.assertFalse(absent.exists())
        self.assert_refused_before_spawn(proc)

    def test_relative_and_traversing_scratch_paths_are_refused(self) -> None:
        self.assert_tools_mode_available()
        for unsafe in ("relative-scratch", f"{self.root}/nested/../scratch"):
            with self.subTest(scratch=unsafe):
                self.reset_artifacts()
                proc = self.run_runner(
                    *self.tools_args(cwd=str(self.project), scratch=unsafe)
                )
                self.assert_refused_before_spawn(proc)

    def test_symlinked_scratch_directory_is_refused(self) -> None:
        self.assert_tools_mode_available()
        self.reset_artifacts()
        link = self.root / "scratch-link"
        link.symlink_to(self.scratch, target_is_directory=True)

        proc = self.run_runner(*self.tools_args(cwd=str(self.project), scratch=str(link)))

        self.assert_refused_before_spawn(proc)

    def test_existing_result_and_metadata_are_never_clobbered(self) -> None:
        self.assert_tools_mode_available()
        for existing in (self.out, self.meta):
            with self.subTest(existing=existing.name):
                self.reset_artifacts()
                existing.write_text("FOREIGN-BYTES\n", encoding="utf-8")

                proc = self.run_runner(*self.default_tools_args())

                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(
                    existing.read_text(encoding="utf-8"),
                    "FOREIGN-BYTES\n",
                    "an existing artifact was overwritten",
                )
                self.assertFalse(
                    self.spawn_marker.exists(), "the CLI ran for a refused --out"
                )
                self.reset_artifacts()


class PermissionDenialsModeTest(ToolsModeCase):
    def test_malformed_denials_fail_in_tools_mode(self) -> None:
        self.assert_tools_mode_available()
        for malformed in ("Bash", ["Bash"]):
            with self.subTest(denials=malformed):
                self.reset_artifacts()
                self.install_envelope(envelope(denials=malformed))

                proc = self.run_runner(*self.default_tools_args())

                self.assert_not_published(proc)

    def test_default_mode_still_rejects_structured_denials(self) -> None:
        self.install_envelope(envelope(denials=EXPECTED_DENIALS))

        proc = self.run_runner(*self.base_args(EFFORT))

        self.assert_not_published(proc)

    def test_default_mode_still_rejects_malformed_denials(self) -> None:
        self.install_envelope(envelope(denials={"tool_name": "Bash"}))

        proc = self.run_runner(*self.base_args(EFFORT))

        self.assert_not_published(proc)


class ErrorEnvelopeReceiptTest(ToolsModeCase):
    """F1: a closed receipt field marks only a validated is_error terminal envelope.

    Without it, a crash, a malformed envelope and a discarded substantive review
    are indistinguishable from an availability failure, so the Strong/Super
    single-lane exception could be applied to a bypass.
    """

    def run_case(
        self,
        *,
        exit_code: int,
        record: dict[str, object] | None = None,
        stdout_text: str | None = None,
        stderr_text: str = "",
    ) -> tuple[object, dict[str, object]]:
        self.reset_artifacts()
        if record is not None:
            self.install_envelope(record, exit_code=exit_code, stderr_text=stderr_text)
        else:
            self.install_fake_claude(
                stdout_text if stdout_text is not None else "",
                exit_code=exit_code,
                stderr_text=stderr_text,
            )
        proc = self.run_runner(*self.base_args(EFFORT))
        return proc, self.assert_not_published(proc)

    def test_error_envelope_codes_keep_only_cli_enum_values(self) -> None:
        """A known code survives only in its own field, at either exit code."""
        secret = "sk-ant-SECRET-c0de"
        api_error = "API Error: 500 Internal server error"
        known = (
            # name, exit code, record, expected codes
            ("api error in the success arm", 0,
             sdk_result_record(subtype="success", is_error=True, result=api_error,
                               terminal_reason="api_error", stop_reason=None),
             {"subtype": "success", "terminal_reason": "api_error"}),
            ("the same arm at a non zero exit", 1,
             sdk_result_record(subtype="success", is_error=True, result=api_error,
                               terminal_reason="api_error", stop_reason=None),
             {"subtype": "success", "terminal_reason": "api_error"}),
            ("execution error with a turn stop", 0,
             sdk_result_record(subtype="error_during_execution", is_error=True,
                               errors=["boom"], stop_reason="end_turn"),
             {"subtype": "error_during_execution", "stop_reason": "end_turn"}),
            # A token limit is a known stop reason, not an unknown string.
            ("token limit is a known stop reason", 1,
             sdk_result_record(subtype="error_during_execution", is_error=True,
                               errors=["boom"], stop_reason="max_tokens"),
             {"subtype": "error_during_execution", "stop_reason": "max_tokens"}),
        )
        for name, exit_code, record, expected in known:
            with self.subTest(case=name):
                _, meta = self.run_case(exit_code=exit_code, record=record)
                self.assertIs(meta.get("error_envelope"), True)
                self.assertEqual(meta.get("error_envelope_codes"), expected)
                self.assertNotIn(secret, json.dumps(meta))

        not_codes = (
            ("ordinary words are not codes", 0,
             sdk_result_record(subtype="success", is_error=True, result=api_error,
                               terminal_reason="the provider said no",
                               stop_reason="agent_gave_up")),
            # Real CLI codes, but each belongs to another field.
            ("a code of another field stays out", 1,
             sdk_result_record(subtype="success", is_error=True, result=api_error,
                               terminal_reason="end_turn", stop_reason="api_error")),
            ("free text never becomes a code", 0,
             sdk_result_record(subtype="success", is_error=True, result=api_error,
                               terminal_reason=f"Bearer {secret}", stop_reason="x" * 65)),
        )
        for name, exit_code, record in not_codes:
            with self.subTest(case=name):
                _, meta = self.run_case(exit_code=exit_code, record=record)
                self.assertIs(meta.get("error_envelope"), True)
                self.assertEqual(meta.get("error_envelope_codes"), {"subtype": "success"})
                self.assertNotIn(secret, json.dumps(meta))

        _, meta = self.run_case(exit_code=1, stdout_text="")
        self.assertNotIn("error_envelope_codes", meta)

    def test_error_envelope_marks_only_a_validated_is_error_envelope(self) -> None:
        secret = "sk-ant-SECRET-f1a7"
        api_error = "API Error: 500 Internal server error"
        review_text = json.dumps(review(status="needs_changes", findings=[REVIEW_SENTINEL]))
        crash_stderr = (
            f"API Error: 401 authentication_error - Authorization: Bearer {secret}\n"
        )
        cases = (
            # name, exit code, runner input, expected receipt value
            (
                "success_api_error_exit0",
                0,
                {"record": sdk_result_record(subtype="success", is_error=True, result=api_error)},
                True,
            ),
            (
                "success_api_error_exit1",
                1,
                {"record": sdk_result_record(subtype="success", is_error=True, result=api_error)},
                True,
            ),
            (
                "error_during_execution_exit0",
                0,
                {
                    "record": sdk_result_record(
                        subtype="error_during_execution", is_error=True, errors=[api_error]
                    )
                },
                True,
            ),
            (
                "error_during_execution_exit1",
                1,
                {
                    "record": sdk_result_record(
                        subtype="error_during_execution", is_error=True, errors=[api_error]
                    )
                },
                True,
            ),
            # A discarded or reported substantive review is not unavailability.
            (
                "success_substantive_review_exit1",
                1,
                {"record": sdk_result_record(subtype="success", is_error=False, result=review_text)},
                None,
            ),
            (
                "is_error_with_review_json_exit1",
                1,
                {"record": sdk_result_record(subtype="success", is_error=True, result=review_text)},
                None,
            ),
            # Exhausting a turn, budget or retry limit is not unavailability.
            *(
                (
                    f"{subtype}_exit1",
                    1,
                    {"record": sdk_result_record(subtype=subtype, is_error=True)},
                    None,
                )
                for subtype in (
                    "error_max_turns",
                    "error_max_budget_usd",
                    "error_max_structured_output_retries",
                )
            ),
            # The execution-error arm needs a non-empty string list.
            # The error arm must not carry the success arm's `result` field.
            (
                "error_during_execution_with_result_hybrid_exit1",
                1,
                {
                    "record": sdk_result_record(
                        subtype="error_during_execution",
                        is_error=True,
                        errors=[api_error],
                        result=api_error,
                    )
                },
                None,
            ),
            (
                "error_during_execution_errors_wrong_type_exit1",
                1,
                {
                    "record": sdk_result_record(
                        subtype="error_during_execution", is_error=True, errors=api_error
                    )
                },
                None,
            ),
            (
                "error_during_execution_errors_empty_exit1",
                1,
                {
                    "record": sdk_result_record(
                        subtype="error_during_execution", is_error=True, errors=[]
                    )
                },
                None,
            ),
            # Only exit 0 and 1 are part of the receipt contract.
            (
                "success_api_error_exit2",
                2,
                {"record": sdk_result_record(subtype="success", is_error=True, result=api_error)},
                None,
            ),
            (
                "malformed_json_exit1",
                1,
                {"stdout_text": '{"type": "result", "is_error": true\n'},
                None,
            ),
            (
                "missing_envelope_exit1",
                1,
                {"stdout_text": "", "stderr_text": crash_stderr},
                None,
            ),
        )

        for name, exit_code, kwargs, expected in cases:
            with self.subTest(case=name):
                proc, meta = self.run_case(exit_code=exit_code, **kwargs)

                self.assertNotEqual(meta.get("status"), "success")
                self.assertFalse(meta.get("output_published"))
                if expected is True:
                    self.assertIs(
                        meta.get("error_envelope"),
                        True,
                        f"{name} must record the closed error-envelope receipt",
                    )
                else:
                    self.assertNotIn(
                        "error_envelope",
                        meta,
                        f"{name} must not claim a validated is_error envelope",
                    )
                for surface in (json.dumps(meta), proc.stdout, proc.stderr):
                    self.assertNotIn(secret, surface, "raw stderr leaked to an artifact")
                    self.assertNotIn(
                        REVIEW_SENTINEL, surface, "review body leaked to an artifact"
                    )


class ErrorEnvelopeExitZeroTest(ToolsModeCase):
    """A model-reported error with exit 0 is a failure, never a review."""

    def failure_category_of(
        self, *, exit_code: int, mode: str, stderr_text: str = ""
    ) -> object:
        self.last_run = None
        self.reset_artifacts()
        self.install_envelope(
            envelope(review_payload=review(findings=[REVIEW_SENTINEL]), is_error=True),
            exit_code=exit_code,
            stderr_text=stderr_text,
        )
        args = self.default_tools_args() if mode == "tools" else self.base_args(EFFORT)
        proc = self.run_runner(*args)
        meta = self.assert_not_published(proc)
        self.assertIsNotNone(meta, "the failed run published no failure metadata")
        self.last_run = (proc, meta)
        return meta.get("failure_category")

    def test_is_error_with_exit_zero_is_not_accepted(self) -> None:
        for mode in ("default", "tools"):
            with self.subTest(mode=mode):
                if mode == "tools":
                    self.assert_tools_mode_available()
                category = self.failure_category_of(exit_code=0, mode=mode)
                self.assertTrue(
                    category,
                    f"{mode} mode must expose a failure_category for is_error exit 0",
                )

    def test_is_error_exit_zero_matches_nonzero_category(self) -> None:
        zero = self.failure_category_of(exit_code=0, mode="default")
        one = self.failure_category_of(exit_code=1, mode="default")
        self.assertEqual(
            zero,
            one,
            "the same envelope must classify the same way for exit 0 and exit 1",
        )
        self.assertEqual(
            zero,
            "unknown",
            "an unclassifiable provider message must stay an honest `unknown`",
        )

    def test_is_error_with_stderr_diagnostic_classifies_the_same_at_both_exits(
        self,
    ) -> None:
        """Paired regression: the exit-0 path must read the same diagnostic."""
        secret = "sk-ant-SECRET-4c8f11"
        diagnostic = f"API Error: 429 rate_limit_error - Authorization: Bearer {secret}\n"

        categories: dict[int, object] = {}
        for exit_code in (0, 1):
            with self.subTest(exit_code=exit_code):
                categories[exit_code] = self.failure_category_of(
                    exit_code=exit_code, mode="default", stderr_text=diagnostic
                )
                proc, meta = self.last_run
                self.assertEqual(
                    categories[exit_code],
                    "rate_limit",
                    f"exit {exit_code} must classify the stderr diagnostic, not ignore it",
                )
                for surface in (json.dumps(meta), proc.stdout, proc.stderr):
                    self.assertNotIn(secret, surface, "raw stderr leaked to an artifact")
                    self.assertNotIn(
                        "rate_limit_error", surface, "raw stderr text leaked verbatim"
                    )


if __name__ == "__main__":
    unittest.main()
