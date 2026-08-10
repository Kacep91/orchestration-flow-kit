# Code Review

[English version](CODE_REVIEW.en.md) · [Русский README](../README.ru.md) ·
Русская документация

Code review — это read-only проверка уже интегрированного изменения через
bounded packet. Reviewer оценивает точный diff целевых файлов и только тот
контекст, который нужен для проверки этого diff.

## Схема review

```mermaid
flowchart LR
    A["Реализация пакета"] --> B["Focused checks"]
    B --> C["Integration"]
    C --> M{"Выбрать один режим review"}
    M -->|"Skip mechanical"| DONE["Готово"]
    M -->|"Weak / Medium / Strong"| P["Собрать один review packet"]
    P --> R["Read-only reviewer\nточный diff + bounded context"]
    R --> V{"Verdict"}
    V -->|"APPROVED"| DONE
    V -->|"NEEDS_CHANGES"| F["Remediation + targeted validation"]
    F --> P
    V -->|"BLOCKED"| STOP["Не хватает evidence или packet неполон"]
```

## Почему diff first, а не весь репозиторий

Diff — граница review. Он показывает, что именно изменила текущая задача, какие
target-файлы затронуты и какие добавления и удаления требуют проверки
причинности. Reviewer не восстанавливает изменение по всему репозиторию.

Точный diff удерживает review в нужной области, потому что он:

- исключает старые изменения и несвязанные файлы;
- позволяет сравнить allowlist задачи с фактическим списком target-файлов;
- не превращает текущие snapshots, generated files и старые transcripts в шум;
- даёт устойчивую основу для findings и исправлений.

В Git worktree источником служит `git diff`. Для явно объявленного текстового
набора вне Git baseline снимается до edits, затем review получает точный unified
diff. Неизменённые target-файлы проверяются, но не попадают в результат.

«Только diff» не означает «без контекста». Diff остаётся главным evidence, а
review packet добавляет ограниченный контекст по target вместо полной истории
задачи или снимка репозитория.

## Что находится внутри review packet

Основной поток создаёт один task-local packet после реализации, integration,
точечных проверок и применимой browser validation. Packet собирается
детерминированно и не требует дополнительного вызова модели.

Packet начинается с `# Reviewer Task` и сохраняет следующие разделы. В него
попадает нужная часть плана, а не весь plan целиком:

| Раздел | Содержимое |
| --- | --- |
| `Task Contract` | Цель, критерии приёмки, явный non-scope, допущения и выбранный режим review. |
| `Completed Packages` | ID пакетов, владельцы, доставленное поведение и состояние handoff. |
| `Change Inventory` | Точный список добавленных, изменённых и удалённых target-файлов и назначение каждого. |
| `Relevant Contracts And Callers` | Только инструкции, callers, тесты, типы и конфигурация, необходимые для оценки target. |
| `Current Diff` | Полный текущий unified diff, включая additions и deletions. |
| `Validation Ledger` | Точные команды, результаты, provenance, покрытая область и freshness. |
| `Browser Evidence` | Проверенный сценарий и результат либо `NOT APPLICABLE` с причиной. |
| `Known Gaps And Risks` | Остаточные риски и не более одного явно названного missing fact с разрешённой проверкой. |
| `Review Contract` | Read-only границы, verdicts, поля finding и владелец результата. |
| `Update Log` | Пораздельные обновления после remediation или поздних evidence. |

Packet не заменяет diff полным snapshot. В него также не встраиваются полный
plan, успешные transcripts команд, несвязанная история задачи и lifecycle-
артефакты за пределами явно объявленной review-цели.

## Режимы review

Перед dispatch выбирается ровно один режим:

| Режим | Когда применяется | Маршрут review |
| --- | --- | --- |
| **Skip mechanical** | Formatting, whitespace, comments или эквивалентное изменение без runtime, control-flow и contract impact; проверки прошли. | Reviewer не вызывается. |
| **Weak / Simple** | Локальное изменение с низким риском. | Отдельный dispatch `simple-code-reviewer` на Sol Low, не более одного раза после integration. |
| **Medium / Ordinary** | Обычное изменение поведения или контракта; режим по умолчанию. | Sol High и DeepSeek V4 Pro Max через Pi. |
| **Strong** | Высокий риск или явно независимая проверка. | Sol High, DeepSeek V4 Pro Max и GLM 5.2 Max через Pi. |

Режимы взаимоисключающие. Weak/simple не использует external lane.
Medium/ordinary и Strong используют одну dispatch group, а Strong запускается
не более одного раза за сессию. External lanes — read-only вызовы через Pi с
thinking `max`, одним полным packet и без OMP. Ошибки quota или транспорта
фиксируются как incomplete или degraded evidence, а не превращаются в retry
или молчаливую замену провайдера.

## Quota routing

Перед любой external lane orchestrator запускает
`python3 skills/pi-worker/scripts/check_review_usage.py` без model request.
Маршрут выбирается один раз для всей dispatch group:

| Маршрут | Medium / Ordinary | Strong | Результат |
| --- | --- | --- | --- |
| `opencode-go` | `opencode-go/deepseek-v4-pro` | `opencode-go/deepseek-v4-pro` и `opencode-go/glm-5.2` | Full, если все обязательные reports полны. |
| `deepseek` | `deepseek/deepseek-v4-pro` | `deepseek/deepseek-v4-pro`; GLM не запускается | Для Strong: `Degraded: yes`. |
| `none` | External lane не запускается | External lane не запускается | Incomplete; review нельзя считать завершённым. |

OpenCode Go используется только если rolling, weekly и monthly windows
присутствуют и ни одна не достигла 100%. Direct DeepSeek — fallback только при
подтверждённом положительном балансе. Strong output всегда явно содержит
`Degraded: yes` или `Degraded: no`; отсутствующий, ошибочный или неполный
external evidence нельзя представить как full-strength `PASS`. Strong attempt
без маршрута получает `Degraded: yes` и `BLOCKED`, а не считается завершённым.

Weak review остаётся на Sol Low: доступны только два исторических вызова Sol
Low, и этого недостаточно для повышения default до Medium.

## Что возвращает reviewer

Reviewer работает read-only и начинает с findings. Он проверяет риски,
вызванные target: корректность, регрессии, соответствие контрактам,
type-safety, покрытие проверками и лишнюю сложность. Стилевые предпочтения,
чужие pre-existing defects и общий security audit в review не входят.

После проверки корректности и контрактов reviewer выполняет одну компактную
replacement-first проверку сложности исполняемой логики в scope. Он проверяет,
достаточны ли удаление, переиспользование существующего repository helper или
pattern, возможность стандартной библиотеки или native capability, удаление
YAGNI или меньший эквивалент. Finding по сложности должен назвать конкретные
target и replacement (для удаления — `nothing`) и использовать один канонический
tag: `delete`, `stdlib`, `native`, `yagni` или `shrink`. Эта проверка входит в
выбранный review, не является отдельным режимом и не дублирует companion
`ponytail-review`. Packet сохраняет существующую topology разделов; review
остаётся read-only, exact-target, findings-first и вне broad security analysis.

Каждая lane возвращает ровно один JSON-объект с идентификатором
`ofk.review-lane-result.v1`. Канонические [schema](../skills/code-reviewer/references/review-lane-result.v1.schema.json)
и [validator](../skills/code-reviewer/scripts/validate_review_lane_result.py)
задают поля и детерминированно проверяют identity packet, совместимость
lane/mode, порядок findings, согласованность verdict и полноту группы.
Структурное принятие не доказывает механически истинность рассуждений
reviewer. Markdown fences и ответы только прозой отклоняются.

Для code review verdict бывает `APPROVED`, `NEEDS_CHANGES` или `BLOCKED`;
findings остаются привязанными к target и отсортированными по severity. После
remediation тот же packet обновляется свежим diff, затронутыми разделами
validation и записью в `Update Log`. Второй packet для того же review не
создаётся.

Packet — task-local evidence исполнения, а не исходный код продукта. В GitHub
публикуется этот контракт review, а не отдельные review packets.
