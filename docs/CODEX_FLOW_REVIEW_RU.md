# Запись о пересмотре Codex Flow V2

Этот документ фиксирует итог пересмотра flow. Он не является отдельной policy:
актуальные правила находятся в `AGENTS.md`, `README*.md`,
`docs/ORCHESTRATION*.md` и owning skills.

## Итоговое решение

Flow использует один human-readable `plan.md`, один производный
`.tasks/<slug>/task.json` с `ofk.task.v2` и один canonical worker result
`ofk.worker-result.v2`. Дублирующий `approved-contract.json` и ceremony exact
clone удалены.

| Mode | Назначение | Review |
| --- | --- | --- |
| `fast` | обычные изменения, default | внешний review не запускается |
| `guarded` | изменения, где нужны approval и дополнительная проверка | одна advisory Sol lane |
| `strict` | только явный запрос пользователя | paired code review или pre-mortem |

Явный owner override действует независимо от промежуточного состояния artifact.
Пропущенные gates фиксируются как `OWNER_OVERRIDE` или `SKIPPED_BY_OWNER`, а не
как `PASS`.

## Сохранённые гарантии

- identity task/revision/package, path containment и symlink escape;
- actual write вне allowlist, foreign-change violation и ложный check `passed`
  остаются hard failure;
- security, data-loss, destructive boundaries и operation-specific consent не
  смягчаются;
- baseline-derived NUL-delimited inventory является canonical;
- allowed claimed/actual mismatch даёт warning, но не подменяет actual files;
- каждый acceptance criterion связан с check ID или deterministic evidence;
- широкий repository search и сбор evidence по умолчанию выполняет стандартный
  Luna `explorer`; каждая нетривиальная repo-dependent задача получает prepass,
  число и волны субагентов выбирает Sol, routine cited facts не перечитываются,
  а `deepseek-explorer` используется только по явному запросу;
- package может включать связанные файлы, но parallel packages имеют disjoint
  scopes/contracts и одного writer на target в wave;
- failure fingerprint, hypothesis, evidence и reset reason принадлежат Sol
  ledger; worker не передаёт authoritative retry count;
- после interruption, restart или compaction выполняется bounded resume
  reconciliation без normal-path checkpoint infrastructure;
- review packet содержит current-revision target, полный in-scope diff и
  coalesced validation/browser/risk evidence;
- strict preflight один раз фиксирует route и pinned models; отсутствуют probes,
  semantic retries и mid-flight provider switching.

## Soft И Advisory Состояния

Необязательные или неизвестные поля, один внешний Markdown JSON fence,
нормализуемый verdict mismatch и provider/reviewer incompleteness возвращаются
как warnings, `needs_changes` или `incomplete`. Nonzero process gate включается
явно через strict mode или `--gate`.

## Намеренно Удалено

- mandatory paired review и pre-mortem для обычных задач;
- universal fail-closed review acceptance;
- duplicate current/approved contract и reapproval без реального изменения
  scope, behavior или risk;
- reviewer-generated scope и veto owner override;
- leases, host-wide dispatch locks, immutable accepted snapshots,
  transactional deployment/recovery и дополнительная reconciliation
  infrastructure;
- обязательные review artifacts, когда review не запускался;
- installer и bidirectional host synchronization.

## Host Integration

Repository является canonical one-way source. `/Users/kacep/.codex` получает
только изменённые canonical flow files с необходимой path adaptation и
сохранением host-only role TOMLs. Tracked `.pi/` overlay использует native
`pi-subagents` roles и saved chains; `/Users/kacep/.pi/agent` получает такую же
одностороннюю адаптацию без отдельного sync framework.

`manifest.json` остаётся names-only inventory. Bundled tests подтверждают
структуру и deterministic lifecycle, но не заменяют отдельно запущенные browser
checks или реальный внешний Pi model call.
