# Orchestration Flow

[English version](ORCHESTRATION.en.md) · [Русский README](../README.ru.md) ·
Русская документация

Этот документ подробно раскрывает контракт, который README показывает в сжатом
виде: планирование, ограниченные пакеты, передача работы, проверки, failure
ledger и review. Процесс рассчитан на AI-разработку, где основной поток всегда
сохраняет ответственность за порядок действий и интеграцию результата.

## 1. Схема процесса

```mermaid
flowchart LR
    U["Запрос"] --> C{"Что нужно сделать?"}
    C -->|"Только ответ или lookup"| R["Ответ без изменения"]
    C -->|"Изменение или bug"| P[".tasks/<slug>/plan.md"]

    P --> Q{"Задача крупная или рискованная?"}
    Q -->|"Да"| PM["Paired pre-mortem\nSol High + DeepSeek V4 Pro Max"]
    PM --> USAGE["check_review_usage.py\nперед DeepSeek"]
    USAGE -->|"no_route / incomplete"| INCOMPLETE["Incomplete: не PASS"]
    USAGE -->|"route confirmed"| COUNT{"Три pre-mortem явно запрошены?"}
    COUNT -->|"Нет: один раунд"| V{"Paired verdict"}
    COUNT -->|"Да: ровно 3"| THREE["Раунды 1–3\nSol меняет risk dispositions"]
    THREE --> V
    INCOMPLETE --> STOP
    V -->|"BLOCK"| STOP["Стоп: нужен новый вход"]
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
    W --> X["Изменение только в allowlist пакета"]
    X --> T["Focused checks"]
    T --> E{"Проверка прошла?"}
    E -->|"Нет: причина не доказана"| D["systematic-debugging\nодна hypothesis"]
    D --> F{"Тот же task-owned fingerprint?"}
    F -->|"Попытки 1–4"| X
    F -->|"Попытка 5"| RP["Sol: material re-plan"]
    RP -->|"Новый план"| FINAL
    RP -->|"Плана нет"| STOP
    F -->|"Другой или внешний"| L["Ledger: reset / non-counting"]
    L --> X

    E -->|"Да"| I["Integration"]
    I --> B["Browser validation, если нужен UI"]
    B --> H["update_review_packet.py"]
    H --> M{"Режим review"}
    M -->|"Mechanical"| DONE["Готово"]
    M -->|"Weak/Simple / Medium/Ordinary / Strong"| CR["Read-only reviewer"]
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
    class C,Q,V,E,F,M,SCOPE,APPROVAL,USAGE,COUNT,SNAP,W control;
    class PAR,OWN,X,T,I,B worker;
    class PM,RP,RP0,CR review;
    class FINAL,PENDING,SUMMARY,K,H,L artifact;
    class STOP,INCOMPLETE stop;
```

## 2. Sol, Luna и роли

### Sol

Sol — главный оркестратор host-сессии. Он:

- задаёт порядок действий и границы пакетов;
- ведёт журналы выполнения и проверок (execution и validation ledger);
- интегрирует изменения в основном потоке;
- выбирает режим review после интеграции;
- пересматривает план после пятой подряд одинаковой task-owned ошибки.

Отдельной роли `Sol` в `agents/*.toml` нет: модель и параметры главной сессии
задаёт host-окружение, а TOML-файлы описывают только подключаемые роли.

### Роли из portable kit

Имена и категории ролей поддерживаются только в [`manifest.json`](../manifest.json).
Соответствующие TOML-файлы являются источником сведений о модели, reasoning и
назначении; этот документ описывает границы ответственности, не копируя
канонический inventory.

Политика режимов едина для всего процесса:

- `Sol / high` — оркестрация сложных или рискованных задач: планирование,
  paired pre-mortem, порядок работ и решения о review;
- `Luna / max` — оркестрация или реализация обычной ограниченной работы,
  требующей более глубокого рассуждения;
- `Luna / xhigh` — простые, механические и низкорисковые изменения.

Luna отвечает за ограниченное исполнение, Sol — за оркестрацию, paired
pre-mortem и review. В каждом pre-mortem Sol High получает один полный
read-only отчёт DeepSeek V4 Pro Max через Pi. Перед каждым внешним dispatch
запускается `python3 skills/pi-worker/scripts/check_review_usage.py`: результат
`opencode-go` выбирает `opencode-go/deepseek-v4-pro`, а `deepseek` —
`deepseek/deepseek-v4-pro` после подтверждения положительного balance.
`none` или неполный внешний отчёт означает incomplete pre-mortem, который нельзя
считать `PASS`; model probe, automatic retry и mid-flight switch запрещены.

### Контракт pre-mortem

- По умолчанию выполняется один paired round: Sol High + DeepSeek V4 Pro Max.
- Только явная просьба пользователя о трёх pre-mortems запускает ровно три
  последовательных paired rounds; Sol пересматривает и фиксирует risk
  dispositions между раундами.
- Любой `BLOCK` останавливает работу немедленно. Иначе gate для подготовки
  финального плана — последний пересмотренный раунд; superseded verdicts
  остаются только историей.
- `PASS` разрешает только подготовку финального плана. После него всё ещё
  необходимы approval summary и явное `Approval: APPROVED`.

Каждая lane получает один подготовленный authoritative packet с design,
scope и non-scope, владельцами пакетов, выбранными доказательствами, рисками,
checks, acceptance criteria, контрактами и нерешённым фактом, если он есть.
Каждая lane возвращает один JSON-объект `ofk.review-lane-result.v1`;
[канонические schema](../skills/code-reviewer/references/review-lane-result.v1.schema.json)
и [group validator](../skills/code-reviewer/scripts/validate_review_lane_result.py)
детерминированно проверяют структуру и полноту, но не доказывают механически
истинность рассуждений lane.

## 3. Как движется контекст

Полная история чата не передаётся каждому участнику. Вместо неё контекст
движется через короткие артефакты с явными границами:

1. **План.** `.tasks/<slug>/plan.md` содержит допущения, критерии успеха, scope
   и non-scope, пакеты, проверки, состояние/доказательство approval и журналы
   выполнения и валидации. Финальный план начинается со статуса
   `Approval: PENDING`; его точная нормализованная revision task contract —
   единица approval.
2. **Worker packet.** `render_worker_packet.py` берёт один пакет из плана и
   передаёт исполнителю только цель, allowlist, контракты, доказательства,
   шаги и команды проверки после того, как основной поток проверил одно
   approval. Перед каждым render текущий contract сравнивается с
   `.tasks/<slug>/approved-contract.json`; несовпадение нормализованных
   документов останавливает dispatch. Initial command:

   ```bash
   python3 -B skills/writing-plans/scripts/render_worker_packet.py \
     --mode initial --contract <contract.json> \
     --approved-contract <approved-contract.json> --package-id <id> \
     --output <worker-packet.md>
   ```

   Retry использует тот же contract и snapshot, retry delta и authoritative
   initial packet:

   ```bash
   python3 -B skills/writing-plans/scripts/render_worker_packet.py \
     --mode retry --contract <contract.json> \
     --approved-contract <approved-contract.json> --package-id <id> \
     --retry-input <retry.json> --initial-package <worker-packet.md> \
     --output <retry-packet.md>
   ```

   Полный план и соседние волны в пакет не попадают.
3. **Worker result и handoff.** Исполнитель возвращает ровно Output Contract
   выбранного packet с `ofk.worker-result.v1`. Оркестратор выбирает ожидаемый
   пакет, а
   `validate_worker_result.py --contract <path> --result <path> --package-id <id>`
   отклоняет несовпадающие identity, точные allowlist paths, check IDs, status
   или failure state до интеграции. Handoff остаётся отдельной review-packet
   проекцией и не переопределяет versioned schemas.
4. **Контекст сбоя.** Для повторяющегося сбоя хранятся нормализованные
   `fingerprint`, `hypothesis`, `consecutive count` и `reset reason`.
   Повторная попытка получает только delta; исходный пакет остаётся основным
   источником.
5. **Review packet.** После интеграции основной поток создаёт один
   `reviewer.task.md` с точной целью, полным diff, контрактами и журналом
   проверок. После исправлений обновляется тот же пакет.

Пакет — единица распределения, а не отдельный файл: его allowlist может
охватывать несколько тесно связанных файлов. Параллельные пакеты допускаются
только при непересекающихся write scope и контрактах; одновременно работающие
пакеты не меняют один target-файл.

Так исполнитель отвечает только за свой пакет, reviewer получает ровно нужный
контекст, а главный поток сохраняет за собой порядок работ и интеграционные
решения.

### Approval и revision contract

Approval summary содержит краткие разделы `Included` и `Deferred`: до dispatch
они показывают одобренные objective, allowlist и checks, а также намеренно
отложенную работу. Одно approval покрывает каждый неизменённый package, wave, declared check,
same-owner retry, integration check и выбранный review mode в точной
нормализованной revision task contract. Package-specific approval не запрашивается.
Изменение любого поля task contract материально: goal, assumptions, acceptance
criteria, non-scope, topology или порядок пакетов, owner, objective, scope,
contracts, steps, evidence или validation commands. Оно увеличивает `revision`,
возвращает план к `Approval: PENDING` и требует нового approval до замены
approved snapshot. Результаты execution/validation ledger, failure counts,
review evidence и status-only updates нематериальны и approval не сбрасывают.

### Доказательства критериев и resume reconciliation

Каждый acceptance criterion в плане или packet связывается с существующим
declared check ID либо детерминированным местом доказательства: разделом плана,
строкой ledger, captured diff или разделом review packet. Используйте текущие
contract и артефакты; не меняйте `ofk.task-contract.v1` только ради evidence
metadata.

Только после compaction, restart или interrupted continuation, до следующего
state-changing действия, перечитайте текущий plan и execution/validation ledgers.
Сравните current и approved contracts и сверьте status, tracked diff,
NUL-delimited untracked inventory и package state. При обычной непрерванной
работе дополнительный checkpoint или lifecycle artifact не нужен.

### Review target и доказательства packet

Для каждой задачи выбирается ровно один взаимоисключающий режим review:
Mechanical, Weak/Simple, Medium/Ordinary или Strong. Review target строится по
current approved revision относительно captured baseline; изменения, уже
принятые в предыдущей revision, исключаются. Implementation, validation,
integration и browser evidence объединяются, после чего детерминированный review
packet обновляется один раз за integration wave или remediation wave, а не после
каждого evidence file. Host-only `critic-plan` и `council-plan` остаются
отдельными explicit opt-in contracts, а не частью canonical manifest flow.
Внешние review lanes не имеют semantic corrective retry; remediation остаётся
в основном потоке.

## 4. Agent Work Window

После успешного dispatch каждый активный subagent получает 10 минут без
перерыва. Sol ждёт completion или attention и не отправляет follow-up, раннее
требование handoff, interrupt, close или replacement только потому, что wait
завершился timeout. Раннее прерывание допустимо только при отмене,
перенаправлении или material scope change от пользователя; явном состоянии
attention, approval, input или blocker у agent/tool; либо реальном более раннем
deadline, указанном в начальном packet. Один timeout ожидания не означает stuck.

В 10 минут Sol может продолжать ждать или отправить один non-interrupting
status/blocker question, но не должен говорить «заверши сейчас» вне этих
исключений. Десять минут — самая ранняя обычная проверка, а не автоматическая
остановка. Multi-agent runtime использует один grouped wait до `600000` ms;
runtime с лимитом 120 секунд делает пять последовательных waits с cursor и
удалением завершённых targets и не отправляет сообщения между вызовами. Для
этой политики не добавляются scheduler, watchdog, heartbeat или timing ledger.

## 5. Cache hit и порядок контекста

Кэш срабатывает, когда неизменная часть запроса стоит в начале контекста.
Поэтому сначала идут роль и правила, инструменты, схемы и контракт результата,
а задача, diff и доказательства — после них.

Правила:

- порядок файлов и секций детерминирован;
- в кэшируемом префиксе нет временных меток, UUID и случайных путей;
- постоянная сессия используется только для последовательной работы одного
  владельца;
- независимые A/B-запуски Pi остаются `--no-session --no-context-files`:
  изоляция важнее гипотетического попадания в кэш;
- решения об оптимизации принимаются по фактическим `cache_read_tokens`,
  `cache_write_1h_tokens`, `cost_micro_cents` и метрикам качества.

Оптимизируется только стабильный полезный префикс. Локальный A/B-результат
намеренно ограничен: retry delta в той же сессии повысила наблюдаемый cache
ratio на 1,78 п. п. и снизила uncached input на 29,4%; свежие initial agents
не доказали общего межсессионного улучшения cache. Кэш нужно считать по
телеметрии, а не обещать заранее.

## 6. Скрипты

| Скрипт | Назначение |
| --- | --- |
| `skills/writing-plans/scripts/render_worker_packet.py` | Рендерит один пакет только при совпадении нормализованных current и approved contracts; initial и retry используют versioned worker-result protocol, а retry оформляется короткой delta. |
| `skills/handoff/scripts/update_review_packet.py` | Создаёт и атомарно обновляет один review packet без отдельного вызова модели. |
| `skills/handoff/scripts/no_git_diff.py` | Строит точный unified diff для явно объявленного UTF-8 набора файлов вне Git worktree. |
| `skills/pi-worker/scripts/run_pi_worker.py` | Запускает изолированный Pi с явными model/thinking/tools allowlist, атомарно принимает успешный результат и пишет метаданные запуска. |
| `test_*.py` рядом со скриптами | Проверяют контракты рендера пакетов, обновления review packet, diff вне Git и Pi runner. |

## 7. Skills

Имена и категории skills поддерживаются только в [`manifest.json`](../manifest.json).
Каждый `skills/<name>/SKILL.md` является источником его контракта и поведения.
Встроенные skills покрывают планирование и worker results, детерминированные
handoff и diff, изолированное выполнение моделей, browser checks, debugging на
основе доказательств и review; дополнительные skills дают необязательные
рекомендации и не входят в основной flow.

Документация и worker-роли по умолчанию не получают отдельный skill: их
поведение задают TOML-инструкции роли и этот контракт. Машинозависимые
интеграции намеренно не входят в переносимый набор; нужные локальные
инструменты подключаются в runtime хоста.

## 8. Минимальный жизненный цикл

1. Read-only запрос завершается без плана. Изменение, правка тестов или
   конфигурации либо расследование ошибки начинается с
   `.tasks/<slug>/plan.md`.
2. Для крупной или рискованной задачи перед финальным планом проходит paired
   pre-mortem: один раунд по умолчанию или ровно три, если пользователь явно
   попросил три. `BLOCK` останавливает работу, а `no_route` или неполный
   внешний отчёт не может стать `PASS`; иначе последний пересмотренный раунд
   определяет gate для подготовки финального плана.
3. После финального плана основной поток записывает `Approval: PENDING`, затем
   отправляет пользователю краткое approval summary с проверенными
   доказательствами, одобряемым scope, следующим путём проверки и краткими
   разделами `Included` и `Deferred`, после чего останавливается.
   Одно approval связывает точную нормализованную revision task contract; только
   явное пользовательское `Approval: APPROVED` разрешает рендер пакета, dispatch
   worker, тесты с изменением состояния и правки. Каждый неизменённый пакет,
   wave, check, retry, integration и выбранный режим review наследует его;
   package-specific approval не запрашивается.
4. Один Luna ведёт цельный пакет от bounded discovery до реализации, точечных
   проверок и своего цикла исправлений. Независимые пакеты могут идти параллельно
   при непересекающихся write scope и контрактах; одновременно работающие
   пакеты не меняют один target-файл, а Sol разрешает интеграцию.
5. Agent Work Window начинается после успешного dispatch: до обычной проверки
   выдерживается десять минут без перерыва, с указанными исключениями. Timeout
   не означает stuck worker; после десяти минут Sol может продолжать ждать или
   отправить один non-interrupting status/blocker question.
6. После изменения запускаются точечные проверки, поддерживаемые репозиторием.
   Если причина сбоя не доказана, включаются systematic debugging и failure
   ledger.
7. После интеграции и проверки в браузере выбирается ровно один
   взаимоисключающий режим review: Mechanical, Weak/Simple, Medium/Ordinary или
   Strong.
8. Нерешённый `BLOCKER`/`HIGH` или прямой запрос пользователя разрешает
   повторный проход: обновляется тот же пакет, затем выполняется точечная
   проверка. Material change любого поля task contract увеличивает `revision`,
   сбрасывает approval и требует нового summary и явного approval; результаты
   execution/validation ledger, failure counts, review evidence и status-only
   updates нематериальны и approval не сбрасывают.

## 9. Состав portable kit

В репозиторий входят:

- `README.md` и `README.ru.md` — точки входа на английском и русском;
- `manifest.json` — names-only inventory и источник текущих категорий и количеств;
- `docs/ORCHESTRATION.md` и `docs/ORCHESTRATION.en.md` — подробное описание
  этого процесса на русском и английском;
- `docs/CODE_REVIEW.md` и `docs/CODE_REVIEW.en.md` — процесс code review и
  контракт review packet на русском и английском;
- `agents/*.toml` — конфигурации ролей и уровней рассуждения;
- `skills/*/SKILL.md` и нужные `references/`, `scripts/`, `agents/openai.yaml`;
- тесты и исполняемые файлы, необходимые для проверки инструментов.
