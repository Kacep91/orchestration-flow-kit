# Аудит текущего Codex flow и reviewer-контрактов

Дата проверки: **09.08.2026**. Это current-state audit portable repository и
его host overlay: он фиксирует состояние, решения и границы, но не меняет
runtime, не переносит исторические `.tasks` и не создаёт commit.

## Короткий вывод

Канонический flow теперь читается последовательно: read-only lookup без
изменений; для изменения — plan; для крупной или рискованной задачи — paired
pre-mortem; затем `Approval: PENDING`, краткое summary с `Included` и
`Deferred`, явное `Approval: APPROVED`, сравнение текущего и approved
`ofk.task-contract.v1`, один bounded worker packet, focused checks, integration,
browser validation при необходимости и ровно один review mode.

| Область | Состояние | Решение | Доказательство |
| --- | --- | --- | --- |
| Plan и Approval | реализовано | Approval относится к точной normalized revision; package-specific approval не нужен. | `AGENTS.md`, `skills/writing-plans/SKILL.md`, `CHK-P3-03` |
| Contract/result | реализовано | `ofk.task-contract.v1` и `ofk.worker-result.v1` проверяются до dispatch и integration; approved snapshot остаётся границей. | `skills/writing-plans/SKILL.md`, `CHK-P3-04` |
| Review routing | реализовано | Для задачи выбирается ровно один взаимоисключающий режим: Mechanical, Weak/Simple, Medium/Ordinary или Strong. | `AGENTS.md`, `README.md`, `README.ru.md`, `CHK-P3-02` |
| Pi и retry | реализовано | Внешняя Pi-линия использует один подтверждённый route, без model probe, provider switch и semantic corrective retry; same-owner retry delta остаётся только для task-owned failure. | `AGENTS.md`, `docs/ORCHESTRATION.md`, `CHK-P3-02` |
| Evidence и resume | реализовано | Каждый acceptance criterion имеет check ID или deterministic evidence location; после compaction, restart или interrupted continuation выполняется resume reconciliation. | `skills/writing-plans/SKILL.md`, `CHK-P3-03` |
| Review packet | реализовано | Review target ограничен current approved revision и captured baseline; принятые изменения прошлой revision исключаются, packet обновляется один раз за wave. | `skills/handoff/SKILL.md`, `CHK-P3-06` |
| Host boundary | синхронизировано | Canonical mirrors совпадают после path normalization; `critic-plan` и `council-plan` остаются отдельными explicit opt-in contracts. | `/Users/kacep/.codex/ORCHESTRATION.md`, host skills |

## Реализовано

### 1. Канонический contract flow

- План содержит scope, non-scope, acceptance criteria, owner, allowlist,
  validation и execution/validation ledgers.
- После финального плана основной поток не запускает worker до явного
  `Approval: APPROVED`. Summary показывает проверенные evidence, `Included`,
  `Deferred` и следующий путь проверки.
- Одна approval связывает точную normalized revision task contract и наследуется
  неизменёнными package, wave, check, retry, integration и review mode.
  Material change возвращает `Approval: PENDING`; ledger results, failure
  counts, review evidence и status-only updates approval не сбрасывают.
- Worker packet рендерится только при совпадении current и approved contracts.
  `validate_worker_result.py` проверяет identity, allowlist, check IDs, status и
  failure state до integration. Handoff остаётся review projection и не создаёт
  второй worker-result contract.

### 2. Ограниченное исполнение и возобновление

- Один Luna владеет связным package от bounded discovery до focused checks и
  собственного fix loop. `luna-worker` единственный запрашивает `fast service
  tier`; механический низкорисковый путь остаётся `luna-fast-worker`.
- Защищённый Agent Work Window составляет десять минут; timeout сам по себе не
  означает stuck. Failure ledger считает только воспроизводимый task-owned
  fingerprint и требует material re-plan после пятой одинаковой ошибки.
- Resume reconciliation запускается только после compaction, restart или
  interrupted continuation. До следующего state-changing действия перечитываются
  plan и execution/validation ledgers, сравниваются current/approved contracts,
  status, tracked diff, NUL-delimited untracked inventory и package state.
  Непрерванной работе дополнительный checkpoint или новый artifact не нужен.

### 3. Review и измеренные правила экономии

- Weak/Simple выполняется Sol Low, Medium/Ordinary — Sol High и DeepSeek V4 Pro
  Max через Pi, Strong — Sol High, DeepSeek V4 Pro Max и GLM 5.2 Max через Pi.
  Direct DeepSeek допускается только как описанный quota fallback; Strong тогда
  помечается `Degraded: yes`. Неполный внешний отчёт не считается завершённым
  review.
- Внешние lanes dispatch-ятся один раз: нет model probe, automatic retry,
  mid-flight provider switch или semantic corrective retry. Remediation остаётся
  в основном потоке и не меняет исходный packet или contract без material
  re-plan.
- Review target строится по current approved revision относительно captured
  baseline. Изменения, уже принятые в предыдущей revision, не попадают в новый
  review diff. Evidence объединяется, а deterministic review packet обновляется
  один раз за integration wave или remediation wave, не после каждого evidence
  file.

## Открытые границы

- Host overlays могут иметь дополнительные skills и workflow. Их доступность,
  native routing и model registry не гарантируются portable kit; absolute paths
  остаются host-only.
- `critic-plan` и `council-plan` имеют собственные state contracts и жизненный
  цикл. Они могут запускаться только как отдельный explicit opt-in; их
  runtime-миграция не является частью canonical manifest flow.

## Отложено

- Runtime enforcement criterion-to-evidence map, resume reconciliation,
  `Included`/`Deferred`, revision-local review target и coalesced packet update.
  Сейчас это документальный policy contract поверх существующих check IDs,
  ledgers, diff и worktree inventory; schema `ofk.task-contract.v1` не меняется.
- Persistent performance telemetry, automatic timing ledger, новая failure
  taxonomy, scheduler, watchdog, heartbeat, cache adapter, test selector,
  benchmark fixture и новые lifecycle artifacts.
- Миграция исторических `.tasks`, старых чатов, host plugins, `critic-plan` или
  `council-plan`, а также изменение role TOML, manifest, scripts и dependencies.

## Отклонено как YAGNI

Рекомендации Sol Medium были сведены к двум low-cost изменениям: criterion to
evidence mapping и resume reconciliation. Отдельные telemetry, taxonomy,
wrapper, scheduler, persistent state и retry machinery отклонены: они не нужны
для текущего acceptance contract и расширили бы portable surface.

Также отклонены:

- отдельный Simple review или companion mode: review mode уже выбирается ровно
  один раз из взаимоисключающего набора;
- semantic corrective retry для reviewer или внешней Pi lane: допускается только
  существующий same-owner retry delta для воспроизводимого task-owned failure;
- model probes, automatic Pi retries и mid-flight provider switching;
- новый evidence schema, отдельный resume artifact или отдельный packet builder:
  используются текущие plan, ledgers, contract, captured baseline, diff и
  deterministic packet updater;
- импорт upstream `ponytail`/`ponytail-review` и host-specific hooks в рамках
  этой синхронизации: это отдельная задача и не устраняет текущую flow-проблему.

## Карта acceptance evidence

| Критерий | Что считается доказательством |
| --- | --- |
| AC-1 | `CHK-P3-01` и `CHK-P3-04`: этот audit и синтаксическая/manifest-проверка. |
| AC-2 | `CHK-P3-02` и `CHK-P3-03`: согласованные review modes, Pi routing, approval, retry и host boundary. |
| AC-3 | `CHK-P3-02` и `CHK-P3-03`: criterion mapping и interruption-only resume reconciliation в policy docs. |
| AC-4 | `CHK-P3-04` и `CHK-P3-05`: manifest, JSON syntax и `git diff --check`. |
| AC-5 | `CHK-P3-02`, `CHK-P3-03` и `CHK-P3-06`: Included/Deferred summary, current approved revision, captured baseline и wave-level packet update. |

Этот audit намеренно не добавляет новую историю поверх старого текста: старые
утверждения о несуществующем Approval gate, отсутствующем review contract и
обязательной синхронизации Ponytail заменены current-state описанием выше.
