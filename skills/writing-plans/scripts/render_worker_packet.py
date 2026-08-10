#!/usr/bin/env python3
"""Render contract-bound worker packages and retry deltas."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Mapping

try:
    from task_contract import ContractError, find_package, load_contract
except ImportError:  # pragma: no cover - supports package-style imports in callers
    from .task_contract import ContractError, find_package, load_contract


class PacketError(ValueError):
    """Raised when packet input does not match the supported contract."""


CONTRACT_PROTOCOL = "ofk.worker-result.v1"
CONTRACT_PACKET_PREFIX = f"Protocol: {CONTRACT_PROTOCOL}\n\n"
_INITIAL_PACKET_PREFIX = (
    CONTRACT_PACKET_PREFIX
    + "# Worker Package\n\n"
    "This packet contains one bounded implementation package.\n\n"
    "## Role Contract\n\n"
    "You are the assigned implementation worker. Read the declared context, "
    "change only the allowlisted files, and run the declared validation. "
    "Do not widen scope, alter contracts, or delegate.\n\n"
)
_RETRY_PACKET_PREFIX = (
    CONTRACT_PACKET_PREFIX
    + "# Worker Retry Delta\n\n"
    "This delta applies only to the selected contract package.\n\n"
    "## Role Contract\n\n"
    "Remain the assigned worker. Investigate only the reported failure and "
    "preserve the selected package scope and contracts.\n\n"
)

RETRY_KEYS = frozenset(
    (
        "owner",
        "fingerprint",
        "latest_validation_evidence",
        "changed_diff",
        "diff_reference",
        "revised_hypothesis",
        "consecutive_count",
        "reset_reason",
    )
)
RETRY_SCOPE_KEYS = frozenset(
    (
        "package",
        "scope",
        "contracts",
        "write_allowlist",
        "read_context",
        "non_scope",
        "objective",
        "goal",
        "steps",
        "validation",
        "evidence",
        "waves",
        "ledger",
    )
)
VOLATILE_KEY_PARTS = (
    "timestamp",
    "createdat",
    "updatedat",
    "startedat",
    "endedat",
    "uuid",
    "session",
    "sessionid",
    "requestid",
    "runid",
    "attemptid",
    "traceid",
    "hash",
)


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PacketError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise PacketError(f"invalid JSON constant: {value}")


def _is_volatile_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return any(part in normalized for part in VOLATILE_KEY_PARTS)


def _reject_volatile_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if _is_volatile_key(key):
                raise PacketError(f"volatile metadata field is not allowed: {key}")
            _reject_volatile_keys(child)
    elif isinstance(value, list):
        for child in value:
            _reject_volatile_keys(child)


def read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as stream:
            value = json.load(
                stream,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_json_constant,
            )
    except FileNotFoundError as exc:
        raise PacketError(f"input JSON not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PacketError(f"invalid input JSON: {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        raise PacketError(f"input JSON is not UTF-8: {path}") from exc
    except PacketError:
        raise
    except OSError as exc:
        raise PacketError(f"cannot read input JSON: {path}") from exc

    if not isinstance(value, dict):
        raise PacketError("input JSON must be an object")
    _reject_volatile_keys(value)
    return value


def _validate_keys(
    value: Mapping[str, Any],
    allowed: frozenset[str],
    required: frozenset[str],
    field: str,
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise PacketError(f"unknown {field} key(s): {', '.join(unknown)}")
    missing = sorted(required - set(value))
    if missing:
        raise PacketError(f"missing {field} key(s): {', '.join(missing)}")


def _required_line(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise PacketError(f"{field} must be a string")
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not value:
        raise PacketError(f"{field} must not be empty or whitespace-only")
    if "\n" in value:
        raise PacketError(f"{field} must be a single line")
    if "\x00" in value:
        raise PacketError(f"{field} must not contain NUL")
    return value


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise PacketError(f"{field} must be a string")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        raise PacketError(f"{field} must not be empty or whitespace-only")
    if "\x00" in normalized:
        raise PacketError(f"{field} must not contain NUL")
    return normalized


def _required_lines(value: Any, field: str, *, sort_items: bool) -> list[str]:
    if not isinstance(value, list):
        raise PacketError(f"{field} must be a list")
    if not value:
        raise PacketError(f"{field} must not be empty")
    values = [_required_line(item, f"{field}[{index}]") for index, item in enumerate(value)]
    return sorted(values) if sort_items else values


def _render_bullets(values: list[str]) -> str:
    return "\n".join(f"- {value}" for value in values)


def _render_numbered(values: list[str]) -> str:
    return "\n".join(f"{index}. {value}" for index, value in enumerate(values, start=1))


def _render_package_body(package: Mapping[str, Any]) -> str:
    scope = package["scope"]
    return (
        f"- Owner: {package['owner']}\n"
        + f"- Package: {package['id']}\n\n"
        + "### Objective\n\n"
        + f"{package['objective']}\n\n"
        + "### Scope\n\n"
        + "#### Write Allowlist\n\n"
        + _render_bullets(scope["write_allowlist"])
        + "\n\n#### Read Context\n\n"
        + _render_bullets(scope["read_context"])
        + "\n\n#### Non-Scope\n\n"
        + _render_bullets(scope["non_scope"])
        + "\n\n### Contracts\n\n"
        + _render_bullets(package["contracts"])
        + "\n\n### Ordered Steps\n\n"
        + _render_numbered(package["steps"])
        + "\n\n### Evidence\n\n"
        + _render_bullets(package["evidence"])
        + "\n"
    )


def _render_output_contract(contract: Mapping[str, Any], package: Mapping[str, Any]) -> str:
    example = {
        "schema": CONTRACT_PROTOCOL,
        "task_id": contract["task_id"],
        "revision": contract["revision"],
        "package_id": package["id"],
        "status": "passed|failed",
        "changed_files": ["repo/relative/path.py"],
        "delivered_behavior": "non-empty string",
        "checks": [
            {
                "id": "declared-check-id",
                "status": "pass|fail|not_run",
                "evidence": "non-empty string",
            }
        ],
        "assumptions": [],
        "residual_risks": [],
        "unrelated_failures": [],
        "failure": {
            "kind": "task_owned|environment",
            "check_id": "declared-check-id|null",
            "failure_class": "non-empty string",
            "stable_location": "non-empty string",
            "normalized_message": "non-empty string",
            "hypothesis": "non-empty string",
            "consecutive_count": 0,
            "reset_reason": "non-empty string|null",
            "diff_reference": "non-empty string|null",
        },
    }
    return (
        "## Output Contract\n\n"
        "Return exactly one JSON object, with no Markdown fences or extra prose, "
        "using these exact fields. The identity values are fixed by this packet; "
        "checks must contain exactly one entry for every declared Check ID.\n\n"
        "```json\n"
        + json.dumps(example, ensure_ascii=True, indent=2)
        + "\n```\n\n"
        "`passed` requires every check to be `pass` and omits `failure`. "
        "`failed` requires a `fail` or `not_run` check and the complete `failure` object.\n\n"
    )


def _render_contract_header(
    contract: Mapping[str, Any], package: Mapping[str, Any], *, retry: bool
) -> str:
    check_lines = [
        f"{index}. {entry['id']}: {entry['command']}"
        for index, entry in enumerate(package["validation"], start=1)
    ]
    prefix = _RETRY_PACKET_PREFIX if retry else _INITIAL_PACKET_PREFIX
    return (
        prefix
        + _render_output_contract(contract, package)
        + "## Check IDs\n\n"
        + "\n".join(check_lines)
        + "\n\n"
    )


def _normalize_retry(value: Mapping[str, Any], *, expected_owner: str) -> dict[str, Any]:
    if set(value) & RETRY_SCOPE_KEYS:
        raise PacketError("retry input cannot replace scope or contracts")
    required = frozenset(RETRY_KEYS - {"reset_reason", "changed_diff", "diff_reference"})
    _validate_keys(value, RETRY_KEYS, required, "retry input")

    diff_keys = set(value) & {"changed_diff", "diff_reference"}
    if len(diff_keys) != 1:
        raise PacketError("retry input must provide exactly one of changed_diff or diff_reference")

    owner = _required_line(value["owner"], "retry input.owner")
    if owner != expected_owner:
        raise PacketError("retry input.owner does not match the canonical package owner")

    count = value["consecutive_count"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise PacketError("retry input.consecutive_count must be a non-negative integer")

    reset_reason = None
    if "reset_reason" in value:
        reset_reason = _required_line(value["reset_reason"], "retry input.reset_reason")
    elif count == 0:
        raise PacketError("retry input.reset_reason is required when consecutive_count is 0")

    result: dict[str, Any] = {
        "owner": owner,
        "fingerprint": _required_line(value["fingerprint"], "retry input.fingerprint"),
        "latest_validation_evidence": _required_lines(
            value["latest_validation_evidence"],
            "retry input.latest_validation_evidence",
            sort_items=True,
        ),
        "revised_hypothesis": _required_line(
            value["revised_hypothesis"], "retry input.revised_hypothesis"
        ),
        "consecutive_count": count,
        "reset_reason": reset_reason,
    }
    if "changed_diff" in value:
        result["changed_diff"] = _required_text(value["changed_diff"], "retry input.changed_diff")
    else:
        result["diff_reference"] = _required_line(
            value["diff_reference"], "retry input.diff_reference"
        )
    return result


def _load_approved_contract(contract_path: Path, approved_contract_path: Path) -> dict[str, Any]:
    try:
        current = load_contract(contract_path)
        approved = load_contract(approved_contract_path)
    except ContractError as exc:
        raise PacketError(str(exc)) from exc
    if current != approved:
        raise PacketError("current and approved contracts do not match after normalization")
    return current


def _package_for_rendering(
    contract_path: Path, approved_contract_path: Path, package_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    contract = _load_approved_contract(contract_path, approved_contract_path)
    try:
        package = find_package(contract, package_id)
    except ContractError as exc:
        raise PacketError(str(exc)) from exc
    return contract, package


def render_contract_initial(contract_path: Path, approved_contract_path: Path, package_id: str) -> str:
    """Render one package from equal normalized current and approved contracts."""

    contract, package = _package_for_rendering(contract_path, approved_contract_path, package_id)
    return (
        _render_contract_header(contract, package, retry=False)
        + "## Worker Package\n\n"
        + _render_package_body(package)
    )


def _diff_fence(diff: str) -> str:
    longest = 0
    for line in diff.splitlines():
        match = re.match(r"^[ \t]*(`{3,})", line)
        if match:
            longest = max(longest, len(match.group(1)))
    fence = "`" * max(3, longest + 1)
    body = diff if diff.endswith("\n") else diff + "\n"
    return f"{fence}diff\n{body}{fence}"


def _render_retry_delta(normalized: Mapping[str, Any]) -> str:
    result = (
        "## Retry Delta\n\n"
        + f"- Owner: {normalized['owner']}\n\n"
        + "### Failure Fingerprint\n\n"
        + f"{normalized['fingerprint']}\n\n"
        + "### Latest Validation Evidence\n\n"
        + _render_bullets(normalized["latest_validation_evidence"])
        + "\n\n### Changed Diff\n\n"
    )
    if "changed_diff" in normalized:
        result += _diff_fence(normalized["changed_diff"])
    else:
        result += f"Reference: {normalized['diff_reference']}"
    result += (
        "\n\n### Revised Hypothesis\n\n"
        + f"{normalized['revised_hypothesis']}\n\n"
        + "### Consecutive Count\n\n"
        + f"{normalized['consecutive_count']}\n"
    )
    if normalized["reset_reason"] is not None:
        result += "\n### Reset Reason\n\n" + normalized["reset_reason"] + "\n"
    return result


def _read_initial_package(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PacketError(f"initial package not found: {path}") from exc
    except UnicodeDecodeError as exc:
        raise PacketError(f"initial package is not UTF-8: {path}") from exc
    except OSError as exc:
        raise PacketError(f"cannot read initial package: {path}") from exc


def render_retry(
    contract_path: Path,
    approved_contract_path: Path,
    package_id: str,
    retry_input_path: Path,
    initial_package_path: Path,
) -> str:
    """Render a retry only when its authoritative initial packet is canonical."""

    contract, package = _package_for_rendering(contract_path, approved_contract_path, package_id)
    canonical = (
        _render_contract_header(contract, package, retry=False)
        + "## Worker Package\n\n"
        + _render_package_body(package)
    )
    if _read_initial_package(initial_package_path) != canonical:
        raise PacketError("initial package does not exactly match the canonical package")
    normalized = _normalize_retry(read_json(retry_input_path), expected_owner=package["owner"])
    return _render_contract_header(contract, package, retry=True) + _render_retry_delta(normalized)


def atomic_write(path: Path, content: str) -> None:
    """Publish content without exposing a partial or failed replacement."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _paths_collide(first: Path, second: Path) -> bool:
    try:
        if first.resolve(strict=False) == second.resolve(strict=False):
            return True
    except (OSError, RuntimeError) as exc:
        raise PacketError(f"cannot resolve packet path: {exc}") from exc

    try:
        return os.path.samefile(first, second)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise PacketError(f"cannot compare packet paths: {exc}") from exc


def _reject_output_collisions(output_path: Path, sources: list[tuple[str, Path]]) -> None:
    for label, source in sources:
        if _paths_collide(output_path, source):
            raise PacketError(f"output path collides with {label}: {source}")


def render_to_path(
    mode: str,
    contract_path: Path,
    approved_contract_path: Path,
    package_id: str,
    output_path: Path,
    *,
    retry_input_path: Path | None = None,
    initial_package_path: Path | None = None,
) -> None:
    if mode not in {"initial", "retry"}:
        raise PacketError(f"unknown mode: {mode}")
    if mode == "initial" and (retry_input_path is not None or initial_package_path is not None):
        raise PacketError("retry inputs are valid only for retry mode")
    if mode == "retry" and retry_input_path is None:
        raise PacketError("retry mode requires --retry-input")
    if mode == "retry" and initial_package_path is None:
        raise PacketError("retry mode requires --initial-package")

    sources = [
        ("contract JSON", contract_path),
        ("approved contract JSON", approved_contract_path),
    ]
    if retry_input_path is not None:
        sources.append(("retry input JSON", retry_input_path))
    if initial_package_path is not None:
        sources.append(("initial package", initial_package_path))
    _reject_output_collisions(output_path, sources)

    if mode == "initial":
        content = render_contract_initial(contract_path, approved_contract_path, package_id)
    else:
        if retry_input_path is None or initial_package_path is None:  # pragma: no cover
            raise PacketError("retry mode requires retry inputs")
        content = render_retry(
            contract_path,
            approved_contract_path,
            package_id,
            retry_input_path,
            initial_package_path,
        )
    atomic_write(output_path, content)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("initial", "retry"))
    parser.add_argument("--mode", choices=("initial", "retry"))
    parser.add_argument("--contract", required=True, metavar="JSON")
    parser.add_argument("--approved-contract", required=True, metavar="JSON")
    parser.add_argument("--package-id", required=True, metavar="ID")
    parser.add_argument("--retry-input", metavar="JSON")
    parser.add_argument("--output", required=True, metavar="PACKET")
    parser.add_argument("--initial-package", metavar="PACKET")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command and args.mode and args.command != args.mode:
        parser.error("positional mode and --mode disagree")
    mode = args.mode or args.command or "initial"
    if mode == "initial":
        if args.retry_input is not None:
            parser.error("--retry-input is valid only for retry mode")
        if args.initial_package is not None:
            parser.error("--initial-package is valid only for retry mode")
    else:
        if args.retry_input is None:
            parser.error("retry mode requires --retry-input")
        if args.initial_package is None:
            parser.error("retry mode requires --initial-package")

    try:
        render_to_path(
            mode,
            Path(args.contract),
            Path(args.approved_contract),
            args.package_id,
            Path(args.output),
            retry_input_path=Path(args.retry_input) if args.retry_input else None,
            initial_package_path=Path(args.initial_package) if args.initial_package else None,
        )
    except (OSError, PacketError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
