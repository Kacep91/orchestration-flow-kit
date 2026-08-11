---
name: writing-plans
description: Native Pi guidance for one task JSON and bounded worker packets.
---

# Writing Plans

Write a concise human plan for code, test, configuration, or bug work, then
derive one `.tasks/<slug>/task.json`. The task JSON contains the task ID,
revision, goal, package allowlist, declared checks, and `flow_mode` of `fast`,
`guarded`, or explicit `strict`. It is the single task contract; do not create
an approved-contract clone.

Fast runs the mandatory Sol Low `simple-code-reviewer` lane after the worker and
checks. Guarded runs Sol High plus DeepSeek V4 Pro Max. Strict code review runs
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

The worker returns exactly `ofk.worker-result.v2`. Normal flow runs the declared
checks and `flow_stage.py finish`; the actual changed-file inventory is
canonical. The lower-level validator remains a root canonical primitive for
focused maintenance. Same-owner retries carry only a failure delta and never
replace the initial packet, identity, scope, or checks.

Map every acceptance criterion to a declared check or deterministic packet,
ledger, inventory, diff, or review evidence location. Keep Pi native roles and
chains task-agnostic; task-local context belongs in the rendered packet.

Start one named logical stage with the canonical `flow_stage.py start` facade.
Its one JSON bundle includes cwd/git/task context and the complete worker prompt.
Batch remaining known-independent read-only tool calls, but do not reread
stage-covered facts unless they conflict, become stale after a write, or
execution resumes. Dependent calls, writes, and checks remain sequential; the
facade does not execute arbitrary commands.

The lifecycle is complete only after `flow_stage.py finish` produces the exact
diff, NUL-delimited actual inventory, and canonical emitted result. Validation
evidence records the exact command, identity, exit status, and location. Rerun
affected checks after each in-scope write; do not reuse a stale pass.
