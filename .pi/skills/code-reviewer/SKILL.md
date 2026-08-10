---
name: code-reviewer
description: Native packet-first review guidance for guarded and strict flows.
---

# Code Reviewer

Consume one complete reviewer packet and review only its exact target. Do not
write, fix, install, deploy, run shell commands, or rediscover repository
context. An incomplete packet is incomplete evidence.

## Modes

Fast has no external review. Guarded runs one advisory Sol lane through
`.pi/chains/guarded-code-review.chain.json`. Strict is explicit and uses the
paired lanes in `.pi/chains/strict-code-review.chain.json`. The group validator
at `skills/code-reviewer/scripts/validate_review_lane_result.py` is the semantic
decision; transport success is not acceptance.

## Packet And Result

The packet contains task identity, exact files, diff, contracts and callers,
validation, browser evidence or `NOT APPLICABLE`, and residual risks. Check
correctness, regressions, contract adherence, tests, and target-caused risks.
Return findings first, ordered by severity, as exactly one
`ofk.review-lane-result.v1` JSON object using the schema at
`skills/code-reviewer/references/review-lane-result.v1.schema.json`.

Identity, scope, security, and data-loss violations are hard failures. Provider
gaps, optional fields, and incomplete lane evidence stay visible as warnings or
incomplete results; never turn them into a false pass.
