# Orchestration Flow

[English README](../README.md) · [Русская версия](ORCHESTRATION.md) ·
English documentation

This document expands the contract shown in the README: planning, bounded
packages, handoffs, validation, the failure ledger, and review. The flow is
designed for AI-assisted engineering where the main thread keeps responsibility
for sequencing and integration.

## 1. Process diagram

```mermaid
flowchart LR
    U["Request"] --> C{"What needs to happen?"}
    C -->|"Answer or lookup only"| R["Answer without changes"]
    C -->|"Change or bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Large or risky task?"}
    Q -->|"Yes"| PM["Paired pre-mortem\nSol High + DeepSeek V4 Pro Max"]
    PM --> USAGE["check_review_usage.py\nbefore DeepSeek"]
    USAGE -->|"no_route / incomplete"| INCOMPLETE["Incomplete: not PASS"]
    USAGE -->|"route confirmed"| COUNT{"Three pre-mortems explicitly requested?"}
    COUNT -->|"No: one round"| V{"Paired verdict"}
    COUNT -->|"Yes: exactly 3"| THREE["Rounds 1-3\nSol revises risk dispositions"]
    THREE --> V
    INCOMPLETE --> STOP
    V -->|"BLOCK"| STOP["Stop: new input required"]
    V -->|"REVISE"| P
    V -->|"PASS"| FINAL["Prepare final plan"]
    Q -->|"No"| FINAL
    FINAL --> PENDING["Record Approval: PENDING"]
    PENDING --> SUMMARY["Approval summary\nInspected evidence + approved scope + next path"]
    SUMMARY --> APPROVAL{"Explicit Approval: APPROVED?"}
    APPROVAL -->|"No / pending"| STOP
    APPROVAL -->|"Yes"| SNAP["Compare current + approved contract"]
    SNAP -->|"Mismatch"| RP0["Material contract change\nNew revision + approval"]
    SNAP -->|"Equal"| K["Contract-only packet(s)\nOne approval covers unchanged packages"]
    RP0 --> FINAL

    K --> SCOPE{"Disjoint package scopes?"}
    SCOPE -->|"Yes"| PAR["Parallel Luna package owners"]
    SCOPE -->|"No"| OWN["One Luna package owner"]
    PAR --> W["Agent Work Window\n10 uninterrupted minutes"]
    OWN --> W
    W --> X["Change only the package allowlist"]
    X --> T["Focused checks"]
    T --> E{"Passed?"}
    E -->|"No: cause unproven"| D["systematic-debugging\none hypothesis"]
    D --> F{"Same task-owned fingerprint?"}
    F -->|"Attempts 1–4"| X
    F -->|"Attempt 5"| RP["Sol: material re-plan"]
    RP -->|"New plan"| FINAL
    RP -->|"No plan"| STOP
    F -->|"Different or external"| L["Ledger: reset / non-counting"]
    L --> X

    E -->|"Yes"| I["Integration"]
    I --> B["Browser validation when UI is involved"]
    B --> H["update_review_packet.py"]
    H --> M{"Review mode"}
    M -->|"Mechanical"| DONE["Done"]
    M -->|"Weak/Simple / Medium/Ordinary / Strong"| CR["Read-only reviewer"]
    CR --> N{"Findings?"}
    N -->|"No"| DONE
    N -->|"Yes"| FIX["Remediation + targeted validation"]
    FIX -->|"Blocker, high, or requested"| H
    FIX -->|"Otherwise"| DONE

    classDef control fill:#17212b,stroke:#5c9ead,color:#ffffff;
    classDef worker fill:#183b32,stroke:#64c99b,color:#ffffff;
    classDef review fill:#3d2b19,stroke:#f0b35b,color:#ffffff;
    classDef artifact fill:#29213f,stroke:#b9a0ff,color:#ffffff;
    classDef stop fill:#4a2025,stroke:#ed8b8b,color:#ffffff;
    class C,Q,V,E,F,M,SCOPE,APPROVAL,USAGE,COUNT,SNAP,W control;
    class PAR,OWN,X,T,I,B worker;
    class PM,RP,RP0,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP,INCOMPLETE stop;
```

## 2. Sol, Luna, and the roles

### Sol

Sol is the main orchestrator for the host session. Sol:

- sets the order of work and the package boundaries;
- maintains the execution and validation ledgers;
- integrates changes in the main thread;
- chooses the review mode after integration;
- revisits the plan after the fifth consecutive matching task-owned failure.

There is no separate `Sol` role in `agents/*.toml`. The host environment sets
the model and parameters for the main session; the TOML files describe the
roles that can be attached to it.

### Roles in the portable kit

Role names and categories are maintained only in [`manifest.json`](../manifest.json).
The corresponding TOML files are authoritative for model, reasoning, and
responsibility details; this document explains the ownership boundaries without
copying the canonical inventory.

The flow uses three orchestration modes:

- `Sol / high` orchestrates complex or risky tasks: planning, the paired
  pre-mortem, sequencing, and review decisions;
- `Luna / max` orchestrates or implements ordinary bounded work that needs deeper
  reasoning;
- `Luna / xhigh` handles simple, mechanical, and low-risk changes.

Luna handles bounded execution; Sol handles orchestration, the paired
pre-mortem, and review. Every pre-mortem pairs one Sol High read-only report
with one complete DeepSeek V4 Pro Max report through Pi. Before each external
dispatch, run `python3 skills/pi-worker/scripts/check_review_usage.py`: an
`opencode-go` result selects `opencode-go/deepseek-v4-pro`, while `deepseek`
selects `deepseek/deepseek-v4-pro` only after a positive balance is confirmed.
`none` or an incomplete external report makes the pre-mortem incomplete and not
`PASS`; model probes, automatic retries, and mid-flight provider switches are
not allowed.

### Pre-mortem contract

- The default is one paired round: Sol High + DeepSeek V4 Pro Max.
- Only an explicit user request for three pre-mortems runs exactly three
  sequential paired rounds; Sol revises and records risk dispositions between
  rounds.
- Any `BLOCK` stops immediately. Otherwise, the last revised round gates
  final-plan preparation; superseded verdicts remain history only.
- `PASS` permits final-plan preparation only. The approval summary and explicit
  `Approval: APPROVED` gate still remain mandatory.

Each lane receives one prepared, authoritative packet containing the design,
scope and non-scope, package owners, selected evidence, risks, checks,
acceptance criteria, contracts, and any unresolved fact. Each lane returns one
`ofk.review-lane-result.v1` JSON object; the [canonical schema](../skills/code-reviewer/references/review-lane-result.v1.schema.json)
and [group validator](../skills/code-reviewer/scripts/validate_review_lane_result.py)
deterministically check structure and completeness, but do not mechanically
establish the truth of the lane's reasoning.

## 3. How context moves

The full chat history is not passed to every participant. Context moves through
short artifacts with explicit boundaries:

1. **Plan.** `.tasks/<slug>/plan.md` contains assumptions, success criteria,
   scope and non-scope, packages, checks, approval state/evidence, and execution
   and validation ledgers. A final plan starts at `Approval: PENDING`; its exact
   normalized task-contract revision is the approval unit.
2. **Worker packet.** `render_worker_packet.py` takes one package from the plan
   and gives the worker only its objective, allowlist, contracts, evidence,
   steps, and validation commands after the main thread has verified the single
   approval. Before every render it compares the current contract with
   `.tasks/<slug>/approved-contract.json`; unequal normalized documents stop
   dispatch. The initial command is:

   ```bash
   python3 -B skills/writing-plans/scripts/render_worker_packet.py \
     --mode initial --contract <contract.json> \
     --approved-contract <approved-contract.json> --package-id <id> \
     --output <worker-packet.md>
   ```

   A retry uses the same contract and snapshot plus the retry delta and the
   authoritative initial packet:

   ```bash
   python3 -B skills/writing-plans/scripts/render_worker_packet.py \
     --mode retry --contract <contract.json> \
     --approved-contract <approved-contract.json> --package-id <id> \
     --retry-input <retry.json> --initial-package <worker-packet.md> \
     --output <retry-packet.md>
   ```

   The full plan and neighboring waves stay out of the packet.
3. **Worker result and handoff.** The worker returns exactly the selected
   packet's `ofk.worker-result.v1` Output Contract. The orchestrator selects the
   expected package, and
   `validate_worker_result.py --contract <path> --result <path> --package-id <id>`
   rejects mismatched identity, exact allowlist paths, check IDs, status, or
   failure state before integration. Handoff remains a separate review-packet
   projection and does not redefine either versioned schema.
4. **Failure context.** A repeated failure keeps a normalized `fingerprint`,
   `hypothesis`, `consecutive count`, and `reset reason`. A retry receives only
   the delta; the original packet remains authoritative.
5. **Review packet.** After integration, the main thread creates one
   `reviewer.task.md` with the exact target, full diff, contracts, and validation
   ledger. Remediation updates that same packet.

The package is the distribution unit, not a single file: its allowlist may cover
several tightly coupled files. Parallel packages are admitted only when their
write scopes and contracts are disjoint; concurrent packages do not edit the
same target file.

This keeps each worker responsible for its own package, gives the reviewer the
context it needs, and leaves sequencing and integration decisions in the main
thread.

### Approval and contract revisions

A single approval summary has concise `Included` and `Deferred` sections. It
must make the approved objective, allowlist, checks, and intentionally excluded
work visible before dispatch. The approval then covers every unchanged package, wave, declared check,
same-owner retry, integration check, and selected review mode in the exact
normalized task-contract revision. No package-specific approval is requested.
A change to any task-contract field is material, including the goal,
assumptions, acceptance criteria, non-scope, package topology or order, owner,
objective, scope, contracts, steps, evidence, or validation commands. It
increments `revision`, returns the plan to `Approval: PENDING`, and requires a
fresh approval before the approved snapshot is replaced. Execution/validation
ledger results, failure counts, review evidence, and status-only updates are
non-material and do not reset approval.

### Acceptance evidence and resume reconciliation

Map every acceptance criterion in the plan or packet to an existing declared
check ID or a deterministic evidence location such as a plan section, ledger
row, captured diff, or review packet section. Reuse the current contract and
artifacts; do not change `ofk.task-contract.v1` just to add evidence metadata.

Only after compaction, restart, or interrupted continuation, before any further
state-changing action, reread the current plan and execution/validation ledgers.
Compare the current and approved contracts and reconcile status, tracked diff,
NUL-delimited untracked inventory, and package state. Normal uninterrupted work
needs no extra checkpoint or lifecycle artifact.

### Review target and packet evidence

Select exactly one mutually exclusive review mode for each task: Mechanical,
Weak/Simple, Medium/Ordinary, or Strong. Build the review target from the
current approved revision against its captured baseline, excluding changes
already accepted under an earlier revision. Coalesce implementation,
validation, integration, and browser evidence, then update the deterministic
review packet once per integration wave or remediation wave, not once per
evidence file. Host-only `critic-plan` and `council-plan` remain separate
explicit opt-in contracts, not canonical manifest flow components. External
review lanes have no semantic corrective retry; remediation stays in the main
flow.

## 4. Agent Work Window

After successful dispatch, every active subagent receives 10 uninterrupted
minutes. Sol waits for completion or attention and sends no follow-up, early
handoff demand, interrupt, close, or replacement merely because a wait call
timed out. Early interruption is allowed only for user cancellation,
redirection, or material scope change; an explicit agent/tool attention,
approval, input, or blocker state; or a real shorter deadline stated in the
initial packet. A wait timeout alone is not stuck.

At 10 minutes Sol may keep waiting or send one non-interrupting status/blocker
question, but must not say "finish now" outside those exceptions. Ten minutes is
the earliest normal check-in, not an automatic stop. A multi-agent runtime uses
one grouped wait up to `600000` ms; a runtime capped at 120 seconds uses five
consecutive waits with cursors and completed-target removal and sends no messages
between calls. No scheduler, watchdog, heartbeat, or persisted timing ledger is
added for this policy.

## 5. Cache hits and context order

A cache hit is useful when the unchanged part of a request stays at the start
of the context. Put role and policy, tools, schemas, and the output contract
before dynamic data; put the task, diff, and evidence after them.

Rules:

- file and section order is deterministic;
- the cacheable prefix contains no timestamps, UUIDs, or random paths;
- a persistent session is used only for sequential work by one owner;
- independent Pi A/B runs keep `--no-session --no-context-files`: isolation is
  more important than a hypothetical cache hit;
- optimization decisions use actual `cache_read_tokens`,
  `cache_write_1h_tokens`, `cost_micro_cents`, and quality metrics.

Only a stable, useful prefix is optimized. The local A/B evidence is deliberately
narrow: same-session retry with a delta improved the observed cache ratio by
1.78 percentage points and reduced uncached input by 29.4%; fresh initial agents
did not establish a general cross-session cache improvement. Treat cache as
measured telemetry, not a promise.

## 6. Scripts

| Script | Purpose |
| --- | --- |
| `skills/writing-plans/scripts/render_worker_packet.py` | Renders one package only when current and approved normalized contracts match; initial and retry modes use the versioned worker-result protocol, with retry as a short delta. |
| `skills/handoff/scripts/update_review_packet.py` | Creates and atomically updates one review packet without another model call. |
| `skills/handoff/scripts/no_git_diff.py` | Builds an exact unified diff for an explicitly declared UTF-8 file set outside a Git worktree. |
| `skills/pi-worker/scripts/run_pi_worker.py` | Runs an isolated Pi with an explicit model/thinking/tools allowlist, atomically accepts successful output, and writes run metadata. |
| `test_*.py` beside the scripts | Check packet rendering, review packet updates, no-Git diffs, and Pi-runner contracts. |

## 7. Skills

Skill names and categories are maintained only in [`manifest.json`](../manifest.json).
Each `skills/<name>/SKILL.md` is authoritative for its contract and behavior.
The bundled skills cover planning and worker results, deterministic handoff and
diffs, isolated model execution, browser checks, evidence-led debugging, and
review; extra skills are optional guidance rather than part of the core flow.

Documentation and worker roles do not receive a separate skill by default; their
behavior comes from the role TOML instructions and this contract. Host-specific
integrations are intentionally omitted from this portable kit; connect any
required local tooling in the host runtime.

## 8. Minimal lifecycle

1. A read-only lookup ends without a plan. A change, test/config change, or bug
   investigation starts at `.tasks/<slug>/plan.md`.
2. A large or risky task gets a paired pre-mortem before the final plan: one
   round by default, or exactly three when the user explicitly requests three.
   `BLOCK` stops the work; `no_route` or an incomplete external report cannot be
   `PASS`; otherwise the last revised round gates final-plan preparation.
3. After the final plan, the main thread records `Approval: PENDING`, then sends
   a concise user-facing approval summary naming inspected evidence, approved
   scope, next investigation path, and concise `Included` and `Deferred`
   sections, and stops. One approval binds the
   exact normalized task-contract revision; only explicit user `Approval:
   APPROVED` permits packet rendering, worker dispatch, state-changing tests,
   and implementation edits. Every unchanged package, wave, check, retry,
   integration step, and selected review mode inherits it; no package-specific
   approval is requested.
4. One Luna owns a coherent package from bounded discovery through implementation,
   focused checks, and its fix loop. Independent packages may run in parallel
   when their write scopes and contracts are disjoint; concurrent packages do
   not edit the same target file, and Sol resolves integration.
5. The Agent Work Window starts after successful dispatch: wait ten uninterrupted
   minutes before a normal check-in, with only the documented exceptions. A
   timeout is not a stuck worker; after ten minutes Sol may keep waiting or send
   one non-interrupting status/blocker question.
6. Repository-supported focused checks run after the change. If the cause of a
   failure is unproven, systematic debugging and the failure ledger take over.
7. After integration and browser validation, select exactly one mutually
   exclusive review mode: Mechanical, Weak/Simple, Medium/Ordinary, or Strong.
8. An unresolved `BLOCKER`/`HIGH` or an explicit request allows a follow-up:
   update the same packet, then run targeted validation. A material change to
   any task-contract field increments `revision`, resets approval, and requires
   a fresh summary and explicit approval; execution/validation ledger results,
   failure counts, review evidence, and status-only updates are non-material
   and do not reset approval.

## 9. Portable kit contents

The repository contains:

- `README.md` and `README.ru.md` — English and Russian entry points;
- `manifest.json` — names-only inventory and source for current categories and
  counts;
- `docs/ORCHESTRATION.en.md` and `docs/ORCHESTRATION.md` — the detailed flow in
  both languages;
- `docs/CODE_REVIEW.en.md` and `docs/CODE_REVIEW.md` — the code review process
  and review packet contract in both languages;
- `agents/*.toml` — role definitions and reasoning levels;
- `skills/*/SKILL.md` plus the required `references/`, `scripts/`, and
  `agents/openai.yaml` files;
- the tests and executable files needed to verify the tooling.
