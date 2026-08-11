# Pi Native Overlay

This directory is the tracked project overlay for native `pi-subagents` roles
and saved chains. Pi loads the role frontmatter and chain JSON through its
native project/package discovery; this repository does not add an installer or
sync layer. Pi discovers `.pi/agents` and `.pi/chains` directly when this
repository is the active project.

## Owner Override

- A clear current-turn owner instruction may waive repository-local planning,
  approval sequencing, pre-mortem, or review gates. Record it as
  `OWNER_OVERRIDE` or `SKIPPED_BY_OWNER`, never as a fabricated pass.
- Approval is valid when stated; it does not depend on an artifact first being
  moved to `PENDING`. Repeat approval only for a real scope, behavior, or risk
  change.
- Findings are advisory unless the user explicitly selected strict gating.
  They do not expand scope or veto an owner override. Safety, destructive Git,
  data-loss, security, and operation-specific consent boundaries remain hard.

## Discovery Routing

- Read one exact authoritative source directly for one deterministic fact.
- For every broader repository search, call-path or ownership map, or evidence
  collection task, dispatch the native `explorer` role by default. Give one
  bounded question to each explorer and parallelize only independent questions.
  Every nontrivial repository-dependent task gets at least one explorer prepass
  unless the required evidence is already supplied.
- Sol autonomously chooses the number, boundaries, order, and follow-up waves of
  evidence subagents; no separate user confirmation is needed for dispatch.
  Delegate repository reading, not interpretation of user intent or final
  product decisions.
- Explorer output contains exact paths, 1-based lines, short raw excerpts,
  facts, inferences, unknowns, and confidence. Trust cited routine facts and do
  not repeat delegated searches. Sol rereads only decision-critical,
  conflicting, uncertain, security/data-loss-sensitive evidence and the final
  integrated diff.
- Never select `deepseek-explorer` automatically or as fallback. It may run only
  when the user explicitly requests that role.

## Flow Modes

- `fast` is the default. Exact bounded fast work uses `task.json` without
  `plan.md` or approval. Dispatch one `luna-worker` package, let `finish`
  execute its declared checks authoritatively, validate `ofk.worker-result.v2`,
  and run the mandatory Sol Low `simple-code-reviewer` lane in simple wire mode.
- `guarded` dispatches the worker and then the saved
  `guarded-code-review` chain for Sol High plus DeepSeek V4 Pro Max in ordinary
  wire mode; guarded and strict retain `plan.md` and recorded approval.
- `strict` is explicit only. Use `strict-code-review` for Sol High, DeepSeek
  V4 Pro Max, and GLM 5.2 Max in strong wire mode, or `strict-premortem` for the
  separate Sol plus DeepSeek pre-mortem group. Missing external evidence is
  incomplete, not a pass.

Before dispatching a review group's external lanes, run
`skills/pi-worker/scripts/check_review_usage.py` once for the group. Use its
selected route and model IDs, then dispatch each DeepSeek or GLM lane through
`skills/pi-worker/scripts/run_pi_worker.py` with `--thinking max`;
the runner's `.meta.json` is the canonical transport metadata. Guarded and
pre-mortem may use the selected direct DeepSeek fallback, while strict strong
review requires OpenCode. A native chain's successful transport is never
semantic acceptance.

Sol owns classification, approval, routing, integration, and final decisions.
Child roles consume one bounded packet and never delegate.

Run `skills/writing-plans/scripts/flow_stage.py start` once for the stage
context bundle. After it returns, batch remaining known-independent read-only
tool calls; dependent calls and writes remain sequential. Do not reread
stage-covered repository or task facts unless they conflict, become stale after
a write, or execution resumes. The facade executes only task-declared checks.

Packages may span tightly coupled files. Parallel packages require disjoint
write scopes and contracts, with one writer per target per wave. Sol verifies
the integrated state and protects foreign changes.

## Native Roles

`explorer` is the default read-only search and evidence role. `luna-worker` owns
one behavior package from bounded package discovery through focused checks and
its local fix loop; it does not repeat a supplied broad evidence search.
`luna-fast-worker` is only for tightly bounded mechanical work. `code-reviewer`,
`simple-code-reviewer`, and `premortem` are read-only packet-first roles. Saved
chains provide routing for each review lane.

## Canonical Artifacts

The root `skills/` directory remains the source for Python tools, validators,
schemas, and result contracts. Pi guidance references those tools; it does not
duplicate scripts under `.pi/`. Task JSON is the single task contract and the
worker returns `ofk.worker-result.v2`.

Each acceptance criterion maps to a declared check or deterministic evidence
location. Sol, not the worker, owns failure streaks. A task-owned retry records
the stable fingerprint, hypothesis, evidence, and reset reason and stays with
the same owner; the fifth matching failure requires a material re-plan unless
the owner explicitly overrides that limit.

Use the root `skills/writing-plans/scripts/flow_stage.py` facade for normal
stage start and finish. Its lower-level `render_worker_packet.py` and
`validate_worker_result.py`, plus
`skills/handoff/scripts/update_review_packet.py` and
`skills/code-reviewer/scripts/validate_review_lane_result.py`, remain canonical
for primitive maintenance and review work.

The complete lifecycle is `start -> worker -> finish`.
`finish` verifies the canonical contract digest, executes every declared check
from the repository root, and only after success builds the exact diff and
NUL-delimited actual inventory before any reviewer packet is prepared. A failed
or timed-out check leaves finish telemetry and cannot publish accepted output.
Record check command, identity, exit status, and evidence provenance; rerun
affected checks after every in-scope write. Keep
stable role policy and schemas before dynamic task and diff content for
cache-prefix hygiene. Fast dispatch has no magic approval wording; guarded and
strict record an already-given owner instruction as `APPROVED` or
`OWNER_OVERRIDE` in the task contract.

## Native Invocation

- Discovery: call `subagent({ agent: "explorer", task: <bounded evidence
  question>, async: true })`. Do not substitute `deepseek-explorer` unless the
  user explicitly named it. Sol may launch additional independent explorers or
  a targeted follow-up wave whenever the evidence packet exposes a concrete gap.
- Fast: call `subagent({ agent: "luna-worker", task: <rendered packet>,
  async: true })`; after successful checks, run `fast-code-review`.
- Guarded: after accepted worker output and focused checks, run the native Sol
  lane from `/run-chain guarded-code-review -- <prepared reviewer packet>` and
  dispatch the external lane through the preflight and runner above.
- Strict review: run `/run-chain strict-code-review -- <prepared reviewer
  packet>` only after explicit strict selection, with DeepSeek and GLM
  dispatched through the preflight and runner above.
- Strict pre-mortem: run `/run-chain strict-premortem -- <prepared pre-mortem
  packet>` only after explicit strict selection, with the external lane
  dispatched through the preflight and runner above.

Use native `subagent_wait` or status notifications for async completion. Do not
launch a nested Pi subprocess for native roles or chains.

After an interrupted or compacted continuation, reread the plan and task/result
state and reconcile status, current diff, NUL-delimited inventory, and active
package before changing state. Do not add normal-path checkpoint machinery.

## Boundaries

Preserve the packet allowlist and foreign changes. Do not add installers,
leases, locks, provider probes, automatic retries, settings, extensions,
sessions, or bidirectional synchronization. A native transport success is not
semantic acceptance; validate structured reports before changing flow state.
One preflight pins a strict route for the group; do not switch providers
mid-flight. Missing or malformed lane evidence is `incomplete`.
