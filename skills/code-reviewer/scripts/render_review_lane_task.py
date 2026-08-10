#!/usr/bin/env python3
"""Render a self-contained, schema-bound external review task."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tempfile
import sys


SCHEMA_ID = "ofk.review-lane-result.v1"
LANES = {"sol", "deepseek", "glm"}
MODES = {"premortem", "simple", "ordinary", "strong", "fast", "guarded", "strict"}


class RenderError(ValueError):
    pass


def _read(path: Path) -> bytes:
    try:
        value = path.read_bytes()
    except OSError as exc:
        raise RenderError(f"cannot read {path}") from exc
    try:
        value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RenderError(f"{path} is not UTF-8") from exc
    if not value.strip():
        raise RenderError(f"{path} must not be empty")
    return value


def _schema(path: Path) -> bytes:
    data = _read(path)
    try:
        value = json.loads(data.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RenderError("review schema is malformed") from exc
    if not isinstance(value, dict) or value.get("$id") != SCHEMA_ID:
        raise RenderError("review schema identity does not match ofk.review-lane-result.v1")
    return data


def render_task(
    packet_path: Path,
    schema_path: Path,
    output_path: Path,
    *,
    lane: str,
    assignment: str,
    task_id: str | None = None,
    revision: int | None = None,
    round_number: int | None = None,
    mode: str | None = None,
) -> None:
    if lane not in LANES:
        raise RenderError("lane must be sol, deepseek, or glm")
    if mode is not None and mode not in MODES:
        raise RenderError("mode is not a supported review mode")
    if not isinstance(assignment, str) or not assignment.strip() or "\x00" in assignment:
        raise RenderError("assignment must be non-empty UTF-8 text")
    packet = _read(packet_path)
    schema = _schema(schema_path)
    identity = {
        "task_id": task_id,
        "revision": revision,
        "round": round_number,
        "mode": mode,
        "lane": lane,
    }
    identity = {key: value for key, value in identity.items() if value is not None}
    head = (
        "Protocol: ofk.review-lane-result.v1\n\n"
        "# Review Lane Task\n\n"
        "Return exactly one strict JSON object matching the canonical schema. "
        "Do not add Markdown fences or commentary.\n\n"
        "## Lane Identity\n\n"
        "```json\n"
        + json.dumps(identity, ensure_ascii=True, indent=2, sort_keys=True)
        + "\n```\n\n"
        "## Imperative Assignment\n\n"
        + assignment.replace("\r\n", "\n").replace("\r", "\n").rstrip()
        + "\n\n## Prepared Packet\n\n"
    )
    packet_text = packet.decode("utf-8")
    schema_text = schema.decode("utf-8")
    content = (
        head
        + packet_text.rstrip("\n")
        + "\n\n## Canonical JSON Schema\n\n```json\n"
        + schema_text.rstrip("\n")
        + "\n```\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{output_path.name}.", dir=output_path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", required=True)
    parser.add_argument("--schema", required=True)
    parser.add_argument("--output", "--out", required=True)
    parser.add_argument("--lane", required=True)
    parser.add_argument("--assignment", "--imperative", required=True)
    parser.add_argument("--task-id")
    parser.add_argument("--revision", type=int)
    parser.add_argument("--round", dest="round_number", type=int)
    parser.add_argument("--mode")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        render_task(
            Path(args.packet),
            Path(args.schema),
            Path(args.output),
            lane=args.lane,
            assignment=args.assignment,
            task_id=args.task_id,
            revision=args.revision,
            round_number=args.round_number,
            mode=args.mode,
        )
    except (OSError, RenderError, UnicodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
