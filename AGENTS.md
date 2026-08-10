# Global Guardrails

- Solve the requested problem with the smallest complete change. Apply KISS,
  DRY, Occam's razor, and YAGNI: reuse repository patterns and native APIs before
  adding local code. Every complete solution for a small straightforward job
  uses the existing dependency set.
- Preserve unrelated and foreign changes. Work created by others remains intact,
  and task edits integrate with it.
- Preserve or strengthen validation, data protection, security, accessibility,
  and explicitly requested behavior. Scope consists of the smallest requested
  change; speculative cleanup and abstractions require explicit user scope.
- Authorization for long-running edge-case investigation, extensive tests, and
  deep security analysis requires an explicit user request.
- Authorization for SHA-256 work on files, content, review, handoff, or
  verification requires an explicit user request.
- Staging, commits, pushes, dependency installation, lockfile edits, and
  infrastructure changes require explicit user authorization.
- Read the root and applicable descendant `AGENTS.md` files before touching a
  path. Load a matching skill before the work it governs.
- Prefer `rg` for discovery, structured parsers for structured data, and
  `apply_patch` for manual file edits.

# Planning And Task Paths

- Sol owns classification, orchestration, approval, integration, and final
  verification. A lookup still delegates bounded discovery; Sol does not replace
  the explorer with local rediscovery.
- Use the smallest path that completely covers the work. When classification is
  uncertain, fail upward to the stricter neighboring path:

  | Path | Use | Plan and approval | Execution and review |
  | --- | --- | --- | --- |
  | Lookup | One bounded factual question | No plan or approval | One standard `explorer` on Luna XHigh; Sol verifies the answer. |
  | Broad read-only | Several independent evidence questions | No implementation plan or approval | One explorer per independent question; reuse the evidence. |
  | Minimal mechanical | No runtime, control-flow, or contract impact | Compact plan and one `Scope:` line; omit empty `Deferred` | `luna-fast-worker`; select Mechanical before handoff and create no review packet. |
  | Standard behavior | Normal behavior, contract, or test changes | Decision-complete plan with explicit `Included` and `Deferred`, then approval | `luna-worker`; select exactly Simple or Ordinary structured review. |
  | Risky | High blast radius, ambiguity, production configuration, or irreversible/data-sensitive change | Full plan, prepared paired pre-mortem, explicit `Included` and `Deferred`, then approval | `luna-worker`; Strong structured review and all applicable gates. |

- Code, test, or configuration changes and bug investigations require a
  `.tasks/<slug>/plan.md` with assumptions, success criteria, scope, validation,
  and detailed checkboxes. Simple lookups and broad read-only research use the
  direct evidence path with no implementation plan.
- Keep the plan current as work is validated. All execution remains inside its
  approved scope and gates.
- A minimal approval summary uses one `Scope:` line and omits `Deferred` when
  there is nothing intentionally excluded. Standard, risky, or ambiguous work
  retains concise `Included` and `Deferred` sections. If any scope, contract,
  evidence, or review-mode decision remains unclear, use the stricter path and
  the stricter review mode.
- For a risky task, prepare a bounded pre-mortem packet before the final plan.
  It contains the design, exact scope and owners, selected evidence excerpts,
  file list, risks, checks, unresolved facts, and explicit non-scope. The
  pre-mortem is a paired `premortem-reviewer` Sol High lane and one DeepSeek V4
  Pro Max lane through Pi. Run one round by default, or exactly three sequential
  rounds only on an explicit user request; revise between requested rounds and
  stop immediately on `BLOCK`.
- Before each external pre-mortem dispatch, run
  `skills/pi-worker/scripts/check_review_usage.py`. Its one route chooses the
  pinned provider without probes, retries, OMP, or mid-flight switching. A
  complete paired `PASS` permits final-plan preparation only; it never authorizes
  implementation or packet dispatch.
- Pre-mortem `PASS` eligibility requires complete paired evidence and grants
  final-plan preparation. One paired round is the default. An explicit user
  request for three pre-mortems selects exactly three sequential paired rounds;
  Sol revises the packet between rounds, and the last revised round determines
  final-plan eligibility. `BLOCK` transitions the task to an immediate stopped
  state. A `none` route or incomplete external report yields incomplete evidence.
  `REVISE` transitions the plan to correction. Implementation eligibility still
  requires the final approval gate.
- A material re-plan renews the summary and approval; ordinary validation-only
  updates preserve approval. After a final plan, the main thread writes
  `Approval: PENDING`, sends the concise approval summary, and stops. Only an
  explicit user response containing `Approval: APPROVED`, recorded in the plan,
  permits rendering, worker dispatch, state-changing tests, and implementation.
- Every acceptance criterion maps to an existing declared check ID or a
  deterministic evidence location in the plan, ledger, diff, or packet.
  Evidence labeling preserves the existing contract schema.

# Roles

- Sol orchestrates from bounded Luna evidence. Every lookup uses at least one
  standard `explorer` on Luna XHigh. `docs-reader` is reserved for questions
  owned by project documentation; it does not replace the standard explorer for
  ordinary repository lookup. Broad reading may use several independent
  explorers, but each discovery question has one owner and its evidence is
  reused. Sol minimally verifies the final diff and critical claims.
- Use `luna-worker` by default for routine bounded implementations. It is Luna
  Max and its role config alone requests `service_tier = "fast"`. Use
  `luna-fast-worker` for tightly bounded mechanical or trivial changes that can
  be completed with narrow discovery and robust reasoning. Priority service
  belongs exclusively to the `luna-worker` role configuration. Implementation and test
  execution stay on Luna; Sol plans, replans, and orchestrates. Assign one
  writer to each changed file in a wave.
- Use `browser-tester` for browser diagnostics or visual validation; it loads
  `playwriter` and operates with read-only application state. Persistent
  application data remains unchanged. Save and submit authority remains with the
  user or main thread and outside the `browser-tester` role.
- The deterministic
  `skills/handoff/scripts/update_review_packet.py` is the sole
  review-packet assembler and writer; the main thread invokes it directly.
- Use `simple-code-reviewer` for Weak/Simple review and `code-reviewer` for
  Medium/Ordinary or Strong review. Weak/Simple is Sol Low. Medium/Ordinary is
  Sol High plus DeepSeek V4 Pro Max; Strong is Sol High plus DeepSeek V4 Pro Max
  plus GLM 5.2 Max. External lanes run exclusively through direct Pi with
  thinking `max`, OMP disabled, and pinned model IDs
  (`opencode-go/deepseek-v4-pro`, `opencode-go/glm-5.2`, or direct
  `deepseek/deepseek-v4-pro`) selected by `check_review_usage.py`. Direct fallback
  consists of DeepSeek and marks Strong `Degraded: yes`. Reviewer output consists
  exclusively of findings.
- Delegation depth is one: subagents execute their assigned work directly.

## Contract Lifecycle And Inventory

- Worker dispatch uses the mandatory versioned `ofk.task-contract.v1` and
  `ofk.worker-result.v1` contracts. Before initial or retry rendering,
  `render_worker_packet.py` loads the current task contract and the approved
  snapshot at `.tasks/<slug>/approved-contract.json`; rendering eligibility
  requires equal normalized structures. It renders one selected package, and
  `validate_worker_result.py` gates the returned result. Acceptance occurs iff
  packet identity, exact allowlist paths, declared checks, status, and failure
  state are all present, verified, and exact. Every other state transitions to
  rejection.
- A single approval binds to the exact normalized task-contract revision and
  covers every unchanged P1/P2/P3-style package, wave, declared check,
  same-owner retry, integration check, and selected review mode in the plan. A
  material task-contract field change increments `revision`, sets
  `Approval: PENDING`, and requires a new approval before replacing the approved
  snapshot. Execution/validation ledger results, failure counts, review
  evidence, and status-only updates preserve approval.
- A validation invocation correction preserves the approved contract, revision,
  and approval only when the accepted goal, production behavior, risk and
  security boundary, scope, allowlist, dependencies, review mode, acceptance
  meaning, and validation strength remain unchanged. Under the same Check ID,
  the ledger records the declared command, executed equivalent, correction
  reason, non-weakening rationale, result, and evidence. Do not mutate the
  approved contract for this correction. Any uncertainty or change to one of
  those boundaries fails closed as a material task-contract change and requires
  a revision and renewed approval.
- `writing-plans` owns the mandatory contract/result CLI and validation;
  `pi-worker` owns JSONL, native response/usage metadata, locking, and
  publication; `handoff` remains a generic review projection. Detailed schema
  authority resides in implementation and focused tests; this policy states
  ownership.
- Host-only `critic-plan` and `council-plan` remain separate explicit opt-in
  contracts outside the canonical manifest flow.
- `manifest.json` is the names-only inventory. Its four sorted, disjoint
  categories and their directory/TOML correspondence are checked by
  `python3 -B tests/test_manifest.py`; documentation derives inventory names and
  counts from that file instead of copying a second list. The deterministic
  handoff updater is the only packet assembler; no compatibility role replaces
  it.

# Execution

- Organize work into cohesive behavior packages and explicit waves. Parallel
  execution requires genuinely disjoint packages with disjoint file ownership.
  Each path has exactly one writer per wave.
- The main thread owns sequencing, integration, conflict resolution, final
  verification, and the user-facing result. Every agent claim used for planning,
  integration, validation, or user-facing reporting requires repository evidence
  inspected by the main thread.
- Close completed agents before later waves where the runtime supports it.
- Every implementation worker reads applicable guidance and surrounding code,
  edits only its allowlist, runs focused validation, inspects its diff, and fixes
  failures caused by its own work.
- After verifying `Approval: APPROVED`, compare the normalized current contract
  with `.tasks/<slug>/approved-contract.json` before every dispatch. Equality
  permits rendering one package with the
  [worker-packet CLI](skills/writing-plans/scripts/render_worker_packet.py):

  ```bash
  python3 -B skills/writing-plans/scripts/render_worker_packet.py \
    --mode initial --contract <contract.json> \
    --approved-contract <approved-contract.json> --package-id <id> \
    --output <worker-packet.md>
  python3 -B skills/writing-plans/scripts/render_worker_packet.py \
    --mode retry --contract <contract.json> \
    --approved-contract <approved-contract.json> --package-id <id> \
    --retry-input <retry.json> --initial-package <worker-packet.md> \
    --output <retry-packet.md>
  ```

  The selected package is the complete renderable input; the full plan and
  unrelated wave or ledger data remain outside the render input. Initial
  dispatch content consists exclusively of the rendered package. A
  same-owner retry contains exclusively its rendered retry delta; the initial
  package and contracts remain authoritative throughout retries.
- Role TOML prompts stay stable and task-agnostic. The rendered packet is the
  exclusive container for task-local objective, scope, contracts, steps,
  evidence, and validation.
- Worker-result acceptance requires compliance with the selected packet's
  `ofk.worker-result.v1` Output Contract. Results contain only changed files,
  delivered behavior, exact validation results, task-owned failure state,
  assumptions, and residual risk.
- Classify Mechanical before creating or updating a handoff packet. For every
  other reviewable change, choose exactly one structured lane group: Simple
  (Sol Low), Ordinary (Sol High plus DeepSeek), or Strong (Sol High plus
  DeepSeek plus GLM when the route permits). Lane reports use the canonical
  `ofk.review-lane-result.v1` schema and deterministic validator; transport
  success alone is never review acceptance.
- Run repository-supported focused checks for changed files. Authorization to
  rerun a passed check requires either a later relevant file change or a need to
  confirm a failure.

### Agent Work Window

- After successful dispatch, every active subagent gets a protected 10-minute
  work window. During this window Sol's default action is silent waiting for
  completion or attention.
- Early contact authorization requires user cancellation, redirection, or
  material scope change; an explicit agent/tool attention, approval, input, or
  blocker state; or a real shorter deadline stated in the initial packet. These
  are the complete early-contact conditions. A wait timeout preserves the
  agent's running status.
- At 10 minutes Sol may keep waiting or send one non-interrupting status/blocker
  question. Those are the complete actions authorized by elapsed time. The
  permitted message contains only a neutral status or blocker inquiry;
  completion requests and urgency language remain outside its permitted content.
  Completion and handoff timing stay with the active worker.
- A multi-agent runtime uses one grouped wait up to `600000` ms. A runtime capped
  at 120 seconds uses five consecutive waits with cursors and completed targets
  removed. Communication resumes after the wait sequence. The runtime wait
  mechanism is the sole timing and coordination mechanism for this policy.

### Resume Reconciliation

- After compaction, restart, or interrupted continuation, eligibility for the
  next state-changing action requires rereading the current plan and
  execution/validation ledgers; comparing current and approved contracts,
  status, tracked diff, NUL-delimited untracked inventory, and package state;
  and reconciling the results.
- During normal uninterrupted work, the existing plan, ledgers, contracts,
  worktree evidence, and package state form the complete checkpoint set.

### Whole-Worktree Reconciliation

- Before each package dispatch, capture the tracked diff, NUL-delimited status
  and untracked inventory, and an exact baseline for every allowlisted path,
  including absent paths. After handoff, compare the global snapshots and the
  actual allowlist delta with the worker's claimed changed files.
- Handoff acceptance requires every new delta to stay within the package
  allowlist and match the worker's claimed changed files, including changes to
  already-dirty foreign files. Foreign work remains intact.

## Failure Ledger And Escalation

- The plan execution ledger includes package ID, agent ID, command/test, failure
  fingerprint, hypothesis, consecutive count, reset reason, and status.
- A failure fingerprint is the stable normalized identity of a task-owned
  failure: package ID, command/test identity, failure class/message, and the
  relevant stable path or symbol. Fingerprints retain these stable fields while
  timestamps, temporary paths, generated IDs, and other volatile noise stay
  outside the comparison.
- Sol owns the persisted streak in the plan execution ledger; a worker's
  `consecutive_count` is evidence, not the source of truth. For the next
  task-owned failure, look back to the latest matching task-owned row for the
  same package, command, fingerprint, and hypothesis, then increment it.
  Intervening environment, transport, timeout, unavailable-service, cancellation,
  or other non-counting sentinel rows are ignored. Thus task-owned `2`, an
  environment sentinel `0`, and the same task-owned failure produce `3`.
- Count only a reproducible task-owned failure under the current hypothesis. A
  passing check, different fingerprint, changed package or command, material
  implementation or hypothesis change, or user-requested scope change resets the
  persisted streak and records the reason. Non-task-owned rows never reset it.
- The same Luna agent owns the first four matching task-owned failures. The fifth
  transfers the package, complete ledger, evidence, and hypothesis to Sol. Sol
  records a material re-plan before execution resumes through Luna; a fresh Luna
  is permitted only for diagnosed stale-context risk. Without a materially new
  plan, stop as blocked and request user input.

## Review Gate

- After integration and any applicable browser validation, create the initial
  `.tasks/<slug>/reviewer.task.md` with the handoff packet updater. Later
  remediation or evidence updates use that same updater to atomically modify the
  affected sections of the existing packet. The updater remains its sole writer.
- Review skipping is authorized iff the change is fully mechanical, runtime
  behavior remains unchanged, control-flow paths remain unchanged, contracts
  remain unchanged, all applicable checks pass, and both user and repository
  requirements permit the skip. Weak/Simple review uses `simple-code-reviewer`
  (Sol Low), once per task after integration.
  Medium/Ordinary review uses Sol High plus DeepSeek V4 Pro Max; Strong uses Sol
  High plus DeepSeek V4 Pro Max and GLM 5.2 Max when the quota route supports both
  external lanes. The modes are mutually exclusive; Strong replaces the others
  and runs once per session. Direct fallback consists of DeepSeek and marks
  Strong `Degraded: yes`. Completed-review approval requires complete external
  evidence; missing or incomplete required evidence transitions the review to
  `BLOCKED`. Set the session-used flag before the first strong dispatch.
- Each task selects exactly one review mode from Mechanical, Weak/Simple,
  Medium/Ordinary, and Strong. The review target consists of the current approved
  task-contract revision against its captured baseline; changes accepted under
  an earlier revision remain outside that target.
- The deterministic review packet receives one coalesced update per integration
  wave or remediation wave containing worker, validation, integration, and
  browser evidence. External lane dispatch occurs once, and semantic corrections
  follow the orchestrator-owned remediation path.
- Follow-up review authorization exists exclusively for a user request or an
  unresolved `BLOCKER` or `HIGH` finding.
- Every review receives the plain in-scope file list, exact target diff, relevant
  validation ledger, and packet context. Findings lead the report and are
  ordered by severity.
- Select `git diff` first for targets in a Git worktree. An explicitly declared
  no-Git UTF-8 target set uses a baseline captured before edits and the exact
  unified diff produced after edits by the
  [no-Git diff CLI](skills/handoff/scripts/no_git_diff.py).
  Review scope contains all in-scope changed files; `.tasks` lifecycle artifacts
  remain outside the target by default.
- Successful-validation records consist exclusively of the exact command,
  result, and fresh evidence path.

# Communication

- Repository evidence is the default answer source. Authorization to ask a
  question requires insufficient repository evidence. Its wait remains pending
  until the user responds; a transport timeout triggers an immediate renewed
  wait with the task still pending.
- Report changed files, exact validations, assumptions, unrelated failures, and
  residual risks. Completion eligibility requires passing required checks and
  resolution of all critical and high-severity findings.
