#!/usr/bin/env python3
"""Process-level tests for the opt-in native image input of the review runner.

The only mocked dependency is the external ``claude`` executable: every test
places a fake executable on ``PATH`` and runs the real runner as a subprocess,
so the captured argv and the captured stdin are the evidence, not the runner's
own claims. Expectations come from the additive requirement, not from the
runner implementation:

* ``--images`` is opt-in. Without it the launch argv and the stdin bytes are
  exactly what the text-only transport already used.
* With it, ``--task-file`` must be one strict UTF-8 JSON document
  ``{"text": <full packet text>, "images": [{"label", "path", "sha256"}]}``.
  That single file is the canonical statement of composition, order and hashes.
* The native CLI gets ``--input-format stream-json`` and one user message whose
  text block carries **all** original task-file bytes decoded (not only
  ``root.text``) followed by real base64 image blocks in the file's order.
* The text block therefore is the shared canonical body for both lanes; the
  receipt keeps ``packet_sha256`` of the original task-file bytes.
* Image bytes are read once, validated (absolute path, no symlink component,
  regular file, bounded size/count/wire total, PNG or JPEG magic, expected
  SHA-256) and then encoded from those same bytes: no silent omit, resize,
  re-encode or fallback.
* Every image error is fail-closed: no accepted result may be published, and
  the runner never spawns the CLI for an unreadable or inconsistent packet.

The rejection matrix starts with a passing control built from the same
fixtures; each case then removes exactly one property, so a rejection cannot
pass because ``--images`` itself was rejected for an unrelated reason.

``fixture.modal``-style JPEG input is represented by a header-only JPEG stream:
the contract derives ``media_type`` from magic bytes and never decodes pixels,
so real pixel decoding is out of scope for a fake-CLI transport test.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import unittest
import zlib
from pathlib import Path

from test_run_claude_review import (
    MODEL,
    OMIT_STRUCTURED_OUTPUT,
    PACKET_BYTES,
    PACKET_TEXT,
    REVIEW_FIELDS,
    RunnerTestCase,
    _envelope_text,
    _review,
)


# The launch contract that already exists; this feature may only add the
# stream-json input format on top of it. The system-prompt text itself is not
# re-pinned here, only its presence: the prompt belongs to the review contract,
# not to the image input, and both modes must reach the CLI with it. The schema
# document is the runner's, so only the review fields it must require are pinned.
SYSTEM_PROMPT_UNPINNED = object()
SCHEMA_UNPINNED = object()

# Resource bounds required by the contract ("bounded size + count + encoded
# wire total"). These magnitudes are far beyond any usable review image, so the
# bound must reject them; the exact limit value is deliberately not pinned.
ABSURD_IMAGE_COUNT = 1000
EXCESSIVE_IMAGE_BYTES = 64 * 1024 * 1024

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
# Header-only JPEG stream (SOI, APP0/JFIF, EOI): enough to prove that the media
# type comes from the bytes, not from the file extension.
JPEG_BYTES = (
    JPEG_MAGIC
    + b"\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    + b"\xff\xd9"
)


def _png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A real, standard-library-only RGB PNG of exactly ``width`` x ``height``."""
    scanlines = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_MAGIC
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(scanlines, 9))
        + chunk(b"IEND", b"")
    )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _strict_value(text: str):
    """Parse JSON refusing duplicate keys, so a malformed request cannot pass."""

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise AssertionError(f"duplicate key in the streamed request: {key}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=pairs)


def _launch_argv(effort: str) -> list[object]:
    """The CLI arguments after the resolved binary, as the fake child records them."""
    return [
        "--print",
        "--safe-mode",
        "--setting-sources",
        "",
        "--settings",
        '{"disableAllHooks":true}',
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--disable-slash-commands",
        "--no-chrome",
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--model",
        MODEL,
        "--effort",
        effort,
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--system-prompt",
        SYSTEM_PROMPT_UNPINNED,
        "--json-schema",
        SCHEMA_UNPINNED,
        "--allowedTools",
        "StructuredOutput",
    ]


def _manifest_bytes(
    entries: object, text: str = PACKET_TEXT, *, indent: int = 2
) -> bytes:
    document = {"text": text, "images": entries}
    return (json.dumps(document, ensure_ascii=False, indent=indent) + "\n").encode("utf-8")


class ImageInputTestCase(RunnerTestCase):
    """Shared fixtures: real PNG/JPEG files, a manifest writer, request parsing."""

    def setUp(self) -> None:
        super().setUp()
        self.images_dir = self.root / "images"
        self.images_dir.mkdir()
        self.png_small = self.images_dir / "figure-b.png"
        self.png_small.write_bytes(_png(9, 7, (30, 90, 200)))
        self.png_other = self.images_dir / "figure-a.png"
        self.png_other.write_bytes(_png(4, 3, (200, 30, 30)))
        self.jpeg = self.images_dir / "figure-c.jpg"
        self.jpeg.write_bytes(JPEG_BYTES)

    # -- fixtures ---------------------------------------------------------

    def entry(self, path: Path | str, *, label: str | None = None, sha: str | None = None):
        path = Path(path)
        content = path.read_bytes() if path.is_file() else b""
        return {
            "label": label if label is not None else f"figure-{path.stem[-1]}",
            "path": str(path),
            "sha256": sha if sha is not None else _sha256(content),
        }

    def ordered_entries(self) -> list[dict[str, object]]:
        """Manifest order deliberately differs from path/name order."""
        return [
            self.entry(self.png_small, label="panel-two"),
            self.entry(self.png_other, label="panel-one"),
            self.entry(self.jpeg, label="panel-three"),
        ]

    def media_types(self) -> list[str]:
        return ["image/png", "image/png", "image/jpeg"]

    def write_packet(self, content: bytes) -> bytes:
        self.packet.write_bytes(content)
        return content

    def image_args(self, *, effort: str = "high", out: Path | None = None) -> list[str]:
        return [
            "--effort",
            effort,
            "--task-file",
            str(self.packet),
            "--out",
            str(out or self.out),
            "--images",
        ]

    # -- request parsing --------------------------------------------------

    def request_records(self) -> list[dict[str, object]]:
        text = self.stdin_file.read_bytes().decode("utf-8", errors="strict")
        return [_strict_value(line) for line in text.split("\n") if line.strip()]

    # -- assertions -------------------------------------------------------

    def assert_text_only_launch_argv(self, argv: list[object], effort: str) -> None:
        self.assertNotIn(
            "--input-format",
            argv,
            "the opt-in flag must not change the text-only launch",
        )
        self.assert_canonical_argv(argv, effort)

    def assert_image_launch_argv(self, argv: list[object], effort: str) -> None:
        self.assertEqual(
            argv.count("--input-format"), 1, "the image launch must set one input format"
        )
        index = argv.index("--input-format")
        self.assertLess(index + 1, len(argv), "--input-format has no value")
        self.assertEqual(argv[index + 1], "stream-json")
        # The only permitted launch delta is that pair; every other flag, its
        # value and the safety posture must be identical to the text-only run.
        self.assert_canonical_argv(argv[:index] + argv[index + 2 :], effort)

    def assert_canonical_argv(self, argv: list[object], effort: str) -> None:
        expected = _launch_argv(effort)
        self.assertEqual(
            len(argv), len(expected), f"launch argv changed: {argv}"
        )
        for actual, wanted in zip(argv, expected):
            if wanted is SYSTEM_PROMPT_UNPINNED:
                self.assertIsInstance(actual, str)
                self.assertTrue(actual.strip(), "system prompt is empty")
                continue
            if wanted is SCHEMA_UNPINNED:
                self.assertIsInstance(actual, str, "the requested schema is not text")
                schema = json.loads(actual)
                self.assertIsInstance(schema, dict, "the requested schema is not an object")
                self.assertTrue(
                    set(REVIEW_FIELDS) <= set(schema.get("required") or ()),
                    f"the requested schema does not require the review fields: {schema}",
                )
                continue
            self.assertEqual(actual, wanted)

    def assert_image_request(self, records: list[dict[str, object]], packet: bytes) -> None:
        self.assertEqual(
            len(records), 1, "the image mode must send exactly one user message"
        )
        message = records[0]
        self.assertEqual(message.get("type"), "user")
        body = message.get("message")
        self.assertIsInstance(body, dict)
        self.assertEqual(body.get("role"), "user")
        content = body.get("content")
        self.assertIsInstance(content, list)
        self.assertGreaterEqual(len(content), 2, "no image block was sent")

        text_block = content[0]
        self.assertIsInstance(text_block, dict)
        self.assertEqual(text_block.get("type"), "text")
        decoded_packet = packet.decode("utf-8", errors="strict")
        self.assertEqual(
            text_block.get("text"),
            decoded_packet,
            "the text block must carry every original task-file byte, not root.text alone",
        )
        manifest = _strict_value(decoded_packet)
        self.assertNotEqual(
            text_block.get("text"),
            manifest["text"],
            "the text block was reduced to the packet's root text",
        )

        entries = manifest["images"]
        image_blocks = content[1:]
        self.assertEqual(
            len(image_blocks),
            len(entries),
            "the canonical manifest does not determine the number of image blocks",
        )
        for block, entry, media_type in zip(
            image_blocks, entries, self.media_types()
        ):
            self.assertIsInstance(block, dict)
            self.assertEqual(block.get("type"), "image")
            self.assertEqual(block.get("source", {}).get("type"), "base64")
            self.assertEqual(block.get("source", {}).get("media_type"), media_type)
            self.assertEqual(
                base64.b64decode(block["source"]["data"], validate=True),
                Path(entry["path"]).read_bytes(),
                "image bytes were omitted, resized, re-encoded or replaced",
            )

    def assert_no_image_material(self, argv: list[object]) -> None:
        joined = " ".join(str(item) for item in argv)
        for path in (self.png_small, self.png_other, self.jpeg):
            self.assertNotIn(str(path), joined, "an image path leaked into argv")
            self.assertNotIn(
                base64.b64encode(path.read_bytes()).decode("ascii"),
                joined,
                "image bytes leaked into argv",
            )

    def assert_image_success(self, packet: bytes, review: dict[str, object]) -> None:
        out_bytes = self.out.read_bytes()
        self.assertEqual(json.loads(out_bytes.decode("utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertIs(meta["output_published"], True)
        self.assertEqual(meta["model_requested"], MODEL)
        self.assertEqual(
            meta["packet_sha256"],
            _sha256(packet),
            "packet_sha256 must stay the hash of the original task-file bytes",
        )
        self.assertEqual(
            meta["output_sha256"],
            _sha256(out_bytes),
            "the receipt must bind the published result bytes",
        )
        self.assertNotIn(
            base64.b64encode(self.png_small.read_bytes()).decode("ascii"),
            json.dumps(meta),
            "image bytes leaked into the receipt",
        )
        self.assert_clean_out_dir(["review.json", "review.json.meta.json"])


class ImageInputTransportTest(ImageInputTestCase):
    def test_opt_in_sends_ordered_native_images_and_publishes_strict_result(self) -> None:
        entries = self.ordered_entries()
        packet = self.write_packet(_manifest_bytes(entries))
        review = _review()
        self.install_fake_claude(_envelope_text(review=review))

        proc = self.run_runner(*self.image_args())

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.spawn_marker.exists(), "runner never started claude")
        argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
        self.assert_image_launch_argv(argv, "high")
        self.assert_no_image_material(argv)
        self.assert_image_request(self.request_records(), packet)
        self.assert_image_success(packet, review)

    def test_no_image_launch_and_stdin_keep_the_packet_bytes(self) -> None:
        """Without ``--images`` nothing about the launch carries image input.

        The default answer mode requests the review schema; that is not an
        image-input change and must hold for both launches.
        """
        review = _review()
        self.install_fake_claude(_envelope_text(review=review))

        proc = self.run_runner(
            "--effort", "high", "--task-file", str(self.packet), "--out", str(self.out)
        )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
        self.assert_text_only_launch_argv(argv, "high")
        self.assertEqual(
            self.stdin_file.read_bytes(),
            PACKET_BYTES,
            "the no-image stdin must stay the exact task-file bytes",
        )
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), review)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "success")
        self.assertEqual(meta["packet_sha256"], _sha256(PACKET_BYTES))

    def test_image_mode_keeps_the_strict_result_contract(self) -> None:
        entries = self.ordered_entries()
        packet = self.write_packet(_manifest_bytes(entries))
        finding = {
            "id": "CR-010",
            "location": "scripts/run_claude_review.py:700",
            "risk": "image request accepted a stale hash",
            "first_fix": "hash the exact bytes that are encoded",
        }
        cases = {
            "accepted review": _review(),
            "needs_changes review": _review(status="needs_changes", findings=[finding]),
        }
        for name, review in cases.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(_envelope_text(review=review))

                proc = self.run_runner(*self.image_args())

                self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr}")
                self.assert_image_request(self.request_records(), packet)
                self.assert_image_success(packet, review)

    def test_image_mode_fails_closed_on_invalid_response(self) -> None:
        entries = self.ordered_entries()
        self.write_packet(_manifest_bytes(entries))
        for name, envelope in {
            "no structured answer": _envelope_text(
                structured_output=OMIT_STRUCTURED_OUTPUT
            ),
            "accepted with findings conflict": _envelope_text(
                review=_review(findings=[{"id": "CR-1"}])
            ),
        }.items():
            with self.subTest(case=name):
                self.reset_artifacts()
                self.install_fake_claude(envelope)

                proc = self.run_runner(*self.image_args())

                self.assertTrue(
                    self.spawn_marker.exists(), "claude was not invoked before validation"
                )
                self.assert_not_published(proc)


class ImagePacketRejectionTest(ImageInputTestCase):
    def test_image_packet_errors_fail_closed_before_spawn(self) -> None:
        # CONTROL: the fixtures below are valid, and --images is understood.
        self.reset_artifacts()
        self.install_fake_claude(_envelope_text(review=_review()))
        self.write_packet(_manifest_bytes(self.ordered_entries()))
        control_proc = self.run_runner(*self.image_args())
        self.assertEqual(control_proc.returncode, 0, control_proc.stderr)
        self.assertTrue(self.spawn_marker.exists(), "the control run never reached claude")

        cases = self._invalid_packets()
        self.assertGreaterEqual(len(cases), 15, "the rejection matrix collapsed")
        for name, packet in cases:
            with self.subTest(case=name):
                self.reset_artifacts()
                self.write_packet(packet)

                proc = self.run_runner(*self.image_args())

                self.assertFalse(
                    self.spawn_marker.exists(),
                    f"{name}: claude was spawned for a rejected image packet",
                )
                self.assertNotEqual(proc.returncode, 0, f"{name}: rejection reported success")
                self.assert_not_published(proc)

    # -- the matrix differs from the control by exactly one property ------

    def _invalid_packets(self) -> list[tuple[str, bytes]]:
        valid = self.ordered_entries()

        def manifest(entries, text: str = PACKET_TEXT) -> bytes:
            return _manifest_bytes(entries, text)

        def replaced(index: int, **changes: object) -> list[dict[str, object]]:
            entries = [dict(entry) for entry in valid]
            entries[index].update(changes)
            return entries

        def without(index: int, key: str) -> list[dict[str, object]]:
            entries = [dict(entry) for entry in valid]
            del entries[index][key]
            return entries

        empty_file = self.images_dir / "empty.png"
        empty_file.write_bytes(b"")
        foreign_format = self.images_dir / "figure-d.png"
        foreign_format.write_bytes(b"GIF89a" + b"\x00" * 32)
        directory = self.images_dir / "directory-as-image"
        directory.mkdir()
        final_link = self.images_dir / "link-final.png"
        final_link.symlink_to(self.png_other)
        middle_link = self.root / "images-link"
        middle_link.symlink_to(self.images_dir, target_is_directory=True)
        excessive = self.images_dir / "excessive.png"
        with open(excessive, "wb") as handle:
            handle.write(PNG_MAGIC)
            remaining = EXCESSIVE_IMAGE_BYTES - len(PNG_MAGIC)
            block = b"\x00" * (1024 * 1024)
            while remaining > 0:
                chunk = block[: min(remaining, len(block))]
                handle.write(chunk)
                remaining -= len(chunk)
        absurd = [
            {
                "label": f"panel-{index}",
                "path": str(self.png_other),
                "sha256": _sha256(self.png_other.read_bytes()),
            }
            for index in range(ABSURD_IMAGE_COUNT)
        ]

        duplicate_key = (
            b'{"text":"first","text":'
            + json.dumps(PACKET_TEXT).encode("utf-8")
            + b',"images":'
            + json.dumps(valid).encode("utf-8")
            + b"}\n"
        )
        invalid_utf8 = manifest(valid)[:-1] + b"\xff\xfe"
        traversal = f"{self.images_dir}/../images/{self.png_other.name}"

        return [
            ("not json", b"# plain packet, one text file\n"),
            ("duplicate manifest key", duplicate_key),
            ("invalid utf-8", invalid_utf8),
            ("missing images key", json.dumps({"text": PACKET_TEXT}).encode("utf-8")),
            (
                "extra manifest key",
                json.dumps(
                    {"text": PACKET_TEXT, "images": valid, "labels": []},
                    ensure_ascii=False,
                ).encode("utf-8"),
            ),
            (
                "images not a list",
                json.dumps({"text": PACKET_TEXT, "images": valid[0]}).encode("utf-8"),
            ),
            (
                "text not a string",
                json.dumps({"text": 12, "images": valid}).encode("utf-8"),
            ),
            ("entry extra key", manifest(replaced(0, extra="x"))),
            ("entry missing label", manifest(without(0, "label"))),
            ("entry missing sha256", manifest(without(0, "sha256"))),
            ("entry is not an object", manifest([str(valid[0])])),
            ("empty label", manifest(replaced(0, label="   "))),
            ("non-string label", manifest(replaced(0, label=7))),
            ("malformed sha256", manifest(replaced(0, sha256="abc"))),
            ("non-hex sha256", manifest(replaced(0, sha256="z" * 64))),
            ("relative image path", manifest(replaced(0, path="images/figure-a.png"))),
            ("parent traversal path", manifest(replaced(0, path=traversal))),
            ("absent image file", manifest(replaced(0, path=str(self.images_dir / "absent.png")))),
            ("symlink final component", manifest(replaced(0, path=str(final_link)))),
            (
                "symlink middle component",
                manifest(replaced(0, path=str(middle_link / self.png_other.name))),
            ),
            ("non-regular image", manifest(replaced(0, path=str(directory)))),
            ("empty image file", manifest(replaced(0, path=str(empty_file)))),
            ("unsupported image format", manifest(replaced(0, path=str(foreign_format)))),
            ("sha256 mismatch", manifest(replaced(0, sha256=_sha256(b"other bytes")))),
            ("absurd image count", manifest(absurd)),
            ("excessive image size", manifest([self.entry(excessive, label="huge")])),
        ]


if __name__ == "__main__":
    unittest.main()
