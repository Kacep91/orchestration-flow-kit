# Code Review

Review is proportional to the selected flow mode, not a second planning
system.

## Modes

| Flow | Review | Decision |
| --- | --- | --- |
| `fast` | none | worker result and checks are sufficient |
| `guarded` | one advisory Sol lane after approval | `accepted`, `needs_changes`, or `incomplete` |
| `strict` | explicitly requested paired or pre-mortem lanes | exact group gate |

The owner may waive a local gate, but the evidence is recorded as
`SKIPPED_BY_OWNER` or `OWNER_OVERRIDE`, never as a forged pass.

## Packet

The packet is prepared deterministically from one task JSON, the canonical
worker result, the exact diff, validation evidence, and task-specific context.
Reviewers are read-only and consume only that packet. Findings lead the report,
are ordered by severity, and name a concrete location, risk, evidence, and
smallest first fix.

The group validator is the single acceptance command. It reads quota `--preflight`
directly, checks route and pinned models, requires the exact selected lane set,
and reports stable warnings for missing, invalid, or unexpected lanes. A
reviewer or provider problem is `incomplete`; a finding is `needs_changes`.

The structural source is
`skills/code-reviewer/references/review-lane-result.v1.schema.json`. The Python
validator owns only semantic relationships, verdict consistency, transport,
preflight, and group status.

### Diff First, Not Diff Only

The review boundary is the complete current in-scope diff against the task's
captured baseline. It excludes unrelated and previously accepted changes while
keeping every addition and deletion caused by the current revision. The packet
adds bounded contracts, callers, tests, and risk context; it does not ask the
reviewer to rediscover the task from the repository or full chat history.

For Git targets, use the exact task diff. For explicitly declared UTF-8 targets
outside Git, capture a pre-edit baseline and emit one exact unified diff with
`no_git_diff.py`. Actual changed-file inventory remains canonical.

### Packet Evidence

One packet is assembled after integration, focused checks, and applicable
browser validation. It contains task identity and scope, completed package
behavior, actual change inventory, relevant contracts and callers, the complete
diff, exact validation results, browser evidence or a reason it is not
applicable, residual risks, and the review contract.

Every acceptance criterion maps to a declared check ID or deterministic packet
location. Evidence is coalesced once per integration or remediation wave and the
same packet is updated atomically. Reviewers are read-only and do not retry
semantically; findings return to the main flow for disposition and targeted
validation.

### Strict Transport

Strict review uses one preflight-selected route and pinned model identities for
the whole group. It does not probe models, retry failed semantic reviews, or
switch providers mid-flight. Missing, malformed, or unavailable lane evidence
is `incomplete`, never a fabricated pass. `--gate` turns that structured status
into a nonzero process gate only when strict gating was explicitly selected.

## Hard Boundaries

Identity, scope, security, data-loss, destructive consent, foreign-change, and
actual allowlist violations remain hard failures. Optional fields, provider
gaps, and verdict spelling do not weaken those boundaries and are returned as
warnings.

### Validation Provenance

The validation ledger records the exact command, task/revision/package identity,
exit status, and evidence location. A changed in-scope revision reruns affected
checks; stale passes do not carry forward. Stable policy, tools, schemas, and
output contracts stay before dynamic task, diff, and evidence content for
cache-prefix hygiene. Dispatch binds to one explicit approval line:
`Approval: APPROVED` or `Approval: OWNER_OVERRIDE`.
