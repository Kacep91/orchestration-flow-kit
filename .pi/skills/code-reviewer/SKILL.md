---
name: code-reviewer
description: Native packet-first review guidance for guarded and strict flows.
---

# Code Reviewer

Consume one complete reviewer packet and review only its exact target. Do not
write, fix, install, deploy, run shell commands, or rediscover repository
context. An incomplete packet is incomplete evidence.

## Modes

Fast runs the mandatory Sol Low `simple-code-reviewer` lane through
`.pi/chains/fast-code-review.chain.json` and emits simple wire mode. Guarded
runs Sol High through `.pi/chains/guarded-code-review.chain.json` and DeepSeek
through the external runner in ordinary wire mode. Strict code review runs Sol
High through `.pi/chains/strict-code-review.chain.json`, with DeepSeek and GLM
through the external runner in strong wire mode. Strict pre-mortem uses the Sol
premortem chain plus an external DeepSeek lane. The group validator at
`skills/code-reviewer/scripts/validate_review_lane_result.py` is the semantic
decision; transport success is not acceptance.

## External Transport

Run `skills/pi-worker/scripts/check_review_usage.py` once for the review group
before dispatching external lanes. Use the returned route and pinned models,
then run each DeepSeek or GLM lane through
`skills/pi-worker/scripts/run_pi_worker.py` with the complete packet and
`--thinking max`. Keep the runner's `.meta.json` beside the report and pass both
to the root validator. Guarded and pre-mortem may use
the selected direct DeepSeek fallback; strict strong review requires OpenCode.
The native saved chain is a route description and transport convenience only;
its successful completion never replaces semantic report or metadata validation.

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
