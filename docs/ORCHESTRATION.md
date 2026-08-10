# Orchestration Flow

Этот документ дополняет `AGENTS.md`. Поток намеренно мал: один human plan,
один производный task JSON, один bounded worker, canonical result validation и
пропорциональный review.

## Режимы

`fast` используется по умолчанию. Он запускает worker, baseline inventory,
validator результата и объявленные checks. Внешний reviewer не вызывается.

`guarded` требует approval до реализации и один advisory review Sol после
проверок. Finding возвращается как `needs_changes` или warning и не скрывается
от владельца.

`strict` выбирается только по явному запросу пользователя. Он может запускать
paired pre-mortem или review lanes; route и pinned model берутся из group
preflight. Неполные или недоступные внешние evidence дают `incomplete`, а не
`accepted`.

Atomic lookup разрешён только для одного точного факта из одного
authoritative source. Неоднозначность и synthesis используют обычный explorer
flow.

Tracked overlay `.pi/` предоставляет native roles и saved chains. Общие Python
tools и schemas остаются canonical в `skills/`; overlay не добавляет installer,
sync и дублирующее дерево scripts.

## Подробная схема

```mermaid
flowchart TD
    REQUEST["Запрос"] --> KIND{"Lookup или изменение?"}
    KIND -->|Lookup| ANSWER["Ответ без plan"]
    KIND -->|Изменение или bug| PLAN[".tasks/<slug>/plan.md\nдопущения, scope, checks"]
    PLAN --> RISK{"Выбран strict pre-mortem?"}
    RISK -->|Нет| TASK[".tasks/<slug>/task.json\nidentity, revision, package, checks"]
    RISK -->|Да| PM["strict-premortem chain\nprepared packet, Sol + DeepSeek"]
    PM --> PMV{"PASS / REVISE / BLOCK"}
    PMV -->|REVISE| PLAN
    PMV -->|BLOCK| STOP["Остановить и решить blocker"]
    PMV -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| WORK["luna-worker\nбез external review"]
    MODE -->|guarded| GATE["Требуется approval"]
    MODE -->|strict| GATE
    GATE -->|Pending| HOLD["Dispatch не выполняется"]
    GATE -->|APPROVED| WORK
    HOLD --> GATE

    WORK --> RESULT["ofk.worker-result.v2\nactual changed files"]
    WORK --> INVENTORY["Baseline + NUL inventory"]
    RESULT --> CHECK["Объявленные checks\nfocused validation"]
    INVENTORY --> CHECK
    CHECK --> EMIT["validate_worker_result.py\ncanonical --emit"]
    EMIT -->|Failure| DEBUG["Systematic debugging\none hypothesis, retry delta"]
    DEBUG --> WORK
    EMIT -->|Pass| INTEGRATE["Integration и browser check\nесли применимо"]

    INTEGRATE --> ROUTE{"Review route"}
    ROUTE -->|fast| DONE["Готово"]
    ROUTE -->|guarded| SOL["guarded-code-review\none advisory Sol lane"]
    ROUTE -->|strict| PAIRED["strict-code-review\npaired Sol + DeepSeek lanes"]
    SOL --> GROUP["validate_review_lane_result.py\ngroup decision"]
    PAIRED --> GROUP
    GROUP -->|accepted| DONE
    GROUP -->|needs_changes| DISPOSITION{"Исправление входит в approved scope?"}
    DISPOSITION -->|Да| FIX["Remediation wave\ntargeted checks"]
    DISPOSITION -->|Нет / owner override| DONE
    GROUP -->|incomplete| STRICTGATE{"Явный strict --gate?"}
    STRICTGATE -->|Да| STOP
    STRICTGATE -->|Нет: advisory warning| DONE
    FIX --> INTEGRATE

    classDef artifact fill:#e8eef7,stroke:#41658a,color:#16202a;
    classDef control fill:#f4ead7,stroke:#9b6b22,color:#16202a;
    classDef worker fill:#e4f1e8,stroke:#39734a,color:#16202a;
    classDef review fill:#f4e5e5,stroke:#914348,color:#16202a;
    classDef stop fill:#f7dddd,stroke:#a13e3e,color:#16202a;
    class PLAN,TASK,RESULT,INVENTORY,EMIT artifact;
    class KIND,RISK,PMV,MODE,GATE,ROUTE,DISPOSITION,STRICTGATE control;
    class WORK,CHECK,DEBUG,INTEGRATE,FIX worker;
    class PM,SOL,PAIRED,GROUP review;
    class STOP stop;
```

## Task И Worker

Human plan создаёт один `.tasks/<slug>/task.json` с task ID, revision, goal,
allowlist пакета, checks и необязательным `flow_mode`; без него используется
`fast`. Approved-contract копия и ceremony equality не нужны.

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md
```

Packet фиксирует identity, owner, scope, contracts, steps, evidence и check IDs.
Retry передаёт только delta для того же owner и не содержит worker retry count.

Worker возвращает `ofk.worker-result.v2`. `validate_worker_result.py` проверяет
identity, checks и actual paths, а `--emit` публикует canonical result. False
`passed`, identity mismatch, path или symlink escape, actual write вне
allowlist, foreign-change violation и неразрешённая destructive/security/data-
loss операция являются hard failure. Остальные reviewer/schema проблемы это
structured warning, `needs_changes` или `incomplete`.

## Inventory И Handoff

До реализации снимается baseline. `no_git_diff.py build` публикует точный
unified diff и NUL-delimited actual changed-file inventory. Actual inventory
имеет приоритет: допустимое расхождение claim добавляет warning, но actual list
не подменяется. Путь вне allowlist остаётся hard failure.

Structured updater получает task JSON, emitted worker result и current diff.
Machine sections строятся автоматически, а task-specific contracts, browser
evidence и known gaps вводятся явно. Topology, fences, неизменённые sections и
atomic replacement сохраняются; обычные updates можно подавать через stdin.

## Review Gate

Fast пропускает review. Guarded использует одну Sol lane. Strict использует
только явно выбранные paired lanes. `group --gate` это единственное решение
группы и принимает `--preflight`. Bundled JSON schema является structural
source; validator требует exact lane set и печатает стабильные warnings.

Pi runner выполняет один изолированный transport call. Он публикует native
metadata и принимает raw JSON либо один внешний `json` fence после normalization.
Transport success сам по себе не означает semantic review acceptance.

## Явно исключено

В kit не добавляются leases, host-wide locks, deployment recovery,
transactional deployment, reconciliation infrastructure, installer и
двусторонняя синхронизация host.
