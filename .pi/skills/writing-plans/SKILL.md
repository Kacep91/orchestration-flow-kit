---
name: writing-plans
description: Native Pi guidance for one task JSON and bounded worker packets.
---

# Writing Plans

For guarded and strict code, test, configuration, or bug work, write a concise
human plan and derive one `.tasks/<slug>/task.json`. Exact bounded `fast` work
may author that complete task JSON directly. The task JSON contains the task ID,
revision, goal, package allowlist, declared checks, and `flow_mode` of `fast`,
`guarded`, or explicit `strict`. It is the single task contract; do not create
an approved-contract clone.

Fast uses one complete `task.json` without `plan.md` or approval and runs the
mandatory Sol Low `simple-code-reviewer` lane after the worker and finish.
Guarded and strict retain `plan.md` and recorded approval. Guarded runs Sol High plus DeepSeek V4 Pro Max. Strict code review runs
Sol High, DeepSeek V4 Pro Max, and GLM 5.2 Max; strict pre-mortem remains a
separate Sol plus DeepSeek group. Guarded and strict record already-given
approval without requiring magic chat wording. The normal stage facade invokes
the root canonical renderer; do not call the lower-level renderer separately
during normal flow.

Before a review group's external lanes, run
`skills/pi-worker/scripts/check_review_usage.py` once for the group and dispatch
each selected model through
`skills/pi-worker/scripts/run_pi_worker.py`. Keep its transport metadata with
the report; a native chain success is not semantic acceptance. Direct DeepSeek
fallback is valid for guarded and pre-mortem, while strict requires OpenCode.

The worker returns exactly `ofk.worker-result.v2`. Normal flow uses
`flow_stage.py finish` to verify the canonical task digest, execute the declared
checks, and then publish the canonical actual changed-file inventory. A failed
or timed-out check leaves finish telemetry and cannot publish accepted output.
The lower-level validator remains a root canonical primitive for focused
maintenance. Same-owner retries carry only a failure delta and never replace
the initial packet, identity, scope, or checks.

Map every acceptance criterion to a declared check or deterministic packet,
ledger, inventory, diff, or review evidence location. Keep Pi native roles and
chains task-agnostic; task-local context belongs in the rendered packet.

Start one named logical stage with the canonical `flow_stage.py start` facade.
Its one JSON bundle includes cwd/git/task context and the complete worker prompt.
Batch remaining known-independent read-only tool calls, but do not reread
stage-covered facts unless they conflict, become stale after a write, or
execution resumes. Dependent calls and writes remain sequential; the facade
executes only checks declared by the task contract.

The lifecycle is complete only after `flow_stage.py finish` produces the exact
diff, NUL-delimited actual inventory, and canonical emitted result. It executes
declared checks before those artifacts and records the exact command, identity,
exit status, and location. Rerun affected checks after each in-scope write; do
not reuse a stale pass.
