<div align="center">

# Portable Orchestration Flow Kit

**Небольшой reference kit для ограниченной разработки с доказательствами.**

[English](README.md)

</div>

Репозиторий описывает поток worker, проверок, handoff и review. Это не hosted
service и не runtime для deployment.

## Топология конфигурации

| Слой | Tracked source | Runtime behavior |
| --- | --- | --- |
| Codex | `.codex/config.toml`, `.codex/AGENTS.md`, `.codex/agents/*.toml` | Файлы объединяются с host `CODEX_HOME`; из project они автоматически не загружаются. |
| Pi | `.pi/settings.json`, `.pi/agents/`, `.pi/chains/`, `.pi/skills/` | Trusted Pi project загружает эти локальные файлы. |
| Общий | `skills/` | Canonical scripts, schemas, validators и portable skill guidance для обеих integrations. |

Tracked configs содержат только model routing и flow policy. В `.pi/skills/`
лежат тонкие native guidance overlays, но общие scripts, schemas и validators
не дублируются. Authentication, provider credentials, MCP endpoints, plugin
state, sessions, memories, абсолютные host paths и private host skills остаются
на host. Подробнее:
[Codex integration](.codex/README.md) и [Pi integration](.pi/README.md).

## Поток

1. Написать краткий human plan и вывести из него один `.tasks/<slug>/task.json`.
2. Выбрать `flow_mode`: по умолчанию `fast`, `guarded` для approval и одного
   advisory review Sol, либо `strict` только по явному запросу.
3. Выполнить одну команду `flow_stage.py start`: проверить task/package, снять
   context и baseline, отрендерить worker packet и вернуть один JSON bundle.
4. После этого bundle объединить оставшиеся известные независимые read-only
   tool calls. Зависимые calls, writes и checks выполнять последовательно.
5. Выполнить worker и объявленные checks, затем запустить `flow_stage.py finish`:
   он строит точные diff и inventory и проверяет `ofk.worker-result.v2`.
6. NUL-delimited actual inventory имеет приоритет над допустимым расхождением
   claimed files и добавляет warning. Actual write вне allowlist это hard failure.
7. Для guarded или strict собрать один structured reviewer packet и выполнить
   group gate. Результат: `accepted`, `needs_changes` или `incomplete`.

```mermaid
flowchart TD
    REQUEST["Запрос"] --> KIND{"Lookup или изменение?"}
    KIND -->|Lookup| ATOMIC{"Один exact source?"}
    ATOMIC -->|Да| ANSWER["Ответ без изменений"]
    ATOMIC -->|Нет| LOOKUP_EXPLORER["explorer\nbounded evidence"]
    LOOKUP_EXPLORER --> SYNTH["Sol synthesis\nтолько critical spot-check"]
    SYNTH --> ANSWER
    KIND -->|Изменение| DISCOVERY{"Нетривиальная repo-задача?"}
    DISCOVERY -->|Да: default prepass| CHANGE_EXPLORER["explorer\npaths + lines + excerpts"]
    CHANGE_EXPLORER --> PLAN["Human plan\n.tasks/<slug>/plan.md"]
    DISCOVERY -->|Нет| PLAN
    PLAN --> PRECHECK{"Явный strict\npre-mortem?"}
    PRECHECK -->|Нет| TASK["Один task JSON\n.tasks/<slug>/task.json"]
    PRECHECK -->|Да| PREMORTEM["strict-premortem chain\nSol + DeepSeek"]
    PREMORTEM --> PREVERDICT{"Вердикт pre-mortem"}
    PREVERDICT -->|BLOCK| STOP["Остановить с blocker"]
    PREVERDICT -->|REVISE| PLAN
    PREVERDICT -->|PASS| TASK

    TASK --> MODE{"flow_mode"}
    MODE -->|fast| START["flow_stage start\ncontext + baseline + packet"]
    MODE -->|guarded| APPROVAL["Approval gate"]
    MODE -->|strict| APPROVAL
    APPROVAL -->|Pending| WAIT["Ждать явного approval"]
    APPROVAL -->|APPROVED| START
    WAIT --> APPROVAL

    START --> BATCH["Batch независимых\nread-only calls"]
    BATCH --> DISPATCH["Dispatch luna-worker"]
    DISPATCH --> WORKER["Bounded package\nтолько allowlist"]
    WORKER --> RESULT["worker result\nofk.worker-result.v2"]
    RESULT --> CHECKS["Объявленные checks"]
    CHECKS --> FINISH["flow_stage finish\ndiff + inventory + validation"]
    FINISH -->|Fail| DEBUG["Одна hypothesis\nsame-owner retry delta"]
    DEBUG --> WORKER
    FINISH -->|Pass| INTEGRATE["Integration"]

    INTEGRATE --> REVIEW{"Review по flow mode"}
    REVIEW -->|fast: none| DONE["Готово"]
    REVIEW -->|guarded: одна Sol| GUARDED["guarded-code-review chain"]
    REVIEW -->|strict: paired| STRICT["strict-code-review chain\nSol + DeepSeek"]
    GUARDED --> GROUP["Group validator"]
    STRICT --> GROUP
    GROUP -->|accepted| DONE
    GROUP -->|needs_changes| DISPOSITION{"Исправление входит в approved scope?"}
    DISPOSITION -->|Да| REMEDIATE["Исправить и проверить снова"]
    DISPOSITION -->|Нет / owner override| DONE
    GROUP -->|incomplete| STRICTGATE{"Явный strict --gate?"}
    STRICTGATE -->|Да| STOP
    STRICTGATE -->|Нет: advisory warning| DONE
    REMEDIATE --> INTEGRATE

    classDef artifact fill:#e8eef7,stroke:#41658a,color:#16202a;
    classDef control fill:#f4ead7,stroke:#9b6b22,color:#16202a;
    classDef worker fill:#e4f1e8,stroke:#39734a,color:#16202a;
    classDef review fill:#f4e5e5,stroke:#914348,color:#16202a;
    classDef stop fill:#f7dddd,stroke:#a13e3e,color:#16202a;
    class PLAN,TASK,START,RESULT,FINISH artifact;
    class KIND,ATOMIC,DISCOVERY,PRECHECK,PREVERDICT,MODE,APPROVAL,REVIEW,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,BATCH,DISPATCH,WORKER,CHECKS,INTEGRATE,DEBUG,REMEDIATE worker;
    class PREMORTEM,GUARDED,STRICT,GROUP review;
    class STOP stop;
```

Fast не запускает внешний review. Strict сохраняет paired или pre-mortem lanes,
но только после явного выбора. Проблемы reviewer и schema остаются честными
warning или incomplete evidence и не превращаются в поддельный pass.

## Операционные гарантии

- Один stage-start bundle возвращает детерминированные task, package, baseline,
  packet context, cwd, repository root, branch, HEAD и status. Эти факты не
  перечитываются, пока write, conflict или resume не сделают их устаревшими.
  Batch разрешён только для оставшихся известных независимых read-only calls;
  зависимые calls, writes и checks остаются последовательными.
- Один exact source читается напрямую. Более широкий repository search и сбор
  evidence выполняет стандартный Luna `explorer`; каждая нетривиальная
  repo-dependent задача по умолчанию получает prepass. Sol без нового approval
  сам делит независимые questions и follow-up waves, доверяет cited routine
  facts, не повторяет чтение и проверяет только critical, conflicting, uncertain,
  security-sensitive evidence и final diff. `deepseek-explorer` только explicit
  opt-in.
- Один package может владеть несколькими тесно связанными файлами. Параллельны
  только packages с непересекающимися write scope и contracts; у каждого target
  один writer на wave. Sol управляет порядком, конфликтами и интеграцией.
- Каждый acceptance criterion связан с declared check ID или deterministic
  evidence location. Worker checks дают ранний feedback, а main flow проверяет
  integrated state.
- Failure streak принадлежит Sol. Task-owned failure сохраняет стабильные
  fingerprint, hypothesis, evidence и reset reason; environment и transport
  failures не увеличивают streak. Пятый одинаковый failure требует material
  re-plan, если owner явно не отменил этот предел.
- После compaction, restart или interruption перед следующей записью сверяются
  plan, task/result state, current diff, NUL-delimited inventory и active
  package. Это resume check, а не normal-path reconciliation infrastructure.
- Review packet использует current task revision относительно captured baseline,
  полный in-scope diff и evidence, объединённые один раз за integration или
  remediation wave. Reviewer не делает semantic retries.
- Strict external lanes используют один выбранный preflight pinned route без
  model probes и переключения provider в процессе. Недостающая evidence даёт
  `incomplete`.

## Дисциплина Проверки

Каждый check фиксирует точную command, task/revision/package identity, exit
status и evidence location. После in-scope write затронутые checks запускаются
заново: старый pass нельзя использовать как доказательство. Stable policy,
tools, schemas и output contracts идут перед dynamic task, diff и evidence для
cache-prefix hygiene. Dispatch привязан к одной строке: `Approval: APPROVED` или
`Approval: OWNER_OVERRIDE`.

## Команды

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

`render_worker_packet.py`, `no_git_diff.py` и `validate_worker_result.py`
остаются canonical lower-level primitives внутри stage facade; normal flow не
вызывает их отдельно.

`skills/handoff/scripts/no_git_diff.py` снимает baseline и публикует точный diff
вместе с canonical changed-file inventory. Pi runner принимает raw JSON или
один внешний `json` fence и отдельно публикует transport metadata. Схема review
находится в `skills/code-reviewer/references/review-lane-result.v1.schema.json`;
validator принимает результат quota через `--preflight`.

## Проверки

Все объявленные проверки запускаются из корня репозитория командами из
`task.json`. Полный набор включает unittest discovery для writing-plans,
handoff, code-reviewer, pi-worker, `tests/` и `tests/test_manifest.py`.

В kit намеренно нет lease service, deployment recovery и двусторонней передачи
состояния host.

`manifest.json` является единственным names-only inventory portable roles и
skills. Role files описывают host integration; host должен предоставлять или
адаптировать указанные модели и capabilities. Bundled checks покрывают
deterministic scripts и policy structure. Browser validation и реальный вызов
Pi-модели требуют подходящего host environment и этими checks не подтверждаются.

Подробности: [orchestration](docs/ORCHESTRATION.md),
[code review](docs/CODE_REVIEW.md) и [English README](README.md).
