<div align="center">

# Portable Orchestration Flow Kit

**A small reference kit for bounded, evidence-led AI development.**

[Русская версия](README.ru.md)

</div>

This repository describes a portable worker, validation, handoff, and review
flow. It is not an installer, hosted service, or deployment runtime.

The tracked `.pi/` overlay uses native Pi roles and saved chains. Shared Python
tools and schemas remain canonical under `skills/` and are not duplicated in
the overlay.

## Flow

1. Write a concise human plan and derive one `.tasks/<slug>/task.json`.
2. Choose `flow_mode`: `fast` by default, `guarded` for approval plus one
   advisory Sol review, or `strict` only when explicitly requested.
3. Render one worker package directly from that task JSON.
4. Capture a baseline, run the worker and declared checks, then validate the
   `ofk.worker-result.v2` result with canonical `--emit`.
5. Let the actual NUL-delimited inventory override an allowed claimed-file
   mismatch with a warning. Actual writes outside the allowlist are a hard
   failure.
6. For guarded or strict flow, build one structured reviewer packet and run
   the group gate. Results are `accepted`, `needs_changes`, or `incomplete`.

```mermaid
flowchart TD
    REQUEST["Request"] --> KIND{"Lookup or change?"}
    KIND -->|Lookup| ATOMIC{"One exact source?"}
    ATOMIC -->|Yes| ANSWER["Answer without changes"]
    ATOMIC -->|No| LOOKUP_EXPLORER["explorer\nbounded evidence"]
    LOOKUP_EXPLORER --> SYNTH["Sol synthesis\ncritical spot-check only"]
    SYNTH --> ANSWER
    KIND -->|Change| DISCOVERY{"Nontrivial repo task?"}
    DISCOVERY -->|Yes: default prepass| CHANGE_EXPLORER["explorer\npaths + lines + excerpts"]
    CHANGE_EXPLORER --> PLAN["Human plan\n.tasks/<slug>/plan.md"]
    DISCOVERY -->|No| PLAN
    PLAN --> PRECHECK{"Explicit strict\npre-mortem?"}
    PRECHECK -->|No| TASK["One task JSON\n.tasks/<slug>/task.json"]
    PRECHECK -->|Yes| PREMORTEM["strict-premortem chain\nSol + DeepSeek"]
    PREMORTEM --> PREVERDICT{"Pre-mortem verdict"}
    PREVERDICT -->|BLOCK| STOP["Stop with blocker"]
    PREVERDICT -->|REVISE| PLAN
    PREVERDICT -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| DISPATCH["Dispatch luna-worker"]
    MODE -->|guarded| APPROVAL["Approval gate"]
    MODE -->|strict| APPROVAL
    APPROVAL -->|Pending| WAIT["Wait for explicit approval"]
    APPROVAL -->|APPROVED| DISPATCH
    WAIT --> APPROVAL

    DISPATCH --> WORKER["Bounded package\nallowlist only"]
    WORKER --> RESULT["worker result\nofk.worker-result.v2"]
    WORKER --> INVENTORY["Actual inventory\nNUL-delimited files"]
    RESULT --> CHECKS["Declared checks"]
    INVENTORY --> CHECKS
    CHECKS --> VALIDATE["Canonical result validation\n--emit"]
    VALIDATE -->|Fail| DEBUG["One hypothesis\nsame-owner retry delta"]
    DEBUG --> WORKER
    VALIDATE -->|Pass| INTEGRATE["Integration"]

    INTEGRATE --> REVIEW{"Review by flow mode"}
    REVIEW -->|fast: none| DONE["Done"]
    REVIEW -->|guarded: one Sol| GUARDED["guarded-code-review chain"]
    REVIEW -->|strict: paired| STRICT["strict-code-review chain\nSol + DeepSeek"]
    GUARDED --> GROUP["Group validator"]
    STRICT --> GROUP
    GROUP -->|accepted| DONE
    GROUP -->|needs_changes| DISPOSITION{"Fix inside approved scope?"}
    DISPOSITION -->|Yes| REMEDIATE["Remediate and recheck"]
    DISPOSITION -->|No / owner override| DONE
    GROUP -->|incomplete| STRICTGATE{"Explicit strict --gate?"}
    STRICTGATE -->|Yes| STOP
    STRICTGATE -->|No: advisory warning| DONE
    REMEDIATE --> INTEGRATE

    classDef artifact fill:#e8eef7,stroke:#41658a,color:#16202a;
    classDef control fill:#f4ead7,stroke:#9b6b22,color:#16202a;
    classDef worker fill:#e4f1e8,stroke:#39734a,color:#16202a;
    classDef review fill:#f4e5e5,stroke:#914348,color:#16202a;
    classDef stop fill:#f7dddd,stroke:#a13e3e,color:#16202a;
    class PLAN,TASK,RESULT,INVENTORY,VALIDATE artifact;
    class KIND,ATOMIC,DISCOVERY,PRECHECK,PREVERDICT,MODE,APPROVAL,REVIEW,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,DISPATCH,WORKER,CHECKS,INTEGRATE,DEBUG,REMEDIATE worker;
    class PREMORTEM,GUARDED,STRICT,GROUP review;
    class STOP stop;
```

Fast flow does not dispatch external review. Strict flow keeps paired or
pre-mortem lanes, but only after explicit selection. Reviewer and schema gaps
remain truthful warnings or incomplete evidence; they are never forged as a
pass.

## Operational Guarantees

- One exact source is read directly. Broader repository search and evidence
  collection use the standard Luna `explorer`; every nontrivial repo-dependent
  task gets a prepass by default. Sol autonomously splits independent questions
  and follow-up waves without another approval. It trusts cited routine facts,
  avoids duplicate reading, and verifies only critical, conflicting, uncertain,
  security-sensitive evidence and the final diff. `deepseek-explorer` is
  explicit opt-in only.
- One package may own several tightly coupled files. Parallel packages are
  allowed only for disjoint write scopes and contracts, with one writer per
  target per wave. Sol sequences, resolves conflicts, and verifies integration.
- Every acceptance criterion points to a declared check ID or deterministic
  evidence location. Worker checks provide early feedback; the main flow checks
  the integrated state.
- Sol owns failure streaks. A task-owned failure keeps a stable fingerprint,
  hypothesis, evidence, and reset reason; environment and transport failures do
  not increment it. The fifth matching failure requires a material re-plan
  unless the owner overrides the limit.
- After compaction, restart, or interruption, reconcile the plan, task/result
  state, current diff, NUL-delimited inventory, and active package before the
  next write. This check is not normal-path reconciliation infrastructure.
- A review packet uses the current task revision against its captured baseline,
  the complete in-scope diff, and evidence coalesced once per integration or
  remediation wave. Reviewers do not perform semantic retries.
- Strict external lanes use one preflight-selected pinned route, without model
  probes or mid-flight provider switching. Missing evidence is `incomplete`.

## Commands

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md

python3 -B skills/writing-plans/scripts/validate_worker_result.py \
  --contract .tasks/<slug>/task.json --result result.json --package-id P1 \
  --actual-changed-files0 .tasks/<slug>/actual-files0 \
  --emit .tasks/<slug>/accepted.json

python3 skills/handoff/scripts/update_review_packet.py \
  --packet .tasks/<slug>/reviewer.task.md --structured \
  --contract .tasks/<slug>/task.json \
  --worker-result .tasks/<slug>/accepted.json \
  --diff .tasks/<slug>/current.diff
```

`skills/handoff/scripts/no_git_diff.py` captures the baseline and emits the
exact diff plus its canonical changed-file inventory. The Pi runner accepts
raw JSON or one outer `json` fence and publishes transport metadata separately.
The review schema lives in
`skills/code-reviewer/references/review-lane-result.v1.schema.json`; its
validator can consume the quota `--preflight` result directly.

## Checks

Run the repository's declared checks from the root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s skills/writing-plans/scripts -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s skills/handoff/scripts -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s skills/code-reviewer/scripts -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s skills/pi-worker/scripts -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/test_manifest.py
```

The kit deliberately contains no lease service, deployment recovery, installer,
or bidirectional host synchronization.

`manifest.json` is the names-only source of truth for the portable role and
skill inventory. Role files describe host integrations; a host must expose or
adapt their named models and capabilities. The bundled checks cover deterministic
scripts and policy structure. Browser validation and a real Pi model invocation
require the corresponding host environment and are not claimed by those checks.

Detailed references: [orchestration](docs/ORCHESTRATION.en.md),
[code review](docs/CODE_REVIEW.en.md), and the [Russian README](README.ru.md).
