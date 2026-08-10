---
name: technical-premortem
description: Packet-first review of a short design draft before the final implementation plan is written. Use for large or risky changes, migrations, contract changes, authorization decisions, or production configuration risk; do not use for diff review, incidents, or implementation.
---

# Technical Pre-Mortem

## Prepared packet boundary

- Review one prepared design packet before the final plan is written. The
  packet is authoritative and must contain the exact objective and decisions,
  scope and non-scope, design, cohesive packages and owners, selected evidence
  excerpts with `path:line`, file list, risks, checks and acceptance criteria,
  dependencies/contracts, and unresolved facts.
- Consume the supplied evidence instead of rediscovering the repository. If one
  material fact is missing, name one exact proof operation that Sol may perform;
  no broad follow-up search, parallel rediscovery, or unbounded repository read
  is allowed. An incomplete packet is not eligible for `PASS`.
- Every round is a paired read-only report: native `gpt-5.6-sol` at high
  reasoning (Sol High) plus one DeepSeek V4 Pro Max report through Pi with
  `--thinking max`. The Sol lane has no fast or priority setting.
- Both lanes return exactly `ofk.review-lane-result.v1` JSON. Use the canonical
  [schema](../code-reviewer/references/review-lane-result.v1.schema.json) and
  [validator](../code-reviewer/scripts/validate_review_lane_result.py); do not
  duplicate their field tables here. The group validator decides whether the
  paired evidence is complete.

## Dispatch and rounds

- Run one paired round by default. Run exactly three sequential paired rounds
  only when the user explicitly requests three pre-mortems. Sol revises the
  prepared packet and records risk dispositions between requested rounds.
- Before every DeepSeek dispatch, run
  `skills/pi-worker/scripts/check_review_usage.py`. An `opencode-go` result
  selects `opencode-go/deepseek-v4-pro`; a `deepseek` result selects
  `deepseek/deepseek-v4-pro` only after direct balance is confirmed. `none`
  means no external dispatch, so the round is incomplete and cannot be `PASS`.
- Do not issue model probes, retry automatically, or switch providers
  mid-flight. Each external report is one-shot, read-only, and validated after
  transport publication. Any `BLOCK` stops immediately; otherwise only the
  last revised round gates final-plan preparation.

## Review

Assume the design shipped and failed. Challenge each risk against the prepared
packet's contracts and evidence; separate observed facts, inferences, and
unknowns. Check only relevant failure surfaces: indirect consumers, strict
schemas, identity and ownership, concurrency and idempotency, partial failure,
deploy order, rollback, operational defaults, and tests that may mock away the
changed boundary. Do not use a coverage quota or perform broad security scans.

Return the schema-valid JSON object and stop. `PASS` from a complete paired
group permits final-plan preparation only. It does not authorize packet
rendering, worker dispatch, state-changing tests, or implementation; those
require the explicit post-plan `Approval: APPROVED` gate.
