# Global Guardrails

## Portable Host Integrations

- `.codex/` is the tracked portable source for a host's `CODEX_HOME` config and
  role files; it is not project-local auto-loading. Keep authentication,
  private host paths, and host-only state outside the repository.
- `.pi/` is the trusted project overlay for native Pi roles and chains. The
  shared `skills/` directory remains canonical; do not copy its scripts or
  private skill trees into either integration.

## Pi Runtime Policy

- When this repository is active in native Pi, read `.pi/AGENTS.md` before
  delegating. It is the project-specific policy for native discovery, roles,
  chains, and review routing; the root flow and validators remain canonical.
- The six tracked Pi roles disable pi-subagents' inferred acceptance with a
  reason-bearing `acceptance` object. OFK validates worker and review result
  contracts instead, so a native role or chain completion is transport only,
  never semantic acceptance.
- Before dispatching a review group's external DeepSeek or GLM lanes, run
  `skills/pi-worker/scripts/check_review_usage.py` once for the group. Use its
  selected route and model IDs, then invoke each external lane through
  `skills/pi-worker/scripts/run_pi_worker.py` so its `.meta.json` transport
  metadata remains canonical. Validate the report and metadata with the root
  review validator; do not infer acceptance from a native chain exit status.
- Guarded and pre-mortem lanes may use the direct DeepSeek fallback selected by
  preflight. Strict strong review requires the OpenCode route because it also
  needs GLM; a missing route is incomplete evidence, not a degraded pass.

- Solve the requested problem with the smallest complete change. Apply KISS,
  DRY, Occam's razor, and YAGNI: reuse repository patterns and native APIs before
  adding local code.
- Preserve unrelated and foreign changes. Work created by others remains intact.
- Preserve validation, data protection, security, accessibility, and requested
  behavior. Do not add speculative infrastructure or dependencies.
- Staging, commits, pushes, dependency installation, lockfile edits, and
  infrastructure changes require explicit user authorization.
- Read the root and applicable descendant `AGENTS.md` files before touching a
  path. Prefer `rg`, structured parsers, and `apply_patch`.

## Owner Override

- An explicit current-turn user instruction may waive any repository-local
  workflow gate in this file or in a repository skill for the current task.
  This includes plans, approval sequencing, pre-mortems, reviewer lanes,
  delegation, retry limits, review modes, and validation ceremonies.
- Interpret an override by its plain meaning. It requires no magic phrase,
  exact token, plan-state transition, or repeated confirmation. Once the scope
  is clear, acknowledge it once, state any material risk briefly, and proceed;
  do not argue with the user or repeat a refusal based on the waived rule.
- Record waived evidence honestly as `SKIPPED_BY_OWNER` or `OWNER_OVERRIDE`,
  never as `PASS`. Reviewer findings become advisory when their gate is waived
  and may not veto the repository owner's explicit decision.
- The user may reject reviewer-, planner-, or agent-added scope at any time.
  Remove rejected requirements from the active scope, contract, and acceptance
  criteria without preserving them as hidden prerequisites or demanding another
  review cycle. Repository workflow may protect requested behavior; it may not
  manufacture new product or infrastructure requirements against the user's
  decision.
- An explicit approval or instruction to implement counts when given; it is not
  invalid merely because a local artifact is still marked `PENDING`, `BLOCKED`,
  or has not yet been created. Update bookkeeping to reflect the decision
  rather than requiring the user to repeat it.
- This override does not supersede system or developer instructions, platform
  safety restrictions, actual tool or permission limits, or operation-specific
  consent that the user has not granted. Never fabricate evidence or claim that
  an unrun check passed.

## Planning And Task Paths

- Guarded and strict code, test, configuration, and bug work use a concise
  `.tasks/<slug>/plan.md` with assumptions, success criteria, scope, checks,
  and checkboxes. Exact bounded `fast` work may use only its complete
  `.tasks/<slug>/task.json`; no plan or approval artifact is required.
- Map every acceptance criterion to a declared check ID or a deterministic
  evidence location in the plan, result, diff, or review packet. Do not add a
  second evidence schema for that mapping.
- The human plan, when required, produces one `.tasks/<slug>/task.json`; do not
  create a second approval copy. `flow_mode` defaults to `fast` and is one of
  `fast`, `guarded`, or `strict`.
- `fast` is the normal path: one worker, one structured worker result, the
  declared checks, and the mandatory Sol Low `simple-code-reviewer` lane in
  simple wire mode.
- `guarded` records approval and runs Sol High plus DeepSeek V4 Pro Max in
  ordinary wire mode. Findings are returned as `needs_changes` or warnings;
  they are not disguised as a pass.
- `strict` is opt-in only and code review runs Sol High, DeepSeek V4 Pro Max,
  and GLM 5.2 Max in strong wire mode. Strict pre-mortem remains a separate Sol
  plus DeepSeek group. Missing or malformed reviewer evidence is `incomplete`,
  not a successful review.
- Atomic lookup is allowed only for one exact authoritative source and a
  deterministic fact. Ambiguity, synthesis, or multiple sources escalates to
  the normal read-only explorer path.
- Use the standard Luna `explorer` by default for repository search, call-path
  mapping, ownership lookup, and evidence collection beyond that atomic case.
  Give each independent question one bounded explorer; parallelize only truly
  independent questions. Every nontrivial repository-dependent task gets at
  least one explorer prepass unless the required evidence is already supplied.
- Sol autonomously chooses the number, boundaries, ordering, and follow-up waves
  of evidence subagents. Their dispatch needs no separate user confirmation.
  Delegate repository reading, not interpretation of the user's intent or final
  product decisions.
- The explorer returns paths, 1-based lines, short raw excerpts, facts,
  inferences, unknowns, and confidence. Treat cited routine facts as reusable
  evidence and do not repeat the delegated search. Sol rereads only evidence
  that is decision-critical, conflicting, uncertain, security/data-loss
  sensitive, or needed to verify the final integrated diff.
- `deepseek-explorer` is not a default or automatic fallback. Use it only when
  the user explicitly requests that role.

## Roles And Execution

- Sol owns classification, approval decisions, sequencing, integration, and the
  final verification. A worker owns one bounded package and its focused checks.
- A package may span several tightly coupled files. Parallel packages require
  disjoint write scopes and contracts, and each target has one writer per wave;
  Sol owns conflict resolution and integrated-state verification.
- Use `luna-worker` for normal packages and `luna-fast-worker` only for tightly
  bounded mechanical work. Do not delegate recursively.
- Every worker reads applicable guidance, edits only its allowlist, may run
  local checks, inspects its diff, and fixes failures caused by its work.
  `flow_stage.py finish` reruns the declared checks authoritatively.
- Use `skills/writing-plans/scripts/flow_stage.py start` for one deterministic
  context bundle before worker work. After that bundle, batch the remaining
  known-independent read-only tool calls; keep dependent calls, writes, and
  checks sequential. Do not reread stage-covered repository or task facts
  unless they conflict, become stale after a write, or execution resumes. The
  stage facade executes only the checks declared by the task contract.
- Complete the lifecycle as `start -> worker -> finish`.
  `skills/writing-plans/scripts/flow_stage.py finish` verifies the start
  contract digest, executes every declared check from the repository root, and
  only after successful exit codes builds the exact diff and NUL-delimited
  actual inventory. A failed or timed-out check records finish telemetry and
  cannot publish an accepted result.
- Complete the default explorer prepass before worker dispatch. A worker may
  inspect surrounding code needed for its bounded package, but should not repeat
  an already supplied repository-wide search. Atomic and tightly mechanical
  tasks may skip the prepass when the exact evidence is already known.
- The renderer consumes the single task JSON and publishes one package
  atomically. A retry may contain only a delta for the same owner and package;
  it must not replace scope or identity.
- Worker results use `ofk.worker-result.v2`. The canonical `--emit` result
  contains identity, actual changed files, delivered behavior, checks, warnings,
  assumptions, residual risks, and unrelated failures. Worker results do not
  carry a failure count; the Sol ledger owns any retry count.
- For a reproducible task-owned failure, Sol records a stable fingerprint,
  check identity, hypothesis, evidence, and reset reason. Environment,
  transport, timeout, and cancellation failures do not advance the streak. A
  changed fingerprint, hypothesis, package, command, or passing check resets it.
  The same owner handles the first four matching failures; the fifth requires a
  material re-plan before another dispatch. A user override may change this
  limit, but a worker never supplies the authoritative count.
- Capture the baseline inventory before work. The canonical actual inventory is
  authoritative when a worker's claimed list differs. A warning is acceptable
  only when actual paths remain inside the allowlist; actual writes outside the
  allowlist are a hard failure.
- Structured handoff projects the task, emitted result, baseline inventory, and
  current diff into the reviewer packet. It accepts updates from stdin and
  preserves packet topology and atomic publication.
- After compaction, restart, or interrupted continuation, reread the current
  plan and task/result state, then reconcile status, tracked diff,
  NUL-delimited inventory, and active package before the next state-changing
  action. This is a resume check, not normal-path reconciliation infrastructure.

## Hard Boundaries

Hard failures are limited to identity mismatch, path containment or symlink
escape, actual writes outside the allowlist, false passed checks, and security,
data-loss, or destructive operations without consent. New unrelated worktree
paths and HEAD movement are advisory telemetry.
Reviewer findings, optional schema fields, provider gaps, and verdict formatting
are represented as structured warnings, `needs_changes`, or `incomplete`.

## Review Gate

- Fast changes use the mandatory Sol Low `simple-code-reviewer` lane in simple
  wire mode.
- Guarded changes use Sol High plus DeepSeek V4 Pro Max in ordinary wire mode
  after checks. A finding remains visible and may yield `needs_changes`.
- Strict code review uses Sol High, DeepSeek V4 Pro Max, and GLM 5.2 Max in
  strong wire mode. Strict pre-mortem remains a separate Sol plus DeepSeek
  group. The group preflight is the source of route and pinned model identity,
  and the group command is the single acceptance decision.
- One preflight selects the strict route once. Do not probe models, retry a
  semantic review automatically, or switch providers mid-flight. Provider or
  lane failure is `incomplete`; remediation remains in the main flow.
- Review packets contain the exact in-scope diff, task identity, validation, and
  residual risks. The target is the current task revision against its captured
  baseline; coalesce evidence once per integration or remediation wave.
  Reviewers are read-only and do not write or deploy.

## Validation

- Run the repository-declared focused checks exactly as written in `task.json`;
  finish records their commands, exit codes, and evidence digests. Do not
  report a pass unless the authoritative finish command exits zero.
- The repository manifest remains the names-only inventory and is checked by
  `python3 -B tests/test_manifest.py`.
- Keep one compact deterministic end-to-end test for task, packet, result,
  actual inventory, handoff, and the selected review gate.

## Validation Provenance

- Every check records its exact command, task/revision/package identity, exit
  status, and deterministic evidence location. A check result without that
  provenance is not a pass.
- After an in-scope write, rerun every affected declared check; never reuse a
  stale pass from an earlier revision or worktree state.
- Keep stable policy, tools, schemas, and output contracts before dynamic task,
  diff, and evidence content. This is cache-prefix hygiene, not an acceptance
  guarantee.
- Fast dispatch needs no magic approval wording. Guarded and strict record an
  already-given owner instruction as `APPROVED` or `OWNER_OVERRIDE`; do not
  infer approval from stale artifacts.
