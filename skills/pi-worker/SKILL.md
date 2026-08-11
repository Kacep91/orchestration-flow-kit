---
name: pi-worker
description: Run one isolated Pi model task and publish its output atomically.
---

# Pi Worker

Use one self-contained task packet and one model invocation:

```bash
python3 skills/pi-worker/scripts/run_pi_worker.py \
  --model <provider/model> --thinking <level> --task-file packet.md \
  --cwd <project> --out result.json --timeout <seconds>
```

Tools, context files, skills, extensions, sessions, prompt templates, themes,
and approval prompts are disabled unless an explicit tool allowlist is passed.
Transport metadata is written separately and accepted output is replaced only
after successful publication. Transport failures, including timeouts, never
replace prior output; a timeout terminates the complete Pi process group while
preserving timeout status, captured stdout/stderr, `exit_code: null`, and
metadata.

The runner accepts raw assistant JSON or exactly one outer lowercase `json`
fence, normalizes the fence away, and rejects prose, multiple fences, malformed
JSON, non-finite values, unresolved operation tags, empty output, and failed
terminal events. It owns transport and metadata; task/result validation belongs
to `writing-plans`.

External review or pre-mortem dispatch is only for explicit `strict` flow. The
group validator consumes the emitted metadata and optional quota preflight;
transport success alone is not a review decision. No semantic retry, lease,
host lock, deployment, or recovery behavior belongs here.
