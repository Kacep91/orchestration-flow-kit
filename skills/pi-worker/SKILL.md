---
name: pi-worker
description: Run isolated Pi model workers from task files with arbitrary models and thinking levels.
---

# Pi Worker

Use this skill for a packet-first task that should be handled by Pi in a
non-interactive, isolated process. Give the worker one task packet and compare
models or thinking levels by reusing the same task file.

Make the packet self-contained, including applicable repository rules and exact
read/write scope, because ambient `AGENTS.md` and `CLAUDE.md` discovery is disabled.
For read-only A/B runs, reuse the same cwd. For implementation A/B runs, use
separate worktrees created from the same state so the workers cannot affect each
other.

Run the bundled CLI:

```bash
python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model <provider/model> \
  --thinking <off|minimal|low|medium|high|xhigh|max> \
  --task-file <packet.md> \
  --cwd <project> \
  --out <accepted-output.md> \
  --timeout <seconds> \
  [--tools read,grep]
```

The command runs Pi with JSONL mode, no session, no context files, no skills,
no extensions, no prompt templates, no themes, and no project approval. Tools
are disabled unless an explicit comma-separated `--tools` allowlist is given.
The model is passed through without local allowlisting. Treat every enabled tool
as an explicit capability grant; prefer `read,grep,find,ls` for read-only work.

## JSONL And Publication Contract

Pi's JSONL output is an input protocol, not the worker's returned format. The
runner selects the last assistant `message_end`, preserves its text blocks as
plain UTF-8 output, and records the native response and numeric usage/cost
facts in `<out>.meta.json`. Malformed JSONL, missing or empty assistant text,
undocumented stop reasons, and assistant `error` or `aborted` results are
failures; they never replace an existing accepted output.

The output lock is acquired before the Pi run and held through publication.
Metadata is first written with `output_published: false`; only after the
accepted text is atomically written is the final metadata written with
`output_published: true`. Lock and metadata paths are reserved and path
collisions are rejected. This runner owns JSONL, native metadata, locking, and
publication only; contract/result validation belongs to `writing-plans`.

Every assigned lane task starts with an imperative, role-bound assignment to
perform the named work now and return the packet-required report. The unchanged
shared packet follows that assignment. A semantic mismatch is incomplete
evidence, not an automatic retry; external dispatch remains one-shot.

For pre-mortem and code-review lanes, the packet-required report is exactly one
`ofk.review-lane-result.v1` JSON object. The canonical schema is
`skills/code-reviewer/references/review-lane-result.v1.schema.json` and the
standard-library validator is
`skills/code-reviewer/scripts/validate_review_lane_result.py`. The Pi runner
publishes transport text and metadata only; the orchestrator must run report
and group validation before accepting a lane or review group. Do not duplicate
the schema, infer a verdict from transport success, or add a semantic retry.

## Review Usage Routing

Before an external review or pre-mortem dispatch, run the read-only quota check:

```bash
python3 skills/pi-worker/scripts/check_review_usage.py
```

The script makes standard-library HTTP requests only and never makes a model
request. It emits fixed JSON with `route`, pinned `models`, provider statuses,
safe reason codes, OpenCode Go percentages for `5h`, `weekly`, and `monthly`,
and DeepSeek `balance_available`. `opencode-go` selects
`opencode-go/deepseek-v4-pro` plus `opencode-go/glm-5.2` only when all three
windows are below 100%. Otherwise, `deepseek` selects only
`deepseek/deepseek-v4-pro` when the direct balance is positive. `none` means no
external dispatch is confirmed. OpenCode credentials come only from
`~/.pi/agent/token-plan-monitor.json`; the DeepSeek key is read through
`pi auth print-api-key` and is never printed or included in the JSON.

Output is accepted only when Pi exits successfully and its final assistant
`message_end` yields non-whitespace text. The extracted assistant text is
atomically replaced at `--out`; failed, timed-out, and empty runs never replace
an existing accepted output. Each attempted run writes machine-readable timing,
status, and native response/usage metadata to `<out>.meta.json`; publication is
marked true only after the accepted text is written.

Use `--dry-run` to print the exact shell-escaped Pi command without starting
Pi or writing output. Tests can set `PI_WORKER_BIN` to a fake executable; normal
runs use `pi` from `PATH`.
