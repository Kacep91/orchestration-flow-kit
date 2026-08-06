---
name: technical-premortem
description: Packet-first review of a short design draft before the final implementation plan is written. Use for large or risky changes, migrations, contract changes, authorization decisions, or production configuration risk; do not use for diff review, incidents, or implementation.
---

# Technical Pre-Mortem

## Dispatch and boundary

- Review one short design-draft packet before the final plan is written. Dispatch one bounded
  Sol Medium pre-mortem per session by default; do not re-dispatch unless explicitly requested.
- The packet must state the goal, intended behavior, scope and non-scope, cohesive packages and
  write allowlists, acceptance criteria, validation, assumptions, and relevant repository evidence.
- Review the packet and its named context first. Do not perform broad repository rediscovery. If
  one material fact is missing, name one exact proof operation; do not roam for extra context.
- Do not edit code, the plan, or any file. Return findings to the orchestrator.
- A `PASS` permits final-plan preparation only. It does not authorize packet rendering, worker
  dispatch, state-changing tests, or implementation edits; those require explicit user
  `Approval: APPROVED` after the final-plan approval summary.

## Review

Assume the design shipped and failed. Challenge each risk against current contracts and evidence;
separate verified facts from assumptions. Check only relevant failure surfaces: indirect consumers,
strict schemas, identity and ownership, concurrency and idempotency, partial failure, deploy order,
rollback, operational defaults, and tests that may mock away the changed boundary. Do not use a
coverage quota.

Order findings by harm. For each, give the symptom, causal mechanism with `path:line`, the one
operation that would prove it false, and the smallest plan mitigation. Then state blast radius,
rollback implications, and one verdict:

- **PASS**: suitable for final-plan preparation; it is not implementation approval.
- **REVISE**: implementable only after the named plan edits.
- **BLOCK**: do not implement until the blocking risk, forbidden mechanism, or scope problem is
  resolved.

Report and stop. A pre-mortem does not implement the change or write the final plan.
