#!/usr/bin/env python3
"""Focused tests for schema-aware external review task rendering."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import render_review_lane_task as renderer


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "references" / "review-lane-result.v1.schema.json"


class ReviewTaskRendererTests(unittest.TestCase):
    def test_render_includes_identity_assignment_packet_and_schema(self) -> None:
        with tempfile.TemporaryDirectory(prefix="review-task-render-") as directory:
            root = Path(directory)
            packet = root / "reviewer.task.md"
            output = root / "lane.task.md"
            packet.write_text("# Reviewer Task\n\n## Current Diff\n\nsmall diff\n", encoding="utf-8")

            renderer.render_task(
                packet,
                SCHEMA,
                output,
                lane="deepseek",
                assignment="Review this exact packet now and return the required JSON report.",
                task_id="task-1",
                revision=3,
                round_number=1,
                mode="ordinary",
            )

            text = output.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("Protocol: ofk.review-lane-result.v1\n\n"))
            self.assertIn('"lane": "deepseek"', text)
            self.assertIn("Review this exact packet now", text)
            self.assertIn("## Prepared Packet", text)
            self.assertIn("## Canonical JSON Schema", text)
            schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
            self.assertIn(json.dumps(schema, ensure_ascii=True, indent=2), text)

    def test_invalid_input_does_not_replace_existing_output(self) -> None:
        with tempfile.TemporaryDirectory(prefix="review-task-render-") as directory:
            root = Path(directory)
            packet = root / "packet.md"
            output = root / "lane.task.md"
            packet.write_text("packet\n", encoding="utf-8")
            output.write_text("previous\n", encoding="utf-8")

            with self.assertRaises(renderer.RenderError):
                renderer.render_task(
                    packet,
                    SCHEMA,
                    output,
                    lane="unknown",
                    assignment="Review now",
                )
            self.assertEqual(output.read_text(encoding="utf-8"), "previous\n")

    def test_flow_modes_can_be_carried_in_lane_identity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="review-task-render-") as directory:
            root = Path(directory)
            packet = root / "packet.md"
            packet.write_text("packet\n", encoding="utf-8")
            for mode in ("fast", "guarded", "strict"):
                output = root / f"{mode}.md"
                renderer.render_task(
                    packet,
                    SCHEMA,
                    output,
                    lane="sol",
                    assignment="Review the prepared packet.",
                    task_id="review-task",
                    revision=1,
                    round_number=1,
                    mode=mode,
                )
                self.assertIn(f'"mode": "{mode}"', output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
