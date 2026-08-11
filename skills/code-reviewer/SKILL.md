---
name: code-reviewer
description: Packet-first, read-only review of an exact code-change target.
---

# Code Reviewer

Consume one complete reviewer packet and review only its exact target. Do not
write, fix, install, deploy, or rediscover repository context. An incomplete
packet is structured `incomplete` evidence.

## Flow Modes

`fast` uses the mandatory Sol Low `simple-code-reviewer` lane in simple wire
mode. `guarded` uses Sol High plus DeepSeek V4 Pro Max in ordinary wire mode.
`strict` uses Sol High, DeepSeek V4 Pro Max, and GLM 5.2 Max in strong wire mode;
strict pre-mortem remains the separate Sol plus DeepSeek premortem group. The
group validator is the one group decision; it uses the route and pinned models
from `--preflight` when supplied.

Review status is one of `accepted`, `needs_changes`, or `incomplete`. Findings,
provider gaps, optional fields, and verdict normalization remain visible in
`warnings`; they do not become a false pass. Identity, scope, security, and
data-loss violations remain hard failures.

## Packet Boundary

The packet contains the goal, task identity, non-scope, exact file list, full
diff, relevant contracts and callers, validation evidence, browser evidence or
`NOT APPLICABLE`, and residual risks. Review only that packet. The reviewer
returns findings first, ordered by severity, and does not create a review
artifact.

## Canonical Schema

The bundled
`references/review-lane-result.v1.schema.json` is the structural source. Use
`scripts/render_review_lane_task.py` to include the schema in a self-contained
lane packet and `scripts/validate_review_lane_result.py` for report and group
validation. Do not duplicate the schema field table in prompts.

For strict groups, `--preflight` is authoritative for route and pinned model
identity. Missing, invalid, or unexpected lanes return `incomplete` with stable
warnings. The validator requires the exact selected lane set and never silently
ignores an extra lane.
