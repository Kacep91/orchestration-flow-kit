# Pi Native Overlay

This directory is the tracked Pi project overlay. Pi loads the package list
from `.pi/settings.json`, runtime tuning from `.pi/subagents.json`, and custom
roles from `.pi/agents/*.md`. The current runtime is
`@gotgenes/pi-subagents`; it does not load `.pi/chains`.

Host credentials, provider configuration, sessions, transcripts, extensions,
and private skills stay outside the repository. Root `skills/` remains the
canonical source for OFK scripts, schemas, validators, and result contracts.

## Owner Override

- A clear current-turn owner instruction may waive repository-local planning,
  approval, pre-mortem, or review gates. Record the skipped evidence as
  `OWNER_OVERRIDE` or `SKIPPED_BY_OWNER`, never as `PASS`.
- An override does not waive system limits, tool permissions, destructive Git
  consent, security, or data-loss boundaries.
- Reviewer suggestions do not expand scope unless the owner accepts them.

## Roles And Routing

Use `subagent` with the exact role filename as `subagent_type`. All project
roles default to background execution and lock their model and thinking level;
the caller supplies the bounded prompt and description.

```text
subagent({
  subagent_type: "explorer",
  prompt: "<bounded evidence question>",
  description: "Map the target flow",
  run_in_background: true
})
```

The six project roles are:

- `explorer`: read-only Luna High evidence collection;
- `luna-worker`: Luna XHigh implementation for one cohesive package;
- `luna-fast-worker`: Luna High implementation for mechanical work only;
- `simple-code-reviewer`: read-only Sol Low fast review;
- `code-reviewer`: read-only Sol High guarded or strict review;
- `premortem`: read-only Sol High pre-mortem for explicit strict flow.

Children cannot spawn other children. The package removes `subagent`,
`get_subagent_result`, and `steer_subagent` from every child toolset. Read-only
roles omit `bash`, `edit`, and `write`; worker roles receive only the built-in
repository tools they need.

For one deterministic fact from one authoritative source, read it directly.
For broader repository search, call-path mapping, ownership lookup, or evidence
collection, dispatch one bounded `explorer` by default. Use a second explorer
only for an independent question or a concrete follow-up gap. Never select
`deepseek-explorer` unless the user explicitly requests it.

## Flow Modes

- `fast` is the default. Use one worker package, run `flow_stage.py finish`,
  then dispatch `simple-code-reviewer` with the prepared review packet.
- `guarded` keeps its plan and recorded approval. After accepted worker checks,
  dispatch `code-reviewer` for the Sol lane and use the root Pi runner for the
  external DeepSeek lane.
- `strict` is explicit only. Dispatch `code-reviewer` for Sol and the selected
  external DeepSeek and GLM lanes. A strict pre-mortem is a separate
  `premortem` plus external DeepSeek group.

Run `skills/pi-worker/scripts/check_review_usage.py` once before a review
group's external lanes. Use the selected route and model IDs, invoke each
external lane through `skills/pi-worker/scripts/run_pi_worker.py`, and retain
its `.meta.json`. Native subagent completion and external transport success are
not semantic acceptance; validate every structured result with the root review
validator.

Consequence risk chooses the mode. Discovery uncertainty chooses zero, one, or
at most two explorers. Implementation breadth chooses one worker per cohesive
package and adds workers only for disjoint write scopes. Do not average these
axes or infer `strict`.

## Task Lifecycle

Guarded and strict changes use `.tasks/<slug>/plan.md` and one
`.tasks/<slug>/task.json`. Exact delegated fast work may begin with only the
task JSON. It contains identity, revision, goal, package allowlists, declared
checks, and `flow_mode`; every acceptance criterion maps to a check or a stable
evidence location.

Run the lifecycle once as:

1. `skills/writing-plans/scripts/flow_stage.py start` captures the baseline,
   validates the contract, and renders the worker packet.
2. Dispatch one `luna-worker` or `luna-fast-worker` per disjoint package.
3. The worker edits only its allowlist, runs focused checks as useful, inspects
   its diff, and returns one `ofk.worker-result.v2` object.
4. `flow_stage.py finish` verifies the task digest, reruns every declared check
   from the repository root, then builds the exact diff and NUL-delimited
   actual inventory.
5. Build one reviewer packet and dispatch the mode's review lanes.

The actual inventory is authoritative. Identity mismatch, path or symlink
escape, writes outside the allowlist, false passed checks, and unconsented
security, data-loss, or destructive operations are hard failures. Missing
provider or reviewer evidence is `incomplete`, not a pass.

After the stage-start bundle, batch only known-independent reads. Keep dependent
reads, writes, and checks ordered. Do not repeat stage-covered discovery unless
evidence conflicts, a relevant write makes it stale, or execution resumes.

## Waiting And Recovery

After a background dispatch, continue independent work or wait once with:

```text
get_subagent_result({ agent_id: "<id>", wait: true })
```

Do not poll progress, ask for partial output, launch a duplicate, or steer an
agent merely to make it finish sooner. `steer_subagent` is reserved for user
cancellation or redirect, a newer scope conflict, a safety stop, or a declared
timeout with concrete stuck evidence. A completion notification is sufficient;
do not fetch the same terminal status again.

If a child asks a question through `ask_parent`, answer by resuming the same
agent ID. A background child's `notify_parent` update is informational and does
not transfer ownership back to the parent.

After interruption or compaction, reread the active task artifacts once and
reconcile status, current diff, NUL-delimited inventory, and package ownership
before the next write.

## Boundaries

Preserve foreign changes and package allowlists. Do not add installer wrappers,
sync layers, leases, host locks, provider probes, automatic retries, or copied
root scripts under `.pi/`. Do not store `.pi/output`, sessions, credentials,
private paths, or host-wide settings in Git.
