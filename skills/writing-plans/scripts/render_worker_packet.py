#!/usr/bin/env python3
"""Render deterministic worker packages and compact retry deltas."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Mapping


class PacketError(ValueError):
    """Raised when packet input does not match the supported contract."""


INITIAL_HEADER = (
    "# Worker Package\n\n"
    "This packet contains one bounded implementation package.\n\n"
    "## Role Contract\n\n"
    "You are the assigned implementation worker. Read the declared context, "
    "change only the allowlisted files, and run the declared validation. "
    "Do not widen scope, alter contracts, or delegate.\n\n"
    "## Output Contract\n\n"
    "Return a handoff of at most 1500 characters. Report changed files, "
    "delivered behavior, exact validation results, assumptions, residual risk, "
    "and unrelated failures. For task-owned failures, include the normalized "
    "fingerprint, current hypothesis, consecutive count, and reset reason.\n\n"
    "## Worker Package\n\n"
)

RETRY_HEADER = (
    "# Worker Retry Delta\n\n"
    "This delta applies only to an existing worker package owned by the same role.\n\n"
    "## Role Contract\n\n"
    "Remain the original assigned worker. Investigate only the reported failure "
    "and preserve the original package scope and contracts.\n\n"
    "## Output Contract\n\n"
    "Return only the changed failure, validation, diff, hypothesis, and retry "
    "state. Do not restate the original package.\n\n"
    "## Retry Delta\n\n"
)

INITIAL_TOP_KEYS = frozenset(("owner", "package"))
PACKAGE_KEYS = frozenset(
    ("id", "objective", "scope", "contracts", "steps", "evidence", "validation")
)
SCOPE_KEYS = frozenset(("write_allowlist", "read_context", "non_scope"))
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


def _require_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PacketError(f"{field} must be an object")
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


def _normalize_initial(value: Mapping[str, Any]) -> dict[str, Any]:
    _validate_keys(value, INITIAL_TOP_KEYS, INITIAL_TOP_KEYS, "initial")
    owner = _required_line(value["owner"], "owner")
    package = _require_object(value["package"], "package")
    _validate_keys(package, PACKAGE_KEYS, PACKAGE_KEYS, "package")

    scope = _require_object(package["scope"], "package.scope")
    _validate_keys(scope, SCOPE_KEYS, SCOPE_KEYS, "package.scope")

    return {
        "owner": owner,
        "package": {
            "id": _required_line(package["id"], "package.id"),
            "objective": _required_line(package["objective"], "package.objective"),
            "scope": {
                "write_allowlist": _required_lines(
                    scope["write_allowlist"],
                    "package.scope.write_allowlist",
                    sort_items=True,
                ),
                "read_context": _required_lines(
                    scope["read_context"],
                    "package.scope.read_context",
                    sort_items=True,
                ),
                "non_scope": _required_lines(
                    scope["non_scope"],
                    "package.scope.non_scope",
                    sort_items=True,
                ),
            },
            "contracts": _required_lines(package["contracts"], "package.contracts", sort_items=True),
            "steps": _required_lines(package["steps"], "package.steps", sort_items=False),
            "evidence": _required_lines(package["evidence"], "package.evidence", sort_items=True),
            "validation": _required_lines(
                package["validation"],
                "package.validation",
                sort_items=True,
            ),
        },
    }


def _normalize_retry(value: Mapping[str, Any], *, expected_owner: str | None) -> dict[str, Any]:
    if set(value) & RETRY_SCOPE_KEYS:
        raise PacketError("retry delta cannot replace scope or contracts")
    required = frozenset(RETRY_KEYS - {"reset_reason", "changed_diff", "diff_reference"})
    _validate_keys(value, RETRY_KEYS, required, "retry")

    diff_keys = set(value) & {"changed_diff", "diff_reference"}
    if len(diff_keys) != 1:
        raise PacketError("retry must provide exactly one of changed_diff or diff_reference")

    owner = _required_line(value["owner"], "owner")
    if expected_owner is not None and owner != expected_owner:
        raise PacketError("retry owner does not match the initial package owner")

    count = value["consecutive_count"]
    if isinstance(count, bool) or not isinstance(count, int):
        raise PacketError("consecutive_count must be a non-negative integer")
    if count < 0:
        raise PacketError("consecutive_count must be a non-negative integer")

    reset_reason = None
    if "reset_reason" in value:
        reset_reason = _required_line(value["reset_reason"], "reset_reason")
    elif count == 0:
        raise PacketError("reset_reason is required when consecutive_count is 0")

    result: dict[str, Any] = {
        "owner": owner,
        "fingerprint": _required_line(value["fingerprint"], "fingerprint"),
        "latest_validation_evidence": _required_lines(
            value["latest_validation_evidence"],
            "latest_validation_evidence",
            sort_items=True,
        ),
        "revised_hypothesis": _required_line(value["revised_hypothesis"], "revised_hypothesis"),
        "consecutive_count": count,
        "reset_reason": reset_reason,
    }
    if "changed_diff" in value:
        result["changed_diff"] = _required_text(value["changed_diff"], "changed_diff")
    else:
        result["diff_reference"] = _required_line(value["diff_reference"], "diff_reference")
    return result


def render_initial(value: Mapping[str, Any]) -> str:
    """Return a deterministic initial packet for exactly one package."""

    normalized = _normalize_initial(value)
    owner = normalized["owner"]
    package = normalized["package"]
    scope = package["scope"]
    return (
        INITIAL_HEADER
        + f"- Owner: {owner}\n"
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
        + "\n\n### Validation\n\n"
        + _render_bullets(package["validation"])
        + "\n"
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


def render_retry(value: Mapping[str, Any], *, expected_owner: str | None = None) -> str:
    """Return only the retry delta, optionally checking the original owner."""

    normalized = _normalize_retry(value, expected_owner=expected_owner)
    result = (
        RETRY_HEADER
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


def read_initial_owner(path: Path) -> str:
    try:
        data = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PacketError(f"initial package not found: {path}") from exc
    except UnicodeDecodeError as exc:
        raise PacketError(f"initial package is not UTF-8: {path}") from exc
    except OSError as exc:
        raise PacketError(f"cannot read initial package: {path}") from exc

    if not data.startswith(INITIAL_HEADER):
        raise PacketError("initial package does not match the worker packet format")
    marker = "- Owner: "
    owner_start = data.find(marker, len(INITIAL_HEADER))
    if owner_start == -1:
        raise PacketError("initial package is missing its owner")
    owner_start += len(marker)
    owner_end = data.find("\n", owner_start)
    if owner_end == -1:
        raise PacketError("initial package has an invalid owner line")
    return _required_line(data[owner_start:owner_end], "initial package owner")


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


def _reject_output_collisions(
    output_path: Path,
    input_path: Path,
    initial_package: Path | None,
) -> None:
    sources = [("input JSON", input_path)]
    if initial_package is not None:
        sources.append(("initial package", initial_package))
    for label, source in sources:
        if _paths_collide(output_path, source):
            raise PacketError(f"output path collides with {label}: {source}")


def render_to_path(
    mode: str,
    input_path: Path,
    output_path: Path,
    *,
    initial_package: Path | None = None,
) -> None:
    if mode == "initial":
        if initial_package is not None:
            raise PacketError("--initial-package is valid only for retry mode")
    elif mode == "retry":
        if initial_package is None:
            raise PacketError("retry mode requires --initial-package")
    else:
        raise PacketError(f"unknown mode: {mode}")

    _reject_output_collisions(output_path, input_path, initial_package)
    value = read_json(input_path)
    if mode == "initial":
        content = render_initial(value)
    else:
        expected_owner = read_initial_owner(initial_package)
        content = render_retry(value, expected_owner=expected_owner)
    atomic_write(output_path, content)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("initial", "retry"))
    parser.add_argument("--mode", choices=("initial", "retry"))
    parser.add_argument("--input", required=True, metavar="JSON")
    parser.add_argument("--output", required=True, metavar="PACKET")
    parser.add_argument(
        "--initial-package",
        "--initial",
        dest="initial_package",
        metavar="PACKET",
        help="existing initial packet required in retry mode",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command and args.mode and args.command != args.mode:
        parser.error("positional mode and --mode disagree")
    mode = args.mode or args.command
    if mode is None:
        parser.error("provide a mode as initial/retry or with --mode")
    try:
        render_to_path(
            mode,
            Path(args.input),
            Path(args.output),
            initial_package=Path(args.initial_package) if args.initial_package else None,
        )
    except (OSError, PacketError, UnicodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
