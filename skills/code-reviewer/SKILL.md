---
name: code-reviewer
description: Packet-first, strictly read-only review of an exact code-change target. Use after implementation and integration validation for staged, unstaged, current, commit, PR, or named file-set reviews; do not use for non-code artifacts or implementation.
---

# Code Reviewer

## Contract

- Consume one complete reviewer packet from `$handoff`; review only its exact target and return
  findings to the orchestrator.
- Write no files. Do not edit, format, fix, generate, install, migrate, deploy, stage, or revert.
- Do not reconstruct missing context or rediscover the repository. If the packet is incomplete,
  return `BLOCKED` and name the missing evidence.
- Review target-caused material risks and project contracts. Do not report style preferences or
  unrelated pre-existing defects.
- Do not produce a diff summary. Findings come first in the structured result.
- Every lane returns exactly `ofk.review-lane-result.v1` as JSON. Use the canonical
  [schema](references/review-lane-result.v1.schema.json) and
  [validator](scripts/validate_review_lane_result.py); do not duplicate their field tables in
  this skill. The orchestrator also runs the validator's group mode before accepting a review.

## Mutually exclusive modes

Select exactly one mode before dispatching:

| Mode | Use | Dispatch |
| --- | --- | --- |
| **Skip mechanical** | Formatting, whitespace, comments, or equivalent changes with no runtime, control-flow, or contract impact, when checks pass and review is not required | No reviewer; tell the orchestrator it was skipped. |
| **Weak / Simple Sol Low** | Low-risk, localized behavior | One separate `simple-code-reviewer` dispatch on Sol Low, at most once after integration; no external lane. |
| **Medium / Ordinary** | Normal behavior or contract changes; default mode | One read-only Sol High lane plus one DeepSeek V4 Pro Max lane through Pi. |
| **Strong** | High-risk work or an explicitly independent check | One session-bounded group: Sol High plus DeepSeek V4 Pro Max plus GLM 5.2 Max when the quota route supports both external lanes. |

Do not combine modes or add an extra lane after dispatch. Weak/simple remains
separate from this role. Medium/ordinary and strong are mutually exclusive with
weak and with each other. Strong replaces the other modes and runs at most once
per session; the orchestrator owns mode selection, remediation, and any later
review request.

For strong mode, read [strong-review.md](references/strong-review.md) before
dispatch and set the session-used flag before launching any lane.

## External quota routing

Before any external review dispatch, run
`python3 skills/pi-worker/scripts/check_review_usage.py`. This is a read-only
quota/balance preflight and never a model prompt. Use its single route result
without retry or mid-flight provider switching:

| Route | Medium / Ordinary | Strong | Status |
| --- | --- | --- | --- |
| `opencode-go` | `opencode-go/deepseek-v4-pro` | `opencode-go/deepseek-v4-pro` and `opencode-go/glm-5.2` | Full when every required report is complete. |
| `deepseek` | `deepseek/deepseek-v4-pro` | `deepseek/deepseek-v4-pro`; GLM is intentionally omitted | Strong is explicitly degraded. |
| `none` | No external lane | No external lane | Incomplete; do not report a completed review. |

OpenCode Go is available only when its rolling, weekly, and monthly windows
are present and below 100%. Missing or invalid configuration, an exhausted
window, timeout, malformed response, or API error makes it unavailable. Direct
DeepSeek is a fallback only when its balance is confirmed positive.

Every external lane uses Pi with `--thinking max`, no tools, one complete
read-only packet, and no OMP. A missing, failed, or incomplete external report
cannot be presented as a full-strength `PASS`. Preserve the packet boundary and
the JSON report contract.

Every external review lane uses the role-bound Pi rule in
`skills/pi-worker/SKILL.md` for its imperative assignment, named work,
packet-required report, and unchanged shared packet; do not duplicate a long
prompt template here. A semantic mismatch is incomplete evidence with no
semantic corrective retry; preserve the one-shot route and verdict semantics.

## Packet boundary

The packet must contain the goal, acceptance criteria, explicit non-scope, exact target, complete
diff, relevant context, assumptions, and exact validation commands/results. It must identify at
most one explicitly missing fact and the exact allowed check for it; otherwise do not search or use
tools. Review only the packet and that one named check, if authorized.

The exact target excludes `.tasks` lifecycle artifacts by default; include those artifacts only
when the task contract explicitly names them. For Git worktrees, the packet uses `git diff` first.
For an explicitly declared no-Git UTF-8 target set, it uses the exact unified diff produced from a
baseline captured before edits by [no_git_diff.py](../handoff/scripts/no_git_diff.py).
Never substitute full current-state snapshots, plans, ledgers, or successful validation transcripts
for the target diff or evidence. Successful validation is represented by its exact command, result,
and fresh evidence path.

Do not run broad security scans or create a separate security dimension. When the target touches
authentication or data-protection contracts, review the correctness of the changed behavior only.

## Replacement-first complexity check

After correctness and contract checks, make one compact replacement-first complexity pass over
executable logic in scope. Ask whether deletion, existing repository reuse, a standard-library or
native capability, YAGNI removal, or a smaller equivalent applies. Report a complexity finding only
when it names a concrete target and replacement (or `nothing` for deletion), using one canonical
tag: `delete`, `stdlib`, `native`, `yagni`, or `shrink`. This check is part of the selected review,
not a separate mode or a `ponytail-review` companion.

## Findings

Return exactly one JSON object and no Markdown fences or surrounding prose. The
selected code-review mode and lane must match the packet. The canonical
validator enforces identity, finding order, verdict consistency, and the
transport metadata/group requirements; transport success alone is not review
acceptance. `APPROVED` requires no findings, while `NEEDS_CHANGES` or `BLOCKED`
must be justified by schema-valid findings. Return the object to the
orchestrator and never write it to disk.
