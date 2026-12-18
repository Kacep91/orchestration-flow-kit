# Plan review

Material implementation always starts with `Plan` → the native draft-only
[`plan-reviewer`](../../../agents/plan-reviewer.md), including small material
changes; the canonical review tier does not by itself require a plan or
justify skipping it. Only an explicit owner decision waives this route,
recorded in the card as `План: пропущено по решению владельца`. A standalone
plan deliverable — the plan itself is the requested result, not
implementation — records `План: не нужен` with that verified reason, and the
artifact is independently reviewed under
[handoff](../../handoff/SKILL.md). Read-only work and unambiguous wording
edits keep their existing rules. The external Claude lane reviews a draft only
by an explicit owner decision for that draft.

1. After the necessary search, give `Plan` the card, verified boundaries and
   nearest analogs. It drafts the plan; it does not implement it.
2. Review the draft on one lane. Whichever lane the draft goes to — the
   native [`plan-reviewer`](../../../agents/plan-reviewer.md) by default, or
   the external Claude lane by an explicit owner decision for that draft — the
   assignment is self-contained: the exact draft, the original request,
   verbatim `## Решения владельца`, verified boundaries and any material
   needed to judge the draft that the reviewer's file tools cannot reach.
   Do not send the whole card or ask the reviewer to open it or other paths
   outside the assignment and the reviewed root. When the draft changes
   review method or routes, include the relevant verified pre-change text in
   the assignment; the proposed version does not govern its own review.
   - Native lane: dispatch the `plan-reviewer` — its own profile, distinct
     from `Plan` and every other draft author. Put every draft author's
     model on the first-line `Pi quota exclusions:` so the quota router can
     use only an independent reserve. The native reviewer returns `ready`,
     `revise` or `incomplete`. If independence from every draft author cannot
     be established, if there is no independent line, or if the reviewer
     cannot run or its route is exhausted before a substantive result, record
     `incomplete` and follow
     [Blocker recovery](subagent-runtime.md#blocker-recovery).
   - Claude lane: send the same self-contained assignment through the
     trusted runner as one `--task-file` (see
     [claude-review](../../claude-review/SKILL.md)); its `accepted` /
     `needs_changes` / `incomplete` result maps to `ready` / `revise` /
     `incomplete` for this draft. A failed run never counts as a review: if
     the lane produces no substantive result, record `incomplete` and
     follow [Blocker recovery](subagent-runtime.md#blocker-recovery); do
     not return to the native lane without the owner's decision.
3. Record the evidence-backed `ready`, `revise` or `incomplete` result in the
   existing card and todo. Resolve confirmed blockers with the same `Plan`
   and send the revised draft to the same reviewer. Start the affected
   implementation only after `ready` on that material revision and with the
   required consent. Review later material changes, including parent edits,
   before dependent work. After two automatic passes, stop and ask the owner
   about remaining blockers.

This is draft review, not canonical review; a draft result does not satisfy a
standalone plan-artifact lane in [handoff](../../handoff/SKILL.md).
`plan-simplicity` advice remains separate.
