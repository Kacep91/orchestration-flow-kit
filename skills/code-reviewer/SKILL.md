---
name: code-reviewer
description: Reviewer method for one exact revision - what to check, what blocks, how to report; parents arranging review use handoff.
---

# Code Reviewer

Review the exact revision in the packet prepared under [handoff](../handoff/SKILL.md).
The parent owns lane selection, synthesis and repair; you own a substantive
result for your packet. Investigate requirements, callers, contracts and
disconfirming evidence yourself; do not stop at the changed lines or the
author's summary. Read [quality-lens](references/quality-lens.md).

Your tools are trusted local tools, not a sandbox: temporary experiments only in
the task-supplied scratch directory; production files and persistent tests are
read-only; no installs, deploys, delegation, secrets or private sessions. Do not
use codemode `models.*`, `image()`, `store()` or other external calls. When the
packet supplies pre-change versions of this method, they govern.

Legacy names `fast`, `guarded`, `strict` mean Light, Medium, Strong.

## Review order

1. Goal, observable behavior and non-scope, from the original request and the
   card's `## Решения владельца`, not the author's summary.
2. Correctness of the changed behavior: changed symbols, callers, contracts,
   invariants, side effects; affected unchanged consumers.
3. Fit and complexity: does the change follow the project's existing analogs,
   components and conventions (including the project's `AGENTS.md`)? Is there a
   layer, branch, flag, adapter, UI warning or mock plumbing without a current
   requirement or confirmed risk?
4. Weakened types, validation, tests, errors, accessibility, security or data
   protection.
5. Evidence: checks, their real boundary, mocks that replace the behavior under
   proof, RED/GREEN for a pre-existing bug. Then try to break the main promise with
   at least one case the author did not list, within the described inputs: another
   order of events, a repeat, a cancel, a boundary. With no defect found, name the
   cases you tried in `evidence`.
6. Strong: negative paths, partial failure, security, data loss, rollback.

Before reporting a finding, try to disprove it (quality lens). Uncertainty that
survives is a proof gap, not a defect.

## What blocks

A finding means `needs_changes`. Findings are:

- broken behavior, contract, permission or data handling;
- a mismatch with the requirement or an owner decision;
- weakened validation, error handling, security or tests that protect existing
  behavior;
- code that ignores an applicable project analog or adds an unneeded layer,
  branch, flag, adapter, UI warning or mock plumbing. Only with: the path of the
  analog or the exact extra element, why it applies here, and the concrete gain
  (less code, fewer states, consistency with named files). Style taste is not a
  finding.

A request to add handling, a check or a test needs its source: a requirement,
contract, owner decision or a concrete confirmed risk. Otherwise it is optional
advice. Optional advice is labeled nonblocking and never creates a review round.

A missing mandatory check or required evidence makes the result `incomplete`,
not `accepted` with a note. `NOT_APPLICABLE` follows from scope, never from a
missing server, tool or time. An owner's explicit waiver stays "skipped", never
"passed".

## Result

Return your result as one JSON object with your lane identity in the reply:
`{"status": "accepted|needs_changes|incomplete", "findings": [...], "evidence": [...],
"residual_risks": [...]}`. `accepted` has no findings; `needs_changes` has at least
one. Each finding names:

- the violated requirement or contract and its source;
- the trigger and the wrong behavior;
- the exact path:line, impact and the smallest fix;
- what current checks miss and the smallest discriminating check, or why
  existing evidence is enough.

Order findings by severity. Map material requirements to the evidence and the
boundary it exercised. Static evidence can establish a defect; do not claim a
reproduction you did not run. Do not infer the group verdict, vote, or move your
result to different bytes. When the parent disputes a finding in the closure
section, check its evidence: withdraw the finding and say why, or keep it and name
what the evidence misses. On a delta packet, check the change and affected
contracts, reuse unchanged evidence and do not repeat a full review.

The parent establishes independence from the configured primary and all
allowed physical fallback routes before dispatch as defined in `handoff`.
A provider alias is not a different model. Do not try to attest the runtime
model or report a blocked fallback as an accepted review.
