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

Fast dispatches the worker and no reviewer. Guarded dispatches one advisory Sol
review after checks. Strict may dispatch the paired code-review chain or the
paired pre-mortem chain, but only after explicit selection and required
approval. Render a package with the canonical root script:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md
```

The worker returns exactly `ofk.worker-result.v2`. Validate it with the root
`validate_worker_result.py` and `--emit`; actual changed-file inventory is
canonical. Same-owner retries carry only a failure delta and never replace the
initial packet, identity, scope, or checks.

Map every acceptance criterion to a declared check or deterministic packet,
ledger, inventory, diff, or review evidence location. Keep Pi native roles and
chains task-agnostic; task-local context belongs in the rendered packet.
