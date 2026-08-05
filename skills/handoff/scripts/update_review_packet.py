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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", required=True, metavar="PATH")
    parser.add_argument("--updates", required=True, metavar="PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        update_packet(Path(args.packet), Path(args.updates))
    except (OSError, UnicodeError, UpdateError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
