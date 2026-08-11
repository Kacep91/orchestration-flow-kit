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

Стандартный Luna `explorer` используется по умолчанию для широкого repository
search, mapping call paths и ownership, а также сбора evidence. Каждая
нетривиальная repo-dependent задача получает explorer prepass, если exact
evidence ещё не передана. Sol без нового approval сам выбирает bounded questions,
parallel lanes и targeted follow-up waves. Packet содержит exact paths, 1-based
lines, короткие raw excerpts, facts, inferences, unknowns и confidence. Sol
доверяет cited routine facts и не повторяет delegated reads; он перечитывает
только decision-critical, conflicting, uncertain, security-sensitive evidence и
final integrated diff. `deepseek-explorer` не подставляется автоматически и
доступен только как explicit opt-in.

Tracked directory `.codex/` является source material для merge в host
`CODEX_HOME`; он не загружается автоматически из project. Pi загружает trusted
project `.pi/settings.json` с package и flow role overrides. Host auth и
доступность provider остаются внешними. Общие Python tools и schemas остаются
canonical в `skills/` и намеренно не копируются, потому что private host skills
исключены.

## Подробная схема

```mermaid
flowchart TD
    REQUEST["Запрос"] --> KIND{"Lookup или изменение?"}
    KIND -->|Lookup| ATOMIC{"Один exact source?"}
    ATOMIC -->|Да| ANSWER["Ответ без plan"]
    ATOMIC -->|Нет| LOOKUP_EXPLORER["explorer\npaths, lines, excerpts"]
    LOOKUP_EXPLORER --> SYNTH["Sol synthesis\nтолько critical spot-check"]
    SYNTH --> ANSWER
    KIND -->|Изменение или bug| DISCOVERY{"Нетривиальная repo-задача?"}
    DISCOVERY -->|Да: default prepass| CHANGE_EXPLORER["explorer\nbounded evidence packet"]
    CHANGE_EXPLORER --> PLAN[".tasks/<slug>/plan.md\nдопущения, scope, checks"]
    DISCOVERY -->|Нет| PLAN
    PLAN --> RISK{"Выбран strict pre-mortem?"}
    RISK -->|Нет| TASK[".tasks/<slug>/task.json\nidentity, revision, package, checks"]
    RISK -->|Да| PM["strict-premortem chain\nprepared packet, Sol + DeepSeek"]
    PM --> PMV{"PASS / REVISE / BLOCK"}
    PMV -->|REVISE| PLAN
    PMV -->|BLOCK| STOP["Остановить и решить blocker"]
    PMV -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| START["flow_stage start\ncontext + baseline + packet"]
    MODE -->|guarded| GATE["Требуется approval"]
    MODE -->|strict| GATE
    GATE -->|Pending| HOLD["Dispatch не выполняется"]
    GATE -->|APPROVED| START
    HOLD --> GATE

    START --> BATCH["Batch независимых\nread-only calls"]
    BATCH --> WORK["luna-worker\nбез external review"]
    WORK --> RESULT["ofk.worker-result.v2\nactual changed files"]
    RESULT --> CHECK["Объявленные checks\nfocused validation"]
    CHECK --> FINISH["flow_stage finish\ndiff + inventory + validation"]
    FINISH -->|Failure| DEBUG["Systematic debugging\none hypothesis, retry delta"]
    DEBUG --> WORK
    FINISH -->|Pass| INTEGRATE["Integration и browser check\nесли применимо"]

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
    class PLAN,TASK,START,RESULT,FINISH artifact;
    class KIND,ATOMIC,DISCOVERY,RISK,PMV,MODE,GATE,ROUTE,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,BATCH,WORK,CHECK,DEBUG,INTEGRATE,FIX worker;
    class PM,SOL,PAIRED,GROUP review;
    class STOP stop;
```

## Task И Worker

Human plan создаёт один `.tasks/<slug>/task.json` с task ID, revision, goal,
allowlist пакета, checks и необязательным `flow_mode`; без него используется
`fast`. Approved-contract копия и ceremony equality не нужны.

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py start \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --packet .tasks/<slug>/worker.P1.md \
  --telemetry .tasks/<slug>/stage.jsonl
```

Packet фиксирует identity, owner, scope, contracts, steps, evidence и check IDs.
Retry передаёт только delta для того же owner и не содержит worker retry count.

Worker выполняет объявленные checks, затем `flow_stage.py finish` строит точные
diff и NUL inventory и проверяет `ofk.worker-result.v2`. False `passed`,
identity mismatch, path или symlink escape, actual write вне allowlist, foreign-
change violation и неразрешённая destructive/security/data-loss операция
являются hard failure. Остальные reviewer/schema проблемы это structured
warning, `needs_changes` или `incomplete`.

### Ownership И Failure State

Package является единицей ownership и может включать несколько тесно связанных
файлов. Параллельны только packages с непересекающимися write scope и contracts;
у каждого target один writer на wave. Sol отвечает за sequencing, разрешение
конфликтов, integrated-state checks и authoritative failure ledger.

Для воспроизводимого task-owned failure ledger сохраняет package и check,
стабильный fingerprint, текущую hypothesis, evidence и reset reason. Environment,
transport, timeout, unavailable-service и cancellation не увеличивают streak.
Passing check или изменение fingerprint, hypothesis, package или command
сбрасывает его. Первые четыре одинаковых failure остаются у того же owner; пятый
требует material re-plan, если owner явно не отменил предел. Worker никогда не
передаёт authoritative count.

Каждый acceptance criterion связан с declared check ID или deterministic
location в plan, canonical result, diff или review packet. Для этого не создаётся
новая schema или отдельный evidence artifact.

## Stage Context И Batching Tool Calls

Canonical `flow_stage.py start` проверяет один task/package, возвращает один
JSON context bundle с cwd, repository root, branch, HEAD, status, task, package
и полным worker prompt, снимает package baseline, рендерит packet и добавляет
локальную JSONL telemetry для именованного логического этапа. Он переиспользует
`task_contract.py` и `render_worker_packet.py`, но не выводит semantic ownership
и не выполняет произвольные команды.

После одного stage-start bundle объединяются только оставшиеся известные
независимые read-only tool calls. Stage-covered факты не перечитываются, пока
conflict, write или resume не сделают их устаревшими. Зависимые calls, writes и checks остаются
последовательными. `finish` последовательно вызывает существующие
`no_git_diff.py` и `validate_worker_result.py` и возвращает один JSON result
bundle с точным diff, NUL inventory, canonical result и путями telemetry.

```bash
python3 -B skills/writing-plans/scripts/flow_stage.py start \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --packet .tasks/<slug>/worker.P1.md \
  --telemetry .tasks/<slug>/stage.jsonl

python3 -B skills/writing-plans/scripts/flow_stage.py finish \
  --contract .tasks/<slug>/task.json --package-id P1 --stage implement \
  --baseline .tasks/<slug>/baseline.json \
  --diff .tasks/<slug>/current.diff \
  --actual-files0 .tasks/<slug>/actual-files0 \
  --result result.json --telemetry .tasks/<slug>/stage.jsonl \
  --emit .tasks/<slug>/accepted.json
```

## Inventory И Handoff

До реализации снимается baseline. `no_git_diff.py build` публикует точный
unified diff и NUL-delimited actual changed-file inventory. Actual inventory
имеет приоритет: допустимое расхождение claim добавляет warning, но actual list
не подменяется. Путь вне allowlist остаётся hard failure.

Structured updater получает task JSON, emitted worker result и current diff.
Machine sections строятся автоматически, а task-specific contracts, browser
evidence и known gaps вводятся явно. Topology, fences, неизменённые sections и
atomic replacement сохраняются; обычные updates можно подавать через stdin.

После compaction, restart или interrupted continuation нужно перечитать текущие
plan и task/result state, затем сверить status, tracked diff, NUL-delimited
inventory и active package перед любым state-changing action. В обычном
непрерывном flow не добавляются checkpoint, lease или reconciliation service.

## Review Gate

Fast пропускает review. Guarded использует одну Sol lane. Strict использует
только явно выбранные paired lanes. `group --gate` это единственное решение
группы и принимает `--preflight`. Bundled JSON schema является structural
source; validator требует exact lane set и печатает стабильные warnings.

Pi runner выполняет один изолированный transport call. Он публикует native
metadata и принимает raw JSON либо один внешний `json` fence после normalization.
Transport success сам по себе не означает semantic review acceptance.

Review target это current task revision относительно captured baseline. Packet
содержит полный in-scope diff и evidence, объединённые один раз за integration
или remediation wave; уже принятые прежние revisions не входят в target.
Reviewer calls не имеют semantic corrective retry. Один preflight фиксирует
strict route и model identities для всей группы; model probes, automatic external
retries и mid-flight provider switches запрещены. Missing или malformed lane
evidence даёт `incomplete`, а remediation остаётся в main flow.

## Context И Host Boundaries

Stable role policy, tools, schemas и output contracts располагаются перед
dynamic task, diff и evidence. Deterministic ordering позволяет измерять cache,
но cache telemetry остаётся сигналом оптимизации, а не acceptance guarantee.
Независимые Pi calls остаются изолированными; persistent session не становится
source of truth.

`manifest.json` является names-only inventory portable roles и skills. Role
files описывают host integration, поэтому доступность моделей и capabilities
проверяет или адаптирует сам host. Bundled deterministic checks не подтверждают
real Pi invocation или browser scenario, если они не запускались отдельно.

## Provenance Проверки

Каждый check фиксирует точную command, task/revision/package identity, exit
status и deterministic evidence location. После каждого in-scope write
затронутые checks запускаются заново; прежний pass считается stale. Stable role
policy, tools, schemas и output contracts идут перед dynamic task, diff и
evidence для cache-prefix hygiene. Dispatch привязан к одной явной строке:
`Approval: APPROVED` или `Approval: OWNER_OVERRIDE`.

## Явно исключено

В kit не добавляются leases, host-wide locks, deployment recovery,
transactional deployment, reconciliation infrastructure и двусторонняя
передача состояния host.
