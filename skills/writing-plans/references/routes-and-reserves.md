# Routes and reserves

Read this reference before the first dispatch in a thread and before any quota
fallback, exclusion or independence decision.

## Dispatch

- Confirm the exact model is in the catalog (`pi --list-models`) and pass model
  and launch effort explicitly. Model and thinking level for profiled roles
  come from the profile frontmatter (`model`/`thinking`); locked fields are
  fixed by the loader. External Claude lanes take their model and effort from
  the [claude-review](../../claude-review/SKILL.md) procedure.
- The quota router only continues the same Pi session when a confirmed
  subscription error arrived before content; no replacement task, tools
  replay, or paid API. Report an exhausted route.

## Independence and exclusions

- Before dispatch, keep production/config/policy authors, the test author and
  independent reviewers on disjoint physical model identities, including the
  parent if it writes and all still-permitted fallbacks of in-flight roles.
  Compare final model IDs (aliases of the same physical model across
  subscriptions are one identity). Fresh context does not create independence.
- Put `Pi quota exclusions: <model-id>, <model-id>` on the first line of the
  native assignment, or `Pi quota exclusions: none` only after checking no
  exclusion applies. Pin the primary separately: the router does not select
  it. Without this first line the router allows same-model aliases, read-only
  scout routes, and the unprofiled coordinator route (the parent's start
  model), but not cross-model fallback for an author. The coordinator route
  does not authorize production authorship; for explicitly approved parent
  authorship, supply the exclusions against the other authors and reviewers.
  Keep the exclusions on amendments; record the selected candidates and quota
  gap, not provider error payloads. Models reserved for the tests-only chain
  are excluded from concurrent production while they are reserved for tests. A
  cross-model continuation remains the same session, not a new independent
  author.

## Reserves

- Model and effort for a role come from `agents/<role>.md` in the active Pi
  agent directory; reserve chains are executable in
  [fast-explorer-router.ts](../../../extensions/fast-explorer-router.ts)
  (`reserves()`) and are not restated here.
- The applicable chain is verified in `reserves()` before every dispatch that
  may fall back: ordinary CC/GO roles, `test-worker`, the unprofiled
  coordinator (the parent's start model), `simplicity-review-prepass`, the draft-only `plan-reviewer`,
  and the fixed canonical reviewers that have no cross-model reserves.
- `scout/fast-explorer` is a virtual route: its fixed chain is `scoutLines` in
  the same extension, selected in the virtual `route` and as
  `configuredReserves` when the session model is the scout — `reserves()` does
  not define it. Verify the scout chain there before dispatching the scout.
- The router skips candidates without the required inputs, reasoning level,
  subscription, or independence. Processes sharing the private Pi directory
  use the same provider cooldown until the confirmed reset, or for 15 minutes
  when the provider gives no reset. The cooldown file contains only provider
  and reset time; no credential lookup or paid alternative.

## Route economics

- Choose routes by total time to a verified result, including handoffs, review
  and rework; do not invent prices, savings or fixed thresholds. When
  evaluating a process change, compare similar tasks using existing thread and
  review evidence. In the existing report, include time from request to
  verified handoff, number of owner interventions, and share accepted without
  a return for rework; mark missing data. Report subscription usage only if
  observed; Pi token counts are not a cost estimate.
