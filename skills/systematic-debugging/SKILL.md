---
name: systematic-debugging
description: Evidence-led investigation for an unexplained task-owned failure.
---

# Systematic Debugging

Use this skill when a check or build fails without a proven cause. Reproduce
the exact failure, trace the first bad value, state one hypothesis, run the
smallest diagnostic, then make the smallest root-cause fix. Record the exact
check, fingerprint, evidence, hypothesis, and reset reason in the Sol ledger.

Worker results do not carry a retry count. A repeated task-owned failure stays
with the same owner until Sol changes the hypothesis or scope; environment,
transport, cancellation, and unrelated failures are non-counting sentinels.
Do not turn a missing reviewer or optional schema field into a product failure;
report it as `incomplete` or a warning.

Return `reproduction`, `evidence`, `working_vs_broken_pattern`, `hypothesis`,
`minimal_test`, `fix_plan`, `validation`, and `unknowns`.
