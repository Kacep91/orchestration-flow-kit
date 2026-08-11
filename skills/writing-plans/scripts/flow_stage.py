#!/usr/bin/env python3
"""Prepare and finish one deterministic orchestration stage."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from typing import Any, Mapping


SCRIPT_DIR = Path(__file__).resolve().parent
SKILLS_ROOT = SCRIPT_DIR.parents[1]
HANDOFF_SCRIPTS = SKILLS_ROOT / "handoff" / "scripts"
if str(HANDOFF_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(HANDOFF_SCRIPTS))

import no_git_diff  # noqa: E402
import render_worker_packet  # noqa: E402
import task_contract  # noqa: E402
import validate_worker_result  # noqa: E402


SCHEMA = "ofk.stage-context.v1"
TELEMETRY_SCHEMA = "ofk.stage-telemetry.v1"
CHECK_TIMEOUT_SECONDS = 1200.0
CHECK_TERMINATION_GRACE_SECONDS = 0.5
CHECK_OUTPUT_EXCERPT_BYTES = 4096
BATCHING_POLICY = {
    "after_start": "Batch remaining known-independent read-only tool calls after one stage-start bundle.",
    "sequential": ["dependent calls", "writes", "checks"],
    "do_not_repeat": ["cwd", "repository root", "branch", "HEAD", "status", "task", "package"],
}
STAGE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class StageError(ValueError):
    """Raised when a stage input or artifact boundary is invalid."""


def _load_context(contract_path: Path, package_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        contract = task_contract.load_contract(contract_path)
        package = task_contract.find_package(contract, package_id)
    except task_contract.ContractError as exc:
        raise StageError(str(exc)) from exc
    return contract, package


def _required_stage(value: str) -> str:
    if not STAGE_PATTERN.fullmatch(value):
        raise StageError("stage must match [A-Za-z0-9][A-Za-z0-9._-]*")
    return value


def _run_git(cwd: Path, *arguments: str) -> tuple[int, str]:
    try:
        process = subprocess.run(
            ["git", "-C", str(cwd), *arguments],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return 127, ""
    # Preserve porcelain's leading status column on the first entry.
    return process.returncode, os.fsdecode(process.stdout).rstrip("\r\n")


def _status_paths(entries: list[str]) -> list[str]:
    paths: set[str] = set()
    for entry in entries:
        payload = entry[3:] if len(entry) >= 3 else entry
        if " -> " in payload:
            payload = payload.rsplit(" -> ", 1)[1]
        if payload:
            paths.add(payload)
    return sorted(paths)


def _repository_context(contract_path: Path) -> dict[str, Any]:
    invocation_cwd = Path.cwd().resolve()
    code, root_text = _run_git(contract_path.parent, "rev-parse", "--show-toplevel")
    if code != 0 or not root_text:
        return {
            "available": False,
            "root": str(invocation_cwd),
            "cwd": str(invocation_cwd),
            "branch": None,
            "head": None,
            "dirty": None,
            "dirty_entries": [],
            "dirty_paths": [],
        }

    root = Path(root_text).resolve()
    commands = (
        ("branch", ("branch", "--show-current")),
        ("head", ("rev-parse", "HEAD")),
        ("status", ("status", "--porcelain=v1", "--untracked-files=all")),
    )
    with ThreadPoolExecutor(max_workers=len(commands)) as executor:
        futures = {
            name: executor.submit(_run_git, root, *arguments)
            for name, arguments in commands
        }
        results = {name: future.result() for name, future in futures.items()}

    branch_code, branch = results["branch"]
    head_code, head = results["head"]
    status_code, status = results["status"]
    dirty_entries = status.splitlines() if status_code == 0 and status else []
    return {
        "available": True,
        "root": str(root),
        "cwd": str(invocation_cwd),
        "branch": branch if branch_code == 0 and branch else None,
        "head": head if head_code == 0 and head else None,
        "dirty": bool(dirty_entries) if status_code == 0 else None,
        "dirty_entries": dirty_entries,
        "dirty_paths": _status_paths(dirty_entries),
    }


@contextmanager
def _working_directory(path: Path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _path_key(path: Path) -> str:
    return str(path)


def _relative_artifact_paths(values: list[str], repository_root: Path) -> set[str]:
    paths: set[str] = set()
    for value in values:
        path = Path(value)
        if not path.is_absolute():
            path = repository_root / path
        try:
            paths.add(path.resolve(strict=False).relative_to(repository_root).as_posix())
        except ValueError:
            continue
    return paths


def _start_event(
    telemetry_path: Path, task_id: str, revision: int, package_id: str, stage: str
) -> Mapping[str, Any] | None:
    if not telemetry_path.is_file():
        return None
    try:
        lines = telemetry_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise StageError(f"cannot read stage telemetry: {telemetry_path}") from exc
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise StageError(f"malformed stage telemetry: {telemetry_path}") from exc
        if (
            isinstance(event, dict)
            and event.get("event") == "start"
            and event.get("task_id") == task_id
            and event.get("revision") == revision
            and event.get("package_id") == package_id
            and event.get("stage") == stage
        ):
            return event
    return None


def _start_repository_snapshot(event: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not isinstance(event, Mapping):
        return None
    repository = event.get("repository")
    if not isinstance(repository, Mapping):
        return None
    snapshot = dict(repository)
    artifacts = event.get("artifacts")
    if isinstance(artifacts, Mapping):
        snapshot["_artifacts"] = dict(artifacts)
    return snapshot


def _foreign_change_report(
    repository: Mapping[str, Any],
    start_repository: Mapping[str, Any] | None,
    package: Mapping[str, Any],
    artifact_paths: list[str],
) -> dict[str, Any]:
    if not repository.get("available") or not start_repository or not start_repository.get("available"):
        return {
            "status": "not_checked",
            "advisory": False,
            "new_paths": [],
            "head_moved": False,
            "branch_changed": False,
        }

    baseline_paths = set(start_repository.get("dirty_paths", []))
    current_paths = set(repository.get("dirty_paths", []))
    ignored_paths = set(package["scope"]["write_allowlist"])
    ignored_paths.update(_relative_artifact_paths(artifact_paths, Path(repository["root"])))
    new_paths = sorted((current_paths - baseline_paths) - ignored_paths)
    baseline_head = start_repository.get("head")
    current_head = repository.get("head")
    baseline_branch = start_repository.get("branch")
    current_branch = repository.get("branch")
    head_moved = bool(baseline_head and current_head and baseline_head != current_head)
    branch_changed = bool(baseline_branch and current_branch and baseline_branch != current_branch)
    return {
        "status": "checked",
        "advisory": bool(new_paths or head_moved or branch_changed),
        "baseline_paths": sorted(baseline_paths),
        "current_paths": sorted(current_paths),
        "ignored_paths": sorted(ignored_paths),
        "new_paths": new_paths,
        "baseline_head": baseline_head,
        "current_head": current_head,
        "head_moved": head_moved,
        "baseline_branch": baseline_branch,
        "current_branch": current_branch,
        "branch_changed": branch_changed,
    }


def _physical(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError as exc:
        raise StageError(f"cannot resolve artifact path: {path}") from exc


def _ensure_distinct_artifacts(
    contract_path: Path,
    package: Mapping[str, Any],
    artifacts: Mapping[str, Path],
) -> None:
    paths = {"contract": contract_path, **artifacts}
    resolved: dict[Path, str] = {}
    for label, path in paths.items():
        physical = _physical(path)
        previous = resolved.get(physical)
        if previous is not None:
            raise StageError(f"{label} path collides with {previous}: {path}")
        resolved[physical] = label

    allowlist = package["scope"]["write_allowlist"]
    targets = {_physical(Path(target)) for target in allowlist}
    for label, path in artifacts.items():
        if _physical(path) in targets:
            raise StageError(f"{label} path collides with a package target: {path}")


def _append_telemetry(path: Path, event: Mapping[str, Any]) -> None:
    if path.is_symlink():
        raise StageError(f"telemetry path must not be a symlink: {path}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            json.dump(event, stream, ensure_ascii=True, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        raise StageError(f"cannot append telemetry: {path}") from exc


def _terminate_process_group(process: subprocess.Popen[bytes]) -> None:
    """Stop a timed-out check and any descendants it started."""

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return

    try:
        process.wait(timeout=CHECK_TERMINATION_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait()
    except OSError:
        pass


def _check_evidence(
    task_id: str,
    revision: int,
    package_id: str,
    check_id: str,
    command: str,
    exit_code: int | None,
    stdout: bytes,
    stderr: bytes,
    telemetry_path: Path,
    *,
    timed_out: bool = False,
    error: str | None = None,
) -> str:
    fields = [
        f"task_id={task_id}",
        f"revision={revision}",
        f"package_id={package_id}",
        f"check_id={check_id}",
        f"command={command!r}",
        f"exit_code={exit_code!r}",
        f"stdout_sha256={hashlib.sha256(stdout).hexdigest()}",
        f"stderr_sha256={hashlib.sha256(stderr).hexdigest()}",
        f"telemetry={telemetry_path}",
    ]
    if timed_out:
        fields.append("timed_out=True")
    if error is not None:
        fields.append(f"error={error!r}")
    return "; ".join(fields)


def _output_excerpt(value: bytes) -> tuple[str, bool]:
    truncated = len(value) > CHECK_OUTPUT_EXCERPT_BYTES
    excerpt = value[-CHECK_OUTPUT_EXCERPT_BYTES:] if truncated else value
    return excerpt.decode("utf-8", errors="replace"), truncated


def _run_declared_check(
    command: str,
    repository_root: Path,
) -> tuple[int | None, str, bytes, bytes, bool, str | None]:
    process: subprocess.Popen[bytes] | None = None
    try:
        process = subprocess.Popen(
            command,
            cwd=repository_root,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=CHECK_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            _terminate_process_group(process)
            captured_stdout, captured_stderr = process.communicate()
            stdout = captured_stdout or os.fsencode(exc.stdout or b"")
            stderr = captured_stderr or os.fsencode(exc.stderr or b"")
            return None, "fail", stdout, stderr, True, "declared check timed out"
        exit_code = process.returncode
        status = "pass" if exit_code == 0 else "fail"
        return exit_code, status, stdout, stderr, False, None
    except OSError as exc:
        return None, "fail", b"", b"", False, str(exc)
    finally:
        if process is not None and process.poll() is None:
            _terminate_process_group(process)


def _execute_declared_checks(
    contract: Mapping[str, Any], package: Mapping[str, Any], repository_root: Path, telemetry_path: Path
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for entry in package["validation"]:
        check_id = entry["id"]
        command = entry["command"]
        exit_code, status, stdout, stderr, timed_out, error = _run_declared_check(
            command, repository_root
        )
        evidence = _check_evidence(
            contract["task_id"],
            contract["revision"],
            package["id"],
            check_id,
            command,
            exit_code,
            stdout,
            stderr,
            telemetry_path,
            timed_out=timed_out,
            error=error,
        )
        stdout_excerpt, stdout_truncated = _output_excerpt(stdout)
        stderr_excerpt, stderr_truncated = _output_excerpt(stderr)
        checks.append(
            {
                "id": check_id,
                "command": command,
                "status": status,
                "exit_code": exit_code,
                "timed_out": timed_out,
                "stdout_sha256": hashlib.sha256(stdout).hexdigest(),
                "stderr_sha256": hashlib.sha256(stderr).hexdigest(),
                "stdout_excerpt": stdout_excerpt,
                "stderr_excerpt": stderr_excerpt,
                "stdout_truncated": stdout_truncated,
                "stderr_truncated": stderr_truncated,
                "evidence": evidence,
                **({"error": error} if error is not None else {}),
            }
        )
    return checks


def _base_bundle(
    command: str,
    stage: str,
    contract_path: Path,
    contract: Mapping[str, Any],
    package: Mapping[str, Any],
    telemetry_path: Path,
    repository: Mapping[str, Any],
    contract_digest: str,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "command": command,
        "stage": stage,
        "task_id": contract["task_id"],
        "revision": contract["revision"],
        "package_id": package["id"],
        "flow_mode": contract["flow_mode"],
        "contract_digest": contract_digest,
        "status": "completed",
        "context": {
            "repository": dict(repository),
            "contract": _path_key(contract_path),
            "task": dict(contract),
            "package": dict(package),
        },
        "telemetry": {"path": _path_key(telemetry_path), "schema": TELEMETRY_SCHEMA},
        "policy": BATCHING_POLICY,
    }


def start_stage(
    contract_path: Path,
    package_id: str,
    baseline_path: Path,
    packet_path: Path,
    telemetry_path: Path,
    stage: str = "implement",
) -> dict[str, Any]:
    """Capture context, baseline, and packet, then return one start bundle."""

    contract_path = contract_path.resolve()
    stage = _required_stage(stage)
    repository = _repository_context(contract_path)
    repository_root = Path(repository["root"])
    with _working_directory(repository_root):
        contract, package = _load_context(contract_path, package_id)
    digest = task_contract.contract_digest(contract)
    artifacts = {
        "baseline": baseline_path,
        "packet": packet_path,
        "telemetry": telemetry_path,
    }
    targets = package["scope"]["write_allowlist"]

    with _working_directory(repository_root):
        _ensure_distinct_artifacts(contract_path, package, artifacts)
        render_worker_packet.render_to_path("initial", contract_path, package_id, packet_path)
        no_git_diff.capture_baseline(targets, baseline_path)

    event = {
        "schema": TELEMETRY_SCHEMA,
        "event": "start",
        "stage": stage,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "status": "completed",
        "task_id": contract["task_id"],
        "revision": contract["revision"],
        "package_id": package["id"],
        "contract_digest": digest,
        "repository": {
            "available": repository["available"],
            "branch": repository["branch"],
            "head": repository["head"],
            "dirty_paths": list(repository["dirty_paths"]),
        },
        "artifacts": {name: _path_key(path) for name, path in artifacts.items() if name != "telemetry"},
    }
    _append_telemetry(telemetry_path, event)

    bundle = _base_bundle(
        "start", stage, contract_path, contract, package, telemetry_path, repository, digest
    )
    bundle["artifacts"] = {
        "baseline": _path_key(baseline_path),
        "packet": _path_key(packet_path),
    }
    bundle["baseline"] = {"path": _path_key(baseline_path), "targets": list(targets)}
    bundle["packet"] = {
        "path": _path_key(packet_path),
        "protocol": "ofk.worker-result.v2",
        "worker_prompt": packet_path.read_text(encoding="utf-8"),
    }
    return bundle


def finish_stage(
    contract_path: Path,
    package_id: str,
    baseline_path: Path,
    diff_path: Path,
    actual_files0_path: Path,
    result_path: Path,
    telemetry_path: Path,
    emit_path: Path | None = None,
    stage: str = "implement",
) -> dict[str, Any]:
    """Run authoritative checks, then build and validate stage artifacts."""

    contract_path = contract_path.resolve()
    stage = _required_stage(stage)
    repository = _repository_context(contract_path)
    repository_root = Path(repository["root"])
    with _working_directory(repository_root):
        contract, package = _load_context(contract_path, package_id)
    digest = task_contract.contract_digest(contract)
    artifacts = {
        "baseline": baseline_path,
        "diff": diff_path,
        "actual_files0": actual_files0_path,
        "result": result_path,
        "telemetry": telemetry_path,
    }
    if emit_path is not None:
        artifacts["accepted_result"] = emit_path
    targets = package["scope"]["write_allowlist"]
    start_event = _start_event(
        telemetry_path, contract["task_id"], contract["revision"], package["id"], stage
    )
    if start_event is None:
        raise StageError(
            "stage start event not found for "
            f"task={contract['task_id']} package={package['id']} stage={stage}"
        )
    started_digest = start_event.get("contract_digest")
    if started_digest != digest:
        raise StageError(
            "contract digest mismatch: "
            f"start={started_digest!r} finish={digest!r}"
        )
    start_repository = _start_repository_snapshot(start_event)
    artifact_paths = [
        str(baseline_path),
        str(diff_path),
        str(actual_files0_path),
        str(result_path),
        str(telemetry_path),
    ]
    if emit_path is not None:
        artifact_paths.append(str(emit_path))
    if (
        isinstance(start_repository, dict)
        and isinstance(start_repository.get("_artifacts"), dict)
    ):
        artifact_paths.extend(start_repository["_artifacts"].values())
    with _working_directory(repository_root):
        _ensure_distinct_artifacts(contract_path, package, artifacts)
        check_results = _execute_declared_checks(
            contract, package, repository_root, telemetry_path
        )
    repository = _repository_context(contract_path)
    foreign_changes = _foreign_change_report(
        repository,
        start_repository,
        package,
        artifact_paths,
    )
    failed_checks = [check for check in check_results if check["status"] != "pass"]
    if failed_checks:
        event = {
            "schema": TELEMETRY_SCHEMA,
            "event": "finish",
            "stage": stage,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "status": "failed",
            "task_id": contract["task_id"],
            "revision": contract["revision"],
            "package_id": package["id"],
            "contract_digest": digest,
            "result_status": "failed",
            "checks": check_results,
            "failed_checks": [check["id"] for check in failed_checks],
            "foreign_changes": foreign_changes,
            "accepted_result_published": False,
        }
        _append_telemetry(telemetry_path, event)
        failed_ids = ", ".join(check["id"] for check in failed_checks)
        raise StageError(f"declared check(s) failed or timed out: {failed_ids}")

    authoritative_checks = [
        {"id": check["id"], "status": "pass", "evidence": check["evidence"]}
        for check in check_results
    ]
    with _working_directory(repository_root):
        no_git_diff.build_diff(targets, baseline_path, diff_path)
        no_git_diff.build_changed_files(targets, baseline_path, actual_files0_path)
        normalized = validate_worker_result.validate_result(
            contract_path,
            result_path,
            package_id,
            actual_files0_path,
            authoritative_checks=authoritative_checks,
        )
    if emit_path is not None:
        validate_worker_result._atomic_emit(emit_path, normalized)

    event = {
        "schema": TELEMETRY_SCHEMA,
        "event": "finish",
        "stage": stage,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "status": "completed",
        "task_id": contract["task_id"],
        "revision": contract["revision"],
        "package_id": package["id"],
        "contract_digest": digest,
        "result_status": normalized["status"],
        "checks": check_results,
        "actual_changed_files": normalized["actual_changed_files"],
        "foreign_changes": foreign_changes,
        "accepted_result_published": emit_path is not None,
        "artifacts": {
            "diff": _path_key(diff_path),
            "actual_files0": _path_key(actual_files0_path),
            "accepted_result": _path_key(emit_path) if emit_path is not None else None,
        },
    }
    _append_telemetry(telemetry_path, event)

    bundle = _base_bundle(
        "finish", stage, contract_path, contract, package, telemetry_path, repository, digest
    )
    bundle["result_status"] = normalized["status"]
    bundle["foreign_changes"] = foreign_changes
    bundle["artifacts"] = {
        "diff": _path_key(diff_path),
        "actual_files0": _path_key(actual_files0_path),
        "accepted_result": _path_key(emit_path) if emit_path is not None else None,
    }
    bundle["diff"] = {"path": _path_key(diff_path)}
    bundle["inventory"] = {
        "path": _path_key(actual_files0_path),
        "format": "NUL-delimited",
        "actual_changed_files": normalized["actual_changed_files"],
    }
    bundle["result"] = normalized
    return bundle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    start = subparsers.add_parser("start", help="capture stage context and baseline")
    start.add_argument("--contract", required=True, metavar="JSON")
    start.add_argument("--package-id", required=True, metavar="ID")
    start.add_argument("--stage", default="implement", metavar="NAME")
    start.add_argument("--baseline", required=True, metavar="PATH")
    start.add_argument("--packet", "--worker-packet", dest="packet", required=True, metavar="PATH")
    start.add_argument("--telemetry", required=True, metavar="JSONL")

    finish = subparsers.add_parser("finish", help="build stage artifacts and validate result")
    finish.add_argument("--contract", required=True, metavar="JSON")
    finish.add_argument("--package-id", required=True, metavar="ID")
    finish.add_argument("--stage", default="implement", metavar="NAME")
    finish.add_argument("--baseline", required=True, metavar="PATH")
    finish.add_argument("--diff", required=True, metavar="PATH")
    finish.add_argument(
        "--actual-files0",
        "--changed-files0",
        "--actual-changed-files0",
        dest="actual_files0",
        required=True,
        metavar="PATH",
    )
    finish.add_argument("--result", required=True, metavar="JSON")
    finish.add_argument("--telemetry", required=True, metavar="JSONL")
    finish.add_argument("--emit", "--accepted-result", dest="emit", metavar="JSON")
    return parser


def _emit(bundle: Mapping[str, Any]) -> None:
    json.dump(bundle, sys.stdout, ensure_ascii=True, sort_keys=True)
    sys.stdout.write("\n")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "start":
            bundle = start_stage(
                Path(args.contract).resolve(),
                args.package_id,
                Path(args.baseline).resolve(),
                Path(args.packet).resolve(),
                Path(args.telemetry).resolve(),
                args.stage,
            )
        else:
            bundle = finish_stage(
                Path(args.contract).resolve(),
                args.package_id,
                Path(args.baseline).resolve(),
                Path(args.diff).resolve(),
                Path(args.actual_files0).resolve(),
                Path(args.result).resolve(),
                Path(args.telemetry).resolve(),
                Path(args.emit).resolve() if args.emit else None,
                args.stage,
            )
        _emit(bundle)
    except (
        OSError,
        UnicodeError,
        StageError,
        no_git_diff.NoGitDiffError,
        render_worker_packet.PacketError,
        task_contract.ContractError,
        validate_worker_result.ResultError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


start = start_stage
finish = finish_stage

__all__ = [
    "StageError",
    "build_parser",
    "finish",
    "finish_stage",
    "main",
    "start",
    "start_stage",
]
