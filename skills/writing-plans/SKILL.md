---
name: writing-plans
description: Parent procedure for material Pi work - task card, plan, author routes, assignments, parallel work, tests, subagent runtime and blocker recovery.
---

# Writing Plans

For work eligible under [Fast in `AGENTS.md`](../../AGENTS.md#fast), use that
short path instead of this procedure. The ordinary rules below apply otherwise;
Fast does not close or waive outstanding obligations.

`AGENTS.md` holds global authority, consent and completion rules. This skill holds
how the parent plans, assigns and integrates material work. Canonical review routes and
procedure live in [handoff](../handoff/SKILL.md). Read this skill before
dispatching authors, planning tests or recovering from a blocker. A small
understood parent-owned material edit does not require reading this skill in
full, but the plan entry rule in [Authors and routes](#authors-and-routes) and,
for bugs, the entry rules in [Tests](#tests) still apply. For material work a
plan is always required; only an explicit owner decision waives it, recorded
in the card as `План: пропущено по решению владельца`. A standalone plan
deliverable is not implementation: `План: не нужен` with a verified reason,
and the artifact itself is independently reviewed under `handoff`.

## Task card

One private card per independent material goal:
`~/.pi/task-storage/<YYYYMMDD-slug-uuid8>/task.md`, task directory mode `0700`,
plus one native todo as the only outcomes list. Put
`Карточка задачи: <absolute-path>/task.md` on its own line once. Owner
clarifications go verbatim into `## Решения владельца`. Before the first write
record the plan entry decision on its own line as `План: ready`,
`План: пропущено по решению владельца` or, for work that is not
implementation (read-only, wording edit, standalone plan deliverable),
`План: не нужен (<verified reason>)`; append a `Scope +: …` line beside any
clarification that adds a criterion, surface, external boundary or a consent
operation. The full card contract — contents, Light form, continuation and
resume without a locator — is in
[task-card](references/task-card.md#task-card); read it before creating or
updating a card, before a `Scope +` line, or when resuming a thread.

## Plan

For material work, plan before dispatch: goal and solution in the card, blocks
in the existing todo.

- **Goal.** One sentence: the outcome the owner will accept, and what is
  explicitly not needed.
- **Solution.** The direct change following the nearest analog. For each added
  file, layer, abstraction, state, flag or fallback ask: "Done directly by the
  existing pattern, which requirement fails?" No concrete answer — do it directly.
- **Blocks.** As few as the goal needs, in execution order. One block is one
  finished result; it may have several criteria; do not cut it by files or
  layers. Each todo item states its done-criterion. Start with the smallest
  end-to-end result that satisfies the main requirement. Finish a block before starting
  the next, except independent blocks under [Parallel work](#parallel-work).
- **Checks at three moments.** While editing: the cheapest check that answers
  the current question. At a block's end: check that block's result, at the real
  boundary when user-visible. Before handover, run the full required set on the
  integrated result and obtain independent review. Do not run that full set at
  every block unless the project rules require it. Recheck affected behavior
  and consumers after a relevant change. Reuse a passing check only if its
  inputs and conditions still apply and the project gate does not require a
  fresh run.

Before sending a plan for review, if the request or a verified source defines a
finite in-scope list (commits, files, consumers or scenarios), reconcile the
whole source list with the plan. Each item must have a planned disposition or
an exclusion justified by the request or a confirmed contract. If acceptance
repeats a search for that list (such as old paths or removed symbols), specify
how to fix the search terms before execution and reuse those terms on the final
snapshot. Include the reconciliation result (or the missing source evidence) in
the existing review input.

Before execution, review the plan against the original request and decide what
to remove, what to merge and which check not to repeat. Each plan step names
the requirement it serves; a step that serves none signals overgrowth or
several goals.

**Checkpoint.** At block boundaries, and at the start of each session in
multi-day work, answer in the card checkpoint: which result of the original
request is still missing, and why the current work is needed for it. No link —
return to the goal; note a significant side finding in one line.

## Authors and routes

| Role | Profile |
|---|---|
| Main session | — (the parent's start model chosen in Pi; reserves are the unprofiled coordinator route in `extensions/fast-explorer-router.ts`) |
| Implementation | [`worker`](../../agents/worker.md) |
| Complex implementation | [`super-worker`](../../agents/super-worker.md) |
| Explicit Astra implementation | [`astra-worker`](../../agents/astra-worker.md) |
| Simple scouting | [`fast-explorer`](../../agents/fast-explorer.md) |
| Code research | [`explorer`](../../agents/explorer.md) |
| Deep code research | [`hard-explorer`](../../agents/hard-explorer.md) |
| Plan draft | [`Plan`](../../agents/Plan.md) |
| Plan draft review | [`plan-reviewer`](../../agents/plan-reviewer.md) by default; the external Claude lane via [claude-review](../claude-review/SKILL.md) only by an explicit owner decision for that draft |
| Docs | [`docs-reader`](../../agents/docs-reader.md), [`docs-updater`](../../agents/docs-updater.md) |
| Tests only | [`test-worker`](../../agents/test-worker.md) |
| Plan simplicity advice | [`plan-simplicity`](../../agents/plan-simplicity.md) |
| Blocker advice | [`astra-resolver`](../../agents/astra-resolver.md) |
| General-purpose | [`general-purpose`](../../agents/general-purpose.md) (no additional author permissions) |

Model, thinking level and locked fields come from each profile's frontmatter;
external Claude lanes take theirs from the `claude-review` procedure. Always
pass model and launch effort explicitly at dispatch. Dispatch mechanics —
catalog check, the `Pi quota exclusions` first line, disjoint physical
identities, reserve chains, cooldowns — live in
[routes-and-reserves](references/routes-and-reserves.md); read it before the
first dispatch in a thread and before any fallback, exclusion or independence
decision.

- Keep a small understood edit with the parent only on explicit assignment,
  with the same independence as before; ordinary spot checks and integration
  do not become the parent's own implementation. The parent, as the chosen
  starting model, coordinates scope, dispatch, physical checks, integration
  and synthesis, and delegates substantive scouting, plan drafts, production
  edits, tests and review to the existing roles by default instead of
  substituting for them. The choice of scout is
  by goal, not by volume: use the parent for an already-known spot check,
  `docs-reader` for local documentation scouting; `fast-explorer` only to
  locate or list facts (declarations, paths, literal values); `explorer` to
  explain how or why local code behaves as it does or how a direct caller
  affects it, even when the file and symbol are already known; `hard-explorer`
  for a complex contract, non-obvious chain between modules, or invariants and
  tests across several boundaries. If a
  full scouting run stays with the parent, name the reason briefly.
  Dispatching must account for all three physical lines of `fast-explorer`.
  Scouting is not a mandatory call for every read or search and not a separate
  stage; pick the scout once by depth, with no automatic
  escalation. The stock `Explore` profile is not a default route and
  not a fallback for these designated scouts. Use `worker`
  for substantial bounded implementation, `super-worker` for complex work.
  `astra-worker` runs only on an explicit parent assignment to that profile;
  there is no automatic route to
  it and it is never a fallback. Its test scope is stricter than
  `super-worker`: tests, fixtures and test helpers are read-only, with no edits
  at all, not even a behavior-preserving rename or move.
- After completed scouting, do not go straight to the author choice: only the
  parent, after every scout has finished, collects all scouting results and
  pending clarifications into one summary — contradictions and gaps stay in
  `unresolved`, not guessed away — then optionally requests a single advice
  call before implementation. The call contract, receipt, fail-closed behavior
  and answer meanings are in [jev-advice](references/jev-advice.md); read it
  before making the call. The advice on the author belongs before
  implementation; the author is never assigned after the diff. Splitting stays
  with the parent, who decides it as before. All original consent points,
  mandatory checks and review procedures keep their existing rules, including
  re-verification against the actual diff; the advice changes nothing
  mandatory and scout, reviewer profiles and routes do not change.
- Use `plan-simplicity` on explicit request, or before dependent implementation
  when a draft adds material abstraction, dependency, service, state or control
  machinery. Give it the original requirements, the current plan and decisions;
  it advises and approves nothing.
- An explicitly assigned external Claude task may use [claude-worker](../claude-worker/SKILL.md); it is a
  solo worker, never a reviewer or a fallback for a native route.
- Route choice and process evaluation follow the economics rules in
  [routes-and-reserves](references/routes-and-reserves.md).

**Plan review.** Material implementation always starts with `Plan` → the native
draft-only [`plan-reviewer`](../../agents/plan-reviewer.md) at its profile
model and effort; the canonical review tier does not by itself require a plan
or justify skipping it. Only an explicit owner decision waives this route,
recorded as `План: пропущено по решению владельца`. A standalone plan deliverable is not
implementation: `План: не нужен` with a verified reason, and the artifact is
independently reviewed under `handoff`. Read-only work and unambiguous wording
edits keep their existing rules. The external Claude lane reviews a draft only
by an explicit owner decision for that draft. Draft review
is not canonical review; a draft result does not satisfy a plan-artifact lane
in [handoff](../handoff/SKILL.md); `plan-simplicity` advice remains separate. The full procedure — draft preparation, statuses,
the `plan-reviewer` lane and the two-pass limit — is in
[plan-review](references/plan-review.md#plan-review); read it before
dispatching the draft or its reviewer. For a child Pi, replace only step 3’s
card and todo entry: record each evidence-backed `ready`, `revise` or
`incomplete` in a message in that child thread. The `ready` and consent gates
before dependent writes still apply. For the main Pi's implementation draft,
`Plan` recommends the route and `plan-reviewer` checks it in the same pass,
including its realistic counterexample (for `multi`, try missing authority or
a shared write). Include the governing [Parallel work](#parallel-work) rule
in the review assignment if the reviewer cannot read it in the reviewed root.

## Assignment

State the result first, in plain sentences, and refer to the card rather than
restating it. Separate owner requirements and verified project contracts from
implementation choices, and leave those choices to the author. A correction names
the mismatch, the requirement, contract or project rule it breaks, and the
expected result.

Every production or test assignment contains:

- original intent, one bounded result (see Blocks in [Plan](#plan)), explicit
  write allowlist and non-scope, accepted facts, checks to run and the expected
  result;
- the task-card path and an instruction to read `## Решения владельца` first; do
  not paraphrase owner decisions from memory;
- the exact path to the nearest existing project analog (found once per task by
  the parent or an explorer), plus one more only when the first does not cover a
  touched contract; if none exists, say so and let the author name what they
  followed. Project-specific components and conventions come from the
  project's `AGENTS.md`;
- no protective branches, UI warnings, flags, adapters, transition modes or mock
  plumbing invented by the parent; add them only for an existing contract or a
  concrete confirmed risk, named in the assignment;
- if another package waits for it, the smallest checked unblock result (for
  example a stable interface).

In a child Pi thread's assignment, state that it is the local coordinator:
run `Plan` → draft check and native subagents only within the assigned scope;
do not spawn threads. Record the draft review result in the child thread as
specified above, not in a second `task.md` or todo or in the shared card
(including `План: ready` and `Режим`). Include relevant owner constraints and
decisions verbatim. Return new owner clarifications verbatim in the turn report;
if they affect the contract, scope or authority, pause dependent work until the
main Pi answers. The main Pi records the clarification in the shared card and
passes the decision to all affected threads only where messaging is authorized.
Without that communication, the dependent work stays paused.

Require the child’s turn report to give one status (`ГОТОВО`, `БЛОКЕР`, `ВОПРОС`
or `В РАБОТЕ`), the exact revision and changed paths, all author and test-author
models, routes and write scopes, observed check results, local review, and gaps.
For a blocker before writes, report the blocker and state that there were no
writes; do not invent a revision or path list.

Before delegated writes, record the baseline of the authorized paths. Follow-up
changes to the same module go to the same retained author by resume, not a fresh
launch, unless that author is unavailable. Workers report blockers to the parent
and never delegate. The parent checks the actual diff against the allowlist, not
the child's claim; an out-of-scope write is a hard failure.

## Parallel work

- Parallelize only independent results with stable seams and one writer per file.
- Coupled files of one feature (types, props, DTO, the screen using them) go to
  one author after the parent fixes the contract. At most 2–3 parallel authors
  on one feature.
- Mechanical changes by a single recipe (lint, rename, import migration, swap to
  an existing component by example) may run in parallel in batches per agent,
  with one recipe, a batch size fixed in the assignment and one check per
  batch.
- A shared helper/schema/fixture gets one owner who delivers its smallest usable
  interface first; dependents start after that.
- Never hand scope still held by an active writer to another agent.
- Keep contended heavy checks and shared GUI state with one coordinator. Read-only
  preparation may overlap writes; recheck it if its source contract changes.

**Choose the route in the existing plan.** `single` uses the main Pi thread
and native subagents. It is the default; an explicit owner choice of `single`
is binding. This rule does not add planning to read-only work. `auto` asks
the main Pi to choose; `multi` expresses a preference for child threads. Neither
is a BB flag or consent. Recommend `multi` only when native subagents alone
are not a simpler route, an explicit owner request covers thread creation, and
at least two independent results each need their own role cycle, not two workers
on one feature. The [global policy](../../AGENTS.md#субагенты) does not grant
this permission. If a planner or draft reviewer cannot read the applicable owner
authorization, supply the relevant text verbatim in the assignment. The results
need stable seams, non-overlapping write
allowlists and one writer per file, including tests and parent writes. If a
gate fails, use `single`. After `План: ready` (or an owner waiver) and before
any write or write assignment, the main Pi records the route in the existing
plan. Use only `Режим: single`, with no extra routing step; for Light, put that
line in the existing plan or reply, not a new card field. For `multi`, record
`Режим: multi`, the reason and the boundaries. A waived plan stays on `single`.
Promotion to `multi` requires review of the affected plan before dispatch and
does not replace consent.

**Run an authorized BB batch.** The pilot allows at most three child Pi
threads per goal, one level deep. Only the main Pi creates threads. Before
dispatch, check that the owner request still covers the launch and verify the
existing project and environment, available slots within
BB's global and host limits, access to the shared card and inputs, and the model
and reasoning level in the target catalog. Keep all consent boundaries; do not
bypass slot limits, provision an environment or raise permissions. Use the child
[assignment](#assignment) contract for one checkable result per thread. Start
each child visibly with a title naming its result and the approved assignment:

```sh
bb provider models pi --environment "$environment"
bb thread spawn --project "$project" --environment "$environment" \
  --parent-self --provider pi --model "$model" --reasoning-level "$effort" \
  --visibility visible --parent-notifications auto --title "$title" \
  --prompt "$assignment" --json
```

Local checks and independent review of a child’s scope do not replace the main
Pi’s review of the integrated revision under [handoff](../handoff/SKILL.md).

**Reconcile results by ID.** Record each child ID from the spawn JSON in the
existing plan or checkpoint as it is returned. `--parent-notifications auto`
signals the end of a turn, not readiness. Read the short report with
`bb thread output <id>` first; open history only for specific missing evidence.
Check the report and actual diff against the [assignment](#assignment) and
allowlist. `В РАБОТЕ`, `ВОПРОС`, `БЛОКЕР` and incomplete reports (including
missing required revision, model or path information) do not close a result
or a batch. `В РАБОТЕ` does not schedule another turn. If no continuation is
active or queued, start one bounded follow-up in the same thread if authorized;
otherwise ask the owner. Before `tell`, check that explicit owner authorization covers the message and
its scope, except when answering its sender under BB's rules. Authorization for
thread creation alone does not cover messages. Apply owner restrictions or
revocation even after launch. An automatic notification
is not an owner request. Do not duplicate notifications or loop on the same
unresolved gap.

If continuation is impossible or refused, keep verified bytes and evidence and
record the gap. Return only the remainder to `single` within existing authority
and once no active or queued work can still write that scope. If release cannot
be confirmed, pause overlapping work, not independent work. Update the route
in the existing plan before launch when simplifying, and on return record what
moved to `single` and what child work is still active or queued. Mark the whole
goal `single` only once no child work remains.

Run a standalone live test only on a separate explicit owner request; this
is not an extra approval step for covered work. Use the external BB plugin
`session-metrics` to compare similar `single` and `multi` tasks end to end,
including child work, coordination, retries and review; report observed time,
token use and evidence gaps, not promised savings. Without the plugin, report
that measurement as unavailable.

## Tests

Order by default: code → check at the real boundary → tests of the final
behavior → final checks. Tests, fixtures and test-only helpers are written and
changed by `test-worker`; the production author or parent may edit a test only
for a behavior-preserving rename or move. When the requirements or an existing
contract already name the public functions, inputs and results, `test-worker`
starts together with `worker` and writes the finished tests from the
requirements; otherwise the scenarios come first from the requirements, and
the tests follow once the code is stable. A pre-existing behavioral bug needs
a regression that fails on the original and passes on the fix, with the
original preserved. The full conditions — the two-step scenario rule, RED
mechanics, unclear regression, the not-a-bug path, acceptance verification,
the `test-worker` launch chain and project-specific check requirements — are in
[tests](references/tests.md#tests); read it before planning, writing or
changing tests, and before any RED or baseline work.

## Subagent runtime

- Use native `subagent` with `inherit_context: false` and
  `run_in_background: true` for starts and resumes. State role, model, effort
  and assignment before dispatch.
- A missing, failed, cancelled or question-only child result is incomplete
  evidence, not delivered work: retry the same owner with a bounded delta, do
  not restart the whole block; stop automatic retries on a recurring failure
  or a disputed expectation. Never reload an active session or its children to
  apply changes.
- The full runtime rules — concurrency limits, waiting without polling,
  interruption reconciliation, codemode batching and result brevity — are in
  [subagent-runtime](references/subagent-runtime.md#subagent-runtime); read it
  before the first dispatch or resume in a thread and on any failed or
  interrupted child.

## Blocker recovery

For a real blocker (not an expected negative probe), consult `astra-resolver`
before ending or asking the owner, with the failure evidence, prior attempts,
owner, scope and permissions; when the only missing input is the owner's
decision, business rule or consent, ask directly and continue other authorized
work. A direct successor for a lost author is new work under strict
conditions, never a resume or an approval transfer. The full rules — resolver
scope, successor conditions and ordinary recovery — are in
[subagent-runtime](references/subagent-runtime.md#blocker-recovery); read it
on a real blocker.
