---
name: writing-plans
description: Create compact task plans and deterministic worker packets.
---

# Writing Plans

Use `.tasks/<slug>/plan.md` for code, test, configuration, and bug changes.
The plan records assumptions, success criteria, exact scope, checks, and
checkboxes. A current-turn owner override may waive planning and approval
ceremony, but the waiver is recorded as `OWNER_OVERRIDE` rather than `PASS`.

## One Task JSON

Derive one `.tasks/<slug>/task.json` from the human plan. It contains the task
identity, revision, goal, package allowlist, declared checks, and optional
`flow_mode`. The default is `fast`; the only modes are `fast`, `guarded`, and
`strict`. Do not create an approved-contract clone or compare two contract
documents.

`fast` runs the worker, canonical worker-result validation, and checks. It does
not dispatch external review. `guarded` requires approval and one advisory Sol
review. `strict` is reserved for an explicit request and may dispatch paired or
pre-mortem lanes.

## Worker Packet And Result

Render one package directly from the task JSON:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md
```

Retries use the same task and owner plus a delta containing the latest failure,
evidence, hypothesis, and diff. The delta cannot replace identity, scope, or
checks. It contains no worker retry count.

The worker returns exactly one `ofk.worker-result.v2` JSON object. Validate it
against the task and the NUL-delimited baseline inventory:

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

## Evidence

Map each success criterion to a declared check or deterministic packet,
ledger, inventory, or diff location. Preserve the baseline-derived inventory
and the full current diff. No installer, deployment recovery, host lock,
lease, or bidirectional sync belongs in this skill.
