# Orchestration Flow Lifecycle

This document explains the rules in `AGENTS.md` in detail: how a task moves
from initial discovery to a checked result, who owns each decision, and which
failures must stop the work.

The main path is intentionally short: one task JSON contract for exact `fast`
work, or one human-readable plan plus that contract for `guarded` and `strict`,
one worker with a bounded write scope, and one structured result.
Additional review is enabled when the risk justifies it or the user explicitly
requests it.

## Three Modes

### `fast`

The default mode for ordinary changes. A complete `task.json` is sufficient;
`plan.md` and approval are not required. The worker receives a bounded package
and does the work. `flow_stage.py finish` reruns the declared checks
authoritatively, compares the real changes with the worker result, then runs the mandatory Sol Low review through
`simple-code-reviewer` in wire mode `simple`.

### `guarded`

For changes that benefit from another perspective. A human `plan.md` and
already-given approval are recorded before implementation. After finish checks, a group containing Sol High
and DeepSeek V4 Pro Max runs in wire mode `ordinary`. Its finding returns
`needs_changes`; a reviewer failure returns `incomplete`.

### `strict`

Enabled only by a direct user request. Code review uses Sol High, DeepSeek V4
Pro Max, and GLM 5.2 Max in wire mode `strong`; strict pre-mortem remains a
separate Sol and DeepSeek group. One preflight fixes the route and exact model
identities in advance. An unavailable or malformed external response returns
`incomplete`, not `accepted`.

## How Context Is Collected

A simple fact from one precisely known source can be read directly. When the
answer is ambiguous, requires comparing several files, or depends on call
relationships, use the Luna `explorer`.

For a nontrivial repository task, the explorer performs a default prepass and
returns:

- exact paths and line numbers;
- short raw excerpts;
- established facts and justified inferences;
- unknown or conflicting points;
- a confidence assessment.

Sol chooses the number of independent questions and any follow-up waves. Facts
with precise citations are not reread. Sol checks again only what affects the
decision, conflicts with other evidence, involves security, or is needed to
verify the final diff. `deepseek-explorer` is not a default fallback and is used
only when the user explicitly requests it.

## Complete Flow

```mermaid
flowchart TD
    REQUEST["Request"] --> KIND{"Lookup or change?"}
    KIND -->|Lookup| ATOMIC{"One exact source?"}
    ATOMIC -->|Yes| ANSWER["Answer without a plan"]
    ATOMIC -->|No| LOOKUP_EXPLORER["explorer\npaths, lines, excerpts"]
    LOOKUP_EXPLORER --> SYNTH["Sol composes the answer\nand checks only critical points"]
    SYNTH --> ANSWER
    KIND -->|Change or failure| DISCOVERY{"Nontrivial task?"}
    DISCOVERY -->|Yes: default prepass| CHANGE_EXPLORER["explorer\nbounded evidence packet"]
    CHANGE_EXPLORER --> PLAN{"Plan required?"}
    DISCOVERY -->|No: exact fast| PLAN
    PLAN -->|Yes: guarded/strict| HUMANPLAN[".tasks/<slug>/plan.md\nassumptions, scope, checks"]
    PLAN -->|No: exact fast| TASK[".tasks/<slug>/task.json\nidentity, revision, package, checks"]
    HUMANPLAN --> RISK{"Strict pre-mortem selected?"}
    RISK -->|No| TASK
    RISK -->|Yes| PM["strict-premortem chain\nSol + DeepSeek"]
    PM --> PMV{"PASS / REVISE / BLOCK"}
    PMV -->|REVISE| PLAN
    PMV -->|BLOCK| STOP["Stop and resolve the blocker"]
    PMV -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| START["flow_stage start\ncontext + baseline + packet"]
    MODE -->|guarded| GATE["Approval required"]
    MODE -->|strict| GATE
    GATE -->|Pending| HOLD["No worker dispatch"]
    GATE -->|APPROVED| START
    HOLD --> GATE

    START --> BATCH["Batch independent\nread-only calls"]
    BATCH --> WORK["luna-worker\nreview follows checks"]
    WORK --> RESULT["ofk.worker-result.v2\nactual changed files"]
    RESULT --> FINISH["flow_stage finish\ndigest + checks + diff + inventory + validation"]
    FINISH -->|Failure| DEBUG["One hypothesis\nretry with new data"]
    DEBUG --> WORK
    FINISH -->|Success| INTEGRATE["Integration and browser check\nwhen applicable"]

    INTEGRATE --> ROUTE{"Review route"}
    ROUTE -->|fast| FASTREVIEW["fast-code-review\nSol Low simple"]
    ROUTE -->|guarded| SOL["guarded-code-review\nSol High + DeepSeek ordinary"]
    ROUTE -->|strict| PAIRED["strict-code-review\nSol + DeepSeek + GLM strong"]
    FASTREVIEW --> GROUP
    SOL --> GROUP["validate_review_lane_result.py\ngroup decision"]
    PAIRED --> GROUP
    GROUP -->|accepted| DONE
    GROUP -->|needs_changes| DISPOSITION{"Does the fix stay\nwithin approved scope?"}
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
    class PLAN,HUMANPLAN,TASK,START,RESULT,FINISH artifact;
    class KIND,ATOMIC,DISCOVERY,RISK,PMV,MODE,GATE,ROUTE,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,BATCH,WORK,DEBUG,INTEGRATE,FIX worker;
    class PM,SOL,PAIRED,GROUP review;
    class STOP stop;
```

## Plan And Task JSON

For `guarded` and `strict`, `plan.md` is the human-facing plan and approval
surface. It must state the goal, assumptions, included and deferred work,
affected files, expected behavior, checks, and material risks. Exact bounded
`fast` work may use only a complete `task.json` and does not require approval.

The plan, when required, produces one `.tasks/<slug>/task.json`; a fast task may
author that same contract directly. It contains:

- `task_id` and `revision`;
- the goal and `flow_mode`;
- acceptance criteria and explicitly excluded work;
- the package owner and write allowlist;
- steps and source evidence;
- exact check commands.

The flow does not create a second, nearly identical contract copy. A clear
approval remains valid even if a local artifact has not yet moved past an
intermediate status. Approval is requested again only when behavior, scope, or
risk has actually changed.

## Preparing The Worker

The normal run begins with one command:

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py start \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --packet .tasks/<slug>/worker.P1.md \
  --telemetry .tasks/<slug>/stage.jsonl
```

`start` validates the task and package, hashes the normalized task object,
saves the baseline for allowed files, prepares the complete worker instructions,
and returns one JSON object with
`cwd`, repository root, branch, `HEAD`, Git status, task, and package.

After that, known-independent read-only operations can be run together.
Dependent operations and all writes remain sequential. Facts from the
`start` result are not reread until a write, conflict, or resume makes them
stale.

The worker receives acceptance criteria, the goal, allowed files, source facts,
and commands. It cannot expand the task, change the contract, or delegate to
another worker.

## Worker Result And Actual Changes

The worker returns one `ofk.worker-result.v2` JSON result containing task and
package identity, status, claimed files, delivered behavior, checks, warnings,
assumptions, and residual risks. A failed result must include a structured
description of the failure.

After the worker returns, execute:

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py finish \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --diff .tasks/<slug>/current.diff \
  --actual-files0 .tasks/<slug>/actual-files0 \
  --result result.json --telemetry .tasks/<slug>/stage.jsonl \
  --emit .tasks/<slug>/accepted.json
```

`finish` first requires the same normalized task digest captured by `start`,
then executes every declared check from the repository root with a fixed
internal timeout. It records command, identity, exit code, output digests, and
telemetry evidence. Only after all checks pass does it compare the current
state with the baseline, create the exact diff and NUL-delimited list of real
changed files, and validate the result. A failed or timed-out check leaves a
finish event in telemetry and does not publish `accepted.json`.

The worker's claimed file list is not authoritative. When the mismatch is
allowed, the computed list is used and a warning is added. An actual write
outside the allowlist, a path or symlink escape, a start/finish digest mismatch,
a failed check, or a false `passed` status blocks acceptance. Unrelated new
paths and HEAD movement are advisory telemetry.

## Package Ownership And Retries

One package may contain several tightly related files. Only packages with
non-overlapping write scopes may run in parallel. Each target file has one
writer per wave. Sol owns ordering, conflict resolution, and the integrated
state check.

For a reproducible failure, Sol records:

- the package and failed check ID;
- a stable failure fingerprint;
- one current hypothesis;
- the evidence;
- the reason the streak was reset.

An environment, transport, timeout, or cancellation failure does not increase
the streak. A passing check, or a change to the failure, hypothesis, package,
or command resets it. The same owner handles the first four matching failures.
The fifth requires a material plan revision unless the owner explicitly waives
that limit. The worker never supplies the authoritative retry count.

## Handoff

After integration and the declared checks, build the structured reviewer packet with:

```bash
python3 skills/handoff/scripts/update_review_packet.py \
  --packet .tasks/<slug>/reviewer.task.md --structured \
  --contract .tasks/<slug>/task.json \
  --worker-result .tasks/<slug>/accepted.json \
  --diff .tasks/<slug>/current.diff
```

The updater projects the task JSON, accepted result, and current diff into the
machine-owned sections. Task contracts, browser evidence, and known gaps are
provided explicitly. Diff paths must match the computed changed-file list. The
file is updated atomically while its structure and unchanged sections remain
intact.

## Review And External Transport

`fast` runs one Sol Low lane. `guarded` runs a Sol and DeepSeek group. `strict`
uses the strong three-lane group; pre-mortem remains separate. The command
`validate_review_lane_result.py group` computes the unified status:

- `accepted`: no substantive findings and all required lanes are available;
- `needs_changes`: a confirmed finding is present;
- `incomplete`: a reviewer is missing, unavailable, or returned an invalid
  result.

The `--gate` flag turns the structured status into a blocking process exit only
when strict gating was explicitly selected. The ordinary validator returns
status and warnings without pretending that review succeeded.

The Pi runner performs one isolated model call and stores transport metadata
separately. It accepts clean JSON or one outer Markdown `json` fence that can be
removed safely. Successful delivery does not mean that the substantive review
was accepted.

## Resuming After Interruption

After context compaction, a restart, or an interruption, reread the current plan
and task/result state before the next write. Then reconcile Git status, the diff,
the NUL-delimited file list, and the active package. This is a one-time resume
guard, not separate infrastructure for continuous synchronization.

## Checks And Evidence

Every acceptance criterion is linked to a check ID or an unambiguous evidence
location. Each command records its exact invocation, `task/revision/package`,
exit code, and result location.

After any write, rerun every affected check. A success from an earlier working
copy state cannot be carried forward as evidence for the new state.

Stable policy, tools, schemas, and result formats come before dynamic task and
diff data. This improves prefix-cache reuse, but the cache remains an
optimization, not acceptance evidence. Fast needs no plan or magic approval
wording; guarded and strict retain `plan.md` and record an already-given owner
instruction as `APPROVED` or `OWNER_OVERRIDE` in the task contract.

The contract path determines the repository root when a Git worktree is
available; the invocation directory is only the fallback. Pi timeout cleanup
terminates the complete process group and preserves timeout metadata and any
existing accepted output.

## Portable Configuration

`.codex/` contains portable roles and settings intended to be merged into
`CODEX_HOME`; the project does not load them itself. A trusted Pi project loads
`.pi/settings.json`, its roles, and its saved chains from `.pi/`. Shared Python
scripts, schemas, and validators remain in the root `skills/` directory.

Authentication data, provider keys, MCP endpoints, sessions, memories, absolute
paths, and a user's private skills do not belong in the repository.
`manifest.json` contains only the names of portable roles and skills. The
bundled tests check structure and the local lifecycle, but they do not replace a
real external model invocation or a separate browser scenario.

## What This Kit Deliberately Does Not Build

The kit does not include leases, a host-wide run lock, immutable accepted
snapshots, transactional deployment or recovery, separate reconciliation
infrastructure, or bidirectional synchronization of machine state. Those
mechanisms are unnecessary for the ordinary local flow and would add more
complexity than value.
