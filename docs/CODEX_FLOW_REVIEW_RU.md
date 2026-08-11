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
- validation provenance включает exact command, task/revision/package identity,
  exit status и evidence location; после каждого in-scope write затронутые
  checks rerun-ятся, а stale pass не переносится;
- stable policy, tools, schemas и output contracts идут перед dynamic task, diff
  и evidence для cache-prefix hygiene; dispatch привязан к одной строке
  `Approval: APPROVED` или `Approval: OWNER_OVERRIDE`.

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
- bidirectional host state transfer.

## Host Integration

Repository предоставляет tracked source material. `.codex/` содержит config и
role files для merge в host `CODEX_HOME`; auth и доступность provider остаются
за пределами repository. Trusted Pi загружает project `.pi/settings.json`, а
native `pi-subagents` roles и saved chains находятся в `.pi/`. Root `skills/`
остаётся canonical и намеренно не копируется: private host skills исключены.

`manifest.json` остаётся names-only inventory. Bundled tests подтверждают
структуру и deterministic lifecycle, но не заменяют отдельно запущенные browser
checks или реальный внешний Pi model call.
