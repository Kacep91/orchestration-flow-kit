# Orchestration Flow

This document is the detailed policy companion to `AGENTS.md`. The flow is
deliberately small: one human plan, one derived task JSON, one bounded worker,
canonical result validation, and proportional review.

## Modes

`fast` is the default. It runs the worker, baseline inventory, result validator,
and declared checks. No external reviewer is dispatched.

`guarded` requires approval before implementation and runs one advisory Sol
review after checks. A reviewer finding is `needs_changes` or a warning and is
not hidden from the owner.

`strict` is selected only by an explicit user request. It may run the paired
pre-mortem or review lanes, with route and pinned model identity supplied by
the group preflight. Missing, malformed, or provider-incomplete evidence is
`incomplete`, not `accepted`.

An atomic lookup is permitted only when one exact authoritative source answers
one deterministic factual question. Ambiguous or synthesized evidence uses the
normal explorer path.

The standard Luna `explorer` is the default for broader repository search,
call-path and ownership mapping, and evidence collection. Every nontrivial
repository-dependent task gets an explorer prepass unless exact evidence is
already supplied. Sol autonomously chooses bounded questions, parallel lanes,
and targeted follow-up waves without another approval. The packet carries exact
paths, 1-based lines, short raw excerpts, facts, inferences, unknowns, and
confidence. Sol trusts cited routine facts and does not repeat delegated reads;
it rereads only decision-critical, conflicting, uncertain, security-sensitive
evidence and the final integrated diff. Do not automatically substitute
`deepseek-explorer`; it is explicit opt-in only.

The tracked `.codex/` directory is source material to merge into a host's
`CODEX_HOME`; it does not auto-load from the project. Pi loads trusted project
`.pi/settings.json` for its package and flow role overrides. Host authentication
and provider availability remain external. Shared Python tools and schemas stay
canonical under `skills/`, intentionally not copied because private host skills
are excluded.

## Detailed Flow

```mermaid
flowchart TD
    REQUEST["Request"] --> KIND{"Lookup or change?"}
    KIND -->|Lookup| ATOMIC{"One exact source?"}
    ATOMIC -->|Yes| ANSWER["Answer without a plan"]
    ATOMIC -->|No| LOOKUP_EXPLORER["explorer\npaths, lines, excerpts"]
    LOOKUP_EXPLORER --> SYNTH["Sol synthesis\ncritical spot-check only"]
    SYNTH --> ANSWER
    KIND -->|Change or bug| DISCOVERY{"Nontrivial repo task?"}
    DISCOVERY -->|Yes: default prepass| CHANGE_EXPLORER["explorer\nbounded evidence packet"]
    CHANGE_EXPLORER --> PLAN[".tasks/<slug>/plan.md\nassumptions, scope, checks"]
    DISCOVERY -->|No| PLAN
    PLAN --> RISK{"Strict pre-mortem selected?"}
    RISK -->|No| TASK[".tasks/<slug>/task.json\nidentity, revision, package, checks"]
    RISK -->|Yes| PM["strict-premortem chain\nprepared packet, Sol + DeepSeek"]
    PM --> PMV{"PASS / REVISE / BLOCK"}
    PMV -->|REVISE| PLAN
    PMV -->|BLOCK| STOP["Stop and resolve blocker"]
    PMV -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| START["flow_stage start\ncontext + baseline + packet"]
    MODE -->|guarded| GATE["Approval required"]
    MODE -->|strict| GATE
    GATE -->|Pending| HOLD["No dispatch"]
    GATE -->|APPROVED| START
    HOLD --> GATE

    START --> BATCH["Batch independent\nread-only calls"]
    BATCH --> WORK["luna-worker\nno external review"]
    WORK --> RESULT["ofk.worker-result.v2\nactual changed files"]
    RESULT --> CHECK["Declared checks\nfocused validation"]
    CHECK --> FINISH["flow_stage finish\ndiff + inventory + validation"]
    FINISH -->|Failure| DEBUG["Systematic debugging\none hypothesis, retry delta"]
    DEBUG --> WORK
    FINISH -->|Pass| INTEGRATE["Integration and browser check\nwhen applicable"]

    INTEGRATE --> ROUTE{"Review route"}
    ROUTE -->|fast| DONE["Complete"]
    ROUTE -->|guarded| SOL["guarded-code-review\none advisory Sol lane"]
    ROUTE -->|strict| PAIRED["strict-code-review\npaired Sol + DeepSeek lanes"]
    SOL --> GROUP["validate_review_lane_result.py\ngroup decision"]
    PAIRED --> GROUP
    GROUP -->|accepted| DONE
    GROUP -->|needs_changes| DISPOSITION{"Fix inside approved scope?"}
    DISPOSITION -->|Yes| FIX["Remediation wave\ntargeted checks"]
    DISPOSITION -->|No / owner override| DONE
    GROUP -->|incomplete| STRICTGATE{"Explicit strict --gate?"}
    STRICTGATE -->|Yes| STOP
    STRICTGATE -->|No: advisory warning| DONE
    FIX --> INTEGRATE

    classDef artifact fill:#e8eef7,stroke:#41658a,color:#16202a;
    classDef control fill:#f4ead7,stroke:#9b6b22,color:#16202a;
    classDef worker fill:#e4f1e8,stroke:#39734a,color:#16202a;
    classDef review fill:#f4e5e5,stroke:#914348,color:#16202a;
    classDef stop fill:#f7dddd,stroke:#a13e3e,color:#16202a;
    class PLAN,TASK,START,RESULT,FINISH artifact;
    class KIND,ATOMIC,DISCOVERY,RISK,PMV,MODE,GATE,ROUTE,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,BATCH,WORK,CHECK,DEBUG,INTEGRATE,FIX worker;
    class PM,SOL,PAIRED,GROUP review;
    class STOP stop;
```

## Task And Worker Boundary

The human plan produces one `.tasks/<slug>/task.json`. It carries task ID,
revision, goal, package allowlist, checks, and optional `flow_mode`; absent mode
means `fast`. There is no approved-contract copy and no equality ceremony.

Start the canonical stage facade from that JSON:

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py start \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --packet .tasks/<slug>/worker.P1.md \
  --telemetry .tasks/<slug>/stage.jsonl
```

The packet fixes identity, owner, scope, contracts, steps, evidence, and check
IDs. A retry uses only a same-owner failure delta and never carries a worker
retry count or replaces task scope.

The worker runs the declared checks, then `flow_stage.py finish` builds the exact
diff and NUL inventory and validates the `ofk.worker-result.v2` result. A false
`passed` result, an identity mismatch, path or symlink escape, an actual write
outside the allowlist, a foreign-change violation, or an unconsented
destructive/security/data-loss operation is hard. Other reviewer or schema
problems are structured warnings, `needs_changes`, or `incomplete`.

### Ownership And Failure State

A package is the ownership unit and may cover several tightly coupled files.
Parallel packages require disjoint write scopes and contracts, with one writer
per target per wave. Sol owns sequencing, conflict resolution, integrated-state
checks, and the authoritative failure ledger.

For a reproducible task-owned failure, that ledger records the package and check,
a stable fingerprint, the current hypothesis, evidence, and reset reason.
Environment, transport, timeout, unavailable-service, and cancellation failures
do not advance the streak. A passing check or changed fingerprint, hypothesis,
package, or command resets it. The same owner handles the first four matching
failures; the fifth requires a material re-plan unless the owner overrides that
limit. The worker never supplies the authoritative count.

Every acceptance criterion maps to a declared check ID or a deterministic
location in the plan, canonical result, diff, or review packet. This mapping does
not require another schema or evidence artifact.

## Stage Context And Tool Batching

The canonical `flow_stage.py start` facade validates one task/package, returns
one JSON context bundle with cwd, repository root, branch, HEAD, status, task,
package, and the complete worker prompt, captures the package baseline, renders
the packet, and appends local JSONL telemetry for the named logical stage. It
reuses `task_contract.py` and `render_worker_packet.py`; it does not infer
semantic ownership or execute arbitrary commands.

After one stage-start bundle, batch the remaining known-independent read-only
tool calls. Do not reread stage-covered facts unless they conflict, become stale
after a write, or execution resumes. Keep dependent calls, writes, and checks sequential. Finish calls
the existing `no_git_diff.py` and `validate_worker_result.py` modules in that
order and returns one JSON result bundle with the exact diff, NUL inventory,
canonical result, and telemetry paths.

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py start \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --packet .tasks/<slug>/worker.P1.md \
  --telemetry .tasks/<slug>/stage.jsonl

python3 -B skills/writing-plans/scripts/flow_stage.py finish \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --diff .tasks/<slug>/current.diff \
  --actual-files0 .tasks/<slug>/actual-files0 \
  --result result.json --telemetry .tasks/<slug>/stage.jsonl \
  --emit .tasks/<slug>/accepted.json
```

## Inventory And Handoff

Capture a baseline before implementation. `no_git_diff.py build` emits both the
exact unified diff and a NUL-delimited actual changed-file inventory. The actual
inventory is canonical: an allowed claimed-file mismatch produces a warning and
does not replace the actual list. A path outside the allowlist remains hard.

The structured handoff updater takes the task JSON, emitted worker result, and
current diff. It projects machine-owned sections and accepts task-specific
contracts, browser evidence, and known gaps. It preserves topology, fences,
unchanged sections, and atomic replacement; ordinary updates can come from
stdin.

After compaction, restart, or interrupted continuation, reread the current plan
and task/result state, then reconcile status, tracked diff, NUL-delimited
inventory, and the active package before any state-changing action. Normal
uninterrupted execution adds no checkpoint, lease, or reconciliation service.

## Review Gate

Fast skips review. Guarded uses one Sol lane. Strict uses only the explicitly
selected paired lanes. `validate_review_lane_result.py group --gate` is the one
group decision and can consume `--preflight` directly. The bundled JSON schema
is the structural source. It requires the exact lane set and prints stable
missing, invalid, and unexpected-lane warnings.

The Pi runner is one isolated transport call. It publishes native metadata and
accepts raw JSON or one outer `json` fence after normalization. Transport
success is not semantic review acceptance.

The review target is the current task revision against its captured baseline.
The packet carries the complete in-scope diff and evidence coalesced once per
integration or remediation wave; already accepted earlier revisions stay out of
the target. Reviewer calls have no semantic corrective retry. One preflight pins
the strict route and model identities for the group; there are no model probes,
automatic external retries, or mid-flight provider switches. Missing or malformed
lane evidence is `incomplete`, and remediation remains in the main flow.

## Context And Host Boundaries

Keep stable role policy, tools, schemas, and output contracts before dynamic task,
diff, and evidence data. Deterministic ordering makes cache behavior measurable,
but cache telemetry is an optimization signal, never an acceptance guarantee.
Independent Pi calls remain isolated; a persistent session must not become the
source of truth.

`manifest.json` is the names-only inventory for portable roles and skills. Role
files describe a host integration, so model and capability availability must be
verified or adapted by that host. Bundled deterministic checks do not claim a
real Pi invocation or browser scenario unless those checks were run separately.

## Verification Provenance

Every check records its exact command, task/revision/package identity, exit
status, and deterministic evidence location. Rerun affected checks after each
in-scope write; a prior pass is stale. Stable role policy, tools, schemas, and
output contracts precede dynamic task, diff, and evidence content for
cache-prefix hygiene. Dispatch is bound to one explicit line:
`Approval: APPROVED` or `Approval: OWNER_OVERRIDE`.

## Explicit Non-Scope

This reference kit does not add leases, host-wide locks, deployment recovery,
transactional deployment, reconciliation infrastructure, or bidirectional host
state transfer.
