---
name: writing-plans
description: Create decision-complete implementation plans for code, test, configuration changes, and bug investigations. Use before edits for those changes; do not use for simple read-only lookups.
---

# Writing Plans

Create `.tasks/<slug>/plan.md` before changing code, tests, or configuration, and before
investigating a bug. Skip the plan only for a simple read-only lookup. Planning is read-only;
do not edit the target until the plan is ready and any required approval gate is satisfied.

## Approval gate

The final plan starts with `Approval: PENDING`. After preparing it, the main thread sends a
concise user-facing approval summary naming the inspected evidence, approved scope, and next
investigation path, then stops. Only an explicit user response containing `Approval: APPROVED`,
recorded in the plan after that summary, permits packet rendering, worker dispatch, state-changing
tests, and implementation edits. A pre-mortem `PASS` permits final-plan preparation only. A
material re-plan resets approval and requires a fresh summary and explicit approval; ordinary
validation-only updates do not reset approval. The packet renderer is a pure schema renderer and
does not authorize work or inspect plan approval, so the main thread must enforce this gate.

Approval follows the task path. A Minimal/Mechanical plan uses one `Scope:` line
for the approved objective, allowlist, checks, and next path; it omits `Deferred`
when nothing is intentionally excluded. Standard, Risky, and ambiguous plans
retain concise `Included` and `Deferred` sections. A mismatch in the approval
summary is a scope issue to resolve before dispatch.

One approval binds to the exact normalized task-contract revision, not to a
package. Every unchanged package, wave, declared check, same-owner retry,
integration check, and selected review mode inherits that approval. A change to
any task-contract field is material: it requires a new revision, returns the
plan to `Approval: PENDING`, and needs fresh approval before the approved
snapshot is replaced. Execution/validation ledger results, failure counts,
review evidence, and status-only updates are non-material and do not reset
approval.

## Contract And Result Lifecycle

Worker packets use the mandatory versioned `ofk.task-contract.v1` task contract
and `ofk.worker-result.v1` result contract. Before every initial or retry
render, `render_worker_packet.py` loads the current contract and
`.tasks/<slug>/approved-contract.json`; their normalized structures must be
equal. The renderer then selects exactly one package and emits its protocol,
output contract, and declared check IDs.

After a contract worker finishes, run
`validate_worker_result.py --contract <path> --result <path> --package-id <id>`. The validator is
the result gate: it fails closed on identity, exact allowlist paths, check IDs,
status, and failure state before the result is accepted. A passed result has
only passing checks; a failed result names a failed or not-run check and the
required failure state. The implementation and focused tests are the detailed
schema authority; this skill does not duplicate their field tables.

Writing-plans owns the mandatory contract rendering and result validation. The
Pi runner owns its JSONL/native metadata and publication semantics; the handoff
skill only projects accepted worker facts into the generic review packet.

## Acceptance Evidence And Resume

Map every acceptance criterion to an existing declared check ID or a deterministic evidence
location such as a plan section, ledger row, captured diff, or review packet section. Keep this map
in the plan or packet; do not change `ofk.task-contract.v1` just to add evidence metadata.

After compaction, restart, or interrupted continuation, reconcile before any further state-changing
action: reread the current plan and execution/validation ledgers, compare current and approved
contracts, and reconcile status, tracked diff, NUL-delimited untracked inventory, and package state.
Normal uninterrupted work needs no extra checkpoint or new artifact.

## Choose the smallest complete plan

Classify before writing a plan or handoff. Use these five paths and fail upward
when a boundary is uncertain:

| Path | Plan and approval | Worker or review |
| --- | --- | --- |
| Lookup | None | One standard Luna XHigh `explorer`; no implementation work. |
| Broad read-only | None | Independent explorers for independent evidence questions. |
| Minimal Mechanical | Compact plan with one `Scope:` line | `luna-fast-worker`; classify before handoff and skip the review packet. |
| Standard behavior | Decision-complete plan with `Included` and `Deferred`, then approval | `luna-worker`; choose Simple or Ordinary structured review. |
| Risky | Full plan, prepared paired pre-mortem, `Included` and `Deferred`, then approval | `luna-worker`; Strong structured review and all applicable gates. |

If the work could be Standard or Risky, use Risky. If review severity is unclear,
choose the stronger neighboring mode. Mechanical selection happens before
creating or updating the deterministic handoff packet.

Use a compact single-package plan when one owner can deliver and validate the behavior without
cross-package dependencies. Keep it to roughly one screen and include:

- goal, assumptions, success criteria, and non-scope;
- one behavior package with exact write allowlist, owner, and validation commands;
- one compact execution row with package, agent ID, command/test identity, failure fingerprint,
  hypothesis, consecutive count, reset reason, and status;
- one compact validation row with scope, exact command, result, and freshness/status;
- checkboxes for implementation and validation.

Do not expand a single-package plan into ceremonial waves or repeat repository context already in
the package. A bounded bug investigation may use the same compact form with reproduction and
hypothesis checks as its package.

Use the full multi-wave plan only when packages have real dependencies, multiple writers,
cross-module contracts, a broad UI flow, or uncertain root cause with material blast radius.

## Full multi-wave plan

Record these sections and keep them current:

- **Assumptions**: repository state, ownership, and unresolved facts.
- **Success Criteria**: observable behavior, exact acceptance checks, and an evidence map for each
  acceptance criterion.
- **Scope / Non-Scope**: paths and behavior included or excluded.
- **Waves**: ordered execution waves. Each wave contains cohesive behavior packages, dependencies,
  one writer per path, and a concrete stop condition.
- **Package Specs**: for every package, list the behavior change, exact write allowlist, read-only
  context, owner, and exact validation commands.
- **Execution Ledger**: track each package, owner, command, failure fingerprint, hypothesis,
  consecutive count, reset reason, and status.
- **Validation Ledger**: track each scope, exact command, result, and last relevant wave.

Use exact paths and commands, not broad goals such as "run tests". Do not silently expand a write
allowlist; add a package or revise the plan when scope changes. Record actual results, failures,
resets, and remaining risks without duplicating command output already stored in a durable ledger.
For a large or risky change, run the packet-first technical pre-mortem before finalizing the plan.

The persisted failure streak belongs to Sol's execution ledger, not to a worker
result. For a task-owned failure, look back to the latest matching row for the
same package, command, fingerprint, and hypothesis and increment its count.
Ignore intervening environment, transport, timeout, unavailable-service,
cancellation, and other non-counting sentinel rows. A worker
`consecutive_count: 0` is only such a sentinel and never resets the persisted
matching streak. Record a reset only for a pass, changed fingerprint/package/
command, material implementation or hypothesis change, or user scope change.

## Worker packets

Use the standard-library renderer when dispatching one bounded package instead of the full plan:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract contract.json \
  --approved-contract approved-contract.json --package-id <id> \
  --output worker.md
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode retry --contract contract.json \
  --approved-contract approved-contract.json --package-id <id> \
  --retry-input retry.json --initial-package worker.md --output retry.md
```

The initial command selects one package from equal normalized current and
approved contracts. The retry command uses the same contract inputs and package
ID, plus one retry delta and the authoritative initial packet; it re-renders the
canonical package before accepting the delta. The renderer rejects scope,
contract, step, plan, wave, or ledger replacement, validates retry ownership and
identity, and writes outputs atomically without generated hashes.

Dispatch only the initial packet for the first attempt. Send a retry delta only for a reproducible
task-owned failure; keep the original package and contracts authoritative, and include only the
latest failure/diff/validation state in the delta. The selected packet's Output Contract remains
authoritative for both initial and retry responses. This same-owner retry is distinct from review:
external review-lane dispatch has no semantic corrective retry.

Build review targets from the current approved revision against its captured baseline, excluding
changes already accepted under an earlier revision. Coalesce packet evidence and update the
deterministic review packet once per integration wave or remediation wave, not once per evidence
file.
