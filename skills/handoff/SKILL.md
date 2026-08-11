---
name: handoff
description: Prepare one deterministic reviewer handoff with an exact diff.
---

# Reviewer Handoff

Use `git diff` first for Git worktrees. For declared no-Git text targets,
capture a baseline and build the exact diff with `scripts/no_git_diff.py`:

```bash
python3 skills/handoff/scripts/no_git_diff.py capture \
  --baseline .tasks/<slug>/baseline.json --target path/to/file
python3 skills/handoff/scripts/no_git_diff.py build \
  --baseline .tasks/<slug>/baseline.json --output .tasks/<slug>/current.diff \
  --changed-files0 .tasks/<slug>/actual-files0 --target path/to/file
```

The baseline also produces a canonical NUL-delimited actual changed-file
inventory. It records missing targets, rejects symlink, binary, duplicate, and
path-set drift cases, and publishes outputs atomically without changing target
files.

## Structured Packet

The deterministic updater is the only packet writer. Its structured form takes
one task JSON, one canonical emitted worker result, and one current diff. It
projects machine-owned task, completed package, actual inventory, validation,
review contract, and update-log sections. Sol supplies only task-specific
contracts/callers, browser evidence, and known gaps. Ordinary section updates
may be read from stdin with `--updates -`; no mandatory temporary update JSON is
needed for structured handoff.

```bash
python3 skills/handoff/scripts/update_review_packet.py \
  --packet .tasks/<slug>/reviewer.task.md --structured \
  --contract .tasks/<slug>/task.json \
  --worker-result .tasks/<slug>/accepted.json \
  --diff .tasks/<slug>/current.diff \
  --contracts "relevant caller evidence" \
  --browser-evidence "NOT APPLICABLE" \
  --known-gaps "Missing fact: NONE"
```

Packet topology, fenced diffs, unchanged sections, and atomic replacement are
preserved. The updater rejects a diff whose parsed paths disagree with the
canonical actual inventory. `.tasks` lifecycle files stay outside the review target unless the
task explicitly includes them.

Do not add deployment, installer, recovery, lease, host-lock, or bidirectional
sync behavior to this skill.
