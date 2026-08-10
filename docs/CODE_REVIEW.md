# Code Review

Review зависит от выбранного flow mode, а не является второй системой
планирования.

| Flow | Review | Решение |
| --- | --- | --- |
| `fast` | нет | достаточно worker result и checks |
| `guarded` | одна advisory Sol lane после approval | `accepted`, `needs_changes` или `incomplete` |
| `strict` | только явно запрошенные paired или pre-mortem lanes | exact group gate |

Owner override фиксируется как `SKIPPED_BY_OWNER` или `OWNER_OVERRIDE`, а не как
поддельный pass.

Packet детерминированно собирается из одного task JSON, canonical worker result,
точного diff, validation evidence и task-specific context. Reviewer работает
только read-only с этим packet. Findings идут первыми, упорядочены по severity
и содержат location, risk, evidence и smallest first fix.

Group validator это одна acceptance command. Он принимает quota `--preflight`,
проверяет route и pinned models, требует exact selected lane set и печатает
стабильные warnings для missing, invalid и unexpected lanes. Проблема reviewer
или provider даёт `incomplete`; finding даёт `needs_changes`.

Structural source находится в
`skills/code-reviewer/references/review-lane-result.v1.schema.json`. Python
validator отвечает только за semantic relationships, verdict consistency,
transport, preflight и group status.

Identity, scope, security, data-loss, destructive consent, foreign-change и
actual allowlist нарушения остаются hard failure. Optional fields, provider
gaps и spelling verdict не ослабляют эти границы и возвращаются как warnings.
