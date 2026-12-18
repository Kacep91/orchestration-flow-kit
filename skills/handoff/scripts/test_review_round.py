#!/usr/bin/env python3
"""Behavior tests for review_round.py.

Expectations come from handoff/SKILL.md and the session-metrics receipt reader
(host.ts `reviewReceipts`), not from the script.  Every case reproduced by the
external reviews of 2026-11-13 has a negative test.  PluginContract runs the
real host parser: valid receipts must be counted, and for each boundary case a
hand-built receipt must be dropped by the host while `record` refuses the same
input.  Contract tests are skipped (never passed) without the plugin or Node.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "review_round.py"
PLUGIN = Path(os.environ.get("SESSION_METRICS_PLUGIN", Path.home() / "bb-plugin-session-metrics"))
VITE_NODE = PLUGIN / "node_modules" / ".bin" / "vite-node"
TASK_STORAGE = Path.home() / ".pi" / "task-storage"
THREAD = "thr_rrtest"
STARTED, ENDED, ELAPSED = "2026-11-13T10:00:00.000000+00:00", "2026-11-13T10:03:00.000000+00:00", 180000
OK_RESULT = {"status": "accepted", "findings": [], "evidence": ["checked"], "residual_risks": []}
NC_RESULT = {"status": "needs_changes", "findings": [{"location": "a.py:1", "problem": "x"}], "evidence": ["a.py:1"],
             "residual_risks": []}
DROP = object()  # marks a metadata key to remove entirely


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    base = {"BB_THREAD_ID": THREAD, "REVIEW_ROUND_ANY_TASK_DIR": "1"}
    return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True,
                          env={**os.environ, **base, **(env or {})})


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def make_repo(path: Path) -> None:
    path.mkdir(exist_ok=True)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@example.invalid")
    git(path, "config", "user.name", "t")
    (path / "a.txt").write_text("one\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-qm", "init")


def runner_meta(packet: str, output_sha: str | None, **overrides: object) -> dict:
    """Runner metadata in the shape run_claude_review.py publishes; DROP removes a key."""
    ok = output_sha is not None
    meta = {"invocation_id": str(uuid.uuid4()), "status": "success" if ok else "nonzero_exit",
            "exit_code": 0 if ok else 1, "output_published": ok, "model_requested": "claude-opus-5-5",
            "effort_requested": "medium", "packet_sha256": packet, "duration_seconds": 180.0, "thread_id": THREAD,
            "process_started_at": STARTED, "process_ended_at": ENDED, "process_elapsed_ms": ELAPSED}
    if ok:
        meta["output_sha256"] = output_sha
    else:
        meta["failure_category"] = "rate_limit"
    meta.update(overrides)
    return {k: v for k, v in meta.items() if v is not DROP}


def tree_state(root: Path) -> dict[str, tuple]:
    """Every entry under ``root`` with its size and content hash: a read must not change it."""
    state: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        key = str(path.relative_to(root))
        state[key] = ("file", path.stat().st_size, sha(path.read_bytes())) if path.is_file() else ("dir",)
    return state


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value) + "\n")


def review_round_module():
    """The real script imported in-process, to observe how often it opens a file."""
    spec = importlib.util.spec_from_file_location("review_round_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.task = root / "task"
        self.task.mkdir(mode=0o700)
        (self.task / "task.md").write_text("# fixture card\n")
        os.chmod(self.task / "task.md", 0o600)
        self.target = root / "target"
        self.target.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def freeze(self, *extra: str, round_: int = 1, target: Path | None = None) -> subprocess.CompletedProcess:
        return run("freeze", "--task-dir", str(self.task), "--round", str(round_),
                   "--target", str(target or self.target), *extra)

    def verify(self, *extra: str) -> subprocess.CompletedProcess:
        return run("verify", "--task-dir", str(self.task), *extra)

    def pin(self, round_: int = 1) -> Path:
        packet = self.task / f"review-r{round_}" / "packet.md"
        packet.write_text("the packet every lane receives")
        result = run("packet", "--task-dir", str(self.task), "--round", str(round_), "--file", str(packet))
        self.assertEqual(result.returncode, 0, result.stderr)
        return packet


class GitRevision(Base):
    def setUp(self) -> None:
        super().setUp()
        make_repo(self.target)

    def test_diff_includes_untracked_files_and_leaves_the_index_alone(self) -> None:
        (self.target / "a.txt").write_text("two\n")
        (self.target / "new.txt").write_text("fresh\n")
        result = self.freeze()
        self.assertEqual(result.returncode, 0, result.stderr)
        diff = (self.task / "review-r1" / "revision.diff").read_text()
        self.assertIn("+two", diff)
        self.assertIn("+fresh", diff)
        status = subprocess.run(["git", "-C", str(self.target), "status", "--porcelain"],
                                capture_output=True, text=True).stdout
        self.assertIn("?? new.txt", status)

    def test_verify_detects_a_working_tree_change(self) -> None:
        (self.target / "a.txt").write_text("two\n")
        self.assertEqual(self.freeze().returncode, 0)
        self.assertEqual(self.verify().returncode, 0)
        (self.target / "late.txt").write_text("added after review\n")
        self.assertEqual(self.verify().returncode, 3)

    def test_verify_detects_a_new_commit_with_the_same_empty_diff(self) -> None:
        self.assertEqual(self.freeze().returncode, 0)
        (self.target / "a.txt").write_text("committed change\n")
        git(self.target, "commit", "-qam", "change")
        result = self.verify()
        self.assertEqual(result.returncode, 3, result.stdout)
        self.assertEqual(json.loads(result.stdout)["changed"], ["HEAD"])

    def test_rounds_are_immutable(self) -> None:
        self.assertEqual(self.freeze().returncode, 0)
        self.assertEqual(self.freeze().returncode, 2)


class IsolatedCopy(Base):
    """Reviewers read a copy; the work tree that will be handed over must still match it."""

    def setUp(self) -> None:
        super().setUp()
        make_repo(self.target)
        self.copy = Path(self.tmp.name).resolve() / "copy"
        subprocess.run(["cp", "-R", str(self.target), str(self.copy)], check=True)

    def test_a_work_tree_change_after_freeze_is_detected(self) -> None:
        result = self.freeze("--deliver", str(self.target), target=self.copy)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.verify().returncode, 0)
        (self.target / "a.txt").write_text("B\n")
        result = self.verify()
        self.assertEqual(result.returncode, 3)
        report = json.loads(result.stdout)
        self.assertTrue(report["revision_unchanged"])
        self.assertFalse(report["deliver_matches"])

    def test_freeze_refuses_a_work_tree_that_already_differs(self) -> None:
        (self.target / "a.txt").write_text("B\n")
        self.assertEqual(self.freeze("--deliver", str(self.target), target=self.copy).returncode, 2)


class FileRevision(Base):
    def test_manifest_names_the_changed_file(self) -> None:
        (self.target / "AGENTS.md").write_text("rules\n")
        (self.target / "skills").mkdir()
        (self.target / "skills" / "x.md").write_text("x\n")
        result = self.freeze("--paths", "AGENTS.md", "skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.verify().returncode, 0)
        (self.target / "skills" / "x.md").write_text("changed\n")
        result = self.verify()
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout)["changed"], ["skills/x.md"])

    def test_non_git_target_requires_paths(self) -> None:
        result = self.freeze()
        self.assertEqual(result.returncode, 2)
        self.assertIn("--paths", result.stderr)


class RemoteRevision(Base):
    HEAD_A, HEAD_B = "a" * 40, "b" * 40

    def diff(self, text: str) -> str:
        path = self.task / f"remote-{uuid.uuid4().hex}.diff"
        path.write_text(text)
        return str(path)

    def test_verify_requires_fresh_remote_state(self) -> None:
        self.assertEqual(self.freeze("--head", self.HEAD_A, "--diff-file", self.diff("d1")).returncode, 0)
        result = self.verify()
        self.assertEqual(result.returncode, 2)
        self.assertIn("fresh", result.stderr)

    def test_a_new_remote_head_with_the_same_diff_is_a_change(self) -> None:
        self.assertEqual(self.freeze("--head", self.HEAD_A, "--diff-file", self.diff("same")).returncode, 0)
        self.assertEqual(self.verify("--head", self.HEAD_A, "--diff-file", self.diff("same")).returncode, 0)
        self.assertEqual(self.verify("--head", self.HEAD_B, "--diff-file", self.diff("same")).returncode, 3)
        self.assertEqual(self.verify("--head", self.HEAD_A, "--diff-file", self.diff("other")).returncode, 3)


class Packet(Base):
    def setUp(self) -> None:
        super().setUp()
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(self.freeze("--paths", "f.md").returncode, 0)

    def test_packet_is_pinned_once_and_only_on_an_unchanged_target(self) -> None:
        packet = self.task / "packet.md"
        packet.write_text("packet")
        args = ("packet", "--task-dir", str(self.task), "--round", "1", "--file", str(packet))
        (self.target / "f.md").write_text("changed before dispatch\n")
        self.assertEqual(run(*args).returncode, 2)
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(run(*args).returncode, 0)
        self.assertEqual(run(*args).returncode, 2)

    def test_a_packet_edited_after_pinning_is_detected(self) -> None:
        packet = self.pin()
        self.assertEqual(self.verify().returncode, 0)
        packet.write_text("requirements changed after pinning")
        result = self.verify()
        self.assertEqual(result.returncode, 3)
        self.assertFalse(json.loads(result.stdout)["packet_unchanged"])


class Record(Base):
    """Round 1 frozen and its packet pinned; lane files are written per test."""

    def setUp(self) -> None:
        super().setUp()
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(self.freeze("--paths", "f.md").returncode, 0)
        self.folder = self.task / "review-r1"
        self.packet_file = self.pin()
        self.packet = sha(self.packet_file.read_bytes())

    def result(self, name: str, value: object) -> str:
        path = self.folder / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return name

    def runner(self, prefix: str, result: dict | None, **overrides: object) -> tuple[str | None, str]:
        result_name, output = None, None
        if result is not None:
            result_name = self.result(f"{prefix}.json", result)
            output = sha((self.folder / result_name).read_bytes())
        meta_name = f"{prefix}.meta.json"
        (self.folder / meta_name).write_text(json.dumps(runner_meta(self.packet, output, **overrides)))
        return result_name, meta_name

    def record(self, status: str, *lanes: str, extra: tuple[str, ...] = (), env: dict | None = None):
        args = ["record", "--task-dir", str(self.task), "--round", "1", "--status", status, *extra]
        for lane in lanes:
            args += ["--lane", lane]
        return run(*args, env=env)

    def test_valid_receipt_has_the_plugin_fields(self) -> None:
        res, meta = self.runner("opus", NC_RESULT)
        native = self.result("astra.json", OK_RESULT)
        result = self.record("needs_changes", f"opus:needs_changes:{res}:{meta}", f"astra:accepted:{native}")
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads((self.folder / "group-result.json").read_text())
        frozen = json.loads((self.folder / "revision.json").read_text())
        self.assertEqual((receipt["schema_version"], receipt["kind"], receipt["thread_id"], receipt["group_id"]),
                         (1, "pi-review-group", THREAD, "r1"))
        self.assertEqual(receipt["revision_sha256"], frozen["revision_sha256"])
        self.assertTrue(all(lane["packet_sha256"] == self.packet for lane in receipt["lanes"]))

    def test_record_rejects_the_removed_glm_lane(self) -> None:
        native = self.result("glm.json", OK_RESULT)
        result = self.record("accepted", f"glm:accepted:{native}")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lane id must be one of", result.stderr)

    def test_record_refuses_when_the_target_changed(self) -> None:
        native = self.result("sol.json", OK_RESULT)
        (self.target / "f.md").write_text("changed during review\n")
        self.assertEqual(self.record("accepted", f"sol:accepted:{native}").returncode, 2)

    def test_record_refuses_a_packet_edited_after_pinning(self) -> None:
        native = self.result("sol.json", OK_RESULT)
        self.packet_file.write_text("different requirements")
        self.assertEqual(self.record("accepted", f"sol:accepted:{native}").returncode, 2)

    def test_foreign_thread_metadata_is_rejected(self) -> None:
        res, meta = self.runner("opus", OK_RESULT, thread_id="thr_other")  # the only defect
        self.assertEqual(self.record("accepted", f"opus:accepted:{res}:{meta}").returncode, 2)

    def test_metadata_from_another_packet_is_rejected(self) -> None:
        res, meta = self.runner("opus", OK_RESULT, packet_sha256="c" * 64)
        self.assertEqual(self.record("accepted", f"opus:accepted:{res}:{meta}").returncode, 2)

    def test_metadata_the_metrics_reader_would_drop_is_rejected(self) -> None:
        cases = ({"model_requested": "claude-sonnet"}, {"effort_requested": "high"}, {"process_ended_at": None},
                 {"invocation_id": ""})
        for index, overrides in enumerate(cases):
            with self.subTest(overrides=overrides):
                res, meta = self.runner(f"opus{index}", OK_RESULT, **overrides)
                self.assertEqual(self.record("accepted", f"opus:accepted:{res}:{meta}").returncode, 2)

    def test_failure_metadata_without_timing_keys_is_rejected(self) -> None:
        _, meta = self.runner("opus", None, process_started_at=DROP, process_ended_at=DROP, process_elapsed_ms=DROP)
        astra = self.result("astra.json", OK_RESULT)
        result = self.record("accepted", f"opus:incomplete::{meta}", f"astra:accepted:{astra}",
                             extra=("--unavailable", "opus"))
        self.assertEqual(result.returncode, 2)

    def test_oversized_result_is_rejected(self) -> None:
        big = self.result("sol.json", {**OK_RESULT, "evidence": ["x" * (1024 * 1024)]})
        self.assertEqual(self.record("accepted", f"sol:accepted:{big}").returncode, 2)

    def test_unknown_failure_status_is_rejected(self) -> None:
        _, meta = self.runner("opus", None, status="rate_limit_failure")
        astra = self.result("astra.json", OK_RESULT)
        result = self.record("accepted", f"opus:incomplete::{meta}", f"astra:accepted:{astra}",
                             extra=("--unavailable", "opus"))
        self.assertEqual(result.returncode, 2)

    def test_failed_runner_cannot_back_a_result(self) -> None:
        # A well-formed failure record next to a result file: the run never published this result.
        res, meta = self.runner("opus", OK_RESULT, status="nonzero_exit", exit_code=1, output_published=False)
        self.assertEqual(self.record("accepted", f"opus:accepted:{res}:{meta}").returncode, 2)

    def test_a_finding_lane_cannot_be_accepted(self) -> None:
        res, meta = self.runner("opus", NC_RESULT)
        result = self.record("accepted", f"opus:needs_changes:{res}:{meta}")
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs_changes", result.stderr)

    def test_result_must_be_json_matching_the_lane_status(self) -> None:
        text = self.result("sol.txt", "accepted")
        self.assertEqual(self.record("accepted", f"sol:accepted:{text}").returncode, 2)
        mismatch = self.result("sol.json", NC_RESULT)
        self.assertEqual(self.record("accepted", f"sol:accepted:{mismatch}").returncode, 2)
        no_findings = self.result("sol2.json", {**OK_RESULT, "status": "needs_changes"})
        self.assertEqual(self.record("needs_changes", f"sol:needs_changes:{no_findings}").returncode, 2)

    def test_accepted_lane_needs_a_result_file(self) -> None:
        self.assertEqual(self.record("accepted", "sol:accepted").returncode, 2)

    def test_lane_ids_are_a_fixed_set_and_opus_needs_runner_metadata(self) -> None:
        native_style = self.result("opus.json", OK_RESULT)
        self.assertEqual(self.record("accepted", f"opus:accepted:{native_style}").returncode, 2)
        renamed = self.result("claude.json", OK_RESULT)
        self.assertEqual(self.record("accepted", f"reviewer2:accepted:{renamed}").returncode, 2)

    def test_native_lane_cannot_carry_runner_metadata(self) -> None:
        res, meta = self.runner("sol", OK_RESULT)
        self.assertEqual(self.record("accepted", f"sol:accepted:{res}:{meta}").returncode, 2)

    def test_runner_classified_unavailability_needs_declaration(self) -> None:
        _, meta = self.runner("opus", None)
        astra = self.result("astra.json", OK_RESULT)
        lanes = (f"opus:incomplete::{meta}", f"astra:accepted:{astra}")
        self.assertEqual(self.record("accepted", *lanes).returncode, 2)
        result = self.record("accepted", *lanes, extra=("--unavailable", "opus"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_timeout_is_not_unavailability(self) -> None:
        _, meta = self.runner("opus", None, status="timeout", exit_code=None, failure_category=DROP,
                              process_ended_at=None, process_elapsed_ms=None)
        astra = self.result("astra.json", OK_RESULT)
        result = self.record("accepted", f"opus:incomplete::{meta}", f"astra:accepted:{astra}",
                             extra=("--unavailable", "opus"))
        self.assertEqual(result.returncode, 2)

    def test_a_non_availability_failure_is_not_unavailable(self) -> None:
        _, meta = self.runner("opus", None, failure_category="context_limit")
        astra = self.result("astra.json", OK_RESULT)
        result = self.record("accepted", f"opus:incomplete::{meta}", f"astra:accepted:{astra}",
                             extra=("--unavailable", "opus"))
        self.assertEqual(result.returncode, 2)

    def test_a_structured_output_failure_is_not_a_lane_unavailability(self) -> None:
        """The model ran and gave no valid structured answer: a malformed review.

        Even a failure category that would otherwise look unavailable must not
        turn this into a declaration that the lane could not run.
        """
        cases = {
            "retry exhaustion": {"failure_detail": "structured_output_failed",
                                 "failure_category": "rate_limit"},
            "missing structured answer": {"failure_detail": "structured_output_missing",
                                          "failure_category": "rate_limit"},
            "no category": {"failure_detail": "structured_output_failed", "failure_category": DROP},
        }
        astra = self.result("astra.json", OK_RESULT)
        for index, (name, overrides) in enumerate(cases.items()):
            with self.subTest(case=name):
                _, meta = self.runner(f"opus{index}", None, status="invalid_json", **overrides)
                lanes = (f"opus:incomplete::{meta}", f"astra:accepted:{astra}")
                declared = self.record("accepted", *lanes, extra=("--unavailable", "opus"))
                self.assertEqual(declared.returncode, 2,
                                 f"{name}: a malformed review was accepted as an unavailable lane")
                self.assertIn("does not classify it as unavailable", declared.stderr)
                self.assertEqual(self.record("accepted", *lanes).returncode, 2,
                                 f"{name}: the lane was accepted without a result")

    def test_native_unavailability_needs_a_basis_file(self) -> None:
        res, meta = self.runner("opus", OK_RESULT)
        lanes = (f"opus:accepted:{res}:{meta}", "astra:incomplete")
        self.assertEqual(self.record("accepted", *lanes, extra=("--unavailable", "astra")).returncode, 2)
        (self.folder / "astra-dispatch.txt").write_text("")
        self.assertEqual(self.record("accepted", *lanes, extra=("--unavailable", "astra:astra-dispatch.txt")).returncode, 2)
        (self.folder / "astra-dispatch.txt").write_text("subagent spawn failed: model not in catalog\n")
        result = self.record("accepted", *lanes, extra=("--unavailable", "astra:astra-dispatch.txt"))
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads((self.folder / "group-result.json").read_text())
        astra = next(lane for lane in receipt["lanes"] if lane["id"] == "astra")
        basis = (self.folder / "astra-dispatch.txt").read_bytes()
        self.assertEqual(astra.get("unavailable_basis"),
                         {"file": "astra-dispatch.txt", "sha256": sha(basis)})

    def test_single_incomplete_lane_cannot_be_accepted(self) -> None:
        (self.folder / "why.txt").write_text("unreachable")
        self.assertEqual(self.record("accepted", "sol:incomplete", extra=("--unavailable", "sol:why.txt")).returncode, 2)

    def test_record_requires_a_pinned_packet(self) -> None:
        os.remove(self.folder / "packet.json")
        native = self.result("sol.json", OK_RESULT)
        self.assertEqual(self.record("accepted", f"sol:accepted:{native}").returncode, 2)

    def test_record_requires_a_task_card(self) -> None:
        native = self.result("sol.json", OK_RESULT)
        os.remove(self.task / "task.md")
        self.assertEqual(self.record("accepted", f"sol:accepted:{native}").returncode, 2)

    def test_record_outside_task_storage_is_refused_by_default(self) -> None:
        native = self.result("sol.json", OK_RESULT)
        result = self.record("accepted", f"sol:accepted:{native}", env={"REVIEW_ROUND_ANY_TASK_DIR": "0"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("task-storage", result.stderr)

    def test_receipt_is_immutable_and_needs_a_thread(self) -> None:
        native = self.result("sol.json", OK_RESULT)
        lane = f"sol:accepted:{native}"
        self.assertEqual(self.record("accepted", lane, env={"BB_THREAD_ID": ""}).returncode, 2)
        self.assertEqual(self.record("accepted", lane).returncode, 0)
        self.assertEqual(self.record("accepted", lane).returncode, 2)


@unittest.skipUnless(VITE_NODE.exists() and (PLUGIN / "host.ts").exists(), "session-metrics plugin not available")
class PluginContract(unittest.TestCase):
    """`record` agrees with the real host parser: what it writes is counted, what it refuses is dropped."""

    STRICT = {"REVIEW_ROUND_ANY_TASK_DIR": "0"}

    def setUp(self) -> None:
        run_id = f"20261113-rrcontract-{uuid.uuid4().hex[:8]}"
        self.card = TASK_STORAGE / run_id
        self.card.mkdir(mode=0o700)
        (self.card / "task.md").write_text("# review_round contract fixture\n")
        os.chmod(self.card / "task.md", 0o600)
        self.task_file = f"{run_id}/task.md"
        self.target = Path(tempfile.mkdtemp()).resolve()
        (self.target / "f.md").write_text("x\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.card, ignore_errors=True)
        shutil.rmtree(self.target, ignore_errors=True)

    def host_groups(self) -> list[dict]:
        out = subprocess.run([str(VITE_NODE), str(HERE / "plugin_receipt_check.ts"), str(PLUGIN), self.task_file, THREAD],
                             cwd=PLUGIN, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])["groups"]

    def prepare_round(self, number: int) -> tuple[Path, str]:
        args = ("--task-dir", str(self.card), "--round", str(number))
        frozen = run("freeze", *args, "--target", str(self.target), "--paths", "f.md", env=self.STRICT)
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        folder = self.card / f"review-r{number}"
        packet = folder / "packet.md"
        # Round 1 of the counting test is recorded needs_changes with one
        # opus finding, so round 2 has to name it in the closure section.
        closure = "\n\n## Закрытие замечаний\n\n- opus#1: fixed → a.py:1\n" if number > 1 else ""
        packet.write_text(f"packet {number}" + closure)
        self.assertEqual(run("packet", *args, "--file", str(packet), env=self.STRICT).returncode, 0)
        return folder, sha(packet.read_bytes())

    def record(self, number: int, status: str, *lanes: str, extra: tuple[str, ...] = ()):
        args = ["record", "--task-dir", str(self.card), "--round", str(number), "--status", status, *extra]
        for lane in lanes:
            args += ["--lane", lane]
        return run(*args, env=self.STRICT)

    def hand_receipt(self, folder: Path, number: int, status: str, packet: str, lanes: list[dict]) -> None:
        """A receipt written without record's checks, to probe the host."""
        revision = json.loads((folder / "revision.json").read_text())["revision_sha256"]
        for lane in lanes:
            lane["packet_sha256"] = packet
            for kind in ("result", "metadata"):
                if f"{kind}_file" in lane:
                    lane[f"{kind}_sha256"] = sha((folder / lane[f"{kind}_file"]).read_bytes())
        receipt = {"schema_version": 1, "kind": "pi-review-group", "thread_id": THREAD, "group_id": f"r{number}",
                   "revision_sha256": revision, "recorded_at": "2026-11-13T12:00:00.000Z", "round": number,
                   "status": status, "packet_sha256": packet, "lanes": lanes}
        (folder / "group-result.json").write_text(json.dumps(receipt))

    def test_needs_changes_then_accepted_rounds_are_counted(self) -> None:
        folder, packet = self.prepare_round(1)
        (folder / "opus.json").write_text(json.dumps(NC_RESULT))
        meta = runner_meta(packet, sha((folder / "opus.json").read_bytes()), invocation_id="inv-1")
        (folder / "opus.meta.json").write_text(json.dumps(meta))
        (folder / "astra.json").write_text(json.dumps(OK_RESULT))
        recorded = self.record(1, "needs_changes", "opus:needs_changes:opus.json:opus.meta.json",
                               "astra:accepted:astra.json")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        folder2, _ = self.prepare_round(2)
        (folder2 / "sol.json").write_text(json.dumps(OK_RESULT))
        recorded = self.record(2, "accepted", "sol:accepted:sol.json")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        groups = sorted(self.host_groups(), key=lambda g: g["round"])
        self.assertEqual([(g["groupId"], g["status"]) for g in groups], [("r1", "needs_changes"), ("r2", "accepted")])
        self.assertEqual([lane["laneId"] for lane in groups[0]["lanes"]], ["opus", "astra"])
        self.assertEqual(groups[0]["lanes"][0]["invocationId"], "inv-1")

    def test_availability_receipt_is_counted(self) -> None:
        folder, packet = self.prepare_round(1)
        (folder / "opus.meta.json").write_text(json.dumps(runner_meta(packet, None, invocation_id="inv-2")))
        (folder / "astra.json").write_text(json.dumps(OK_RESULT))
        recorded = self.record(1, "accepted", "opus:incomplete::opus.meta.json", "astra:accepted:astra.json",
                               extra=("--unavailable", "opus"))
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual([(g["status"], [lane["status"] for lane in g["lanes"]]) for g in self.host_groups()],
                         [("accepted", ["incomplete", "accepted"])])

    def test_hand_receipt_control_is_counted(self) -> None:
        # Control for the negative cases below: the same hand-built path with valid data is counted.
        folder, packet = self.prepare_round(1)
        (folder / "sol.json").write_text(json.dumps(OK_RESULT))
        self.hand_receipt(folder, 1, "accepted", packet, [{"id": "sol", "status": "accepted", "result_file": "sol.json"}])
        self.assertEqual([g["status"] for g in self.host_groups()], ["accepted"])

    def test_oversized_result_is_dropped_by_host_and_refused_by_record(self) -> None:
        folder, packet = self.prepare_round(1)
        (folder / "sol.json").write_text(json.dumps({**OK_RESULT, "evidence": ["x" * (1024 * 1024)]}))
        self.assertEqual(self.record(1, "accepted", "sol:accepted:sol.json").returncode, 2)
        self.hand_receipt(folder, 1, "accepted", packet, [{"id": "sol", "status": "accepted", "result_file": "sol.json"}])
        self.assertEqual(self.host_groups(), [])

    def test_failure_metadata_without_timing_keys_is_dropped_by_host_and_refused_by_record(self) -> None:
        folder, packet = self.prepare_round(1)
        meta = runner_meta(packet, None, invocation_id="inv-3", process_started_at=DROP, process_ended_at=DROP,
                           process_elapsed_ms=DROP)
        (folder / "opus.meta.json").write_text(json.dumps(meta))
        (folder / "astra.json").write_text(json.dumps(OK_RESULT))
        lanes = ("opus:incomplete::opus.meta.json", "astra:accepted:astra.json")
        self.assertEqual(self.record(1, "accepted", *lanes, extra=("--unavailable", "opus")).returncode, 2)
        self.hand_receipt(folder, 1, "accepted", packet, [
            {"id": "opus", "status": "incomplete", "metadata_file": "opus.meta.json"},
            {"id": "astra", "status": "accepted", "result_file": "astra.json"}])
        self.assertEqual(self.host_groups(), [])

    def test_text_result_is_dropped_by_host_and_refused_by_record(self) -> None:
        folder, packet = self.prepare_round(1)
        (folder / "sol.txt").write_text("accepted")
        self.assertEqual(self.record(1, "accepted", "sol:accepted:sol.txt").returncode, 2)
        self.hand_receipt(folder, 1, "accepted", packet, [{"id": "sol", "status": "accepted", "result_file": "sol.txt"}])
        self.assertEqual(self.host_groups(), [])


class ClosureAndLimits(Base):
    """Packet closure, round limit, scaffold and the metrics dedupe."""

    def setUp(self) -> None:
        super().setUp()
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(self.freeze("--paths", "f.md").returncode, 0)
        self.pin(1)
        (self.task / "review-r1" / "astra.json").write_text(json.dumps({
            "status": "needs_changes",
            "findings": [{"location": "a.py:1", "problem": "one"}, {"location": "a.py:2", "problem": "two"}],
            "evidence": ["a.py"], "residual_risks": []}))
        recorded = run("record", "--task-dir", str(self.task), "--round", "1", "--status", "needs_changes",
                       "--lane", "astra:needs_changes:astra.json")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual(self.freeze("--paths", "f.md", round_=2).returncode, 0)
        self.packet = self.task / "review-r2" / "packet.md"

    def pin2(self, body: str):
        self.packet.write_text(body)
        return run("packet", "--task-dir", str(self.task), "--round", "2", "--file", str(self.packet))

    def test_closure_section_names_both_ids_inside_its_own_section(self) -> None:
        fixed = "- astra#1: fixed → a.py:1\n- astra#2: fixed → a.py:2\n"
        bad = {
            "missing id": "## Закрытие замечаний\n\n- astra#1: fixed → a.py:1\n",
            "wrong title": "## Закрытие замечаний отсутствует\n\n" + fixed,
            "fenced heading": "```\n## Закрытие замечаний\n" + fixed + "```\n",
            "outside the section": "## Закрытие замечаний\n\n- astra#1: fixed → a.py:1\n\n## Gaps\n\n"
                                   "- astra#2: fixed → a.py:2\n",
            "inside an html comment": "<!--\n## Закрытие замечаний\n\n" + fixed + "-->\n",
            "after a setext = heading": "## Закрытие замечаний\n\nGaps\n====\n\n" + fixed,
            "after a setext - heading": "## Закрытие замечаний\n\nGaps\n----\n\n" + fixed,
        }
        for name, body in bad.items():
            with self.subTest(case=name):
                refused = self.pin2(body)
                self.assertEqual(refused.returncode, 2, f"{name}: {refused.stderr}")
                self.assertFalse((self.packet.parent / "packet.json").exists())
        self.assertEqual(self.pin2("## Закрытие замечаний\n\n" + fixed).returncode, 0)
        pinned = json.loads((self.packet.parent / "packet.json").read_text())
        self.assertEqual(pinned["packet_sha256"], sha(self.packet.read_bytes()))

    def test_a_rewritten_previous_result_breaks_the_hash(self) -> None:
        (self.task / "review-r1" / "astra.json").write_text(json.dumps({
            "status": "needs_changes", "findings": [{"location": "a.py:1", "problem": "rewritten"}],
            "evidence": [], "residual_risks": []}))
        refused = self.pin2("## Закрытие замечаний\n\n- astra#1: fixed → a.py:1\n"
                            "- astra#2: fixed → a.py:2\n")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("does not match the hash", refused.stderr)

    def test_rounds_three_and_four_run_without_and_five_needs_the_owner_basis(self) -> None:
        # The automatic limit is four rounds: the fifth and later need an explicit
        # owner decision, which is stored with the freeze.
        for number in (3, 4):
            frozen = self.freeze("--paths", "f.md", round_=number)
            self.assertEqual(frozen.returncode, 0, frozen.stderr)
        refused = self.freeze("--paths", "f.md", round_=5)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("exceeds the limit of 4", refused.stderr)
        basis = "  owner: continue  "
        self.assertEqual(self.freeze("--paths", "f.md", "--owner-continue", basis, round_=5).returncode, 0)
        revision = json.loads((self.task / "review-r5" / "revision.json").read_text())
        self.assertEqual(revision["owner_continue"], basis.strip())

    def test_scaffold_shows_a_voluntary_owner_decision_without_calling_it_over_the_limit(self) -> None:
        # Round 4 is still automatic, so the owner decision attached to its freeze
        # is extra context: the packet must show it and must not claim the limit.
        for number in (3, 4):
            extra = ("--owner-continue", "owner: continue") if number == 4 else ()
            frozen = self.freeze("--paths", "f.md", *extra, round_=number)
            self.assertEqual(frozen.returncode, 0, frozen.stderr)
        result = run("scaffold", "--task-dir", str(self.task), "--round", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("owner: continue", result.stdout)
        self.assertNotIn("over the limit", result.stdout.lower())

    def test_scaffold_prints_without_writing(self) -> None:
        before = tree_state(self.task)
        result = run("scaffold", "--task-dir", str(self.task), "--round", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in ("- astra#1:", "- astra#2:", "<!-- fill -->"):
            self.assertIn(expected, result.stdout)
        self.assertEqual(tree_state(self.task), before)

    def test_packet_and_previous_result_are_opened_once(self) -> None:
        module = review_round_module()
        self.packet.write_text("## Закрытие замечаний\n\n- astra#1: fixed → a.py:1\n- astra#2: fixed → a.py:2\n")
        counts: dict[str, int] = {}
        real = pathlib.Path.read_bytes

        def counting(path: pathlib.Path) -> bytes:
            counts[str(path.resolve())] = counts.get(str(path.resolve()), 0) + 1
            return real(path)

        pathlib.Path.read_bytes = counting
        try:
            self.assertEqual(module.main(["packet", "--task-dir", str(self.task), "--round", "2",
                                          "--file", str(self.packet)]), 0)
        finally:
            pathlib.Path.read_bytes = real
        self.assertEqual(counts.get(str(self.packet.resolve())), 1, "the packet was read twice")
        prior = str((self.task / "review-r1" / "astra.json").resolve())
        self.assertEqual(counts.get(prior), 1, "the previous result was reopened after hashing")


class DisputedFindings(Base):
    """A pinned dispute is resolved only by the raising lane, never by a later round alone.

    R1 records one astra finding.  R2 is where the dispute appears; the carried
    form below goes through an incomplete R2 and asks whether R3 can accept
    without astra.  A repaired finding may instead be closed by a fix line.
    """

    DISPUTE = "## Закрытие замечаний\n\n- astra#1: оспорено → contract: owner decision\n"

    def setUp(self) -> None:
        super().setUp()
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(self.freeze("--paths", "f.md").returncode, 0)
        self.pin(1)
        write_json(self.task / "review-r1" / "astra.json", {
            "status": "needs_changes", "findings": [{"location": "a.py:1", "problem": "one"}],
            "evidence": ["a.py:1"], "residual_risks": []})
        recorded = run("record", "--task-dir", str(self.task), "--round", "1", "--status", "needs_changes",
                       "--lane", "astra:needs_changes:astra.json")
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual(self.freeze("--paths", "f.md", round_=2).returncode, 0)

    def pin_round(self, number: int, body: str) -> subprocess.CompletedProcess:
        packet = self.task / f"review-r{number}" / "packet.md"
        packet.write_text(body)
        return run("packet", "--task-dir", str(self.task), "--round", str(number), "--file", str(packet))

    def record_round(self, number: int, status: str, *lanes: str, extra: tuple[str, ...] = ()):
        args = ["record", "--task-dir", str(self.task), "--round", str(number), "--status", status, *extra]
        for lane in lanes:
            args += ["--lane", lane]
        return run(*args)

    def accepted_result(self, name: str, round_: int = 2) -> str:
        (self.task / f"review-r{round_}" / name).write_text(json.dumps(OK_RESULT))
        return name

    def basis(self, round_: int = 2) -> str:
        (self.task / f"review-r{round_}" / "astra-basis.txt").write_text(
            "subagent spawn failed: model not in catalog\n")
        return "astra-basis.txt"

    def record_incomplete_round_two(self) -> None:
        self.assertEqual(self.pin_round(2, self.DISPUTE).returncode, 0)
        result = self.record_round(2, "incomplete", "astra:incomplete", "sol:incomplete")
        self.assertEqual(result.returncode, 0, result.stderr)

    def start_round_three(self, closure: str | None) -> subprocess.CompletedProcess:
        # Change the reviewed file so a later repair is plausible, then open round 3;
        # it is below the automatic limit, so no owner basis is needed.
        (self.target / "f.md").write_text("x\nfixed\n")
        frozen = self.freeze("--paths", "f.md", round_=3)
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        return self.pin_round(3, "packet 3\n" + (closure or ""))

    def test_a_disputed_finding_allows_acceptance_only_from_the_raising_lane(self) -> None:
        astra, sol = self.accepted_result("astra.json"), self.accepted_result("sol.json")
        self.assertEqual(self.pin_round(2, self.DISPUTE).returncode, 0)
        result = self.record_round(2, "accepted", f"astra:accepted:{astra}", f"sol:accepted:{sol}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_disputed_finding_blocks_acceptance_when_its_lane_is_unavailable(self) -> None:
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.assertEqual(self.pin_round(2, self.DISPUTE).returncode, 0)
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.task / "review-r2" / "group-result.json").exists())

    def test_a_disputed_finding_blocks_acceptance_when_its_lane_is_skipped(self) -> None:
        sol = self.accepted_result("sol.json")
        self.assertEqual(self.pin_round(2, self.DISPUTE).returncode, 0)
        self.assertEqual(self.record_round(2, "accepted", f"sol:accepted:{sol}").returncode, 2)
        self.assertFalse((self.task / "review-r2" / "group-result.json").exists())

    def test_a_repair_line_still_allows_the_other_lane_alone(self) -> None:
        sol, basis = self.accepted_result("sol.json"), self.basis()
        repair = "## Закрытие замечаний\n\n- astra#1: fixed → a.py:1 now handled\n"
        self.assertEqual(self.pin_round(2, repair).returncode, 0)
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_dispute_does_not_vanish_through_an_incomplete_round(self) -> None:
        self.record_incomplete_round_two()
        self.start_round_three(None)
        sol, basis = self.accepted_result("sol.json", 3), self.basis(3)
        result = self.record_round(3, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2, "an unresolved dispute was accepted after an incomplete round")
        self.assertFalse((self.task / "review-r3" / "group-result.json").exists())

    def test_the_raising_lane_can_withdraw_a_carried_dispute(self) -> None:
        self.record_incomplete_round_two()
        self.assertEqual(self.start_round_three(self.DISPUTE).returncode, 0)
        astra, sol = self.accepted_result("astra.json", 3), self.accepted_result("sol.json", 3)
        result = self.record_round(3, "accepted", f"astra:accepted:{astra}", f"sol:accepted:{sol}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_carried_dispute_uses_the_locked_result_hash(self) -> None:
        self.record_incomplete_round_two()
        (self.task / "review-r1" / "astra.json").write_text(json.dumps({
            "status": "needs_changes", "findings": [{"location": "a.py:1", "problem": "rewritten"}],
            "evidence": [], "residual_risks": []}))
        self.start_round_three(None)
        astra, sol = self.accepted_result("astra.json", 3), self.accepted_result("sol.json", 3)
        result = self.record_round(3, "accepted", f"astra:accepted:{astra}", f"sol:accepted:{sol}")
        self.assertEqual(result.returncode, 2)
        self.assertIn("does not match the hash", result.stderr)

    def test_a_later_repair_closes_a_carried_dispute(self) -> None:
        self.record_incomplete_round_two()
        repair = "## Закрытие замечаний\n\n- astra#1: fixed → a.py:1 now handled\n"
        self.assertEqual(self.start_round_three(repair).returncode, 0)
        sol, basis = self.accepted_result("sol.json", 3), self.basis(3)
        result = self.record_round(3, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def pin_raw(self, body: str, *, name: str = "packet.md") -> None:
        """A hand-pinned packet.json, as the CLI would write it, to probe record alone."""
        folder = self.task / "review-r2"
        path = folder / name
        path.write_text(body)
        revision = json.loads((folder / "revision.json").read_text())["revision_sha256"]
        write_json(folder / "packet.json", {"schema_version": 1, "round": 2, "file": str(path.resolve()),
                                             "packet_sha256": sha(path.read_bytes()), "revision_sha256": revision,
                                             "pinned_at": "2026-11-18T10:00:00.000Z"})

    def test_ambiguous_dispute_rows_are_refused_at_pinning(self) -> None:
        # The reviewer's counterexamples: packet must not pin a row that record
        # cannot read as one disposition.
        variants = {
            "arrow after id": "- astra#1 → оспорено → contract\n",
            "dash": "- astra#1 - оспорено → contract\n",
            "wrapped": "- astra#1: оспорено\n  → contract\n",
            "table row": "| astra#1 | оспорено → contract |\n",
            "subheading": "### astra#1: оспорено → contract\n",
        }
        for name, row in variants.items():
            with self.subTest(case=name):
                refused = self.pin_round(2, "## Закрытие замечаний\n\n" + row)
                pinned = self.task / "review-r2" / "packet.json"
                pinned_before = pinned.exists()
                if pinned_before:
                    pinned.unlink()
                self.assertEqual(refused.returncode, 2, f"{name}: {refused.stderr}")
                self.assertFalse(pinned_before, f"{name}: an ambiguous disposition was pinned")

    def test_a_bold_id_dispute_reads_like_the_plain_form(self) -> None:
        # Bold/emphasized IDs and the dispute word are unambiguous formatting:
        # one parser must treat them as the same dispute on packet and record.
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.assertEqual(self.pin_round(2, "## Закрытие замечаний\n\n- **astra#1**: оспорено → contract\n").returncode, 0)
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2, "a bold-id dispute must still require the raising lane")

    def test_a_bold_word_dispute_reads_like_the_plain_form(self) -> None:
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.assertEqual(self.pin_round(2, "## Закрытие замечаний\n\n- astra#1: **оспорено** → contract\n").returncode, 0)
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2, "an emphasized dispute must still require the raising lane")

    def test_a_repair_quoting_the_dispute_word_still_closes_its_finding(self) -> None:
        # Requirements: after the ID a repair reads violated → fixed → where else
        # checked → evidence. Quoting the word inside the evidence field is a
        # quotation, not the decision label, so the repair must be accepted.
        repair = ("## Закрытие замечаний\n\n- astra#1: маркер спора не распознавался → исправлен разбор → "
                  "проверен record → тест на строку `оспорено` прошёл\n")
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.assertEqual(self.pin_round(2, repair).returncode, 0, "a quoted repair must pin")
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_dispute_whose_evidence_quotes_the_word_is_still_a_dispute(self) -> None:
        # The decision label stays at the head of the row: a quotation later in
        # the evidence does not turn a real dispute into a repair.
        dispute = ("## Закрытие замечаний\n\n- astra#1: оспорено → владелец сослался на формулировку "
                   "`оспорено` в отчёте\n")
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.assertEqual(self.pin_round(2, dispute).returncode, 0)
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2, "a dispute must not be opened for acceptance by a quotation")
        self.assertFalse((self.task / "review-r2" / "group-result.json").exists())

    def test_a_displaced_dispute_label_is_still_refused(self) -> None:
        # A label moved off the disposition line is ambiguous and must keep failing
        # closed, not become a repair by default.
        moved = "## Закрытие замечаний\n\n- astra#1: fixed → a.py:1 now handled\n- оспорено\n"
        self.assertEqual(self.pin_round(2, moved).returncode, 2)

    def test_a_raw_ambiguous_dispute_cannot_be_recorded(self) -> None:
        # Even a hand-written packet.json must not turn an unparsed row into a
        # non-dispute, so the raising lane is still required.
        sol, basis = self.accepted_result("sol.json"), self.basis()
        self.pin_raw("## Закрытие замечаний\n\n- astra#1 → оспорено → contract\n")
        result = self.record_round(2, "accepted", f"sol:accepted:{sol}", "astra:incomplete",
                                   extra=("--unavailable", f"astra:{basis}"))
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.task / "review-r2" / "group-result.json").exists())

    def test_a_dispute_closure_still_needs_the_previous_result_hash(self) -> None:
        (self.task / "review-r1" / "astra.json").write_text(json.dumps({
            "status": "needs_changes", "findings": [{"location": "a.py:1", "problem": "rewritten"}],
            "evidence": [], "residual_risks": []}))
        refused = self.pin_round(2, self.DISPUTE)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("does not match the hash", refused.stderr)


class StatsDedupe(unittest.TestCase):
    def stats_card(self, root: Path, name: str, rounds: int, owner: int | None = None) -> Path:
        card = root / name
        card.mkdir(parents=True)
        (card / "task.md").write_text("# card\n")
        for number in range(1, rounds + 1):
            folder = card / f"review-r{number}"
            folder.mkdir()
            write_json(folder / "revision.json", {"round": number, "frozen_at": "2026-11-18T10:00:00+00:00",
                                                  **({"owner_continue": "owner: go"} if number == owner else {})})
            write_json(folder / "packet.json", {"pinned_at": "2026-11-18T10:05:00+00:00"})
            write_json(folder / "group-result.json", {"status": "accepted",
                                                      "recorded_at": "2026-11-18T10:10:00+00:00"})
        return card

    def stats_report(self, root: Path) -> dict:
        result = run("stats", "--root", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_one_run_and_rounds_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            card = self.stats_card(root, "20261118-fixture", 5, owner=5)
            meta = runner_meta("2" * 64, "3" * 64, invocation_id="run-1", duration_seconds=90.0)
            for number in (1, 2, 3, 4, 5):
                write_json(card / f"review-r{number}" / "claude.json.meta.json", meta)
            before = tree_state(card)
            report = self.stats_report(root)
            self.assertEqual(report["opus_runs"]["total"], 1, "a copied receipt counted twice")
            self.assertEqual(report["rounds"]["per_task"], {"5": 1})
            self.assertEqual(report["rounds"]["over_limit_with_owner_basis"], 1)
            self.assertEqual(tree_state(card), before)

    def test_five_rounds_are_counted_as_over_the_automatic_limit(self) -> None:
        # The limit is four automatic rounds; the fifth needs and carries the
        # owner basis, and only then counts as an explained over-limit task.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.stats_card(root, "20261118-five", 5, owner=5)
            report = self.stats_report(root)
            self.assertEqual(report["rounds"]["over_limit_tasks"], 1)
            self.assertEqual(report["rounds"]["over_limit_with_owner_basis"], 1)

    def test_four_rounds_are_not_over_the_automatic_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.stats_card(root, "20261118-four", 4)
            report = self.stats_report(root)
            self.assertEqual(report["rounds"]["per_task"], {"4": 1})
            self.assertEqual(report["rounds"]["over_limit_tasks"], 0)
            self.assertEqual(report["rounds"]["over_limit_with_owner_basis"], 0)

    def test_a_five_round_card_without_owner_basis_is_over_the_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.stats_card(root, "20261118-nobasis", 5)
            report = self.stats_report(root)
            self.assertEqual(report["rounds"]["over_limit_tasks"], 1)
            self.assertEqual(report["rounds"]["over_limit_with_owner_basis"], 0)


KINDS = {"repair", "retry_unavailable", "scope_or_unknown", "unknown"}
CLOSURE = "## Закрытие замечаний\n\n- astra#1: fixed\n"


def values_for_key(node: object, key: str):
    """Every value stored under ``key`` anywhere in the flow card object."""
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key:
                yield value
            else:
                yield from values_for_key(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from values_for_key(value, key)


class StatsFlow(unittest.TestCase):
    """`stats --flow`: time to first acceptance, what the extra rounds were, and prepass tail.

    Expectations come from the task requirement and the handoff timing rule, not
    from the script: the reliable start of the original task is its card-linked
    local metrics request, never the first freeze; a transition exists only
    between adjacent numbered receipts; a repair is needs_changes plus a
    closed-finding link, a retry is the same revision plus proven unavailability;
    prepass tail is the screening run after checks, not the dispatch delay; and a
    prepass tail needs the full checks/prepass/canonical triple on the pinned
    packet.
    """

    BASE = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
    A, B, C = "a" * 64, "b" * 64, "c" * 64
    UNAVAILABLE_META = {"status": "nonzero_exit", "exit_code": 1, "output_published": False,
                        "model_requested": "claude-opus-5-5", "effort_requested": "medium",
                        "failure_category": "rate_limit", "invocation_id": "inv-flow",
                        "thread_id": THREAD, "packet_sha256": B,
                        "process_started_at": None, "process_ended_at": None, "process_elapsed_ms": None}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / "task-storage"
        self.root.mkdir()
        self.card = self.root / "20261118-flowfixture"
        self.card.mkdir()
        (self.card / "task.md").write_text("# flow fixture\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def stamp(self, seconds: int) -> str:
        return (self.BASE + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def add_round(self, number: int, status: str | None = None, *, recorded_at: int | None = 0,
                  revision: str = A, packet: str | None = None, frozen_at: int = 0,
                  packet_md: str | None = None, lanes: list[dict] | None = None) -> Path:
        folder = self.card / f"review-r{number}"
        folder.mkdir()
        if packet is None:
            packet = sha(packet_md.encode()) if packet_md is not None else self.B
        write_json(folder / "revision.json", {"round": number, "revision_sha256": revision,
                                              "frozen_at": self.stamp(frozen_at)})
        write_json(folder / "packet.json", {"schema_version": 1, "round": number,
                                            "file": str((folder / "packet.md").resolve()),
                                            "packet_sha256": packet, "revision_sha256": revision,
                                            "pinned_at": self.stamp(frozen_at)})
        if status is not None:
            receipt = {"schema_version": 1, "kind": "pi-review-group", "thread_id": THREAD,
                       "group_id": f"r{number}", "revision_sha256": revision, "round": number,
                       "status": status, "packet_sha256": packet, "lanes": lanes or []}
            if recorded_at is not None:
                receipt["recorded_at"] = self.stamp(recorded_at)
            write_json(folder / "group-result.json", receipt)
        if packet_md is not None:
            (folder / "packet.md").write_text(packet_md)
        return folder

    ACCEPTED_RESULT = {"status": "accepted", "findings": [], "evidence": ["checked the packet"],
                       "residual_risks": []}

    def accepted_round(self, number: int, *, recorded_at: int, revision: str | None = None,
                       packet: str | None = None, packet_md: str | None = None,
                       frozen_at: int = 0, lane_id: str = "astra",
                       runner_meta_data: dict | None = None) -> Path:
        # An acceptance is confirmed by a real accepted lane of the same packet:
        # its result file sits beside the receipt and hashes into it. Only the
        # external lane carries the runner metadata, as build_lane requires.
        packet = packet or (sha(packet_md.encode()) if packet_md is not None else self.B)
        data = json.dumps(self.ACCEPTED_RESULT).encode()
        lane = {"id": lane_id, "status": "accepted", "result_file": "astra.json",
                "result_sha256": sha(data), "packet_sha256": packet}
        meta_data = None
        if runner_meta_data is not None:
            meta_data = json.dumps(runner_meta(packet, sha(data), **runner_meta_data)).encode()
            lane["metadata_file"], lane["metadata_sha256"] = "opus.json.meta.json", sha(meta_data)
        folder = self.add_round(number, "accepted", recorded_at=recorded_at, revision=revision or self.A,
                                packet=packet, frozen_at=frozen_at, packet_md=packet_md, lanes=[lane])
        (folder / "astra.json").write_bytes(data)
        if meta_data is not None:
            (folder / "opus.json.meta.json").write_bytes(meta_data)
        return folder

    def add_metrics(self, created_at: int = 0, turns: list[tuple[int, int | None]] | None = None) -> None:
        rows = []
        for index, (started, ended) in enumerate(turns or [], start=1):
            row = {"root_turn_id": f"pi_flow:t{index}", "started_at": self.stamp(started), "status": "completed"}
            if index == 1:
                row["scope_turn_id"] = "scope1"
            if ended is not None:
                row["ended_at"] = self.stamp(ended)
            rows.append(row)
        write_json(self.card / "metrics.json", {
            "schema_version": 2,
            "summary": {"thread_id": THREAD, "created_at": self.stamp(created_at)},
            "requests": [{"request_id": "creq_flow1", "kind": "thread-start",
                           "root_turn_ids": [rows[0]["root_turn_id"]] if rows else [],
                           "scoped_turn_ids": ["scope1"],
                           "task_locator_id": "task_flow0001", "status": "accepted",
                           "requested_seq": 1, "accepted_seq": 1,
                           "started_at": self.stamp(created_at), "ended_at": self.stamp(created_at + 30)}],
            "turns": rows,
            "projector_state": {
                "session": {"thread_id": THREAD, "task_locators": [
                    {"task_locator_id": "task_flow0001", "task_file": f"{self.card.name}/task.md"}]},
                "snapshot": {"generated_at": self.stamp(86400),
                             "collection_window_start": self.stamp(-86400),
                             "history_complete": True, "history_left_truncated": False,
                             "task_locator_scopes": [{"task_locator_id": "task_flow0001",
                                                      "scope_turn_id": "scope1"}]},
            },
        })

    def flow(self) -> dict:
        result = run("stats", "--root", str(self.root), "--flow")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertIn("flow", report)
        return report

    def card_flow(self) -> dict:
        cards = self.flow()["flow"]["cards"]
        names = [card.get("card", card.get("name")) for card in cards]
        self.assertEqual(names, [self.card.name])
        return cards[0]

    # ---------------------------------------------------------------- report

    def test_without_the_flag_the_report_is_unchanged_and_the_flag_only_adds_flow(self) -> None:
        self.add_metrics(turns=[(0, 30)])
        self.add_round(1, "accepted", recorded_at=600)
        plain = json.loads(run("stats", "--root", str(self.root)).stdout)
        self.assertNotIn("flow", plain)
        with_flow = self.flow()
        self.assertEqual({k: v for k, v in with_flow.items() if k != "flow"}, plain)

    def test_flow_reading_the_cards_does_not_change_them(self) -> None:
        self.add_metrics(turns=[(0, 60)])
        self.add_round(1, "accepted", recorded_at=600, packet_md=CLOSURE)
        before = tree_state(self.root)
        self.card_flow()
        self.assertEqual(tree_state(self.root), before)

    # ------------------------------------------------------- first acceptance

    def test_first_acceptance_starts_at_the_reliable_task_start_not_the_freeze(self) -> None:
        # The card starts at 10:00, round 1 is frozen only at 10:05 and the first
        # acceptance is recorded at 10:20: the metric is 20 minutes, not 15.
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.add_round(1, "needs_changes", recorded_at=600, frozen_at=300)
        self.accepted_round(2, recorded_at=1200, revision=self.B, frozen_at=900, packet_md=CLOSURE)
        self.assertAlmostEqual(self.card_flow()["first_accept_seconds"], 1200, delta=1)

    def test_first_acceptance_is_null_without_a_reliable_start(self) -> None:
        # Frozen rounds exist, so a freeze fallback would invent a number here.
        self.accepted_round(1, recorded_at=1200, frozen_at=300)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_first_acceptance_is_the_first_acceptance_not_the_last(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.accepted_round(1, recorded_at=600)
        self.accepted_round(2, recorded_at=1800, revision=self.B)
        self.assertAlmostEqual(self.card_flow()["first_accept_seconds"], 600, delta=1)

    def test_the_same_receipt_confirms_only_with_a_real_accepted_lane(self) -> None:
        # One receipt, one gap: the accepted lane yields 600 seconds, and the same
        # receipt with an empty lane list yields null.
        self.add_metrics(created_at=0, turns=[(0, 30)])
        folder = self.accepted_round(1, recorded_at=600)
        self.assertAlmostEqual(self.card_flow()["first_accept_seconds"], 600, delta=1)
        receipt_path = folder / "group-result.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["lanes"] = []
        write_json(receipt_path, receipt)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_the_same_receipt_needs_runner_metadata_only_for_the_external_lane(self) -> None:
        # build_lane accepts a native lane without runner metadata and refuses that
        # for the external Claude lane, so the same receipt must differ only there.
        self.add_metrics(created_at=0, turns=[(0, 30)])
        folder = self.accepted_round(1, recorded_at=600, lane_id="astra")
        self.assertAlmostEqual(self.card_flow()["first_accept_seconds"], 600, delta=1)
        receipt_path = folder / "group-result.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["lanes"][0]["id"] = "opus"
        write_json(receipt_path, receipt)
        self.assertIsNone(self.card_flow()["first_accept_seconds"],
                          "an external lane without runner metadata confirmed the acceptance")

    def test_an_external_lane_with_valid_runner_metadata_confirms_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.accepted_round(1, recorded_at=600, lane_id="opus", runner_meta_data={})
        self.assertAlmostEqual(self.card_flow()["first_accept_seconds"], 600, delta=1)

    def test_a_native_lane_with_runner_metadata_cannot_confirm_the_first_acceptance(self) -> None:
        # build_lane refuses runner metadata on a native lane, so a receipt carrying
        # it does not describe a lane that could have accepted this packet.
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.accepted_round(1, recorded_at=600, lane_id="astra", runner_meta_data={})
        self.assertIsNone(self.card_flow()["first_accept_seconds"],
                          "a native lane with runner metadata confirmed the acceptance")

    def test_an_accepted_receipt_without_lanes_cannot_confirm_the_first_acceptance(self) -> None:
        # The BB reader rejects both an empty list and a missing field, so neither
        # may produce a number here.
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.add_round(1, "accepted", recorded_at=600, lanes=[])
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_an_accepted_receipt_without_the_lanes_field_cannot_confirm_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        folder = self.add_round(1, "accepted", recorded_at=600, lanes=[])
        receipt_path = folder / "group-result.json"
        receipt = json.loads(receipt_path.read_text())
        receipt.pop("lanes")
        write_json(receipt_path, receipt)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_an_accepted_lane_of_another_packet_cannot_confirm_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        data = json.dumps(self.ACCEPTED_RESULT).encode()
        folder = self.add_round(1, "accepted", recorded_at=600,
                                lanes=[{"id": "astra", "status": "accepted", "result_file": "astra.json",
                                        "result_sha256": sha(data), "packet_sha256": self.C}])
        (folder / "astra.json").write_bytes(data)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_a_lane_that_is_not_accepted_cannot_confirm_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.add_round(1, "accepted", recorded_at=600,
                       lanes=[{"id": "astra", "status": "needs_changes", "packet_sha256": self.B}])
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    # ----------------------------------------------------------- transitions

    def test_only_adjacent_numbered_receipts_make_a_transition(self) -> None:
        self.add_round(1, "needs_changes", recorded_at=60)
        self.add_round(3, "accepted", recorded_at=600, revision=self.B, packet_md=CLOSURE)
        self.assertEqual(self.card_flow()["transitions"], [])

    def test_elapsed_seconds_span_the_two_receipts(self) -> None:
        self.add_round(1, "needs_changes", recorded_at=30)
        self.add_round(2, "accepted", recorded_at=630, revision=self.B, packet_md=CLOSURE)
        transitions = self.card_flow()["transitions"]
        self.assertEqual(len(transitions), 1)
        self.assertAlmostEqual(transitions[0]["elapsed_seconds"], 600, delta=1)

    def test_a_missing_receipt_time_makes_the_elapsed_unknown(self) -> None:
        self.add_round(1, "needs_changes", recorded_at=30)
        self.add_round(2, "accepted", recorded_at=None, revision=self.B, packet_md=CLOSURE)
        transitions = self.card_flow()["transitions"]
        self.assertEqual(len(transitions), 1)
        self.assertIsNone(transitions[0]["elapsed_seconds"])

    def test_needs_changes_with_a_closed_finding_link_is_a_repair(self) -> None:
        finding = {"status": "needs_changes",
                   "findings": [{"location": "a.py:1", "problem": "x"}],
                   "evidence": ["a.py:1"], "residual_risks": []}
        data = json.dumps(finding).encode()
        packet = sha(CLOSURE.encode())
        folder = self.add_round(1, "needs_changes", recorded_at=30, packet=packet,
                                lanes=[{"id": "astra", "status": "needs_changes", "result_file": "astra.json",
                                        "result_sha256": sha(data), "packet_sha256": packet}])
        (folder / "astra.json").write_bytes(data)
        self.add_round(2, "accepted", recorded_at=600, revision=self.B, packet_md=CLOSURE)
        transition = self.card_flow()["transitions"][0]
        self.assertIn(transition["kind"], KINDS)
        self.assertEqual(transition["kind"], "repair")

    def test_the_next_number_without_a_finding_link_is_not_a_repair(self) -> None:
        self.add_round(1, "needs_changes", recorded_at=30)
        self.add_round(2, "accepted", recorded_at=600, revision=self.B,
                       packet_md="## Gaps\n\n- none\n")
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_nothing_after_an_acceptance_is_a_repair(self) -> None:
        self.add_round(1, "accepted", recorded_at=30)
        self.add_round(2, "needs_changes", recorded_at=600, revision=self.B, packet_md=CLOSURE)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def unavailable_round(self, number: int, revision: str) -> Path:
        data = json.dumps(self.UNAVAILABLE_META).encode()
        packet = self.B
        folder = self.add_round(number, "incomplete", recorded_at=30, revision=revision, packet=packet,
                                lanes=[{"id": "opus", "status": "incomplete", "metadata_file": "opus.meta.json",
                                        "metadata_sha256": sha(data), "packet_sha256": packet}])
        (folder / "opus.meta.json").write_bytes(data)
        return folder

    def test_same_revision_with_proven_unavailability_is_a_retry(self) -> None:
        self.unavailable_round(1, self.A)
        self.add_round(2, "accepted", recorded_at=600, revision=self.A)
        self.assertEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def test_same_revision_without_proven_unavailability_is_not_a_retry(self) -> None:
        self.add_round(1, "incomplete", recorded_at=30, revision=self.A)
        self.add_round(2, "accepted", recorded_at=600, revision=self.A)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def test_unavailability_on_a_new_revision_is_not_a_retry(self) -> None:
        self.unavailable_round(1, self.A)
        self.add_round(2, "accepted", recorded_at=600, revision=self.B)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def finding_round(self, number: int, *, at: int, revision: str,
                      packet_md: str | None = None, findings: int = 1) -> Path:
        finding = {"status": "needs_changes",
                   "findings": [{"location": f"a.py:{i}", "problem": "x"} for i in range(1, findings + 1)],
                   "evidence": ["a.py:1"], "residual_risks": []}
        data = json.dumps(finding).encode()
        packet = sha(packet_md.encode()) if packet_md is not None else self.B
        folder = self.add_round(number, "needs_changes", recorded_at=at, revision=revision, packet=packet,
                                packet_md=packet_md,
                                lanes=[{"id": "astra", "status": "needs_changes", "result_file": "astra.json",
                                        "result_sha256": sha(data), "packet_sha256": packet}])
        (folder / "astra.json").write_bytes(data)
        return folder

    def pin_packet_file(self, number: int, name: str, body: str, *, revision: str,
                        digest: str | None = None) -> str:
        """Pin a packet under an arbitrary name inside the round directory."""
        folder = self.card / f"review-r{number}"
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_text(body)
        digest = digest or sha(body.encode())
        write_json(folder / "packet.json", {"schema_version": 1, "round": number, "file": str(path.resolve()),
                                             "packet_sha256": digest, "revision_sha256": revision,
                                             "pinned_at": self.stamp(0)})
        return digest

    def add_receipt(self, number: int, revision: str, packet: str, recorded_at: int) -> Path:
        folder = self.card / f"review-r{number}"
        folder.mkdir(exist_ok=True)
        write_json(folder / "revision.json", {"round": number, "revision_sha256": revision,
                                              "frozen_at": self.stamp(0)})
        write_json(folder / "group-result.json", {
            "schema_version": 1, "kind": "pi-review-group", "thread_id": THREAD, "group_id": f"r{number}",
            "revision_sha256": revision, "round": number, "status": "accepted", "packet_sha256": packet,
            "recorded_at": self.stamp(recorded_at), "lanes": []})
        return folder

    def test_grouped_ids_share_one_repair_disposition(self) -> None:
        # A single row may close several findings of the same lane: keep the
        # grouped-ID form that older packets used.
        self.finding_round(1, at=30, revision=self.A, findings=2)
        grouped = "## Закрытие замечаний\n\n- astra#1, astra#2: fixed → a.py\n"
        self.add_round(2, "accepted", recorded_at=300, revision=self.B, packet_md=grouped)
        self.assertEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_an_ambiguous_dispute_is_not_a_repair(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        ambiguous = "## Закрытие замечаний\n\n- astra#1 → оспорено → contract\n"
        self.add_round(2, "accepted", recorded_at=300, revision=self.A, packet_md=ambiguous)
        self.assertIn(self.card_flow()["transitions"][0]["kind"], {"scope_or_unknown", "unknown"})

    def test_an_ambiguous_repair_is_not_a_repair(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        ambiguous = "## Закрытие замечаний\n\n- astra#1 → fixed → a.py:1\n"
        self.add_round(2, "accepted", recorded_at=300, revision=self.B, packet_md=ambiguous)
        self.assertIn(self.card_flow()["transitions"][0]["kind"], {"scope_or_unknown", "unknown"})

    def test_a_repair_quoting_the_dispute_word_is_still_a_repair(self) -> None:
        # The evidence field may quote the word; the row is still one repair of
        # the finding, so the extra round is a repair rather than an unknown change.
        self.finding_round(1, at=30, revision=self.A)
        quoted = ("## Закрытие замечаний\n\n- astra#1: маркер спора не распознавался → исправлен разбор → "
                  "проверен record → тест на строку `оспорено` прошёл\n")
        self.add_round(2, "accepted", recorded_at=300, revision=self.B, packet_md=quoted)
        self.assertEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_a_repair_uses_the_pinned_packet_name(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        digest = self.pin_packet_file(2, "delta.md", CLOSURE, revision=self.B)
        self.add_receipt(2, self.B, digest, 600)
        self.assertEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_a_changed_pinned_packet_file_is_not_a_repair(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        digest = self.pin_packet_file(2, "delta.md", CLOSURE, revision=self.B)
        (self.card / "review-r2" / "delta.md").write_text("## Закрытие замечаний\n\n- astra#1: fixed → changed\n")
        self.add_receipt(2, self.B, digest, 600)
        self.assertIn(self.card_flow()["transitions"][0]["kind"], {"scope_or_unknown", "unknown"})

    def test_a_receipt_without_identity_cannot_prove_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        folder = self.card / "review-r1"
        folder.mkdir()
        write_json(folder / "revision.json", {"round": 1, "revision_sha256": self.A, "frozen_at": self.stamp(0)})
        write_json(folder / "packet.json", {"packet_sha256": self.B, "pinned_at": self.stamp(0)})
        write_json(folder / "group-result.json", {"status": "accepted", "thread_id": THREAD,
                                                   "recorded_at": self.stamp(300)})
        self.accepted_round(2, recorded_at=600, revision=self.B)
        card = self.card_flow()
        self.assertIsNone(card["first_accept_seconds"])
        self.assertTrue(all(item["elapsed_seconds"] is None for item in card["transitions"]))

    def test_elapsed_seconds_require_one_common_thread(self) -> None:
        self.add_round(1, "needs_changes", recorded_at=30)
        folder = self.add_round(2, "accepted", recorded_at=600, revision=self.B)
        receipt_path = folder / "group-result.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["thread_id"] = "thr_other"
        write_json(receipt_path, receipt)
        self.assertIsNone(self.card_flow()["transitions"][0]["elapsed_seconds"])
        receipt["thread_id"] = THREAD
        write_json(receipt_path, receipt)
        self.assertAlmostEqual(self.card_flow()["transitions"][0]["elapsed_seconds"], 570, delta=1)

    def native_basis_round(self, number: int, revision: str, *, digest: str | None = None) -> Path:
        basis = b"subagent spawn failed: model not in catalog\n"
        folder = self.add_round(number, "incomplete", recorded_at=30, revision=revision, packet=self.B,
                                lanes=[{"id": "astra", "status": "incomplete",
                                        "unavailable_basis": {"file": "astra-basis.txt",
                                                              "sha256": digest or sha(basis)},
                                        "packet_sha256": self.B}])
        (folder / "astra-basis.txt").write_bytes(basis)
        return folder

    def test_a_repair_after_an_earlier_acceptance_is_still_a_repair(self) -> None:
        # R1 accepted, R2 raises a finding, R3 repairs it: the earlier acceptance
        # must not turn the R2→R3 repair into an unrelated change.
        self.add_round(1, "accepted", recorded_at=30)
        self.finding_round(2, at=300, revision=self.B)
        self.add_round(3, "accepted", recorded_at=600, revision=self.C, packet_md=CLOSURE)
        transitions = self.card_flow()["transitions"]
        self.assertEqual(len(transitions), 2)
        self.assertEqual(transitions[1]["kind"], "repair")

    def test_a_pure_dispute_on_the_same_revision_is_not_a_repair(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        dispute = "## Закрытие замечаний\n\n- astra#1: оспорено → contract: owner decision\n"
        self.add_round(2, "accepted", recorded_at=300, revision=self.A, packet_md=dispute)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_a_pure_dispute_on_a_new_revision_is_not_a_repair(self) -> None:
        self.finding_round(1, at=30, revision=self.A)
        dispute = "## Закрытие замечаний\n\n- astra#1: оспорено → contract: owner decision\n"
        self.add_round(2, "accepted", recorded_at=300, revision=self.B, packet_md=dispute)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "repair")

    def test_same_revision_with_a_linked_native_basis_is_a_retry(self) -> None:
        self.native_basis_round(1, self.A)
        self.add_round(2, "accepted", recorded_at=600, revision=self.A)
        self.assertEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def test_a_native_basis_with_a_wrong_hash_is_not_a_retry(self) -> None:
        self.native_basis_round(1, self.A, digest="d" * 64)
        self.add_round(2, "accepted", recorded_at=600, revision=self.A)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def test_an_old_native_incomplete_receipt_stays_unknown(self) -> None:
        self.add_round(1, "incomplete", recorded_at=30, revision=self.A,
                       lanes=[{"id": "astra", "status": "incomplete", "packet_sha256": self.B}])
        self.add_round(2, "accepted", recorded_at=600, revision=self.A)
        self.assertNotEqual(self.card_flow()["transitions"][0]["kind"], "retry_unavailable")

    def test_a_missing_early_receipt_prevents_proving_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        self.add_round(1, None, recorded_at=30)
        self.accepted_round(2, recorded_at=600, revision=self.B)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    def test_an_unreadable_early_receipt_prevents_proving_the_first_acceptance(self) -> None:
        self.add_metrics(created_at=0, turns=[(0, 30)])
        folder = self.add_round(1, None, recorded_at=30)
        (folder / "group-result.json").write_text("{not json")
        self.accepted_round(2, recorded_at=600, revision=self.B)
        self.assertIsNone(self.card_flow()["first_accept_seconds"])

    # -------------------------------------------------------- turn intervals

    def test_between_turns_is_the_union_of_the_gaps_without_overlaps(self) -> None:
        # 10:00:30-10:04:00, 10:06:00-10:10:00 and an overlapping 10:08:00-10:10:30,
        # then 10:16:00-10:20:30: the gaps are 120 s + 330 s, counted once each.
        self.add_metrics(turns=[(30, 240), (360, 600), (480, 630), (960, 1230)])
        self.add_round(1, "accepted", recorded_at=30)
        self.add_round(2, "accepted", recorded_at=1230, revision=self.B)
        transition = self.card_flow()["transitions"][0]
        self.assertAlmostEqual(transition["between_turns_seconds"], 450, delta=1)

    def test_between_turns_is_null_without_complete_turn_times(self) -> None:
        self.add_metrics(turns=[(60, 120), (180, None)])
        self.add_round(1, "accepted", recorded_at=30)
        self.add_round(2, "accepted", recorded_at=600, revision=self.B)
        self.assertIsNone(self.card_flow()["transitions"][0]["between_turns_seconds"])

    # ---------------------------------------------------------- prepass tail

    def test_prepass_tail_comes_from_the_matching_flow_timing_file(self) -> None:
        folder = self.add_round(1, "accepted", recorded_at=1300, frozen_at=60, packet=self.C)
        write_json(folder / "flow-timing.json", {"checks_finished_at": self.stamp(300),
                                                  "prepass_finished_at": self.stamp(600),
                                                  "canonical_started_at": self.stamp(780),
                                                  "packet_sha256": self.C})
        tails = [value for value in values_for_key(self.card_flow(), "prepass_tail_seconds")
                 if value is not None]
        self.assertEqual(tails, [300])

    def test_a_prepass_that_ended_before_the_checks_has_a_zero_tail(self) -> None:
        # Only the three observed marks count: a screening that ended before the
        # checks contributes nothing, and no overlap percentage is invented.
        folder = self.add_round(1, "accepted", recorded_at=1300, frozen_at=60, packet=self.C)
        write_json(folder / "flow-timing.json", {"checks_finished_at": self.stamp(600),
                                                  "prepass_finished_at": self.stamp(300),
                                                  "canonical_started_at": self.stamp(900),
                                                  "packet_sha256": self.C})
        card = self.card_flow()
        tails = [value for value in values_for_key(card, "prepass_tail_seconds") if value is not None]
        self.assertEqual(tails, [0])
        invented = json.dumps(card).lower()
        for word in ("overlap", "percent", "share"):
            self.assertNotIn(word, invented)

    def test_prepass_tail_is_unknown_without_the_full_triple(self) -> None:
        cases = {
            "no file": None,
            "missing canonical start": {"checks_finished_at": self.stamp(300),
                                        "prepass_finished_at": self.stamp(600), "packet_sha256": self.C},
            "hash of another packet": {"checks_finished_at": self.stamp(300),
                                       "prepass_finished_at": self.stamp(600),
                                       "canonical_started_at": self.stamp(780), "packet_sha256": self.B},
            "canonical before prepass": {"checks_finished_at": self.stamp(300),
                                         "prepass_finished_at": self.stamp(780),
                                         "canonical_started_at": self.stamp(600), "packet_sha256": self.C},
            "naive timestamp": {"checks_finished_at": "2026-11-18T10:05:00",
                                "prepass_finished_at": self.stamp(600),
                                "canonical_started_at": self.stamp(780), "packet_sha256": self.C},
        }
        for name, timing in cases.items():
            with self.subTest(case=name):
                shutil.rmtree(self.card)
                self.card.mkdir()
                (self.card / "task.md").write_text("# flow fixture\n")
                folder = self.add_round(1, "accepted", recorded_at=1300, frozen_at=60, packet=self.C)
                if timing is not None:
                    write_json(folder / "flow-timing.json", timing)
                tails = [value for value in values_for_key(self.card_flow(), "prepass_tail_seconds")
                         if value is not None]
                self.assertEqual(tails, [], f"{name}: an invented prepass tail")


SKILLS_ROOT = HERE.parents[1]
METHOD_FILES = (
    "code-reviewer/SKILL.md",
    "code-reviewer/references/quality-lens.md",
    "handoff/SKILL.md",
    "claude-review/SKILL.md",
    "writing-plans/references/plan-review.md",
)
DEFAULT_METHOD_FILES = METHOD_FILES[:2]


def input_files(task: Path, round_: int = 1) -> dict[str, Path]:
    inputs = task / f"review-r{round_}" / "scratch" / "inputs"
    if not inputs.is_dir() or inputs.is_symlink():
        return {}
    return {path.relative_to(inputs).as_posix(): path for path in sorted(inputs.rglob("*"))
            if path.is_file() or path.is_symlink()}


def make_baseline(root: Path, name: str = "baseline") -> Path:
    baseline = root / name
    for rel in METHOD_FILES:
        path = baseline / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"PRE-CHANGE {rel}\n")
    return baseline


class MaterialInputs(Base):
    """The packet pins accessible copies of the diff/manifest and method under scratch/inputs.

    Requirements: restricted lanes get only the frozen diff (or files manifest) and the
    governing method in the task scratch, without symlinks, overwrite or access to the
    whole task card; a method/route change is impossible without a pinned baseline.
    """

    def setUp(self) -> None:
        super().setUp()
        (self.target / "f.md").write_text("x\n")
        self.root = Path(self.tmp.name).resolve()

    def make_task(self, name: str) -> Path:
        task = self.root / f"case-{name}"
        task.mkdir(mode=0o700)
        card = task / "task.md"
        card.write_text("# fixture card\n")
        os.chmod(card, 0o600)
        return task

    def new_case(self, name: str, *, target_files: dict[str, str] | None = None,
                 extra_freeze: tuple[str, ...] = (), packet_extra: tuple[str, ...] = ()):
        task = self.make_task(name)
        target = self.root / f"case-{name}-target"
        target.mkdir()
        files = target_files or {"f.md": "x\n"}
        for rel, content in files.items():
            path = target / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(target),
                     "--paths", *files.keys(), *extra_freeze)
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        packet = task / "review-r1" / "packet.md"
        packet.write_text("pinned packet body")
        result = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet), *packet_extra)
        return task, target, packet, result

    def assert_pinned_hashes(self, task: Path, round_: int = 1) -> dict:
        folder = task / f"review-r{round_}"
        pinned_text = (folder / "packet.json").read_text()
        pinned = json.loads(pinned_text)
        revision = json.loads((folder / "revision.json").read_text())["revision_sha256"]
        self.assertEqual(pinned.get("revision_sha256"), revision)
        for rel, path in input_files(task, round_).items():
            self.assertIn(sha(path.read_bytes()), pinned_text, f"packet.json does not pin {rel}")
        return pinned

    def record_sol(self, task: Path, round_: int = 1) -> subprocess.CompletedProcess:
        folder = task / f"review-r{round_}"
        (folder / "sol.json").write_text(json.dumps(OK_RESULT))
        return run("record", "--task-dir", str(task), "--round", str(round_), "--status", "accepted",
                   "--lane", "sol:accepted:sol.json")

    def test_default_packet_copies_only_code_reviewer_method_and_manifest(self) -> None:
        task, _, _, result = self.new_case("default")
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = task / "review-r1" / "scratch" / "inputs"
        self.assertTrue(inputs.is_dir(), "packet did not create scratch/inputs")
        self.assertFalse(inputs.is_symlink())
        files = input_files(task)
        self.assertEqual(set(files), set(DEFAULT_METHOD_FILES) | {"manifest.json"})
        self.assertFalse((inputs / "revision.diff").exists(), "files mode has no diff to copy")
        for rel in DEFAULT_METHOD_FILES:
            self.assertEqual(files[rel].read_bytes(), (SKILLS_ROOT / rel).read_bytes())
            self.assertEqual(stat_mode(files[rel]), 0o400, f"{rel} is not read-only")
        frozen = json.loads((task / "review-r1" / "revision.json").read_text())
        self.assertEqual(json.loads(files["manifest.json"].read_text()), frozen["manifest"])
        self.assertEqual(stat_mode(files["manifest.json"]), 0o400)
        self.assert_pinned_hashes(task)

    def test_method_baseline_copies_all_five_prechange_files(self) -> None:
        baseline = make_baseline(self.root)
        task, _, _, result = self.new_case("baseline", packet_extra=("--method-baseline", str(baseline)))
        self.assertEqual(result.returncode, 0, result.stderr)
        files = input_files(task)
        self.assertEqual(set(files), set(METHOD_FILES) | {"manifest.json"})
        for rel in METHOD_FILES:
            self.assertEqual(files[rel].read_bytes(), (baseline / rel).read_bytes(), rel)
            self.assertEqual(stat_mode(files[rel]), 0o400, f"{rel} is not read-only")
        self.assert_pinned_hashes(task)

    def test_method_baseline_with_a_missing_or_symlinked_file_is_refused(self) -> None:
        cases = {}
        missing = make_baseline(self.root, "missing-baseline")
        (missing / "handoff" / "SKILL.md").unlink()
        cases["missing"] = missing
        symlinked = make_baseline(self.root, "symlink-baseline")
        target = self.root / "outside.md"
        target.write_text("outside\n")
        (symlinked / "handoff" / "SKILL.md").unlink()
        (symlinked / "handoff" / "SKILL.md").symlink_to(target)
        cases["symlink"] = symlinked
        for name, baseline in cases.items():
            with self.subTest(case=name):
                task, _, _, result = self.new_case(
                    f"baseline-{name}", packet_extra=("--method-baseline", str(baseline)))
                self.assertEqual(result.returncode, 2, f"{name}: incomplete baseline was accepted")
                self.assertFalse((task / "review-r1" / "packet.json").exists())

    def test_a_revision_touching_each_method_file_requires_a_baseline(self) -> None:
        for index, rel in enumerate(METHOD_FILES):
            with self.subTest(method=rel):
                task, _, _, result = self.new_case(
                    f"touches-{index}", target_files={rel: "POST-CHANGE\n"})
                self.assertEqual(result.returncode, 2,
                                 f"{rel}: a method change was pinned without a baseline")
                self.assertFalse((task / "review-r1" / "packet.json").exists())

    def test_bootstrap_handoff_copies_the_baseline_not_the_post_change_file(self) -> None:
        baseline = make_baseline(self.root)
        task, target, _, result = self.new_case(
            "bootstrap", target_files={"handoff/SKILL.md": "POST-CHANGE handoff\n"},
            packet_extra=("--method-baseline", str(baseline)))
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = (task / "review-r1" / "scratch" / "inputs" / "handoff" / "SKILL.md").read_bytes()
        self.assertEqual(copied, (baseline / "handoff" / "SKILL.md").read_bytes())
        self.assertNotEqual(copied, (target / "handoff" / "SKILL.md").read_bytes(),
                            "a candidate reviewed itself instead of the pre-change method")
        self.assertEqual(set(input_files(task)), set(METHOD_FILES) | {"manifest.json"})

    def test_a_copy_of_the_code_reviewer_folder_requires_a_baseline(self) -> None:
        real_root = SKILLS_ROOT / "code-reviewer"
        source = real_root / "SKILL.md"
        self.assertTrue(source.is_file(), f"missing installed method: {source}")
        task = self.make_task("code-reviewer-copy")
        copy = self.root / "code-reviewer-copy"
        copy.mkdir()
        shutil.copyfile(source, copy / "SKILL.md")
        frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(copy),
                     "--deliver", str(real_root), "--paths", "SKILL.md")
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        packet = task / "review-r1" / "packet.md"
        packet.write_text("packet")
        result = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet))
        self.assertEqual(result.returncode, 2,
                         "a copied code-reviewer/SKILL.md was pinned without a baseline")
        self.assertFalse((task / "review-r1" / "packet.json").exists())

    def test_git_revision_touching_method_requires_baseline_and_accepts_it(self) -> None:
        repo = self.root / "method-repo"
        make_repo(repo)
        method = repo / "handoff" / "SKILL.md"
        method.parent.mkdir(parents=True)
        method.write_text("old\n")
        git(repo, "add", "handoff/SKILL.md")
        git(repo, "commit", "-qm", "method")
        method.write_text("POST-CHANGE\n")
        task = self.make_task("git-method")
        frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(repo))
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        packet = task / "review-r1" / "packet.md"
        packet.write_text("packet")
        refused = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet))
        self.assertEqual(refused.returncode, 2)
        self.assertFalse((task / "review-r1" / "packet.json").exists())
        baseline = make_baseline(self.root)
        task2 = self.make_task("git-method-baseline")
        self.assertEqual(run("freeze", "--task-dir", str(task2), "--round", "1",
                             "--target", str(repo)).returncode, 0)
        packet2 = task2 / "review-r1" / "packet.md"
        packet2.write_text("packet")
        accepted = run("packet", "--task-dir", str(task2), "--round", "1", "--file", str(packet2),
                       "--method-baseline", str(baseline))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertTrue((task2 / "review-r1" / "scratch" / "inputs" / "revision.diff").is_file())
        self.assertEqual(set(input_files(task2)), set(METHOD_FILES) | {"revision.diff"})

    def test_remote_packet_copies_the_frozen_diff_and_checks_it(self) -> None:
        head = "a" * 40
        task = self.make_task("remote")
        target = self.root / "remote-target"
        target.mkdir()
        diff = self.root / "remote-original.diff"
        diff.write_text("remote diff bytes\n")
        fresh = self.root / "remote-fresh.diff"
        fresh.write_text("remote diff bytes\n")
        baseline = make_baseline(self.root)
        frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(target),
                     "--head", head, "--diff-file", str(diff))
        self.assertEqual(frozen.returncode, 0, frozen.stderr)
        packet = task / "review-r1" / "packet.md"
        packet.write_text("remote packet")
        pinned = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet),
                     "--head", head, "--diff-file", str(fresh), "--method-baseline", str(baseline))
        self.assertEqual(pinned.returncode, 0, pinned.stderr)
        files = input_files(task)
        self.assertEqual(set(files), set(METHOD_FILES) | {"revision.diff"})
        self.assertEqual(files["revision.diff"].read_bytes(), b"remote diff bytes\n")
        self.assertEqual(stat_mode(files["revision.diff"]), 0o400)
        self.assert_pinned_hashes(task)
        self.assertEqual(run("verify", "--task-dir", str(task), "--head", head, "--diff-file", str(fresh)).returncode, 0)
        os.chmod(files["revision.diff"], 0o600)
        files["revision.diff"].write_bytes(b"tampered\n")
        self.assertEqual(run("verify", "--task-dir", str(task), "--head", head, "--diff-file", str(fresh)).returncode, 3)

        task2 = self.make_task("remote-tampered-frozen")
        target2 = self.root / "remote-target-2"
        target2.mkdir()
        self.assertEqual(run("freeze", "--task-dir", str(task2), "--round", "1", "--target", str(target2),
                             "--head", head, "--diff-file", str(diff)).returncode, 0)
        (task2 / "review-r1" / "revision.diff").write_text("changed frozen diff\n")
        packet2 = task2 / "review-r1" / "packet.md"
        packet2.write_text("remote packet")
        refused = run("packet", "--task-dir", str(task2), "--round", "1", "--file", str(packet2),
                      "--head", head, "--diff-file", str(fresh))
        self.assertEqual(refused.returncode, 2,
                         "a frozen diff that does not match diff_sha256 was copied")
        self.assertFalse((task2 / "review-r1" / "packet.json").exists())

    def test_large_diff_is_copied_intact(self) -> None:
        repo = self.root / "large-repo"
        make_repo(repo)
        (repo / "big.txt").write_text("A" * (2 * 1024 * 1024 + 123))
        task = self.make_task("large")
        self.assertEqual(run("freeze", "--task-dir", str(task), "--round", "1",
                             "--target", str(repo)).returncode, 0)
        packet = task / "review-r1" / "packet.md"
        packet.write_text("packet")
        result = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet))
        self.assertEqual(result.returncode, 0, result.stderr)
        frozen_diff = (task / "review-r1" / "revision.diff").read_bytes()
        self.assertGreater(len(frozen_diff), 2 * 1024 * 1024)
        copied = task / "review-r1" / "scratch" / "inputs" / "revision.diff"
        self.assertTrue(copied.is_file(), "packet did not copy the large frozen diff")
        self.assertEqual(copied.read_bytes(), frozen_diff)
        self.assertEqual(stat_mode(copied), 0o400)
        self.assertEqual(run("verify", "--task-dir", str(task)).returncode, 0)

    def test_verify_and_record_refuse_changed_or_deleted_inputs_but_ignore_scratch_probes(self) -> None:
        probe_task, _, _, probe = self.new_case("probe")
        self.assertEqual(probe.returncode, 0, probe.stderr)
        self.assertTrue((probe_task / "review-r1" / "scratch").is_dir(), "packet did not create scratch")
        (probe_task / "review-r1" / "scratch" / "probe.txt").write_text("reviewer probe\n")
        probe_verify = run("verify", "--task-dir", str(probe_task))
        self.assertEqual(probe_verify.returncode, 0, probe_verify.stdout)
        self.assertEqual(self.record_sol(probe_task).returncode, 0)

        for name, action in (("changed", "write"), ("deleted", "delete")):
            with self.subTest(case=name):
                task, _, _, result = self.new_case(f"tamper-{name}")
                self.assertEqual(result.returncode, 0, result.stderr)
                path = task / "review-r1" / "scratch" / "inputs" / "code-reviewer" / "SKILL.md"
                if action == "write":
                    os.chmod(path, 0o600)
                    path.write_text("substituted method\n")
                else:
                    path.unlink()
                verify = run("verify", "--task-dir", str(task))
                self.assertEqual(verify.returncode, 3, verify.stdout)
                self.assertFalse(json.loads(verify.stdout)["unchanged"])
                recorded = self.record_sol(task)
                self.assertEqual(recorded.returncode, 2, recorded.stderr)
                self.assertFalse((task / "review-r1" / "group-result.json").exists())

    def test_repeat_packet_and_existing_destinations_are_not_overwritten(self) -> None:
        task, _, _, result = self.new_case("repeat")
        self.assertEqual(result.returncode, 0, result.stderr)
        folder = task / "review-r1"
        inputs_before = tree_state(folder / "scratch" / "inputs")
        pinned_before = (folder / "packet.json").read_bytes()
        second = folder / "packet2.md"
        second.write_text("second packet")
        repeated = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(second))
        self.assertEqual(repeated.returncode, 2)
        self.assertEqual(tree_state(folder / "scratch" / "inputs"), inputs_before)
        self.assertEqual((folder / "packet.json").read_bytes(), pinned_before)

        existing_task = self.make_task("existing-inputs")
        target = self.root / "existing-inputs-target"
        target.mkdir()
        (target / "f.md").write_text("x\n")
        self.assertEqual(run("freeze", "--task-dir", str(existing_task), "--round", "1", "--target", str(target),
                             "--paths", "f.md").returncode, 0)
        sentinel = existing_task / "review-r1" / "scratch" / "inputs" / "sentinel.txt"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("keep me\n")
        packet = existing_task / "review-r1" / "packet.md"
        packet.write_text("packet")
        refused = run("packet", "--task-dir", str(existing_task), "--round", "1", "--file", str(packet))
        self.assertEqual(refused.returncode, 2, "an existing inputs directory was overwritten")
        self.assertEqual(sentinel.read_text(), "keep me\n")
        self.assertFalse((existing_task / "review-r1" / "packet.json").exists())

        for name, link_name in (("symlink-inputs", "inputs"), ("symlink-scratch", "scratch")):
            with self.subTest(case=name):
                link_task = self.make_task(name)
                link_target = self.root / f"{name}-target"
                link_target.mkdir()
                (link_target / "f.md").write_text("x\n")
                self.assertEqual(run("freeze", "--task-dir", str(link_task), "--round", "1",
                                     "--target", str(link_target), "--paths", "f.md").returncode, 0)
                outside = self.root / f"{name}-outside"
                outside.mkdir()
                round_folder = link_task / "review-r1"
                if link_name == "inputs":
                    (round_folder / "scratch").mkdir()
                (round_folder / link_name if link_name == "scratch"
                 else round_folder / "scratch" / link_name).symlink_to(outside, target_is_directory=True)
                packet2 = round_folder / "packet.md"
                packet2.write_text("packet")
                refused = run("packet", "--task-dir", str(link_task), "--round", "1", "--file", str(packet2))
                self.assertEqual(refused.returncode, 2, f"{name}: a symlink destination was followed")
                self.assertEqual(list(outside.rglob("*")), [])
                self.assertFalse((round_folder / "packet.json").exists())

    def test_scaffold_embeds_owner_decisions_and_points_only_at_accessible_copies(self) -> None:
        task = self.make_task("scaffold-files")
        target = self.root / "scaffold-target"
        target.mkdir()
        (target / "f.md").write_text("x\n")
        self.assertEqual(run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(target),
                             "--paths", "f.md").returncode, 0)
        card = task / "task.md"
        card.write_text("# card\n\n## Решения владельца\n\n- Решение А\n- Решение Б\n\n"
                        "## Закрытые заметки\n\n- не показывать владельцу\n")
        result = run("scaffold", "--task-dir", str(task), "--round", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn("- Решение А", out)
        self.assertIn("- Решение Б", out)
        self.assertNotIn("не показывать владельцу", out, "the whole task card was exposed")
        self.assertNotIn(str(card), out, "scaffold still points the reviewer at the unreadable task card")
        self.assertNotIn("read `## Решения владельца` first", out)
        self.assertNotIn(str(SKILLS_ROOT / "code-reviewer" / "SKILL.md"), out,
                         "scaffold still points outside cwd and scratch to the installed method")
        for rel in DEFAULT_METHOD_FILES:
            self.assertIn(f"scratch/inputs/{rel}", out)
        self.assertIn("scratch/inputs/manifest.json", out)
        self.assertNotIn("scratch/inputs/revision.diff", out)

        repo = self.root / "scaffold-repo"
        make_repo(repo)
        task2 = self.make_task("scaffold-git")
        self.assertEqual(run("freeze", "--task-dir", str(task2), "--round", "1",
                             "--target", str(repo)).returncode, 0)
        (task2 / "task.md").write_text("# card\n\n## Решения владельца\n\n- Решение В\n")
        git_out = run("scaffold", "--task-dir", str(task2), "--round", "1")
        self.assertEqual(git_out.returncode, 0, git_out.stderr)
        self.assertIn("- Решение В", git_out.stdout)
        self.assertIn("scratch/inputs/revision.diff", git_out.stdout)
        self.assertNotIn("scratch/inputs/manifest.json", git_out.stdout)

    def test_inline_comment_marker_in_owner_decisions_never_leaks_the_next_section(self) -> None:
        def scaffold_for(name: str, card_text: str) -> str:
            task = self.make_task(name)
            target = self.root / f"{name}-target"
            target.mkdir()
            (target / "f.md").write_text("x\n")
            frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(target),
                         "--paths", "f.md")
            self.assertEqual(frozen.returncode, 0, frozen.stderr)
            (task / "task.md").write_text(card_text)
            result = run("scaffold", "--task-dir", str(task), "--round", "1")
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        ambiguous = scaffold_for(
            "inline-marker",
            "# card\n\n## Решения владельца\n\n- Не удаляй маркер `<!--`\n- Решение Б\n\n"
            "## Приватные заметки\n\n- УНИКАЛЬНАЯ ПРИВАТНАЯ СТРОКА\n")
        self.assertNotIn("УНИКАЛЬНАЯ ПРИВАТНАЯ СТРОКА", ambiguous)
        parts = ambiguous.split("\n## Решения владельца\n", 1)
        self.assertEqual(len(parts), 2, "scaffold has no owner decisions section")
        section = parts[1].split("\n## ", 1)[0]
        extracted = ("- Не удаляй маркер `<!--`" in section and "- Решение Б" in section)
        self.assertTrue(extracted or "<!-- fill -->" in section,
                        "ambiguous owner markup neither extracted safely nor left a mandatory placeholder")

        for name, card_text, secret in (
            ("unclosed-list-fence",
             "# card\n\n## Решения владельца\n\n- Пример:\n  ```\n  x\n\n"
             "## Приватные заметки\n\n- ПЕРВАЯ ПРИВАТНАЯ СТРОКА\n```bash\necho 1\n```\n",
             "ПЕРВАЯ ПРИВАТНАЯ СТРОКА"),
            ("html-block-fence",
             "# card\n\n## Решения владельца\n\n<div>\n```\n</div>\n\n"
             "## Приватные заметки\n\n- ВТОРАЯ ПРИВАТНАЯ СТРОКА\n```bash\necho 1\n```\n",
             "ВТОРАЯ ПРИВАТНАЯ СТРОКА"),
        ):
            with self.subTest(case=name):
                out = scaffold_for(name, card_text)
                self.assertNotIn(secret, out)
                owner = out.split("\n## Решения владельца\n", 1)[1].split("\n## ", 1)[0]
                self.assertIn("<!-- fill -->", owner,
                              f"{name}: risky fence did not leave the mandatory placeholder")

        control = scaffold_for(
            "inline-marker-control",
            "# card\n\n## Решения владельца\n\n- Открытое решение\n\n"
            "## Приватные заметки\n\n- СКРЫТЫЙ КОНТРОЛЬ\n")
        control_parts = control.split("\n## Решения владельца\n", 1)
        self.assertEqual(len(control_parts), 2, "scaffold has no owner decisions section")
        self.assertIn("- Открытое решение", control_parts[1].split("\n## ", 1)[0])
        self.assertNotIn("СКРЫТЫЙ КОНТРОЛЬ", control)

    def test_unpinned_input_file_or_symlink_is_rejected_but_scratch_probes_are_allowed(self) -> None:
        for kind in ("file", "symlink"):
            with self.subTest(added=kind):
                task, _, _, result = self.new_case(f"extra-input-{kind}")
                self.assertEqual(result.returncode, 0, result.stderr)
                inputs = task / "review-r1" / "scratch" / "inputs"
                extra = inputs / "handoff" / "SKILL.md"
                extra.parent.mkdir(parents=True, exist_ok=True)
                if kind == "file":
                    extra.write_text("внезапные правила ревью\n")
                else:
                    extra.symlink_to(inputs / "code-reviewer" / "SKILL.md")
                verify = run("verify", "--task-dir", str(task))
                self.assertEqual(verify.returncode, 3, verify.stdout)
                self.assertFalse(json.loads(verify.stdout)["unchanged"])
                recorded = self.record_sol(task)
                self.assertEqual(recorded.returncode, 2, recorded.stderr)
                self.assertFalse((task / "review-r1" / "group-result.json").exists())

        probe_task, _, _, probe = self.new_case("extra-input-control")
        self.assertEqual(probe.returncode, 0, probe.stderr)
        (probe_task / "review-r1" / "scratch" / "probe.txt").write_text("diagnostic probe\n")
        control_verify = run("verify", "--task-dir", str(probe_task))
        self.assertEqual(control_verify.returncode, 0, control_verify.stdout)
        self.assertEqual(self.record_sol(probe_task).returncode, 0)

    def test_git_diff_noprefix_method_change_requires_baseline(self) -> None:
        cases = {
            "noprefix": ((("diff.noprefix", "true"),), "modified"),
            "mnemonic-tracked": ((("diff.mnemonicPrefix", "true"),), "modified"),
            "mnemonic-new": ((("diff.mnemonicPrefix", "true"),), "new"),
            "custom-prefix": ((("diff.srcPrefix", "old/"), ("diff.dstPrefix", "new/")), "modified"),
        }

        def prepare_repo(name: str, configs: tuple[tuple[str, str], ...], kind: str) -> Path:
            repo = self.root / f"prefix-repo-{name}"
            make_repo(repo)
            for key, value in configs:
                git(repo, "config", key, value)
            method = repo / "handoff" / "SKILL.md"
            method.parent.mkdir(parents=True)
            if kind == "new":
                method.write_text("POST-CHANGE\n")
            else:
                method.write_text("old\n")
                git(repo, "add", "handoff/SKILL.md")
                git(repo, "commit", "-qm", "method")
                method.write_text("POST-CHANGE\n")
            return repo

        for name, (configs, kind) in cases.items():
            with self.subTest(git_diff=name):
                repo = prepare_repo(name, configs, kind)
                task = self.make_task(f"prefix-{name}")
                frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(repo))
                self.assertEqual(frozen.returncode, 0, frozen.stderr)
                packet = task / "review-r1" / "packet.md"
                packet.write_text("packet")
                refused = run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet))
                self.assertEqual(refused.returncode, 2,
                                 f"{name}: a local method change was pinned without a baseline")
                self.assertFalse((task / "review-r1" / "packet.json").exists())

        control_repo = prepare_repo("control", (("diff.noprefix", "true"),), "modified")
        baseline = make_baseline(self.root, "noprefix-baseline")
        task2 = self.make_task("noprefix-git-baseline")
        self.assertEqual(run("freeze", "--task-dir", str(task2), "--round", "1",
                             "--target", str(control_repo)).returncode, 0)
        packet2 = task2 / "review-r1" / "packet.md"
        packet2.write_text("packet")
        accepted = run("packet", "--task-dir", str(task2), "--round", "1", "--file", str(packet2),
                       "--method-baseline", str(baseline))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_remote_diff_without_prefixes_method_change_requires_baseline(self) -> None:
        head = "b" * 40
        unprefixed = ("diff --git handoff/SKILL.md handoff/SKILL.md\n"
                      "index 1111111..2222222 100644\n"
                      "--- handoff/SKILL.md\n+++ handoff/SKILL.md\n@@ -1 +1 @@\n-old\n+new\n")
        prefixed = ("diff --git a/handoff/SKILL.md b/handoff/SKILL.md\n"
                    "index 1111111..2222222 100644\n"
                    "--- a/handoff/SKILL.md\n+++ b/handoff/SKILL.md\n@@ -1 +1 @@\n-old\n+new\n")

        def remote_case(name: str, diff_text: str, *packet_extra: str) -> subprocess.CompletedProcess:
            task = self.make_task(name)
            target = self.root / f"{name}-target"
            target.mkdir()
            diff_file = self.root / f"{name}.diff"
            diff_file.write_text(diff_text)
            fresh = self.root / f"{name}-fresh.diff"
            fresh.write_text(diff_text)
            frozen = run("freeze", "--task-dir", str(task), "--round", "1", "--target", str(target),
                         "--head", head, "--diff-file", str(diff_file))
            self.assertEqual(frozen.returncode, 0, frozen.stderr)
            packet = task / "review-r1" / "packet.md"
            packet.write_text("packet")
            return run("packet", "--task-dir", str(task), "--round", "1", "--file", str(packet),
                       "--head", head, "--diff-file", str(fresh), *packet_extra)

        refused = remote_case("remote-unprefixed", unprefixed)
        self.assertEqual(refused.returncode, 2,
                         "a method change in a remote diff without a/ b/ prefixes was pinned without a baseline")
        prefixed_refused = remote_case("remote-prefixed-control", prefixed)
        self.assertEqual(prefixed_refused.returncode, 2)
        baseline = make_baseline(self.root, "remote-unprefixed-baseline")
        accepted = remote_case("remote-unprefixed-baseline", unprefixed,
                               "--method-baseline", str(baseline))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def test_restricted_process_reads_scratch_copies_and_not_the_task_card(self) -> None:
        if sys.platform != "darwin" or shutil.which("sandbox-exec") is None:
            self.skipTest("real restricted check needs macOS sandbox-exec")
        task, _, _, result = self.new_case("restricted")
        self.assertEqual(result.returncode, 0, result.stderr)
        task = task.resolve()
        scratch = (task / "review-r1" / "scratch").resolve()
        card = (task / "task.md").resolve()
        inputs = sorted((scratch / "inputs").rglob("*"))
        files = [str(path.resolve()) for path in inputs if path.is_file()]
        self.assertTrue(files, "no pinned copies exist for the restricted reviewer")
        profile = self.root / "restricted.sb"
        profile.write_text("(version 1)\n(allow default)\n"
                           f"(deny file-read* (subpath \"{task}\"))\n"
                           f"(allow file-read* (subpath \"{scratch}\"))\n")
        code = ("import json, pathlib\n"
                f"files = {files!r}\n"
                "sizes = {p: len(pathlib.Path(p).read_bytes()) for p in files}\n"
                "blocked = False\n"
                "try:\n"
                f"    pathlib.Path({str(card)!r}).read_text()\n"
                "except PermissionError:\n"
                "    blocked = True\n"
                "print(json.dumps({'sizes': sizes, 'blocked': blocked}))\n")
        out = subprocess.run(["sandbox-exec", "-f", str(profile), sys.executable, "-B", "-c", code],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        observed = json.loads(out.stdout)
        self.assertTrue(observed["blocked"], "the sandbox still allowed reading the task card")
        self.assertEqual(observed["sizes"], {p: Path(p).stat().st_size for p in files})


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


class StatsCompatibilityAfterPacket(Base):
    """The extended packet.json stays readable by stats and the flow repair reader."""

    def test_stats_and_flow_read_a_card_with_pinned_inputs(self) -> None:
        storage = self.root = Path(self.tmp.name).resolve() / "storage"
        storage.mkdir()
        card = storage / "20261214-fixture-12345678"
        card.mkdir(mode=0o700)
        (card / "task.md").write_text("# fixture card\n")
        os.chmod(card / "task.md", 0o600)
        (self.target / "f.md").write_text("x\n")
        self.assertEqual(run("freeze", "--task-dir", str(card), "--round", "1", "--target", str(self.target),
                             "--paths", "f.md").returncode, 0)
        folder1 = card / "review-r1"
        packet1 = folder1 / "packet.md"
        packet1.write_text("round 1 packet\n")
        self.assertEqual(run("packet", "--task-dir", str(card), "--round", "1",
                             "--file", str(packet1)).returncode, 0)
        (folder1 / "astra.json").write_text(json.dumps(NC_RESULT))
        self.assertEqual(run("record", "--task-dir", str(card), "--round", "1", "--status", "needs_changes",
                             "--lane", "astra:needs_changes:astra.json").returncode, 0)
        self.assertEqual(run("freeze", "--task-dir", str(card), "--round", "2", "--target", str(self.target),
                             "--paths", "f.md").returncode, 0)
        folder2 = card / "review-r2"
        packet2 = folder2 / "packet.md"
        packet2.write_text("round 2 packet\n\n## Закрытие замечаний\n\n- astra#1: fixed → a.py:1\n")
        self.assertEqual(run("packet", "--task-dir", str(card), "--round", "2",
                             "--file", str(packet2)).returncode, 0)
        (folder2 / "sol.json").write_text(json.dumps(OK_RESULT))
        self.assertEqual(run("record", "--task-dir", str(card), "--round", "2", "--status", "accepted",
                             "--lane", "sol:accepted:sol.json").returncode, 0)
        plain = run("stats", "--root", str(storage))
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("flow", json.loads(plain.stdout))
        report = run("stats", "--root", str(storage), "--flow")
        self.assertEqual(report.returncode, 0, report.stderr)
        flow = json.loads(report.stdout)["flow"]["cards"]
        self.assertEqual(len(flow), 1)
        self.assertEqual(flow[0]["transitions"][0]["kind"], "repair")
        self.assertEqual(json.loads(plain.stdout)["rounds"]["per_task"], {"2": 1})


if __name__ == "__main__":
    unittest.main()
