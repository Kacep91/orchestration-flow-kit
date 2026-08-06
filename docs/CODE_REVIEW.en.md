# Code Review

[English README](../README.md) · [Русская версия](CODE_REVIEW.md) ·
English documentation

Code review is a read-only, packet-first check of an integrated change. The
reviewer evaluates the exact target diff together with only the context needed
to judge that diff.

## Review at a glance

```mermaid
flowchart LR
    A["Package implementation"] --> B["Focused checks"]
    B --> C["Integration"]
    C --> M{"Select one review mode"}
    M -->|"Skip mechanical"| DONE["Done"]
    M -->|"Simple / Ordinary / Strong"| P["Build one review packet"]
    P --> R["Read-only reviewer\nexact diff + bounded context"]
    R --> V{"Verdict"}
    V -->|"APPROVED"| DONE
    V -->|"NEEDS_CHANGES"| F["Remediation + targeted validation"]
    F --> P
    V -->|"BLOCKED"| STOP["Missing or incomplete evidence"]
```

## Diff first, not diff only

The diff is the review boundary. It shows what the current task changed, which
targets it changed, and the additions and deletions that need a causality check.
The reviewer does not reconstruct the change from the whole repository.

Using the exact diff keeps the review focused because it:

- excludes pre-existing changes and unrelated files;
- makes the task allowlist and actual target inventory comparable;
- prevents current-state snapshots, generated files, and old transcripts from
  becoming review noise;
- gives the reviewer a stable basis for findings and remediation.

For a Git worktree, the source is `git diff`. For an explicitly declared text
target outside Git, a baseline is captured before edits and the review uses the
resulting exact unified diff. Unchanged declared targets are validated and then
omitted from the emitted diff.

"Diff only" does not mean "no context". The diff is the primary evidence; the
review packet adds bounded, target-relevant context instead of the full task
history or a repository dump.

## What is inside the review packet

The main thread creates one task-local packet after implementation, integration,
focused validation, and applicable browser checks. Packet assembly is
deterministic and does not require another model call.

It starts with `# Reviewer Task` and keeps the following headings stable. The
packet contains the relevant slice of the plan, not the full plan:

| Section | What it contains |
| --- | --- |
| `Task Contract` | Goal, acceptance criteria, explicit non-scope, assumptions, and the selected review mode. |
| `Completed Packages` | Package IDs, owners, delivered behavior, and handoff state. |
| `Change Inventory` | The exact added, changed, or deleted target files and the purpose of each. |
| `Relevant Contracts And Callers` | Only the instructions, callers, tests, types, and configuration needed to assess the target. |
| `Current Diff` | The complete current unified diff, including additions and deletions. |
| `Validation Ledger` | Exact commands, results, provenance, covered scope, and freshness. |
| `Browser Evidence` | The tested scenario and result, or `NOT APPLICABLE` with a reason. |
| `Known Gaps And Risks` | Residual risks and at most one explicitly named missing fact with its allowed check. |
| `Review Contract` | Read-only boundary, verdicts, finding fields, and the return owner. |
| `Update Log` | Section-level remediation or late-evidence updates. |

The packet does not replace the diff with a full snapshot. It also does not
embed the full plan, successful command transcripts, unrelated task history, or
lifecycle artifacts outside the declared review target.

## Review modes

Exactly one mode is selected before dispatch:

| Mode | When it is used | Review route |
| --- | --- | --- |
| **Skip mechanical** | Formatting, whitespace, comments, or an equivalent change with no runtime, control-flow, or contract impact; checks pass. | No reviewer. |
| **Simple** | Low-risk, localized behavior. | One read-only Sol Low reviewer. |
| **Ordinary** | Normal behavior or contract change; the default. | One read-only Sol High reviewer. |
| **Strong** | High-risk work or an explicitly independent check. | Sol High plus one Kimi K3 Max lane over the same packet. |

Modes are mutually exclusive. Strong review is one session-bounded dispatch; a
transport failure is reported as degraded evidence rather than retried or
silently replaced.

## What the reviewer returns

The reviewer is read-only and reports findings first. It checks target-caused
correctness and contract risks, regressions, type safety, validation coverage,
and unnecessary complexity. It does not report style preferences, unrelated
pre-existing defects, or a general security audit.

After correctness and contract checks, the reviewer makes one compact
replacement-first complexity pass over executable logic in scope. It asks
whether deletion, existing repository reuse, a standard-library or native
capability, YAGNI removal, or a smaller equivalent applies. A complexity finding
must name a concrete target and replacement (or `nothing` for deletion) and use
one canonical tag: `delete`, `stdlib`, `native`, `yagni`, or `shrink`. This pass
is part of the selected review, not a separate mode or a `ponytail-review`
companion. The packet keeps its existing section topology; the review remains
read-only, exact-target, findings-first, and outside broad security analysis.

Each active finding has a stable ID and includes:

```md
### CR-001
- Severity: BLOCKER | HIGH | MEDIUM | LOW
- Location: `path/to/file:line`
- Risk: Concrete failure, exposure, or cost.
- Causality: How the target introduced or worsened it.
- Evidence: Packet evidence or the one authorized check.
- First fix: Smallest credible remediation.
```

The report ends with exactly one verdict: `APPROVED`, `NEEDS_CHANGES`, or
`BLOCKED`. After remediation, the same packet is updated with the fresh diff,
affected validation sections, and an entry in `Update Log`. A second packet is
not created for the same review.

The packet is task-local execution evidence, not product source. The repository
publishes this review contract, not individual review packets.
