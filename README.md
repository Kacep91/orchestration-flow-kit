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
- **Proportional review.** Mechanical, Simple, Ordinary, and Strong review
  modes scale with the risk and blast radius of the change.

## Flow at a glance

<details>
<summary><strong>Open the orchestration flow</strong></summary>

```mermaid
flowchart LR
    U["Request"] --> C{"Read-only lookup?"}
    C -->|"Yes"| R["Answer without changes"]
    C -->|"No: change or bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Large or risky?"}
    Q -->|"Yes"| PM["Pre-mortem\nSol / medium"]
    PM --> V{"Verdict"}
    V -->|"BLOCK"| STOP["Stop and resolve the blocker"]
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
    class C,Q,V,E,F,M,N,B,SCOPE,APPROVAL control;
    class PAR,OWN,X,T,I,BT worker;
    class PM,RP,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP stop;
```

</details>

## Core loop

| Stage | What happens | Guardrail or artifact |
| --- | --- | --- |
| Plan | A change, a test or config change, or a bug investigation starts from a plan with all decisions made. A pre-mortem `PASS` permits final-plan preparation only. | `.tasks/<slug>/plan.md` |
| Approve | After the final plan, the main thread records `Approval: PENDING`, then sends a concise user-facing summary of inspected evidence, approved scope, and the next investigation path. Only explicit user `Approval: APPROVED` permits packet rendering, worker dispatch, state-changing tests, and implementation edits. A material re-plan repeats the summary and approval; ordinary validation-only updates do not reset approval. | Approval state and evidence |
| Packet | One behavior package is rendered with its allowlist, contracts, evidence, steps, and validation after approval. | `render_worker_packet.py` |
| Implement | One Luna owner carries a cohesive behavior package through bounded discovery, implementation, focused checks, and its fix loop. Independent packages may run in parallel when their write scopes and contracts are disjoint. | Package allowlist; concurrent packages do not edit the same target file; handoff ≤ 1,500 characters |
| Validate | Focused checks run after the change. A failure with an unknown cause enters the debugging loop. | Failure fingerprint, hypothesis, count, and reset reason |
| Integrate | The main flow verifies the change and runs browser checks when the surface is UI. | Main-thread sequencing and integration |
| Review | A single review packet carries the exact target and the full diff. The mode matches the risk. | `update_review_packet.py` |

## Roles

`Sol` is the main orchestrator in the host session: it sequences the work,
keeps the failure ledger, integrates changes, and picks the review mode. The
repository ships the role definitions that can be attached to that runtime:

| Role | Model | Reasoning | Responsibility |
| --- | --- | --- | --- |
| `luna-worker` | `gpt-5.6-luna` | `max` | Bounded discovery, implementation, focused checks, and local fixes. |
| `luna-fast-worker` | `gpt-5.6-luna` | `xhigh` | Low-risk mechanical changes. |
| `docs-updater` | `gpt-5.6-luna` | `xhigh` | Scoped documentation updates. |
| `explorer` | `gpt-5.6-luna` | `xhigh` | Read-only repository mapping when independent discovery is useful. |
| `docs-reader` | `gpt-5.6-luna` | `xhigh` | Evidence-backed documentation lookup. |
| `browser-tester` | `gpt-5.6-luna` | `high` | Read-only browser and visual validation. |
| `premortem-reviewer` | `gpt-5.6-sol` | `medium` | One pre-mortem for a large or risky task. |
| `simple-code-reviewer` | `gpt-5.6-sol` | `low` | One low-risk read-only review. |
| `code-reviewer` | `gpt-5.6-sol` | `high` | Ordinary review or the Sol lane of a Strong review. |
| `review-preparer` | `gpt-5.6-luna` | `xhigh` | Compatibility role; packet assembly normally stays deterministic. |

Three modes cover the whole flow:

- `Sol / medium` is the orchestration mode for complex or risky tasks:
  planning, the pre-mortem (a design check before the final plan), sequencing,
  and review decisions.
- `Luna / max` is the orchestration or implementation mode for ordinary
  bounded work that needs deeper reasoning.
- `Luna / xhigh` is the mode for simple, mechanical, or low-risk changes.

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
├── README.md                         # English entry point
├── README.ru.md                      # Russian translation
├── docs/
│   ├── ORCHESTRATION.en.md           # detailed flow notes (English)
│   ├── ORCHESTRATION.md              # подробные заметки на русском
│   ├── CODE_REVIEW.en.md             # code review process (English)
│   └── CODE_REVIEW.md                # процесс code review на русском
├── agents/*.toml                     # role definitions
└── skills/
    ├── writing-plans/                # plan and worker-packet tooling
    ├── handoff/                      # review packet and no-Git diff tooling
    ├── pi-worker/                    # isolated Pi runner
    ├── code-reviewer/                # review contract
    ├── playwriter/                   # browser validation contract
    ├── systematic-debugging/         # evidence-led debugging contract
    └── technical-premortem/          # pre-mortem contract
```

The kit contains ten role definitions, seven skills, focused tests, and four
small helper scripts: worker-packet rendering, review packet updates,
deterministic diffs outside Git, and isolated Pi execution.

## Adapt the kit

1. Read [`AGENTS.md`](AGENTS.md) and the [detailed flow notes](docs/ORCHESTRATION.en.md)
   as one contract.
2. Copy the role TOML files into the host system's role directory.
3. Map every `<CODEX_HOME>` reference to the host's installation root.
4. Connect the skills in whatever format the host runtime supports.
5. Confirm the host actually exposes the models and reasoning levels named in
   the role files, or map them explicitly.
6. Run the checks below.

## Verify the bundled tooling

Run from the repository root:

```bash
for skill_path in skills/writing-plans/scripts skills/handoff/scripts skills/pi-worker/scripts; do
  PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$skill_path" -p 'test_*.py' -v
done
```

The tests cover packet contracts, atomic packet updates, no-Git diff behavior,
and Pi-runner failure handling. Browser validation and a real Pi run need
external binaries and a suitable host environment.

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
