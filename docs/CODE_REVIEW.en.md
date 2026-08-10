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

## Hard Boundaries

Identity, scope, security, data-loss, destructive consent, foreign-change, and
actual allowlist violations remain hard failures. Optional fields, provider
gaps, and verdict spelling do not weaken those boundaries and are returned as
warnings.
