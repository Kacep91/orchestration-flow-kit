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
    Q -->|"Yes"| PM["premortem-reviewer\nSol / medium"]
    PM --> V{"Verdict"}
    V -->|"BLOCK"| STOP["Stop: new input required"]
    V -->|"REVISE"| P
    V -->|"PASS"| FINAL["Prepare final plan"]
    Q -->|"No"| FINAL
    FINAL --> PENDING["Record Approval: PENDING"]
    PENDING --> SUMMARY["Approval summary\nInspected evidence + approved scope + next path"]
    SUMMARY --> APPROVAL{"Explicit Approval: APPROVED?"}
    APPROVAL -->|"No / pending"| STOP
    APPROVAL -->|"Yes"| K["Worker packet(s) + evidence"]

    K --> SCOPE{"Disjoint package scopes?"}
    SCOPE -->|"Yes"| PAR["Parallel Luna package owners"]
    SCOPE -->|"No"| OWN["One Luna package owner"]
    PAR --> X["Change only the package allowlist"]
    OWN --> X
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
    M -->|"Simple / Ordinary / Strong"| CR["Read-only reviewer"]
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
    class C,Q,V,E,F,M,SCOPE,APPROVAL control;
    class PAR,OWN,X,T,I,B worker;
    class PM,RP,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP stop;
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

| Role | Model | Reasoning | Responsibility |
| --- | --- | --- | --- |
| `luna-worker` | `gpt-5.6-luna` | `max` | Bounded discovery, implementation, focused checks, and a local fix loop. One package owner keeps the task context. |
| `luna-fast-worker` | `gpt-5.6-luna` | `xhigh` | Low-risk mechanical changes. |
| `docs-updater` | `gpt-5.6-luna` | `xhigh` | Focused documentation updates. |
| `explorer` | `gpt-5.6-luna` | `xhigh` | Read-only mapping of files, call paths, ownership, and contracts when separate discovery is useful. |
| `docs-reader` | `gpt-5.6-luna` | `xhigh` | Read-only documentation lookup and claim checking. |
| `browser-tester` | `gpt-5.6-luna` | `high` | Browser and visual validation without persistent changes. |
| `premortem-reviewer` | `gpt-5.6-sol` | `medium` | One pre-mortem for a large or risky task. Returns `PASS`, `REVISE`, or `BLOCK`. |
| `simple-code-reviewer` | `gpt-5.6-sol` | `low` | One read-only review for a low-risk change. |
| `code-reviewer` | `gpt-5.6-sol` | `high` | Ordinary review by default or the Sol lane of a Strong review. |
| `review-preparer` | `gpt-5.6-luna` | `xhigh` | Compatibility role; the packet is normally assembled by a script. |

The flow uses three orchestration modes:

- `Sol / medium` orchestrates complex or risky tasks: planning, the pre-mortem,
  sequencing, and review decisions;
- `Luna / max` orchestrates or implements ordinary bounded work that needs deeper
  reasoning;
- `Luna / xhigh` handles simple, mechanical, and low-risk changes.

Luna handles bounded execution; Sol handles orchestration, the pre-mortem, and
review. A repeated failure never triggers an automatic model swap: the plan
must change first. The role files name concrete models and reasoning levels, but
they describe a host integration and do not guarantee that every runtime
provides those models.

## 3. How context moves

The full chat history is not passed to every participant. Context moves through
short artifacts with explicit boundaries:

1. **Plan.** `.tasks/<slug>/plan.md` contains assumptions, success criteria,
   scope and non-scope, packages, checks, approval state/evidence, and execution
   and validation ledgers. A final plan starts at `Approval: PENDING`.
2. **Worker packet.** `render_worker_packet.py` takes one package from the plan
   and gives the worker only its objective, allowlist, contracts, evidence,
   steps, and validation commands after the main thread has verified
   `Approval: APPROVED`. The full plan and neighboring waves stay out of the
   packet.
3. **Handoff.** The worker returns no more than 1,500 characters: changed files,
   behavior, the exact validation command, assumptions, residual risk, and
   failure state.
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

## 4. Cache hits and context order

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

## 5. Scripts

| Script | Purpose |
| --- | --- |
| `skills/writing-plans/scripts/render_worker_packet.py` | Deterministically turns one plan package into a self-contained worker packet; a retry becomes a short delta. |
| `skills/handoff/scripts/update_review_packet.py` | Creates and atomically updates one review packet without another model call. |
| `skills/handoff/scripts/no_git_diff.py` | Builds an exact unified diff for an explicitly declared UTF-8 file set outside a Git worktree. |
| `skills/pi-worker/scripts/run_pi_worker.py` | Runs an isolated Pi with an explicit model/thinking/tools allowlist, atomically accepts successful output, and writes run metadata. |
| `test_*.py` beside the scripts | Check packet rendering, review packet updates, no-Git diffs, and Pi-runner contracts. |

## 6. Skills

| Skill | Purpose |
| --- | --- |
| `writing-plans` | Decision-complete `.tasks/<slug>/plan.md`, worker-packet rendering, and retry deltas. |
| `technical-premortem` | Checks a design draft before the final plan; verdict `PASS`, `REVISE`, or `BLOCK`. |
| `systematic-debugging` | Evidence-led investigation of an observed failure with one hypothesis and a minimal check. |
| `handoff` | Contract for one review packet, the full diff, and validation evidence. |
| `code-reviewer` | Read-only review of an exact target in Simple, Ordinary, or Strong mode. |
| `playwriter` | Headless Chromium checks after frontend changes without durable side effects. |
| `pi-worker` | Isolated Pi execution with explicit model, thinking, and tools. |

`docs-updater` and most worker roles do not receive a separate skill; their
behavior comes from the role TOML instructions and this contract. Host-specific
integrations are intentionally omitted from this portable kit; connect any
required local tooling in the host runtime.

## 7. Minimal lifecycle

1. A read-only lookup ends without a plan. A change, test/config change, or bug
   investigation starts at `.tasks/<slug>/plan.md`.
2. A large or risky task gets one pre-mortem before the final plan. `BLOCK`
   stops the work, `REVISE` sends the plan back for changes, and `PASS` permits
   final-plan preparation only.
3. After the final plan, the main thread records `Approval: PENDING`, then sends
   a concise user-facing approval summary naming inspected evidence, approved
   scope, and the next investigation path, and stops. Only explicit user
   `Approval: APPROVED` permits packet rendering, worker dispatch, state-changing
   tests, and implementation edits.
4. One Luna owns a coherent package from bounded discovery through implementation,
   focused checks, and its fix loop. Independent packages may run in parallel
   when their write scopes and contracts are disjoint; concurrent packages do
   not edit the same target file, and Sol resolves integration.
5. Repository-supported focused checks run after the change. If the cause of a
   failure is unproven, systematic debugging and the failure ledger take over.
6. After integration and browser validation, choose one review mode: Mechanical,
   Simple, Ordinary, or Strong.
7. An unresolved `BLOCKER`/`HIGH` or an explicit request allows a follow-up:
   update the same packet, then run targeted validation. A material re-plan
   resets approval and requires a fresh summary and explicit approval; ordinary
   validation-only updates do not.

## 8. Portable kit contents

The repository contains:

- `README.md` and `README.ru.md` — English and Russian entry points;
- `docs/ORCHESTRATION.en.md` and `docs/ORCHESTRATION.md` — the detailed flow in
  both languages;
- `docs/CODE_REVIEW.en.md` and `docs/CODE_REVIEW.md` — the code review process
  and review packet contract in both languages;
- `agents/*.toml` — role definitions and reasoning levels;
- `skills/*/SKILL.md` plus the required `references/`, `scripts/`, and
  `agents/openai.yaml` files;
- the tests and executable files needed to verify the tooling.
