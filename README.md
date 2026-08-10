<div align="center">

# Portable Orchestration Flow Kit

**A reference kit for bounded, evidence-led AI development workflows.**

[English (default)](README.md) · [Русская версия](README.ru.md)

![Documentation](https://img.shields.io/badge/docs-English-2563eb?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)
![Portable reference kit](https://img.shields.io/badge/type-portable%20reference%20kit-4b5563?style=flat-square)

</div>

This repository is a working contract for AI-assisted engineering: how a task
gets planned, split into bounded packages, handed to an implementation owner,
checked, retried when it fails, and reviewed before it ships.

It is a **portable reference kit** — not an installer, a hosted service, or a
production runtime. Before using it, adapt the paths, the model registry, the
role format, and the external tooling to your host system.

## Why this flow

- **Bounded context.** A worker receives one worker packet — a self-contained
  package with an explicit allowlist (the files it may change), contracts,
  evidence, and checks — instead of the whole task history.
- **Deterministic handoffs.** Worker packets, review packets, and diffs
  outside Git are assembled by local scripts. Building a packet never costs
  another model call.
- **Traceable failures.** A repeated failure is tracked in a failure ledger: a
  normalized fingerprint, one active hypothesis, a retry count, and a reset
  reason. The fifth matching failure forces a material re-plan.
- **Package ownership.** One Luna owner carries a cohesive behavior package from
  bounded discovery through implementation, focused checks, and its fix loop.
  Independent packages may run in parallel when their write scopes and
  contracts are disjoint; Sol owns sequencing, integration, and conflicts.
- **Cache-aware context.** Stable role/policy, tools, schemas, and the output
  contract stay in the prefix; task-local packets and retry deltas stay in the
  dynamic tail. Same-session A/B evidence reduced uncached retry input by
  29.4%; cross-session cache gains are not promised.
- **Proportional review.** Mechanical, Weak/Simple, Medium/Ordinary, and
  Strong review modes scale with the risk and blast radius of the change.

## Flow at a glance

<details>
<summary><strong>Open the orchestration flow</strong></summary>

```mermaid
flowchart LR
    U["Request"] --> C{"Read-only lookup?"}
    C -->|"Yes"| R["Answer without changes"]
    C -->|"No: change or bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Large or risky?"}
    Q -->|"Yes"| PM["Paired pre-mortem\nSol High + DeepSeek V4 Pro Max"]
    PM --> V{"Verdict"}
    V -->|"BLOCK"| STOP["Stop and resolve the blocker"]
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
    E -->|"No: cause unknown"| D["Systematic debugging\none hypothesis"]
    D --> F{"Same task-owned fingerprint?"}
    F -->|"Attempts 1–4"| X
    F -->|"Attempt 5"| RP["Sol: material re-plan"]
    RP -->|"New plan"| FINAL
    RP -->|"No new plan"| STOP
    F -->|"Different or external"| L["Ledger reset / non-counting"]
    L --> X

    E -->|"Yes"| I["Integration"]
    I --> B{"UI involved?"}
    B -->|"Yes"| BT["Browser validation"]
    B -->|"No"| H["Review packet"]
    BT --> H
    H --> M{"Review mode"}
    M -->|"Mechanical"| DONE["Done"]
    M -->|"Weak/Simple / Medium/Ordinary / Strong"| CR["Read-only Sol/Pi reviewers"]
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
    class C,Q,V,E,F,M,N,B,SCOPE,APPROVAL,SNAP,W control;
    class PAR,OWN,X,T,I,BT worker;
    class PM,RP,RP0,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP stop;
```

</details>

## Core loop

| Stage | What happens | Guardrail or artifact |
| --- | --- | --- |
| Plan | A change, a test or config change, or a bug investigation starts from a plan with all decisions made. A large or risky task gets a paired Sol High + DeepSeek V4 Pro Max pre-mortem: one round by default, exactly three only on explicit request. For three rounds, Sol revises between rounds and only the last revised round gates final-plan preparation. `BLOCK`, no confirmed route, or incomplete external evidence stops the pre-mortem; `PASS` permits final-plan preparation only. | `.tasks/<slug>/plan.md` |
| Approve | After the final plan, the main thread records `Approval: PENDING`, then sends a concise user-facing summary of inspected evidence, approved scope, and the next investigation path. The summary has concise `Included` and `Deferred` sections. A single approval binds the exact normalized `ofk.task-contract.v1` revision and covers every unchanged package, wave, check, retry, integration step, and selected review mode. No package-specific approval is required. A material task-contract field change requires a new revision, summary, and approval; execution/validation ledger results, failure counts, review evidence, and status-only updates do not reset approval. | Approval state and evidence |
| Packet | One contract-bound behavior package is rendered only after the current contract equals `.tasks/<slug>/approved-contract.json`; the package carries its allowlist, contracts, evidence, steps, and validation. | `render_worker_packet.py` |
| Contract / result | Every worker packet declares `ofk.worker-result.v1`, and its result is validated against the selected `ofk.task-contract.v1` package before integration. | `render_worker_packet.py`; `validate_worker_result.py` |
| Implement | One Luna owner carries a cohesive behavior package through bounded discovery, implementation, focused checks, and its fix loop. Independent packages may run in parallel when their write scopes and contracts are disjoint. | Package allowlist; concurrent packages do not edit the same target file; selected packet Output Contract; no plan/diff repetition |
| Agent Work Window | After successful dispatch, every active subagent gets 10 uninterrupted minutes before a normal check-in. A wait timeout alone is not stuck. | Protected wait policy; grouped wait up to `600000` ms |
| Validate | Focused checks run after the change. A failure with an unknown cause enters the debugging loop. | Failure fingerprint, hypothesis, count, and reset reason |
| Integrate | The main flow verifies the change and runs browser checks when the surface is UI. | Main-thread sequencing and integration |
| Review | A single review packet carries the exact target and the full diff. The mode matches the risk. | `update_review_packet.py` |

### Acceptance evidence and resume reconciliation

Each acceptance criterion maps in the plan or packet to an existing declared check ID or a
deterministic evidence location. This reuses the current contract, checks, ledgers, diff, and
packet instead of adding schema fields or a new evidence system.

After compaction, restart, or interrupted continuation, pause before any further state-changing
action. Reread the current plan and execution/validation ledgers, compare the current and approved
contracts, and reconcile status, tracked diff, NUL-delimited untracked inventory, and package
state. Normal uninterrupted work needs no extra checkpoint or lifecycle artifact.

Review routing is mutually exclusive: Weak/Simple is Sol Low; Medium/Ordinary is
Sol High plus DeepSeek V4 Pro Max through Pi; Strong is Sol High plus DeepSeek
V4 Pro Max and GLM 5.2 Max through Pi. The quota route may fall back to direct
DeepSeek; Strong is then `Degraded: yes` because GLM is omitted. All external
lanes are Pi-only with thinking `max`, no OMP, and pinned model IDs; quota
selection is read-only and never probes models, retries, or switches providers
mid-flight. A missing route or incomplete external report is not a completed
review. Exactly one mutually exclusive review mode is selected for each task.
External lane dispatch has no semantic corrective retry; any required fix follows
the orchestrator-owned remediation path.

Review targets use the current approved revision against its captured baseline,
excluding changes already accepted under an earlier revision. Evidence is
coalesced and the deterministic review packet is updated once per integration
wave or remediation wave, not once per evidence file. Host overlays may expose
`critic-plan` and `council-plan` as separate explicit opt-in contracts; they are
not part of the canonical manifest flow.

### Contract/result lifecycle

The task contract is mandatory. Before every render,
`render_worker_packet.py` structurally normalizes the current contract and
`.tasks/<slug>/approved-contract.json`; a mismatch stops dispatch. The initial
packet is rendered with:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract <contract.json> \
  --approved-contract <approved-contract.json> --package-id <id> \
  --output <worker-packet.md>
```

A same-owner retry reuses the same contract and approved snapshot, verifies the
authoritative initial packet, and adds only its retry delta:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode retry --contract <contract.json> \
  --approved-contract <approved-contract.json> --package-id <id> \
  --retry-input <retry.json> --initial-package <worker-packet.md> \
  --output <retry-packet.md>
```

The worker returns exactly the selected packet's `ofk.worker-result.v1` Output
Contract. Validate it before integration with
`validate_worker_result.py --contract <path> --result <path> --package-id <id>`;
the validator rejects mismatched identity, exact allowlist paths, check IDs,
status, or failure state. Pi preserves accepted assistant text as plain output
and records native response/usage facts in metadata only after publication is
accepted. Handoff remains a generic review projection and does not redefine
either versioned schema.

### Agent Work Window

After a successful dispatch, Sol gives each active subagent 10 uninterrupted
minutes and waits for completion or attention. During that window there is no
follow-up, early handoff demand, interrupt, close, or replacement merely because
a wait timed out. Early interruption is allowed only for user cancellation,
redirection, or material scope change; an explicit attention, approval, input,
or blocker state; or a real shorter deadline stated in the initial packet. At
10 minutes Sol may keep waiting or send one non-interrupting status/blocker
question, but must not say "finish now" outside those exceptions. A multi-agent
runtime uses one grouped wait up to `600000` ms; a runtime capped at 120 seconds
uses five consecutive waits with cursors and completed targets removed, with no
messages between calls. Ten minutes is the earliest normal check-in, not an
automatic stop, and no timing ledger is persisted.

## Roles

`Sol` is the main orchestrator in the host session: it sequences the work,
keeps the failure ledger, integrates changes, and picks the review mode. The
repository ships role definitions that can be attached to that runtime. Role
names and categories are maintained only in [`manifest.json`](manifest.json),
while the corresponding TOML files define models, reasoning levels, and
responsibilities. This README intentionally does not duplicate that inventory.

Three modes cover the whole flow:

- `Sol / high` is the orchestration mode for complex or risky tasks: planning,
  the paired pre-mortem (a design check before the final plan), sequencing, and
  review decisions.
- `Luna / max` is the orchestration or implementation mode for ordinary
  bounded work that needs deeper reasoning.
- `Luna / xhigh` is the mode for simple, mechanical, or low-risk changes.

Only Luna Max `luna-worker` requests `service_tier = "fast"`, a deliberate
latency/cost tradeoff for bounded implementation packages. Sol roles,
`luna-fast-worker`, and global config do not request fast or priority.

Luna runs bounded execution; Sol runs orchestration, the pre-mortem, and
review. A repeated failure never triggers an automatic model takeover — the
plan has to change first. The role files name concrete models and reasoning
levels, but they describe a host integration; they do not guarantee that a
particular runtime exposes them.

## Repository map

```text
.
├── .gitignore                        # ignored local artifacts
├── AGENTS.md                         # repository guardrails
├── manifest.json                      # names-only role/skill inventory
├── README.md                         # English entry point
├── README.ru.md                      # Russian translation
├── docs/
│   ├── ORCHESTRATION.en.md           # detailed flow notes (English)
│   ├── ORCHESTRATION.md              # подробные заметки на русском
│   ├── CODE_REVIEW.en.md             # code review process (English)
│   └── CODE_REVIEW.md                # процесс code review на русском
├── agents/                           # role definitions indexed by manifest
└── skills/                           # skill definitions indexed by manifest
```

The kit contains the role and skill definitions indexed by `manifest.json`,
focused tests, and helper scripts for worker-packet rendering, review packet
updates, deterministic diffs outside Git, quota/balance routing, and isolated
Pi execution.

### Manifest inventory

[`manifest.json`](manifest.json) is the names-only source of truth for role and
skill names, categories, and counts. The manifest test verifies that its sorted,
disjoint categories match the repository files; documentation links here rather
than maintaining a second inventory.

## Adapt the kit

1. Read [`AGENTS.md`](AGENTS.md) and the [detailed flow notes](docs/ORCHESTRATION.en.md)
   as one contract.
2. Copy the role TOML files into the host system's role directory.
3. Map every `<CODEX_HOME>` reference to the host's installation root.
4. Connect the skills in whatever format the host runtime supports.
5. Confirm the host actually exposes the models and reasoning levels named in
   the role files, or map them explicitly.
6. Run the checks below.

Before any external review or pre-mortem dispatch, run
`python3 skills/pi-worker/scripts/check_review_usage.py`. On the active host,
the selected `@yoyoyoake/pi-token-plan-monitor@0.2.1` extension is an optional
usage-visibility convenience; it does not replace the quota script or dispatch
models.

## Verify the bundled tooling

Run from the repository root:

```bash
for skill_path in skills/writing-plans/scripts skills/handoff/scripts skills/pi-worker/scripts; do
  PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$skill_path" -p 'test_*.py' -v
done
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/test_manifest.py
```

The tests cover packet contracts, atomic packet updates, no-Git diff behavior,
quota/balance routing, and Pi-runner failure handling. Browser validation and a
real Pi run need external binaries and a suitable host environment.

## Documentation

- [`README.ru.md`](README.ru.md) — Russian version of this page.
- [`docs/ORCHESTRATION.en.md`](docs/ORCHESTRATION.en.md) — detailed English notes
  on context flow, cache placement, scripts, skills, and lifecycle.
- [`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md) — Russian version of the
  detailed orchestration notes.
- [`docs/CODE_REVIEW.en.md`](docs/CODE_REVIEW.en.md) — English code review
  process, diff rationale, and review packet contents.
- [`docs/CODE_REVIEW.md`](docs/CODE_REVIEW.md) — русская версия процесса code
  review.
