---
name: code-reviewer
description: Packet-first, strictly read-only review of an exact code-change target. Use after implementation and integration validation for staged, unstaged, current, commit, PR, or named file-set reviews; do not use for non-code artifacts or implementation.
---

# Code Reviewer

## Contract

- Consume one complete reviewer packet from `$handoff`; review only its exact target and return
  findings to the orchestrator.
- Write no files. Do not edit, format, fix, generate, install, migrate, deploy, stage, or revert.
- Do not reconstruct missing context or rediscover the repository. If the packet is incomplete,
  return `BLOCKED` and name the missing evidence.
- Review target-caused material risks and project contracts. Do not report style preferences or
  unrelated pre-existing defects.
- Do not produce a diff summary. Findings come first.

## Mutually exclusive modes

Select exactly one mode before dispatching:

| Mode | Use | Dispatch |
| --- | --- | --- |
| **Skip mechanical** | Formatting, whitespace, comments, or equivalent changes with no runtime, control-flow, or contract impact, when checks pass and review is not required | No reviewer; tell the orchestrator it was skipped. |
| **Simple Sol Low** | Low-risk, localized behavior | One read-only Sol Low reviewer. |
| **Ordinary Sol High** | Normal behavior or contract changes; default mode | One read-only Sol High reviewer. |
| **Strong Sol High + Kimi K3 Max** | High-risk or explicitly independent review | One strong-review dispatch/session with Sol High plus Kimi K3 Max by default. Do not retry transport. If Kimi fails, mark the result degraded and return the Sol findings plus the limitation. |

Do not combine modes or add an extra lane after dispatch. The orchestrator owns mode selection,
remediation, and any later review request.

For strong mode, read [strong-review.md](references/strong-review.md) before dispatch. Set the
session-used flag before launching either lane. A failed Kimi transport is degraded evidence, not
permission to retry or substitute another model.

## Packet boundary

The packet must contain the goal, acceptance criteria, explicit non-scope, exact target, complete
diff, relevant context, assumptions, and exact validation commands/results. It must identify at
most one explicitly missing fact and the exact allowed check for it; otherwise do not search or use
tools. Review only the packet and that one named check, if authorized.

The exact target excludes `.tasks` lifecycle artifacts by default; include those artifacts only
when the task contract explicitly names them. For Git worktrees, the packet uses `git diff` first.
For an explicitly declared no-Git UTF-8 target set, it uses the exact unified diff produced from a
baseline captured before edits by [no_git_diff.py](../handoff/scripts/no_git_diff.py).
Never substitute full current-state snapshots, plans, ledgers, or successful validation transcripts
for the target diff or evidence. Successful validation is represented by its exact command, result,
and fresh evidence path.

Do not run broad security scans or create a separate security dimension. When the target touches
authentication or data-protection contracts, review the correctness of the changed behavior only.

## Replacement-first complexity check

After correctness and contract checks, make one compact replacement-first complexity pass over
executable logic in scope. Ask whether deletion, existing repository reuse, a standard-library or
native capability, YAGNI removal, or a smaller equivalent applies. Report a complexity finding only
when it names a concrete target and replacement (or `nothing` for deletion), using one canonical
tag: `delete`, `stdlib`, `native`, `yagni`, or `shrink`. This check is part of the selected review,
not a separate mode or a `ponytail-review` companion.

## Findings

Return a human report with findings first. Every active finding uses a stable local ID and includes:

```md
### CR-001
- Severity: BLOCKER | HIGH | MEDIUM | LOW
- Location: `path/to/file:line`
- Risk: Concrete failure, exposure, or cost.
- Causality: How the target introduced or worsened it.
- Evidence: Packet evidence or the one authorized check.
- First fix: Smallest credible remediation.
```

Sort findings by severity. Use exactly one verdict: `APPROVED`, `NEEDS_CHANGES`, or `BLOCKED`.
Any confirmed material finding, including `LOW`, requires `NEEDS_CHANGES`; missing or stale packet
context requires `BLOCKED`. `APPROVED` requires sufficient target-bound validation and no unresolved
target-caused failure. After findings, include only relevant validation, residual risks, or
questions. Return the report to the orchestrator; never write it to disk.
