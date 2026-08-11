#!/usr/bin/env python3
"""Create or update a deterministic reviewer handoff packet."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "writing-plans" / "scripts"))
try:
    from task_contract import ContractError, find_package, load_contract
except ImportError:  # pragma: no cover - supports package-style imports in callers
    from .task_contract import ContractError, find_package, load_contract


TITLE = "Reviewer Task"
SECTION_NAMES = (
    "Task Contract",
    "Completed Packages",
    "Change Inventory",
    "Relevant Contracts And Callers",
    "Current Diff",
    "Validation Ledger",
    "Browser Evidence",
    "Known Gaps And Risks",
    "Review Contract",
    "Update Log",
)
SECTION_SET = frozenset(SECTION_NAMES)
SECTION_LINES = frozenset(f"## {name}".encode("utf-8") for name in SECTION_NAMES)
TITLE_LINE = f"# {TITLE}".encode("utf-8")
HEADING_RE = re.compile(rb"^(#{1,6})[ \t]+(.*?)[ \t]*$")
FENCE_RE = re.compile(rb"^[ \t]{0,3}(`{3,}|~{3,})")
BACKTICK_FENCE_RE = re.compile(rb"^[ \t]{0,3}(`{3,})")


class UpdateError(ValueError):
    """Raised for invalid packet topology or update data."""


@dataclass(frozen=True)
class Heading:
    level: int
    raw: bytes
    start: int
    line_end: int


@dataclass(frozen=True)
class SectionSpan:
    name: str
    body_start: int
    body_end: int


@dataclass(frozen=True)
class Packet:
    data: bytes
    sections: tuple[SectionSpan, ...]

    def section(self, name: str) -> SectionSpan:
        for section in self.sections:
            if section.name == name:
                return section
        raise UpdateError(f"missing packet section: {name}")


def _iter_lines(data: bytes):
    start = 0
    while start < len(data):
        newline = data.find(b"\n", start)
        if newline == -1:
            yield start, len(data), data[start:]
            return
        content = data[start:newline]
        if content.endswith(b"\r"):
            content = content[:-1]
        yield start, newline + 1, content
        start = newline + 1


def _fence_closes(content: bytes, marker: bytes) -> bool:
    character = re.escape(marker[:1])
    pattern = rb"^[ \t]{0,3}" + character + rb"{" + str(len(marker)).encode() + rb",}[ \t]*$"
    return re.fullmatch(pattern, content) is not None


def _heading_events(data: bytes) -> list[Heading]:
    events: list[Heading] = []
    fence: bytes | None = None
    for start, line_end, content in _iter_lines(data):
        if fence is not None:
            if _fence_closes(content, fence):
                fence = None
            continue

        fence_match = FENCE_RE.match(content)
        if fence_match is not None:
            fence = fence_match.group(1)
            continue

        match = HEADING_RE.fullmatch(content)
        if match is not None:
            events.append(Heading(len(match.group(1)), content, start, line_end))
    return events


def _heading_label(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")[:80]


def _after_header_blank(data: bytes, offset: int) -> int:
    if data.startswith(b"\r\n", offset):
        return offset + 2
    if data.startswith(b"\n", offset):
        return offset + 1
    return offset


def _before_section_separator(data: bytes, boundary: int, *, last: bool) -> int:
    if last:
        if data[:boundary].endswith(b"\r\n"):
            return boundary - 2
        if data[:boundary].endswith(b"\n"):
            return boundary - 1
        return boundary
    if data[:boundary].endswith(b"\r\n\r\n"):
        return boundary - 4
    if data[:boundary].endswith(b"\n\n"):
        return boundary - 2
    return boundary


def parse_packet(data: bytes) -> Packet:
    """Validate packet topology and return byte spans for section bodies."""

    events = _heading_events(data)
    if not events or events[0].start != 0 or events[0].level != 1 or events[0].raw != TITLE_LINE:
        raise UpdateError("packet must start with '# Reviewer Task'")

    for event in events[1:]:
        if event.level == 1:
            raise UpdateError(f"unknown or duplicate heading: {_heading_label(event.raw)}")
        if event.level == 2 and event.raw not in SECTION_LINES:
            raise UpdateError(f"unknown heading: {_heading_label(event.raw)}")

    section_events = [event for event in events[1:] if event.level == 2]
    names = [event.raw[3:].decode("utf-8") for event in section_events]
    duplicates = [name for name in SECTION_NAMES if names.count(name) > 1]
    missing = [name for name in SECTION_NAMES if name not in names]
    if duplicates or missing:
        detail: list[str] = []
        if duplicates:
            detail.append("duplicate=" + ",".join(duplicates))
        if missing:
            detail.append("missing=" + ",".join(missing))
        raise UpdateError("invalid packet section topology (" + "; ".join(detail) + ")")
    if names != list(SECTION_NAMES):
        raise UpdateError("packet sections are out of order")

    spans: list[SectionSpan] = []
    for index, event in enumerate(section_events):
        boundary = section_events[index + 1].start if index + 1 < len(section_events) else len(data)
        body_start = _after_header_blank(data, event.line_end)
        body_end = _before_section_separator(data, boundary, last=index == len(section_events) - 1)
        if body_end < body_start:
            raise UpdateError(f"invalid body boundary for section: {names[index]}")
        spans.append(SectionSpan(names[index], body_start, body_end))
    return Packet(data, tuple(spans))


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def read_updates(path: Path) -> dict[str, Any]:
    try:
        if str(path) == "-":
            value = json.load(
                sys.stdin,
                object_pairs_hook=_object_pairs,
                parse_constant=_reject_json_constant,
            )
        else:
            with path.open("r", encoding="utf-8") as stream:
                value = json.load(
                    stream,
                    object_pairs_hook=_object_pairs,
                    parse_constant=_reject_json_constant,
                )
    except FileNotFoundError as exc:
        raise UpdateError(f"updates file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise UpdateError(f"invalid updates JSON: {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        raise UpdateError(f"updates file is not UTF-8: {path}") from exc
    except ValueError as exc:
        raise UpdateError(str(exc)) from exc
    except OSError as exc:
        raise UpdateError(f"cannot read updates file: {path}") from exc

    if not isinstance(value, dict):
        raise UpdateError("updates JSON must be an object")
    return value


def _validate_update_keys(updates: dict[str, Any], *, initial: bool) -> None:
    unknown = [key for key in updates if key not in SECTION_SET]
    if unknown:
        raise UpdateError("unknown heading key: " + ", ".join(map(str, unknown)))
    if initial:
        missing = [name for name in SECTION_NAMES if name not in updates]
        if missing:
            raise UpdateError("incomplete initial creation; missing: " + ", ".join(missing))


def _read_diff_fence(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        raise UpdateError("Current Diff file value must be a non-empty string")
    try:
        content = Path(value).read_bytes()
    except FileNotFoundError as exc:
        raise UpdateError(f"diff file not found: {value}") from exc
    except (OSError, ValueError) as exc:
        raise UpdateError(f"cannot read diff file: {value}") from exc
    if not content.strip():
        raise UpdateError("diff file must not be empty or whitespace-only")
    longest_fence = 0
    for _, _, line in _iter_lines(content):
        match = BACKTICK_FENCE_RE.match(line)
        if match is not None:
            longest_fence = max(longest_fence, len(match.group(1)))
    fence = b"`" * max(3, longest_fence + 1)
    suffix = b"" if content.endswith(b"\n") else b"\n"
    return fence + b"diff\n" + content + suffix + fence


def _normalize_diff_path(value: str) -> str:
    path = value
    if path.startswith(("a/", "b/")):
        path = path[2:]
    if (
        not path
        or path.startswith("/")
        or "\\" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise UpdateError(f"diff contains an invalid path: {value}")
    return path


def _diff_paths(diff_path: Path) -> set[str]:
    try:
        content = diff_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise UpdateError(f"diff file not found: {diff_path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise UpdateError(f"cannot read diff file: {diff_path}") from exc

    paths: set[str] = set()
    for line in content.splitlines():
        if line.startswith(("--- ", "+++ ")):
            value = line[4:].split("\t", 1)[0]
            if value != "/dev/null":
                paths.add(_normalize_diff_path(value))
        elif line.startswith("diff --git "):
            fields = line.split(" ")
            if len(fields) == 4:
                for value in fields[2:]:
                    paths.add(_normalize_diff_path(value))
    return paths


def _prepare_replacement(name: str, value: Any, *, initial: bool, existing_body: bytes | None) -> bytes:
    if isinstance(value, str):
        if not value.strip():
            raise UpdateError(f"value for {name} must not be empty or whitespace-only")
        return value.encode("utf-8")
    if not isinstance(value, dict):
        raise UpdateError(f"value for {name} must be a string or supported object")

    keys = set(value)
    if keys == {"file"}:
        if name != "Current Diff":
            raise UpdateError('{"file": ...} is supported only for Current Diff')
        return _read_diff_fence(value["file"])

    if keys == {"append"}:
        if initial:
            raise UpdateError("append is only valid for an existing packet")
        append_value = value["append"]
        if not isinstance(append_value, str):
            raise UpdateError(f"append value for {name} must be a string")
        if not append_value.strip():
            raise UpdateError(f"append value for {name} must not be empty")
        if existing_body is None:
            raise UpdateError(f"missing existing body for {name}")
        separator = b"" if not existing_body or existing_body.endswith((b"\n", b"\r")) else b"\n"
        return existing_body + separator + append_value.encode("utf-8")

    raise UpdateError(f"invalid object value for {name}")


def _render_initial(updates: dict[str, Any]) -> bytes:
    _validate_update_keys(updates, initial=True)
    replacements = {
        name: _prepare_replacement(name, updates[name], initial=True, existing_body=None)
        for name in SECTION_NAMES
    }
    chunks = [TITLE_LINE + b"\n\n"]
    for index, name in enumerate(SECTION_NAMES):
        chunks.extend(
            (
                f"## {name}\n\n".encode("utf-8"),
                replacements[name],
                b"\n\n" if index < len(SECTION_NAMES) - 1 else b"\n",
            )
        )
    result = b"".join(chunks)
    parse_packet(result)
    return result


def _render_incremental(data: bytes, updates: dict[str, Any]) -> bytes:
    _validate_update_keys(updates, initial=False)
    packet = parse_packet(data)
    replacements: dict[str, bytes] = {}
    for name, value in updates.items():
        section = packet.section(name)
        existing_body = data[section.body_start : section.body_end]
        replacements[name] = _prepare_replacement(
            name,
            value,
            initial=False,
            existing_body=existing_body,
        )

    chunks: list[bytes] = []
    cursor = 0
    for section in packet.sections:
        if section.name not in replacements:
            continue
        chunks.append(data[cursor : section.body_start])
        chunks.append(replacements[section.name])
        cursor = section.body_end
    chunks.append(data[cursor:])
    result = b"".join(chunks)
    parse_packet(result)
    return result


def atomic_replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def update_packet(packet_path: Path, updates_path: Path) -> None:
    updates = read_updates(updates_path)
    if packet_path.exists():
        try:
            current = packet_path.read_bytes()
        except OSError as exc:
            raise UpdateError(f"cannot read packet: {packet_path}") from exc
        result = _render_incremental(current, updates)
    else:
        result = _render_initial(updates)
    atomic_replace(packet_path, result)


def _read_object(path: Path) -> dict[str, Any]:
    value = read_updates(path)
    if not isinstance(value, dict):  # read_updates already enforces this
        raise UpdateError(f"JSON object required: {path}")
    return value


def _structured_updates(
    contract_path: Path,
    worker_result_path: Path,
    diff_path: Path,
    semantic: dict[str, str] | None = None,
) -> dict[str, Any]:
    try:
        contract = load_contract(contract_path)
        package = None
    except ContractError as exc:
        raise UpdateError(str(exc)) from exc
    result = _read_object(worker_result_path)
    if result.get("schema") != "ofk.worker-result.v2":
        raise UpdateError("structured handoff requires an accepted ofk.worker-result.v2 result")
    if result.get("status") != "passed":
        raise UpdateError("structured handoff requires a passed worker result")
    if result.get("task_id") != contract.get("task_id"):
        raise UpdateError("worker result task_id does not match the task")
    if result.get("revision") != contract.get("revision"):
        raise UpdateError("worker result revision does not match the task")
    if "consecutive_count" in result or (
        isinstance(result.get("failure"), dict) and "consecutive_count" in result["failure"]
    ):
        raise UpdateError("worker result contains retired consecutive_count")
    actual_changed_files = result.get("actual_changed_files")
    if not isinstance(actual_changed_files, list):
        raise UpdateError("accepted worker result must contain actual_changed_files")
    package_id = result.get("package_id")
    try:
        package = find_package(contract, package_id)
    except ContractError as exc:
        raise UpdateError(str(exc)) from exc
    if package is None:
        raise UpdateError("worker result package is absent from the task")
    actual_paths = {str(path) for path in actual_changed_files}
    diff_paths = _diff_paths(diff_path)
    if diff_paths != actual_paths:
        missing = sorted(actual_paths - diff_paths)
        extra = sorted(diff_paths - actual_paths)
        details = []
        if missing:
            details.append("missing from diff: " + ", ".join(missing))
        if extra:
            details.append("not in canonical actual inventory: " + ", ".join(extra))
        raise UpdateError(
            "diff paths disagree with canonical actual inventory (" + "; ".join(details) + ")"
        )
    machine = {
        "Task Contract": json.dumps(contract, ensure_ascii=False, indent=2, sort_keys=True),
        "Completed Packages": json.dumps(
            [{"id": package_id, "status": result.get("status"), "delivered_behavior": result.get("delivered_behavior")}],
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        "Change Inventory": "\n".join(sorted(actual_changed_files)) or "(none)",
        "Current Diff": {"file": str(diff_path)},
        "Validation Ledger": json.dumps(result.get("checks", []), ensure_ascii=False, indent=2, sort_keys=True),
        "Review Contract": json.dumps(
            {
                "task_id": contract.get("task_id"),
                "revision": contract.get("revision"),
                "package_id": package_id,
                "flow_mode": contract.get("flow_mode", "fast"),
                "objective": package.get("objective"),
                "contracts": package.get("contracts"),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        "Update Log": "Structured projection from the task and accepted worker result.",
    }
    if semantic:
        allowed_semantic = {
            "Relevant Contracts And Callers",
            "Browser Evidence",
            "Known Gaps And Risks",
        }
        unknown = sorted(set(semantic) - allowed_semantic)
        if unknown:
            raise UpdateError("structured semantic update has unknown section(s): " + ", ".join(unknown))
        for name, value in semantic.items():
            if not isinstance(value, str) or not value.strip():
                raise UpdateError(f"structured section {name} must be non-empty text")
            machine[name] = value
    return machine


def update_structured_packet(
    packet_path: Path,
    contract_path: Path,
    worker_result_path: Path,
    diff_path: Path,
    semantic: dict[str, str] | None = None,
) -> None:
    updates = _structured_updates(contract_path, worker_result_path, diff_path, semantic)
    if packet_path.exists():
        current = packet_path.read_bytes()
        updates["Update Log"] = {"append": "Structured handoff projection refreshed."}
        result = _render_incremental(current, updates)
    else:
        required_semantic = {
            "Relevant Contracts And Callers",
            "Browser Evidence",
            "Known Gaps And Risks",
        }
        missing = sorted(required_semantic - set(semantic or {}))
        if missing:
            raise UpdateError(
                "structured initial creation requires explicit sections: " + ", ".join(missing)
            )
        for name in SECTION_NAMES:
            updates.setdefault(name, "No evidence supplied.")
        result = _render_initial(updates)
    atomic_replace(packet_path, result)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", required=True, metavar="PATH")
    parser.add_argument("--updates", metavar="PATH", help="JSON updates path or - for stdin")
    parser.add_argument("--structured", action="store_true")
    parser.add_argument("--contract", metavar="JSON")
    parser.add_argument("--worker-result", metavar="JSON")
    parser.add_argument("--diff", metavar="PATH")
    parser.add_argument("--contracts", "--relevant-contracts-and-callers", dest="contracts")
    parser.add_argument("--browser-evidence", dest="browser_evidence")
    parser.add_argument("--known-gaps", "--known-gaps-and-risks", dest="known_gaps")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.structured or args.contract or args.worker_result or args.diff:
            if not all((args.contract, args.worker_result, args.diff)):
                raise UpdateError("structured mode requires task, worker result, and diff")
            semantic = {
                name: value
                for name, value in (
                    ("Relevant Contracts And Callers", args.contracts),
                    ("Browser Evidence", args.browser_evidence),
                    ("Known Gaps And Risks", args.known_gaps),
                )
                if value is not None
            }
            update_structured_packet(
                Path(args.packet),
                Path(args.contract),
                Path(args.worker_result),
                Path(args.diff),
                semantic,
            )
        else:
            if args.updates is None:
                raise UpdateError("--updates is required outside structured mode")
            update_packet(Path(args.packet), Path(args.updates))
    except (OSError, UnicodeError, UpdateError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
