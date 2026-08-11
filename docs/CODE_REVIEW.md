# Code Review

Review зависит от выбранного flow mode, а не является второй системой
планирования.

## Режимы

| Flow | Review | Решение |
| --- | --- | --- |
| `fast` | нет | достаточно worker result и checks |
| `guarded` | одна advisory Sol lane после approval | `accepted`, `needs_changes` или `incomplete` |
| `strict` | только явно запрошенные paired или pre-mortem lanes | exact group gate |

Owner override фиксируется как `SKIPPED_BY_OWNER` или `OWNER_OVERRIDE`, а не как
поддельный pass.

## Packet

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

### Diff First, А Не Diff Only

Review boundary это полный current in-scope diff относительно captured baseline
задачи. Он исключает unrelated и уже принятые изменения, но сохраняет все
additions и deletions текущей revision. Packet добавляет bounded contracts,
callers, tests и risk context; reviewer не восстанавливает задачу из всего
репозитория или chat history.

Для Git target используется exact task diff. Для явно объявленных UTF-8 target
вне Git до изменения снимается baseline, после чего `no_git_diff.py` публикует
один exact unified diff. Actual changed-file inventory остаётся canonical.

### Evidence В Packet

Один packet собирается после integration, focused checks и применимой browser
validation. Он содержит task identity и scope, delivered behavior packages,
actual change inventory, relevant contracts и callers, полный diff, точные
validation results, browser evidence или причину `NOT APPLICABLE`, residual
risks и review contract.

Каждый acceptance criterion связан с declared check ID или deterministic packet
location. Evidence объединяется один раз за integration или remediation wave, а
тот же packet обновляется atomically. Reviewers остаются read-only и не делают
semantic retry; findings возвращаются в main flow для disposition и targeted
validation.

### Strict Transport

Strict review использует один preflight-selected route и pinned model identities
для всей группы. Model probes, semantic retries и mid-flight provider switches
не выполняются. Missing, malformed или unavailable lane evidence даёт
`incomplete`, а не поддельный pass. `--gate` превращает structured status в
nonzero process gate только при явно выбранном strict gating.

## Hard Boundaries

Identity, scope, security, data-loss, destructive consent, foreign-change и
actual allowlist нарушения остаются hard failure. Optional fields, provider
gaps и spelling verdict не ослабляют эти границы и возвращаются как warnings.

### Validation Provenance

Validation ledger фиксирует точную command, task/revision/package identity, exit
status и evidence location. После изменения in-scope revision затронутые
checks запускаются заново; stale pass не переносится. Stable policy, tools,
schemas и output contracts остаются перед dynamic task, diff и evidence для
cache-prefix hygiene. Dispatch связывается с одной approval строкой:
`Approval: APPROVED` или `Approval: OWNER_OVERRIDE`.
