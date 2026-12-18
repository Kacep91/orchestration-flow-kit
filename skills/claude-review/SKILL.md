---
name: claude-review
description: Run the external Claude Opus 5.5 review lane through the trusted runner and read its result; diagnose a failed run without private sessions.
---

# External Claude review

The parent runs the installed `claude` CLI with its existing login through the
runner. This is an external reviewer lane, not a native Pi agent, worker or
fallback. Lane selection belongs to [handoff](../handoff/SKILL.md). Do not
install Claude, change auth or providers, enable paid extras or substitute a model
inside the runner. After independently confirmed subscription quota, the parent
may dispatch an independent native Codex reviewer under `handoff` for
canonical review. Do not change the Claude model. A plan draft uses this lane
only by an explicit owner decision for that draft; by default a draft reviews
on the native `plan-reviewer` under `writing-plans`.

## Launch

```sh
python3 -B "${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/skills/claude-review/scripts/run_claude_review.py" \
  --tools-enabled --cwd /abs/reviewed/root --scratch-dir /abs/task/review-rN/scratch \
  --effort medium --task-file /abs/task/review-rN/packet.md \
  --out /abs/task/review-rN/opus.json --timeout 1200
```

- In a shell outside Pi, set `PI_CODING_AGENT_DIR` to the absolute path of this
  slice if it is not installed at the default location.
- `--cwd` is the reviewed project root (or the policy directory, or an isolated
  copy when `handoff` asks for one). For an implementation or standalone
  plan-artifact review, prepare and pin the packet with `review_round.py freeze`
  and `packet`, then run `verify` before launching and after the run. Follow
  [handoff](../handoff/SKILL.md#packet) for the frozen inputs and remote flags.
  The runner hashes the `--task-file` bytes, so pass exactly the pinned file.
  Use `review-rN/scratch` as `--scratch-dir` and read the revision and method
  under its `inputs/`; write temporary probes elsewhere in scratch. The packet
  supplies the owner's decisions verbatim; do not ask the reviewer to read the
  private card or other files outside the granted roots.
- For a plan-draft review the owner explicitly routed to this lane, pass a
  self-contained `--task-file` that the runner sends on stdin; see
  [plan review](../writing-plans/references/plan-review.md). The task file
  itself does not need to be readable by the reviewer, and the draft must not
  depend on file tools opening it, the card or other material outside the
  reviewed root and the existing scratch grant.
- Paths are absolute physical paths without `..` or symlinks (resolve macOS
  `/tmp`/`/var` aliases). The output's parent must exist; outputs are never
  overwritten, so each invocation needs a new `--out`.
- `--effort medium` for Medium, Strong, plan-artifact and owner-decided
  plan-draft review. There is no `--model` flag; the runner requests
  `claude-opus-5-5`.
- `--tools-enabled` is required on every run. The runner applies restricted
  file tools and explicit grants; this is trusted local execution, not a
  sandbox. Tools-off (omit the flag and embed the complete evidence in the
  packet) only on a direct owner request for this review.
- The review comes back as structured output by default: the runner passes the
  review schema with `--json-schema` and reads `structured_output`. The CLI may
  re-prompt the model inside this one invocation until the answer matches the
  schema; that stays within the same run and timeout. `--text-output` returns
  to parsing the `result` text.
- `--dry-run` prints the launch configuration without calling Claude. Screenshots
  only on explicit request: [image packets](references/opt-in-image-packets.md).
- Count the run against the parent's concurrency; never run duplicates for speed.
- The packet never contains credentials or private sessions.

## Optional consumer suggestions

With `--tools-enabled`, an ordinary local Git round can expose one local stdio
MCP tool, `mcp__review_probe__find_consumers`. It requires the exact pinned
`review-rN/packet.md`, matching Git revision metadata and a regular read-only
`scratch/inputs/revision.diff` (up to 512 KiB) with the pinned SHA-256. Keep the
usual pre/post `verify`; the helper does not replace it. The runner omits
`--safe-mode` only for this invocation because Claude Code 2.1.346 otherwise
ignores the dynamic server. Restricted mode, an empty settings source list,
strict MCP config, disabled hooks, and `dontAsk` stay in force. Other runs keep
safe mode and no MCP servers.

Use the tool at most once per runner launch, with a single exact ASCII symbol
from a diff hunk. It does not search the repository and does not open the paths
it reports. It returns at most eight candidate locations (file, line, old/new
side); the bounded diff scan and lexical signals cannot establish completeness
or a verdict. Verify suggestions against the pinned diff; if the tool is
unavailable or returns nothing, continue the regular manual review.

The local helper sends only ephemeral candidate IDs and lexical flags (call,
import, arity, added/removed/context) to physical OpenCode Go DeepSeek Flash
through the installed Pi ModelRuntime. No source, paths, symbol or Claude text
is sent. It reads existing subscription credentials only beside the trusted Pi
configuration that ships the runner, without login, tools or retries, and has
one shared 10-minute cancellation budget. It consults the configured
Command Code subscription route only on a confirmed Go usage-limit error
without a partial answer. No paid endpoint is selected. If ranking is unavailable,
the tool may return bounded, unranked local matches instead.

## Result

The runner writes the result to `--out` and transport metadata to
`<out>.meta.json`. Accept the run only when the metadata has `status: success`,
`exit_code: 0`, `output_published: true` and `output_sha256` matching the result
file; `review_round.py record` checks this. The result is plain JSON:

```json
{"status": "accepted", "findings": [], "evidence": ["..."], "residual_risks": ["..."]}
```

`status` is `accepted`, `needs_changes` or `incomplete`; `accepted` has no
findings and `needs_changes` has at least one. Valid JSON is transport, not proof:
the parent still reads and normalizes the review. Ignore any model-usage fields;
runtime model identity is not checked.

## Failure

The runner makes one invocation: no semantic retries or login recovery. A failed
run never counts as a review. For the availability rule in `handoff`, a failure
category `unknown` counts as unavailable only when the same metadata has
`error_envelope: true`; exit status alone, a crash without an envelope, a timeout
(the runner does not record confirmed cleanup) or any substantive result never
counts. A justified retry or a new revision is a new
invocation on the same lane with a new output path; keep earlier files.
`failure_category: rate_limit` and an error envelope alone do not distinguish
subscription exhaustion from throttling. The runner adds `subscription_quota`
with `window` and Unix `reset_at` only when Claude reports a rejected 5-hour,
weekly or weekly-Opus window in the same CLI session as a validated terminal
429, with no usable overage or structured review. The field is metadata, not
an accepted review, and binds to the same invocation and packet as the failure.
If the CLI omits either part, leave the quota unconfirmed.

`status: invalid_json` with `failure_detail: structured_output_failed` (the CLI
ended with `error_max_structured_output_retries`) or `structured_output_missing`
(no object in `structured_output`) means the model ran but gave no valid
answer: a malformed result, never an unavailable lane, whatever the exit status
or envelope. There is no fallback to the `result` text.

With `--text-output`, `status: invalid_json` with `failure_detail: invalid_review_json` means the
transport and envelope were valid but the model's review text was not one strict
JSON object. `review_text_shape` then gives only `reason`
(`syntax|duplicate_key|nonfinite_number|other`), `chars`, `fenced`,
`text_before_object`, `text_after_object`; the text itself is never stored.
With `error_envelope: true`, `error_envelope_codes` records only known values
of `subtype`, `terminal_reason` and `stop_reason`, checked separately for each
field. Unknown values are omitted; this does not change the failure status.

For a non-zero exit before publication, follow
[nonzero-exit diagnosis](references/nonzero-exit-diagnosis.md). Transport tests:
`python3 -B scripts/test_run_claude_review.py` from this skill's directory (fake
executable; no live login).
