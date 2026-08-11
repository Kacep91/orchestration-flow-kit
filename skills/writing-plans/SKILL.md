---
name: writing-plans
description: Create compact task plans and deterministic worker packets.
---

# Writing Plans

Use `.tasks/<slug>/plan.md` for guarded and strict code, test, configuration,
and bug changes. Exact bounded `fast` work may start from one complete
`.tasks/<slug>/task.json`; it needs no `plan.md` or approval artifact. When a
plan is used, it records assumptions, success criteria, exact scope, checks,
and checkboxes. A current-turn owner override may waive planning and approval
ceremony, but the waiver is recorded as `OWNER_OVERRIDE` rather than `PASS`.

## One Task JSON

Derive one `.tasks/<slug>/task.json` from the human plan when a plan is
required, or author that complete contract directly for exact bounded `fast`
work. It contains the task identity, revision, goal, package allowlist,
declared checks, and optional `flow_mode`. The default is `fast`; the only
modes are `fast`, `guarded`, and `strict`. Do not create an approved-contract
clone or compare two contract documents.

`fast` runs the worker, canonical worker-result validation, authoritative checks
in `flow_stage.py finish`, and the mandatory Sol Low `simple-code-reviewer` lane
in simple wire mode. `guarded`
runs Sol High plus DeepSeek V4 Pro Max in ordinary wire mode. `strict` is
reserved for an explicit request and runs Sol High, DeepSeek V4 Pro Max, and
GLM 5.2 Max in strong wire mode, while strict pre-mortem remains a separate Sol
plus DeepSeek premortem group.

## Worker Packet And Result

`flow_stage.py start` normally invokes the lower-level renderer. Call it
directly only when working on the primitive itself:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md
```

Retries use the same task and owner plus a delta containing the latest failure,
evidence, hypothesis, and diff. The delta cannot replace identity, scope, or
checks. It contains no worker retry count.

The worker returns exactly one `ofk.worker-result.v2` JSON object. Normal flow
uses `flow_stage.py finish`; the lower-level validator remains available for
focused maintenance:

```bash
python3 -B skills/writing-plans/scripts/validate_worker_result.py \
  --contract .tasks/<slug>/task.json --result result.json --package-id P1 \
  --actual-changed-files0 .tasks/<slug>/actual-files0 \
  --emit .tasks/<slug>/accepted.json
```

The emitted result is canonical. Its actual inventory wins over an allowed
claimed-file mismatch and adds a warning. An actual path outside the package
allowlist, an identity mismatch, a symlink escape, a false passed check, or a
security/data-loss/destructive operation is a hard failure. Reviewer and
optional schema problems are warnings, `needs_changes`, or `incomplete`.

## Stage Context And Tool Flow

Use the canonical `flow_stage.py start` facade once to validate the task and
package, capture cwd/git/task context and the package baseline, render the full
worker prompt, register the named logical stage, and emit one JSON bundle. After
that bundle, batch remaining known-independent read-only tool calls. Do not
reread stage-covered facts unless they conflict, become stale after a write, or
execution resumes. Dependent calls, writes, and checks remain sequential. The
facade executes only the checks declared by the task contract.

Finish with `flow_stage.py finish` to verify the normalized task digest, execute
the declared checks from the repository root, and only then build the exact diff
and NUL-delimited inventory and validate the worker result. Failed or timed-out
checks leave finish telemetry and cannot publish an accepted result.

## Validation Provenance

Each check evidence entry names the exact command, task/revision/package
identity, exit status, and its evidence location. After any in-scope write,
rerun affected checks instead of carrying forward a stale pass. Keep stable
policy, tools, schemas, and output contracts before dynamic task, diff, and
evidence content for cache-prefix hygiene. Fast needs no plan or magic approval
wording; guarded and strict retain `plan.md` and record an already-given owner
instruction in the task contract as `APPROVED` or `OWNER_OVERRIDE`.

## Evidence

Map each success criterion to a declared check or deterministic packet,
ledger, inventory, or diff location. Preserve the baseline-derived inventory
and the full current diff. No installer, deployment recovery, host lock,
lease, or bidirectional sync belongs in this skill.
