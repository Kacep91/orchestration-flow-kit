<div align="center">

# Portable Orchestration Flow Kit

**Небольшой reference kit для ограниченной разработки с доказательствами.**

[English](README.md)

</div>

Репозиторий описывает поток worker, проверок, handoff и review. Это не installer,
сервис и не runtime для deployment.

Tracked overlay `.pi/` использует native Pi roles и saved chains. Общие Python
tools и schemas остаются canonical в `skills/` и не дублируются в overlay.

## Поток

1. Написать краткий human plan и вывести из него один `.tasks/<slug>/task.json`.
2. Выбрать `flow_mode`: по умолчанию `fast`, `guarded` для approval и одного
   advisory review Sol, либо `strict` только по явному запросу.
3. Отрендерить один worker package непосредственно из task JSON.
4. Снять baseline, выполнить worker и объявленные checks, затем проверить
   `ofk.worker-result.v2` с canonical `--emit`.
5. NUL-delimited actual inventory имеет приоритет над допустимым расхождением
   claimed files и добавляет warning. Actual write вне allowlist это hard failure.
6. Для guarded или strict собрать один structured reviewer packet и выполнить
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
    MODE -->|fast| DISPATCH["Dispatch luna-worker"]
    MODE -->|guarded| APPROVAL["Approval gate"]
    MODE -->|strict| APPROVAL
    APPROVAL -->|Pending| WAIT["Ждать явного approval"]
    APPROVAL -->|APPROVED| DISPATCH
    WAIT --> APPROVAL

    DISPATCH --> WORKER["Bounded package\nтолько allowlist"]
    WORKER --> RESULT["worker result\nofk.worker-result.v2"]
    WORKER --> INVENTORY["Actual inventory\nNUL-delimited files"]
    RESULT --> CHECKS["Объявленные checks"]
    INVENTORY --> CHECKS
    CHECKS --> VALIDATE["Canonical result validation\n--emit"]
    VALIDATE -->|Fail| DEBUG["Одна hypothesis\nsame-owner retry delta"]
    DEBUG --> WORKER
    VALIDATE -->|Pass| INTEGRATE["Integration"]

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
    class PLAN,TASK,RESULT,INVENTORY,VALIDATE artifact;
    class KIND,ATOMIC,DISCOVERY,PRECHECK,PREVERDICT,MODE,APPROVAL,REVIEW,DISPOSITION,STRICTGATE control;
    class LOOKUP_EXPLORER,CHANGE_EXPLORER,DISPATCH,WORKER,CHECKS,INTEGRATE,DEBUG,REMEDIATE worker;
    class PREMORTEM,GUARDED,STRICT,GROUP review;
    class STOP stop;
```

Fast не запускает внешний review. Strict сохраняет paired или pre-mortem lanes,
но только после явного выбора. Проблемы reviewer и schema остаются честными
warning или incomplete evidence и не превращаются в поддельный pass.

## Операционные гарантии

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

## Команды

```bash
python3 -B skills/writing-plans/scripts/render_worker_packet.py \
  --mode initial --contract .tasks/<slug>/task.json --package-id P1 \
  --output .tasks/<slug>/worker.P1.md

python3 -B skills/writing-plans/scripts/validate_worker_result.py \
  --contract .tasks/<slug>/task.json --result result.json --package-id P1 \
  --actual-changed-files0 .tasks/<slug>/actual-files0 \
  --emit .tasks/<slug>/accepted.json
```

`skills/handoff/scripts/no_git_diff.py` снимает baseline и публикует точный diff
вместе с canonical changed-file inventory. Pi runner принимает raw JSON или
один внешний `json` fence и отдельно публикует transport metadata. Схема review
находится в `skills/code-reviewer/references/review-lane-result.v1.schema.json`;
validator принимает результат quota через `--preflight`.

## Проверки

Все объявленные проверки запускаются из корня репозитория командами из
`task.json`. Полный набор включает unittest discovery для writing-plans,
handoff, code-reviewer, pi-worker, `tests/` и `tests/test_manifest.py`.

В kit намеренно нет lease service, deployment recovery, installer и двусторонней
синхронизации host.

`manifest.json` является единственным names-only inventory portable roles и
skills. Role files описывают host integration; host должен предоставлять или
адаптировать указанные модели и capabilities. Bundled checks покрывают
deterministic scripts и policy structure. Browser validation и реальный вызов
Pi-модели требуют подходящего host environment и этими checks не подтверждаются.

Подробности: [orchestration](docs/ORCHESTRATION.md),
[code review](docs/CODE_REVIEW.md) и [English README](README.md).
