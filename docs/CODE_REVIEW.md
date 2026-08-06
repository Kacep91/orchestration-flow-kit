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
    M -->|"Simple / Ordinary / Strong"| P["Собрать один review packet"]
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
| **Simple** | Локальное изменение с низким риском. | Один read-only reviewer Sol Low. |
| **Ordinary** | Обычное изменение поведения или контракта; режим по умолчанию. | Один read-only reviewer Sol High. |
| **Strong** | Высокий риск или явно независимая проверка. | Sol High и одна lane Kimi K3 Max на том же packet. |

Режимы взаимоисключающие. Strong review ограничен одной dispatch в сессии;
ошибка транспорта фиксируется как degraded evidence и не превращается в
автоматический retry или молчаливую замену модели.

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

Каждый активный finding имеет стабильный ID и содержит:

```md
### CR-001
- Severity: BLOCKER | HIGH | MEDIUM | LOW
- Location: `path/to/file:line`
- Risk: Конкретный сбой, exposure или стоимость.
- Causality: Как target вызвал или усилил проблему.
- Evidence: Доказательство из packet или одна разрешённая проверка.
- First fix: Наименьшее правдоподобное исправление.
```

Отчёт заканчивается ровно одним verdict: `APPROVED`, `NEEDS_CHANGES` или
`BLOCKED`. После remediation тот же packet обновляется свежим diff,
затронутыми разделами validation и записью в `Update Log`. Второй packet для
того же review не создаётся.

Packet — task-local evidence исполнения, а не исходный код продукта. В GitHub
публикуется этот контракт review, а не отдельные review packets.
