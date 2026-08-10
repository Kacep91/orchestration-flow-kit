---
name: systematic-debugging
description: Evidence-led root-cause investigation for observed bugs, regressions, failing tests or builds, flaky behavior, performance symptoms, and unexpected output. Feature work or routine verification alone is not a trigger, but an unexplained failure observed during either is. Do not use when the root cause is already proven.
---

# Systematic Debugging

## Trigger gate

Activate when a concrete unexplained failure or symptom is observed: a bug, regression, failing
test/build, flaky behavior, performance symptom, or unexpected output. Feature work and routine
verification alone do not trigger this skill, but an unexplained failure discovered during either
does. Do not activate when the root cause is already proven. Once active, gather evidence before
proposing or applying a fix.

## Workflow

1. **Reproduce and capture**: read the complete error, stack, logs, and assertion; reproduce it with
   exact commands or steps; record environment differences and the first failing operation.
2. **Trace the cause**: inspect recent changes and relevant configuration, then trace bad values or
   invalid state backward to where they are introduced. Compare a working path with the broken path.
3. **Test one hypothesis**: state `I think X is the root cause because Y`, run the smallest
   diagnostic or regression test, and change one variable at a time. Keep unknowns explicit.
4. **Fix and verify**: implement the smallest root-cause fix only after evidence supports it; rerun
   the original reproduction and focused regression checks. Sol owns the persisted task-owned
   streak in the plan execution ledger. For the next matching failure, look back to the latest
   row for the same package, command, fingerprint, and hypothesis and increment it, ignoring
   intervening environment/transport or other non-counting sentinel rows. A worker
   `consecutive_count: 0` is not a reset. The same Luna owner handles the first four matching
   fingerprints. On the fifth, stop unchanged retries and return the package, ledger, evidence,
   and hypothesis to Sol for a material re-plan before Luna-only execution can resume. Reuse the
   same Luna when its context remains useful; start one fresh Luna Max only when stale context is
   a diagnosed risk. If Sol cannot form a materially different plan, stop as blocked. A different
   fingerprint, hypothesis, package/command, material change, or passing check resets the count
   and must record why.

Use the bundled references when needed: [root-cause-tracing.md](references/root-cause-tracing.md),
[defense-in-depth.md](references/defense-in-depth.md), and
[condition-based-waiting.md](references/condition-based-waiting.md).

## Report

Return `reproduction`, `evidence`, `working_vs_broken_pattern`, `hypothesis`, `minimal_test`,
`fix_plan`, `validation`, and `unknowns`. For flaky async behavior, prefer observable conditions
over fixed sleeps.
