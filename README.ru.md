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
- **Review по риску.** Режимы Mechanical, Weak/Simple, Medium/Ordinary и
  Strong подбираются под риск и радиус последствий изменения.

## Схема процесса

<details>
<summary><strong>Открыть схему orchestration flow</strong></summary>

```mermaid
flowchart LR
    U["Запрос"] --> C{"Только read-only lookup?"}
    C -->|"Да"| R["Ответ без изменений"]
    C -->|"Нет: изменение или bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Задача крупная или рискованная?"}
    Q -->|"Да"| PM["Paired pre-mortem\nSol High + DeepSeek V4 Pro Max"]
    PM --> V{"Verdict"}
    V -->|"BLOCK"| STOP["Стоп: устранить blocker"]
    V -->|"REVISE"| P
    V -->|"PASS"| FINAL["Подготовить финальный план"]
    Q -->|"Нет"| FINAL
    FINAL --> PENDING["Записать Approval: PENDING"]
    PENDING --> SUMMARY["Approval summary\nПроверенные доказательства + одобряемый scope + следующий путь"]
    SUMMARY --> APPROVAL{"Явное Approval: APPROVED?"}
    APPROVAL -->|"Нет / pending"| STOP
    APPROVAL -->|"Да"| SNAP["Сравнить current + approved contract"]
    SNAP -->|"Mismatch"| RP0["Material contract change\nНовая revision + approval"]
    SNAP -->|"Equal"| K["Contract-only packet(s)\nОдно approval для неизменённых пакетов"]
    RP0 --> FINAL

    K --> SCOPE{"Scope пакетов не пересекается?"}
    SCOPE -->|"Да"| PAR["Владельцы Luna-пакетов параллельно"]
    SCOPE -->|"Нет"| OWN["Один владелец Luna-пакета"]
    PAR --> W["Agent Work Window\n10 минут без перерыва"]
    OWN --> W
    W --> X["Изменить только allowlist пакета"]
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
    M -->|"Weak/Simple / Medium/Ordinary / Strong"| CR["Read-only Sol/Pi reviewers"]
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
    class C,Q,V,E,F,M,N,B,SCOPE,APPROVAL,SNAP,W control;
    class PAR,OWN,X,T,I,BT worker;
    class PM,RP,RP0,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP stop;
```

</details>

## Основной цикл

| Этап | Что происходит | Артефакт или ограничение |
| --- | --- | --- |
| Plan | Изменение, правка тестов или конфигурации либо расследование ошибки начинается с плана, в котором уже приняты все решения. Для крупной или рискованной задачи выполняется paired pre-mortem: Sol High + DeepSeek V4 Pro Max, один раунд по умолчанию и ровно три только по явной просьбе. Для трёх раундов Sol меняет packet между ними; только последний изменённый раунд разрешает подготовку финального плана. `BLOCK`, отсутствие подтверждённого route или неполный внешний отчёт останавливают pre-mortem; `PASS` разрешает только подготовку финального плана. | `.tasks/<slug>/plan.md` |
| Approve | После финального плана основной поток записывает `Approval: PENDING`, затем отправляет пользователю краткое summary: какие доказательства проверены, какой scope одобряется и куда пойдёт следующая проверка. В summary есть краткие разделы `Included` и `Deferred`. Одно approval связывает точную нормализованную revision `ofk.task-contract.v1` и распространяется на каждый неизменённый пакет, wave, check, retry, integration и выбранный режим review. Package-specific approval не нужен. Material change поля task contract требует новой revision, summary и approval; результаты execution/validation ledger, failure counts, review evidence и status-only updates approval не сбрасывают. | Состояние approval и доказательство |
| Packet | Один contract-bound пакет рендерится только после того, как текущий contract совпал с `.tasks/<slug>/approved-contract.json`; пакет содержит allowlist, контракты, доказательства, шаги и проверки. | `render_worker_packet.py` |
| Contract / result | Каждый worker packet объявляет `ofk.worker-result.v1`, а его result проверяется против выбранного пакета `ofk.task-contract.v1` до интеграции. | `render_worker_packet.py`; `validate_worker_result.py` |
| Implement | Один владелец Luna ведёт связный behavior package от bounded discovery до реализации, точечных проверок и своего цикла исправлений. Независимые пакеты могут выполняться параллельно, если их allowlist и контракты не пересекаются. | Allowlist пакета; параллельные пакеты не меняют один target-файл; Output Contract выбранного packet; без повторения plan/diff |
| Agent Work Window | После успешного dispatch каждый активный subagent получает 10 минут без перерыва до обычной проверки. Один timeout ожидания не означает stuck. | Защищённое ожидание; grouped wait до `600000` ms |
| Validate | После изменения запускаются точечные проверки. Сбой с неизвестной причиной уходит в цикл отладки. | Fingerprint, гипотеза, счётчик и причина сброса |
| Integrate | Главный поток проверяет результат; для UI запускается проверка в браузере. | Порядок работ и интеграция в основном потоке |
| Review | Один review packet содержит точную цель и полный diff. Режим выбирается по риску. | `update_review_packet.py` |

### Доказательства критериев и resume reconciliation

Каждый acceptance criterion связывается в плане или packet с существующим check ID либо
детерминированным местом доказательства. Используются текущие contract, checks, ledgers, diff и
packet; новые поля схемы или отдельная evidence-система не добавляются.

Только после compaction, restart или interrupted continuation, до следующего state-changing
действия, перечитайте текущий plan и execution/validation ledgers. Сравните current и approved
contracts и сверьте status, tracked diff, NUL-delimited untracked inventory и package state.
При обычной непрерванной работе дополнительный checkpoint или lifecycle artifact не нужен.

Режимы review взаимоисключающие: Weak/Simple — Sol Low; Medium/Ordinary —
Sol High и DeepSeek V4 Pro Max через Pi; Strong — Sol High, DeepSeek V4 Pro Max
и GLM 5.2 Max через Pi. Quota route может перейти на direct DeepSeek; тогда
Strong получает `Degraded: yes`, потому что GLM пропущен. Все внешние линии
работают только через Pi с thinking `max`, без OMP и с закреплёнными model ID;
quota selection read-only и не делает model probes, retries или mid-flight switch.
Отсутствующий route или неполный внешний отчёт не считается завершённым review.
Для каждой задачи выбирается ровно один взаимоисключающий режим review.
Внешний lane dispatch не имеет semantic corrective retry; нужное исправление
идёт по remediation path, которым владеет orchestrator.

Review target строится по current approved revision относительно captured baseline;
изменения, уже принятые в предыдущей revision, исключаются. Evidence coalesced,
а детерминированный review packet обновляется один раз за integration wave или
remediation wave, а не после каждого evidence file. Host overlay может содержать
`critic-plan` и `council-plan` как отдельные explicit opt-in contracts; в canonical
manifest flow они не входят.

### Contract/result lifecycle

Task contract обязателен. Перед каждым render
`render_worker_packet.py` структурно нормализует текущий contract и
`.tasks/<slug>/approved-contract.json`; несовпадение останавливает dispatch.
Initial packet рендерится так:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract <contract.json> \
  --approved-contract <approved-contract.json> --package-id <id> \
  --output <worker-packet.md>
```

Same-owner retry использует тот же contract и approved snapshot, проверяет
authoritative initial packet и добавляет только свою retry delta:

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode retry --contract <contract.json> \
  --approved-contract <approved-contract.json> --package-id <id> \
  --retry-input <retry.json> --initial-package <worker-packet.md> \
  --output <retry-packet.md>
```

Worker возвращает ровно Output Contract выбранного packet с
`ofk.worker-result.v1`. До интеграции запустите
`validate_worker_result.py --contract <path> --result <path> --package-id <id>`:
validator отбрасывает несовпадающие identity, точные allowlist paths, check IDs,
status или failure state. Pi сохраняет принятый assistant text как plain output
и пишет native response/usage в metadata только после принятой публикации.
Handoff остаётся общей review-проекцией и не переопределяет versioned schemas.

### Agent Work Window

После успешного dispatch Sol даёт каждому активному subagent 10 минут без
перерыва и ждёт completion или attention. В это окно нет follow-up, раннего
требования handoff, interrupt, close или replacement только потому, что wait
завершился timeout. Раннее прерывание допустимо только при отмене,
перенаправлении или material scope change от пользователя; явном состоянии
attention, approval, input или blocker у agent/tool; либо реальном более раннем
deadline, указанном в начальном packet. В 10 минут Sol может продолжать ждать
или отправить один non-interrupting status/blocker question, но не должен
говорить «заверши сейчас» вне этих исключений. Multi-agent runtime использует
один grouped wait до `600000` ms; runtime с лимитом 120 секунд делает пять
последовательных waits с cursor и удалением завершённых targets, не отправляя
сообщения между вызовами. Десять минут — самая ранняя обычная проверка, а не
автоматическая остановка; timing ledger не сохраняется.

## Роли

`Sol` — главный оркестратор host-сессии: он задаёт порядок работ, ведёт
failure ledger, интегрирует изменения и выбирает режим review. Репозиторий
содержит определения ролей, которые можно подключить к этому окружению. Имена
и категории ролей поддерживаются только в [`manifest.json`](manifest.json),
а соответствующие TOML-файлы задают модели, уровни reasoning и назначение. Эта
страница намеренно не дублирует inventory.

Весь процесс покрывают три режима:

- `Sol / high` — режим оркестрации для сложных или рискованных задач:
  планирование, paired pre-mortem (проверка замысла до финального плана),
  порядок работ и решения о review.
- `Luna / max` — режим оркестрации или реализации для обычной ограниченной
  работы, которой нужно более глубокое рассуждение.
- `Luna / xhigh` — режим для простых, механических или низкорисковых
  изменений.

Только Luna Max `luna-worker` запрашивает `service_tier = "fast"` как осознанный
компромисс между latency и стоимостью для ограниченных пакетов реализации.
Роли Sol, `luna-fast-worker` и global config не запрашивают fast или priority.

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
├── manifest.json                      # names-only inventory ролей и skills
├── README.md                         # английская точка входа
├── README.ru.md                      # русская версия
├── docs/
│   ├── ORCHESTRATION.md              # подробное описание flow на русском
│   ├── ORCHESTRATION.en.md           # English version of the flow notes
│   ├── CODE_REVIEW.md                # процесс code review на русском
│   └── CODE_REVIEW.en.md             # code review process (English)
├── agents/                           # определения ролей из manifest
└── skills/                           # определения skills из manifest
```

В набор входят определения ролей и skills из `manifest.json`, точечные тесты и
helper scripts для рендера worker packet, обновления review packet,
детерминированных diff вне Git, quota/balance routing и изолированного Pi.

### Inventory по manifest

[`manifest.json`](manifest.json) — names-only источник истины для имён ролей и
skills, их категорий и количества. Тест manifest проверяет сортировку,
непересечение категорий и соответствие файлов репозитория; документация даёт
ссылку на него вместо второго inventory.

## Как адаптировать набор

1. Прочитайте [`AGENTS.md`](AGENTS.md) и [подробное описание flow](docs/ORCHESTRATION.md)
   как единый контракт.
2. Скопируйте TOML-файлы ролей в каталог ролей вашей системы.
3. Направьте все ссылки `<CODEX_HOME>` на корень установки.
4. Подключите skills в формате, который поддерживает ваш runtime.
5. Убедитесь, что окружение действительно предоставляет модели и уровни
   рассуждения из файлов ролей, либо явно задайте соответствия.
6. Запустите проверки ниже.

Перед каждым внешним review или pre-mortem запускайте
`python3 skills/pi-worker/scripts/check_review_usage.py`. На активном host
выбранное расширение `@yoyoyoake/pi-token-plan-monitor@0.2.1` — необязательное
удобство для просмотра usage; оно не заменяет quota script и не выбирает модели.

## Проверка встроенных инструментов

Запускайте из корня репозитория:

```bash
for skill_path in skills/writing-plans/scripts skills/handoff/scripts skills/pi-worker/scripts; do
  PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s "$skill_path" -p 'test_*.py' -v
done
PYTHONDONTWRITEBYTECODE=1 python3 -B tests/test_manifest.py
```

Тесты проверяют контракты пакетов, атомарное обновление review packet,
поведение diff вне Git, quota/balance routing и обработку сбоев Pi runner. Для
проверки в браузере и реального запуска Pi нужны внешние бинарные файлы и
подходящее окружение.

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
