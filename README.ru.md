<div align="center">

# Portable Orchestration Flow Kit

**Переносимый эталонный набор для AI-разработки в ограниченном контексте и с проверяемым результатом.**

[English (default)](README.md) · [Русская версия](README.ru.md)

![Документация](https://img.shields.io/badge/docs-Русский-d97706?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)
![Переносимый reference-набор](https://img.shields.io/badge/type-portable%20reference%20kit-4b5563?style=flat-square)

</div>

Этот репозиторий — рабочий контракт для AI-разработки: как задача планируется,
делится на ограниченные пакеты, передаётся владельцу реализации, проверяется,
повторяется после сбоя и проходит review перед завершением.

Это **переносимый эталонный набор**, а не установщик, облачный сервис или
production-окружение. Перед использованием адаптируйте пути, реестр моделей,
формат ролей и внешние инструменты под свою систему.

## Почему такой процесс

- **Ограниченный контекст.** Исполнитель получает один worker packet —
  самодостаточный пакет с явным allowlist (списком файлов, которые можно
  менять), контрактами, доказательствами и проверками — вместо всей истории
  задачи.
- **Детерминированная передача.** Worker packet, review packet и diff вне Git
  собираются локальными скриптами, поэтому сборка пакета не требует лишнего
  вызова модели.
- **Прозрачная работа со сбоями.** Повторяющийся сбой отслеживается в failure
  ledger (журнале сбоев): нормализованный fingerprint, одна активная гипотеза,
  счётчик попыток и причина сброса. Пятая одинаковая ошибка требует
  существенно пересмотреть план.
- **Ответственность за пакет.** Один владелец Luna ведёт связный behavior
  package от bounded discovery до реализации, точечных проверок и своего
  цикла исправлений. Независимые пакеты могут выполняться параллельно, если их
  allowlist и контракты не пересекаются; Sol отвечает за порядок, интеграцию и
  конфликты.
- **Контекст с учётом кэша.** Стабильные роль и policy, инструменты, схемы и
  контракт результата остаются в префиксе; task-local packets и retry delta —
  в динамическом хвосте. В A/B для той же сессии delta снизила uncached input
  повторной попытки на 29,4%; межсессионный cache gain не обещается.
- **Review по риску.** Режимы Mechanical, Simple, Ordinary и Strong
  подбираются под риск и радиус последствий изменения.

## Схема процесса

<details>
<summary><strong>Открыть схему orchestration flow</strong></summary>

```mermaid
flowchart LR
    U["Запрос"] --> C{"Только read-only lookup?"}
    C -->|"Да"| R["Ответ без изменений"]
    C -->|"Нет: изменение или bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Задача крупная или рискованная?"}
    Q -->|"Да"| PM["Pre-mortem\nSol / medium"]
    PM --> V{"Verdict"}
    V -->|"BLOCK"| STOP["Стоп: устранить blocker"]
    V -->|"REVISE"| P
    V -->|"PASS"| FINAL["Подготовить финальный план"]
    Q -->|"Нет"| FINAL
    FINAL --> PENDING["Записать Approval: PENDING"]
    PENDING --> SUMMARY["Approval summary\nПроверенные доказательства + одобряемый scope + следующий путь"]
    SUMMARY --> APPROVAL{"Явное Approval: APPROVED?"}
    APPROVAL -->|"Нет / pending"| STOP
    APPROVAL -->|"Да"| K["Worker packet(s) + evidence"]

    K --> SCOPE{"Scope пакетов не пересекается?"}
    SCOPE -->|"Да"| PAR["Владельцы Luna-пакетов параллельно"]
    SCOPE -->|"Нет"| OWN["Один владелец Luna-пакета"]
    PAR --> X["Изменить только allowlist пакета"]
    OWN --> X
    X --> T["Focused checks"]
    T --> E{"Проверка прошла?"}
    E -->|"Нет: причина неизвестна"| D["Systematic debugging\nодна hypothesis"]
    D --> F{"Тот же task-owned fingerprint?"}
    F -->|"Попытки 1–4"| X
    F -->|"Попытка 5"| RP["Sol: новый план"]
    RP -->|"Новый план"| FINAL
    RP -->|"Плана нет"| STOP
    F -->|"Другой или внешний"| L["Ledger: reset / non-counting"]
    L --> X

    E -->|"Да"| I["Integration"]
    I --> B{"Есть UI?"}
    B -->|"Да"| BT["Browser validation"]
    B -->|"Нет"| H["Review packet"]
    BT --> H
    H --> M{"Режим review"}
    M -->|"Mechanical"| DONE["Готово"]
    M -->|"Simple / Ordinary / Strong"| CR["Read-only reviewer"]
    CR --> N{"Есть findings?"}
    N -->|"Нет"| DONE
    N -->|"Да"| FIX["Remediation + targeted validation"]
    FIX -->|"Blocker, high или запрос"| H
    FIX -->|"Иначе"| DONE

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

## Основной цикл

| Этап | Что происходит | Артефакт или ограничение |
| --- | --- | --- |
| Plan | Изменение, правка тестов или конфигурации либо расследование ошибки начинается с плана, в котором уже приняты все решения. `PASS` pre-mortem разрешает только подготовку финального плана. | `.tasks/<slug>/plan.md` |
| Approve | После финального плана основной поток записывает `Approval: PENDING`, затем отправляет пользователю краткое summary: какие доказательства проверены, какой scope одобряется и куда пойдёт следующая проверка. Только явное пользовательское `Approval: APPROVED` разрешает рендер пакета, dispatch worker, тесты с изменением состояния и правки. Material re-plan повторяет summary и approval; обычные обновления валидации не сбрасывают approval. | Состояние approval и доказательство |
| Packet | Один пакет получает allowlist, контракты, доказательства, шаги и проверки только после approval. | `render_worker_packet.py` |
| Implement | Один владелец Luna ведёт связный behavior package от bounded discovery до реализации, точечных проверок и своего цикла исправлений. Независимые пакеты могут выполняться параллельно, если их allowlist и контракты не пересекаются. | Allowlist пакета; параллельные пакеты не меняют один target-файл; отчёт ≤ 1 500 знаков |
| Validate | После изменения запускаются точечные проверки. Сбой с неизвестной причиной уходит в цикл отладки. | Fingerprint, гипотеза, счётчик и причина сброса |
| Integrate | Главный поток проверяет результат; для UI запускается проверка в браузере. | Порядок работ и интеграция в основном потоке |
| Review | Один review packet содержит точную цель и полный diff. Режим выбирается по риску. | `update_review_packet.py` |

## Роли

`Sol` — главный оркестратор host-сессии: он задаёт порядок работ, ведёт
failure ledger, интегрирует изменения и выбирает режим review. Репозиторий
содержит определения ролей, которые можно подключить к этому окружению:

| Роль | Модель | Reasoning | Ответственность |
| --- | --- | --- | --- |
| `luna-worker` | `gpt-5.6-luna` | `max` | Исследование в заданных границах, реализация, точечные проверки и локальные исправления. |
| `luna-fast-worker` | `gpt-5.6-luna` | `xhigh` | Механические изменения с низким риском. |
| `docs-updater` | `gpt-5.6-luna` | `xhigh` | Точечные обновления документации. |
| `explorer` | `gpt-5.6-luna` | `xhigh` | Read-only карта репозитория, когда нужно отдельное исследование. |
| `docs-reader` | `gpt-5.6-luna` | `xhigh` | Проверка документации с опорой на доказательства. |
| `browser-tester` | `gpt-5.6-luna` | `high` | Read-only проверка в браузере и визуальная валидация. |
| `premortem-reviewer` | `gpt-5.6-sol` | `medium` | Один pre-mortem для крупной или рискованной задачи. |
| `simple-code-reviewer` | `gpt-5.6-sol` | `low` | Один read-only review для изменения с низким риском. |
| `code-reviewer` | `gpt-5.6-sol` | `high` | Ordinary review или Sol-линия в Strong review. |
| `review-preparer` | `gpt-5.6-luna` | `xhigh` | Роль для совместимости; обычно пакет собирается скриптом. |

Весь процесс покрывают три режима:

- `Sol / medium` — режим оркестрации для сложных или рискованных задач:
  планирование, pre-mortem (проверка замысла до финального плана), порядок
  работ и решения о review.
- `Luna / max` — режим оркестрации или реализации для обычной ограниченной
  работы, которой нужно более глубокое рассуждение.
- `Luna / xhigh` — режим для простых, механических или низкорисковых
  изменений.

Luna выполняет ограниченную работу, Sol управляет оркестрацией, pre-mortem и
review. Повторяющийся сбой никогда не приводит к автоматической замене модели:
сначала должен измениться план. В файлах ролей указаны конкретные модели и
уровни рассуждения, но они описывают интеграцию с конкретным окружением и не
гарантируют, что эти модели доступны в любом runtime.

## Структура репозитория

```text
.
├── .gitignore                        # локальные исключения
├── AGENTS.md                         # общие правила работы
├── README.md                         # английская точка входа
├── README.ru.md                      # русская версия
├── docs/
│   ├── ORCHESTRATION.md              # подробное описание flow на русском
│   ├── ORCHESTRATION.en.md           # English version of the flow notes
│   ├── CODE_REVIEW.md                # процесс code review на русском
│   └── CODE_REVIEW.en.md             # code review process (English)
├── agents/*.toml                     # определения ролей
└── skills/
    ├── writing-plans/                # plan и worker-packet tooling
    ├── handoff/                      # review packet и diff вне Git
    ├── pi-worker/                    # изолированный Pi runner
    ├── code-reviewer/                # review contract
    ├── playwriter/                   # browser validation contract
    ├── systematic-debugging/         # evidence-led debugging contract
    └── technical-premortem/          # pre-mortem contract
```

В набор входят десять определений ролей, семь skills, точечные тесты и четыре
небольших вспомогательных скрипта: рендер worker packet, обновление review
packet, детерминированный diff вне Git и изолированный запуск Pi.

## Как адаптировать набор

1. Прочитайте [`AGENTS.md`](AGENTS.md) и [подробное описание flow](docs/ORCHESTRATION.md)
   как единый контракт.
2. Скопируйте TOML-файлы ролей в каталог ролей вашей системы.
3. Направьте все ссылки `<CODEX_HOME>` на корень установки.
4. Подключите skills в формате, который поддерживает ваш runtime.
5. Убедитесь, что окружение действительно предоставляет модели и уровни
   рассуждения из файлов ролей, либо явно задайте соответствия.
6. Запустите проверки ниже.

## Проверка встроенных инструментов

Запускайте из корня репозитория:

```bash
for skill_path in skills/writing-plans/scripts skills/handoff/scripts skills/pi-worker/scripts; do
  PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$skill_path" -p 'test_*.py' -v
done
```

Тесты проверяют контракты пакетов, атомарное обновление review packet,
поведение diff вне Git и обработку сбоев Pi runner. Для проверки в браузере и
реального запуска Pi нужны внешние бинарные файлы и подходящее окружение.

## Документация

- [`README.md`](README.md) — английская версия и версия по умолчанию.
- [`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md) — подробное русское описание
  движения контекста, размещения кэша, скриптов, skills и жизненного цикла.
- [`docs/ORCHESTRATION.en.md`](docs/ORCHESTRATION.en.md) — English version of
  the detailed orchestration notes.
- [`docs/CODE_REVIEW.md`](docs/CODE_REVIEW.md) — подробное описание процесса
  code review, diff и содержимого review packet.
- [`docs/CODE_REVIEW.en.md`](docs/CODE_REVIEW.en.md) — English version of the
  code review process.
