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

## Choose the smallest complete plan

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
- **Success Criteria**: observable behavior and exact acceptance checks.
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

## Worker packets

Use the standard-library renderer when dispatching one bounded package instead of the full plan:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --input initial.json --output worker.md
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode retry --input retry.json --initial-package worker.md --output retry.md
```

Initial JSON must contain exactly `owner` and one `package` with `id`, `objective`, `scope`
(`write_allowlist`, `read_context`, `non_scope`), `contracts`, ordered `steps`, `evidence`, and
`validation`. All lists must be non-empty strings; paths, contracts, evidence, and validation are
sorted, while `steps` retain input order. Retry JSON must contain the same `owner`, a
`fingerprint`, non-empty `latest_validation_evidence`, one of `changed_diff` or `diff_reference`,
`revised_hypothesis`, and a non-negative `consecutive_count`; `reset_reason` is required for a
zero count. Retry packets reject scope, contract, step, plan, wave, or ledger replacement and
must use the initial packet to verify the owner. Inputs reject duplicate or unknown keys and
volatile metadata. Outputs are atomic, must not alias the input JSON or authoritative initial
package, and contain no generated hashes.

Dispatch only the initial packet for the first attempt. Send a retry delta only for a reproducible
task-owned failure; keep the original package and contracts authoritative, and include only the
latest failure/diff/validation state in the delta.
