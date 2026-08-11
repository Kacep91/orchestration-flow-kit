---
name: handoff
description: Native Pi guidance for the deterministic reviewer handoff.
---

# Reviewer Handoff

Use the canonical root tools, not a Pi copy. Build the exact current diff and
NUL-delimited actual inventory with
`skills/handoff/scripts/no_git_diff.py` when the target is outside Git, or use
`git diff` first in a Git worktree.

Project the task JSON, canonical emitted `ofk.worker-result.v2`, and current
diff with `skills/handoff/scripts/update_review_packet.py`. Supply relevant
contracts, browser evidence, and known gaps explicitly. The updater remains the
only packet writer, verifies that diff paths exactly match the canonical actual
inventory, and preserves topology and unchanged sections. The canonical actual inventory
is the only allowed source for changed-file claims.

Do not add installers, sync frameworks, leases, host locks, deployment
recovery, or bidirectional synchronization to the Pi overlay. Lifecycle files
under `.tasks/` stay outside the review target unless the task explicitly
includes them.
