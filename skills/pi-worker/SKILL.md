---
name: pi-worker
description: Run isolated Pi model workers from task files with arbitrary models and thinking levels.
---

# Pi Worker

Use this skill for a packet-first task that should be handled by Pi in a
non-interactive, isolated process. Give the worker one task packet and compare
models or thinking levels by reusing the same task file.

Make the packet self-contained, including applicable repository rules and exact
read/write scope, because ambient `AGENTS.md` and `CLAUDE.md` discovery is disabled.
For read-only A/B runs, reuse the same cwd. For implementation A/B runs, use
separate worktrees created from the same state so the workers cannot affect each
other.

Run the bundled CLI:

```bash
python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model <provider/model> \
  --thinking <off|minimal|low|medium|high|xhigh|max> \
  --task-file <packet.md> \
  --cwd <project> \
  --out <accepted-output.md> \
  --timeout <seconds> \
  [--tools read,grep]
```

The command runs Pi with print mode, no session, no context files, no skills,
no extensions, no prompt templates, no themes, and no project approval. Tools
are disabled unless an explicit comma-separated `--tools` allowlist is given.
The model is passed through without local allowlisting. Treat every enabled tool
as an explicit capability grant; prefer `read,grep,find,ls` for read-only work.

Output is accepted only when Pi exits successfully and writes non-whitespace
stdout. It is atomically replaced at `--out`; failed, timed-out, and empty
runs never replace an existing accepted output. Each attempted run writes
machine-readable timing and status metadata to `<out>.meta.json`, including
the command, model, thinking level, exit code, and whether output was
published.

Use `--dry-run` to print the exact shell-escaped Pi command without starting
Pi or writing output. Tests can set `PI_WORKER_BIN` to a fake executable; normal
runs use `pi` from `PATH`.
