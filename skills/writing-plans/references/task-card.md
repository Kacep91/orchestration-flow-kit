# Task card

One private card per independent material goal:
`~/.pi/task-storage/<YYYYMMDD-slug-uuid8>/task.md`, task directory mode `0700`,
plus one native todo as the only outcomes list. Put
`Карточка задачи: <absolute-path>/task.md` on its own line once: in the first
ordinary work message and in the first todo description. Do not repeat it in
later turns or later todo items.

The card holds: absolute target/project path and goal; verbatim requests and
clarifications, separate from parent conclusions; a `## Решения владельца`
section where each owner clarification about style, patterns or task decisions
is appended verbatim when received; scope and non-scope; criteria; authority;
decisions; current checkpoint. Logs, scratch and review artifacts live beside it
under the same task directory. When a review level is chosen, record it on its
own line as `Уровень ревью: Light|Medium|Strong` (append a new line if it
changes).
Before the first writing assignment or a direct edit by the parent, record
the plan entry decision on its own line as `План: ready`,
`План: пропущено по решению владельца` or `План: не нужен (<verified reason>)`.
For `не нужен`, record the verified reason the task is not implementation:
read-only work, an unambiguous wording edit, or a standalone plan deliverable
where the plan itself is the requested result — such an artifact still gets
independent review under `handoff`. A material implementation task records
only `План: ready` or, by an explicit owner decision,
`План: пропущено по решению владельца`. Append a new line if the decision
changes.

For Light work the card holds only the path and goal, the verbatim request,
`## Решения владельца`, the write scope, the review level, the plan entry
decision, any `Scope +` lines and the checks with results. Do not copy the diff,
subagent reports or the packet into it.

An owner clarification that adds a criterion, a surface, an external boundary
(a test environment, live data or an external service) or an operation requiring
consent gets a `Scope +: …` line next to the verbatim quote. Re-evaluate the
review level and plan entry decision, and report the outcome to the owner in
one line. Pause only the dependent step until the plan delta is settled. A
clarification that leaves criteria, paths and authority unchanged and does not
expand scope needs only the verbatim quote.

Continue the same card for the same outcome in the same thread. A new
independent goal gets a new card that links the previous one by absolute path.
Append new instructions; replace only the checkpoint; never rewrite earlier
review artifacts. When resuming without a locator, search only
`~/.pi/task-storage/*/task.md` and verify the request; never scan HOME or network
shares recursively. Do not create extra plan, status, backlog or evidence workflows.
An approved plan authorizes only its explicit scope; "plan only" authorizes no
implementation.
