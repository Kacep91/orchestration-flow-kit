# Opt-in image packets

Read only when an explicitly authorized Claude review includes screenshots. This is optional transport guidance; ordinary reviews remain text-only and follow `../SKILL.md`.

Without `--images`, the runner keeps the existing text-only stdin, CLI flags and receipt semantics unchanged. To attach actual screenshot bytes, add `--images` and use the same `--task-file` option with a strict UTF-8 JSON object:

```json
{
  "text": "The full self-contained review packet, including all required evidence",
  "images": [
    {
      "label": "Settings dialog before the change",
      "path": "/absolute/physical/frozen/settings-before.png",
      "sha256": "<the frozen file's 64 hexadecimal SHA-256 characters>"
    }
  ]
}
```

Replace the hash placeholder with the actual digest. Only these root and image entry keys are accepted; `text` and every `label` must be nonempty strings. The JSON file is the single source of truth for image membership, order and expected hashes, not a sidecar or a list parsed out of Markdown. Freeze the JSON and all listed images for the review revision. The parent verifies the frozen image hashes before dispatch and supplies that same original JSON packet and listed image files to every selected native lane for inspection. Do not give native and external lanes different evidence.

Claude receives one newline-delimited `type: user` message through `--input-format stream-json`. Its first content block is `type: text` containing the **entire original JSON file decoded as UTF-8**, preserving its original formatting, not just the extracted `text` field or reserialized JSON. Subsequent native `type: image` blocks carry base64 sources in manifest order with MIME `image/png` or `image/jpeg`. Labels and identity remain in the original JSON text block. `packet_sha256` still hashes the original task-file bytes, binding those image identities to the existing invocation/output receipt. Image-mode receipts additionally report only `input_format: stream-json` and `image_count`; these are transport settings, not proof that the reviewer saw the images.

The runner opens each image entry once with no symlink components, requires a regular file, and checks its PNG/JPEG magic and SHA-256 before encoding those same bytes. Absolute physical paths without parent traversal are required. Local safety caps are 1–20 images, 5 MiB per image, and 32 MiB for the complete encoded input message, including the original JSON text. These are runner-local bounds, **not API limits**. There is no resize, crop, skipped image or text-only fallback. Signature/hash checks do not establish full image decodability; a provider rejection remains a failed transport. Prepare sanitized frozen copies before creating the packet: screenshot pixels and metadata must not contain credentials, private sessions or unrelated personal data.

`--images --dry-run` validates the JSON, image files/hashes and local size bounds, and exposes the mode/count without invoking Claude, writing artifacts, or printing packet text, base64 or image-path details. Offline fake-CLI checks prove wire serialization only. Before relying on image review, the parent must run a separately authorized neutral-image live probe against the installed CLI; neither dry-run nor a successful code-only review proves image acceptance/perception. All existing tools-off, login, model/effort, output validation, timeout, cleanup, privacy and no-overwrite rules still apply.
