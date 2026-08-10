---
name: systematic-debugging
description: Evidence-led debugging guidance for a task-owned Pi check failure.
---

# Systematic Debugging

When a declared check fails without a proven cause, reproduce the exact failure,
trace the first bad value, state one hypothesis, run the smallest diagnostic,
and make the smallest root-cause fix. Keep the worker packet authoritative and
change only its allowlist.

The worker result has no retry count. Sol owns the failure ledger and keeps a
same-owner retry to the latest failure delta. Environment, transport,
cancellation, timeout, and unrelated failures are non-counting sentinels. Do
not turn a missing reviewer or optional schema field into a product failure;
report incomplete evidence or a warning.

Return the debugging evidence, hypothesis, minimal test, fix, validation, and
unknowns through the packet's result contract rather than adding a new Pi
artifact or synchronization mechanism.
