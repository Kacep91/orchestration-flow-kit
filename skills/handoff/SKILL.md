---
name: handoff
description: Parent procedure for independent review - tiers and lanes, the review packet, revision binding, synthesis, repair and round limit; reviewers use code-reviewer.
---

# Reviewer Handoff

[Fast in `AGENTS.md`](../../AGENTS.md#fast) is a separate exemption from this
procedure, including the prepass and independent review. It applies only to
work eligible under that rule and does not waive outstanding review obligations.

Every material integrated revision (code, config, policy, skills, profiles, test
expectations, business documentation) gets one independent review group after
its affected checks. No review for read-only answers or for unambiguous wording
edits that change no meaning, behavior or authority (see `AGENTS.md`). The size
of a change never exempts it: one line can remove a permission check.

The author and the parent never review their own work. Let A be every model that
authored production, config or policy in this revision, including parent and
child-thread contributions. Independent lanes must not share a physical model
with A, any test author, or another canonical lane. Compare final model IDs,
not provider labels; aliases of the same physical model across subscriptions
are the same identity. Do this before each dispatch or reserve, taking
in-flight candidates into account. Fresh context does not create independence.

For delegated [Pi threads](../writing-plans/SKILL.md#parallel-work), only the
main Pi owns formal rounds (`review-rN/`) for the shared goal. Children run
local checks and independent review within their scope, without allocating
rounds in the shared card directory. After reconciling every child report,
the main Pi runs the affected integration checks, the prepass and canonical
review on the exact integrated revision, including all author and test-author
models in the independence check. Child results are evidence, not acceptance
of the integrated revision.

## Tiers and lanes

Light: a bounded local change. Medium: wider callers or integration. Strong:
money, permissions/auth, personal or financial data, security, shared contracts,
or policy that changes authority or gates.

| Tier | Lane(s) |
|---|---|
| Light | [`simple-code-reviewer`](../../agents/simple-code-reviewer.md) |
| Medium | one lane: external Claude Medium via [claude-review](../claude-review/SKILL.md) |
| Strong | [`astra-reviewer`](../../agents/astra-reviewer.md) + external Claude Medium |
| Plan artifact | one external Claude Medium lane; after confirmed subscription quota choose an independent native Codex lane; otherwise unavailable means `incomplete` |

Lane models and efforts come from each profile's frontmatter; the external
Claude lane takes its model and effort from the `claude-review` procedure.

Two distinct Medium cases:

- *Confirmed subscription quota* — only with the runner's `subscription_quota`
  metadata from [claude-review](../claude-review/SKILL.md): dispatch an
  independent native lane, `code-reviewer` or `astra-reviewer`, whichever is
  independent and not already assigned. A bare 429 or `rate_limit` is not
  confirmation.
- *Other unavailability* — dispatch or reachability failure, or a runner
  failure category from the availability rule below, before any substantive
  result: finish with the native `code-reviewer` lane under that rule. If no
  independent line can run, record `incomplete`.

- Compare A against the `model` in the frontmatter of the canonical profile
  being dispatched: a match means the lane is not independent. When the model
  of the Light or Medium native profile is in A, the lane is `astra-reviewer`
  if independent; when the model of `astra-reviewer` is in A, the Strong
  native lane may use `code-reviewer` if independent; never launch a
  conflicting lane just to fill a slot.
- The GLM identity is not a canonical reviewer, including for a standalone
  plan artifact. The draft-only `plan-reviewer` in
  [writing-plans](../writing-plans/SKILL.md) does not replace a canonical lane.
- Canonical reviewers do not change provider or model inside Pi. The parent
  explicitly replaces a quota-rejected lane on the same packet, only before
  a substantive result. For the external Claude lane, the replacement on
  confirmed quota is the Medium rule above. For a confirmed native Codex
  quota, use the external Claude Medium lane if not already assigned; if the
  Codex subscription itself is blocked, another model on that subscription
  does not bypass the block. No DeepSeek identity, no GLM identity and no author
  model may replace a canonical lane. Pass the same checks, scope and packet;
  save the failed attempt and replacement selection. Bare 429 or `rate_limit`
  is not confirmation. Strong requires two independent lanes on this path;
  if no distinct line can run, record `incomplete`. This prospective rule
  does not retroactively change the rules of a pinned review.
- Confirm the model in the catalog and pass model and effort explicitly. No
  silent substitution. DeepSeek screens only as described below,
  never in the canonical group. Legacy or unused profiles are never fallbacks.
- The owner may add or remove participants or set the order for a specific
  review. Record it in the card. The group stays nonempty and independent of A; a
  removed lane is not a pass.

## Mini-review before canonical review

Before the first canonical review and before a canonical delta, the parent runs one advisory sweep on the stable, integrated change. No sweep for work exempt from review and no separate Sol-only repair pass. Give each participant the same immutable diff/snapshot, original intent and available check evidence, but only its assigned aspect. Run five `code-reviewer-prepass` aspects, six if the sixth applies, at the
profile's model and effort, fresh context, read-only; never reuse the test
author's session. Run the applicable aspects in parallel within available slots (queue the remainder).

1. Missed requirement or out-of-scope change.
2. Caller, type or data-contract mismatch.
3. State transition, stale result or error path.
4. Local inconsistency with an existing project pattern; for non-code changes, also a needless branch in the proposed flow.
5. Missing evidence for changed behavior; never count a model's opinion of its own tests as independent verification.
6. A change-specific boundary, e.g. accessibility for UI, permissions or data handling; do not invent a risk to fill the slot.

For a code change, add one `simplicity-review-prepass` (fresh context,
read-only) in the same parallel sweep. It takes over the search for needless code branches from aspect 4 and looks more broadly for a smaller equivalent solution. Ask for the smallest concrete replacement and evidence that it preserves required behavior and affected contracts. Before a canonical delta review, include it only if the delta itself changes code. Never reuse the test author's session. On confirmed quota its reserve chain runs in
`extensions/fast-explorer-router.ts`, excluding any conflicting physical model
in the native assignment. When the same physical
model already authored the material under a prepass check,
mark that check as an advisory evidence gap rather than independently verified;
keep the applicable sweep on material it did not author.

Add one `architecture-review-prepass` (fresh context, read-only) in the same sweep only for a feature or complex bug fix that introduces or materially changes a mechanism, component boundary, dependency direction, or cross-component state ownership. This is an extra aspect, not a replacement for any prepass participant. Task label, diff size and review tier alone do not trigger it. A new mechanism qualifies even inside one component: adding request deduplication qualifies, but correcting a condition in existing deduplication without materially changing the mechanism or an architectural relationship does not. Wording and formatting changes do not qualify. On a canonical repair delta, include it only if the delta itself meets the trigger, not simply because the original change did. It is advisory even when the change was authored on the same model; model overlap is not independent evidence and never changes the canonical lane selection.

For plans/policy apply the prepass questions to the stated steps, consumers, decision boundaries and evidence, not imaginary runtime behavior. On repair use only the delta, open findings and their affected callers. Overlap the sweep with already required checks when both can use the same stable bytes. Wait before canonical dispatch; if a sweep invocation is unavailable or inconclusive, note the gap, never substitute a model or claim a pass. A prepass cannot waive a mandatory check, block on taste, produce a group receipt, or approve any work. The parent verifies and deduplicates observations, routes confirmed fixes to their owners, rechecks affected behavior and freezes the final bytes for the independent canonical group. Do not recursively screen a screen-triggered repair. For `review_round.py stats --flow`, after canonical dispatch save its observed `canonical_started_at` and the observed `checks_finished_at` and `prepass_finished_at` (UTC ISO timestamps) with the pinned `packet_sha256` in `review-rN/flow-timing.json`. Use the final affected checks and the end of the whole sweep, including the simplicity and architecture aspects when run; omit unknown times. This is timing evidence only; never edit a pinned packet or delay canonical review to collect it.

## Packet

When changing the review method or routes, first preserve and verify these five
files against their pre-change sources in a private baseline directory, with
paths relative to `skills/`:

- `code-reviewer/SKILL.md`
- `code-reviewer/references/quality-lens.md`
- `handoff/SKILL.md`
- `claude-review/SKILL.md`
- `writing-plans/references/plan-review.md`

Pass the physical baseline directory (an absolute path with no symlinks) as
`--method-baseline <directory>` to `packet` in every revision mode for such a
change. `packet` refuses revisions that include these method files without a
baseline. The parent still checks for route changes elsewhere and verifies the
baseline: a candidate never approves itself. Include any other necessary
pre-change rules in the packet text before pinning it, not as external links.
For other revisions, `packet` uses the installed `code-reviewer/SKILL.md` and
`code-reviewer/references/quality-lens.md`.

Freeze the revision after integration and affected checks:

```sh
R="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/skills/handoff/scripts/review_round.py"
python3 -B "$R" freeze --task-dir <task-dir> --round <N> --target <repo-or-dir> [--paths ...] [--deliver <work-tree>]
(set -C; python3 -B "$R" scaffold --task-dir <task-dir> --round <N> > <task-dir>/review-rN/packet.md)
python3 -B "$R" packet --task-dir <task-dir> --round <N> --file <task-dir>/review-rN/packet.md [--method-baseline <directory>]
```

In a shell outside Pi, set `PI_CODING_AGENT_DIR` to the absolute path of this
slice if it is not installed at the default location.

`scaffold` prints the accessible reviewer input paths and copies the card's
owner decisions verbatim when their section can be isolated safely. Otherwise,
fill its `<!-- fill -->` placeholder with just the verbatim decisions. `packet`
refuses a packet that still has a placeholder. `set -C` in the subshell makes
the shell refuse to overwrite an existing packet before `scaffold` runs; never
regenerate a pinned packet.

The revision identity is HEAD, scope and the diff including untracked files (Git),
or a file manifest under `--paths` (non-Git). For a repository reachable only
through a remote Git wrapper, pass `--head <full id>` and `--diff-file <diff>`
produced by the wrapper; `packet`, `verify` and `record` then need both produced
again from the remote tree, never a saved copy. The automatic baseline check
recognizes Git diff headers with `a/` and `b/` or without path prefixes. For
local Git it also recognizes mnemonic prefixes and the configured source and
destination prefixes, without changing the frozen diff.
`packet` pins the one packet file all lanes of the round receive; run it after
writing the packet and before dispatching any reviewer. Changing the packet afterwards (new requirements, an evidence
supplement) needs a new round; `verify` and `record` refuse an edited packet.
Keep the reviewed files unchanged until all lanes settle; work outside them may
continue. When writes to the work tree during review are unacceptable or other
writers cannot be excluded, review an isolated copy: freeze the copy as
`--target` with `--deliver <work tree>` and point the lanes (`--cwd` for Claude)
at the copy. `verify` then also checks that the work tree to hand over still
matches the reviewed copy; if it does not, the review does not transfer to it.

`packet` creates `review-rN/scratch/inputs` without following symlinks or
reusing an existing inputs directory. It copies the governing method (keeping
its relative paths) and writes either `revision.diff` (Git or remote, checked
against the frozen diff hash) or `manifest.json` (files mode, just the frozen
manifest). Copies are read-only (`0400`) and their hashes are pinned in
`packet.json` alongside the revision and packet hashes. Verification requires
exactly the pinned files and their directories under `inputs`. Keep all probes
outside `inputs` but within `scratch`. If publication is interrupted after
`inputs` was created, use a new round rather than reusing those inputs.

The packet (inline for Light; one file in `review-rN/` shared by all Medium/Strong
lanes) contains:

- the original request and the verbatim text of `## Решения владельца`, kept
  apart from parent conclusions, with no request to open the private card;
- what changed and non-scope; the diff or manifest path under `scratch/inputs`;
- relevant callers, contracts and unchanged consumers the change relies on;
- each check with its command and observed result, the real boundary it
  exercised and mock limits;
- every author and test-author model, route and actual write scope, including
  contributions from child threads;
- for a pre-existing bug, RED on the original and GREEN on the fix, or the gap;
- browser/runtime evidence or "not applicable" (by scope, not by missing access);
- known gaps and residual risks.

Do not give lanes different packets or truncate evidence. Hand-written packets
use the same `scratch/inputs` paths as `scaffold`. For a baseline, explicitly
name the pinned pre-change files there that the reviewer needs. Refer to
project files under the reviewed root, not to the private card, the installed
method, the original frozen diff or other paths outside the reviewer's access.

Run `review_round.py verify --task-dir <task-dir> --round <N>` (with fresh
`--head`/`--diff-file` in remote mode) before dispatch, when all lanes settle
(before any repair), and before final handoff. For a newly pinned packet,
require `packet_unchanged` and `inputs_unchanged` to be true. Legacy pinned
packets keep their original verification and are not rewritten. If verification
fails, stop and inspect before dispatching or using results. A changed or
missing pinned input blocks `record` just like a changed revision, delivered
tree or packet. Freeze a new round for changed evidence.
Tests added after an earlier round belong to the final revision and are reviewed.

## Results and synthesis

- A finding means `needs_changes`. A failed, missing, malformed, cancelled or
  question-only result means `incomplete`. A missing mandatory check means
  `incomplete`, not "accepted with a note". Never vote; never move an approval to
  different bytes.
- Optional advice never creates a round; blocking classes are defined in
  [code-reviewer](../code-reviewer/SKILL.md).
- Availability outside the confirmed-quota replacement rule above: in a
  two-lane group, if one lane is genuinely unavailable before
  producing a substantive result (dispatch or reachability failure; Claude
  failure category `authentication`, `model_unavailable`,
  `service_unavailable`, or `unknown` with `error_envelope: true`; a timeout does
  not count while the runner does not record confirmed cleanup; a native lane
  needs its dispatch failure saved as a basis file in `review-rN/`), the other
  lane may finish alone
  with a substantive no-finding result on the exact revision. Prior findings stay
  open until verified. Both unavailable means `incomplete`. A finding or a
  malformed result is never "unavailable".
- Save each lane's result in `review-rN/` as one JSON object
  `{"status", "findings", "evidence", "residual_risks"}` (native lanes return it
  in this shape, Claude's runner writes it). After synthesizing the round, write
  its receipt. `record` first runs the same check as `verify` and refuses a
  changed state, then refuses a status the rules forbid (a finding under
  `accepted`, a result that does not match its lane, runner metadata from another
  thread or packet or that the metrics reader would drop, an unpublished run
  backing a result). Lane ids are fixed: `opus` (external Claude, runner metadata
  required), `astra`, `sol`. The task directory must be a valid card under
  `~/.pi/task-storage/`:

```sh
python3 -B "$R" record --task-dir <task-dir> --round <N> --status accepted|needs_changes|incomplete \
  --lane opus:needs_changes:opus.json:opus.json.meta.json --lane astra:accepted:astra.json \
  [--unavailable opus | --unavailable astra:<basis-file>]
```

  `--unavailable` names a lane that produced no result and that the availability
  rule above covers: `opus` is judged by its runner metadata, a native lane by
  its basis file.

`record` does not need the BB `session-metrics` plugin. The optional
`scripts/plugin_receipt_check.ts` checks compatibility with a separately
available plugin checkout and its installed `vite-node` and Plugin SDK. If that
boundary is unavailable, report compatibility as not checked; a local receipt
is not evidence that the external reader accepted it.

## Repair and round limit

Merge duplicate findings by the violated invariant without dropping any lane's
evidence. Before repair, check each finding against the requirement and the exact
revision. The parent may dispute one only with evidence: a contract, an owner
decision, code that makes the trigger unreachable, or a run. A disputed finding is
not repaired yet and stays open until the lane that raised it withdraws it in the
next round; the parent never closes it alone, and an unavailable lane does not turn
a dispute into acceptance. Give one bounded repair to the same author; fix the invariant at every
affected place, not only the reported line; run the affected checks; freeze the
next round. Delta review covers the change and affected contracts, not a
blanket re-review. Use the same bounded mini-review on the repair delta before the canonical reviewers resume. A missing repair, unsupported check claim or still-broken caller belongs to its corresponding aspect, not to an extra review round.

When a round was recorded `needs_changes`, the next packet opens with
`## Закрытие замечаний`. For every finding, named `LANE#INDEX` (1-based, from the
result files in that round's receipt; merged duplicates are listed together):
what was violated → what changed → where else the same case was checked → the
evidence; or `оспорено` → the evidence. Write each disposition on one line as
`- astra#1, opus#2: violation → repair → where checked → evidence` or
`- astra#1: оспорено → evidence`. Keep the colon after the ID list. The section is that exact level-2 heading outside code fences and ends
at the next level-1 or level-2 heading. `packet` refuses the packet if a finding
is not named there or a result no longer matches its receipt; whether a finding is really closed is the
reviewer's call. This replaces a free-form repair summary.

After four review rounds of one task, stop automatic rework; `freeze` refuses
round 5 or later without `--owner-continue "<owner's decision>"`, which is kept
in `revision.json`. Report to the owner the remaining defects, missing checks
and options to continue. A result with unmet criteria is not declared done.

Reviewers may ask for decision-critical evidence: add one supplement to the
packet and ask only affected follow-up questions. Changed requirements are a new
revision.

## Lanes in practice

- Native reviewers start with `run_in_background: true`; delta review resumes the
  same reviewer.
- External Claude has no session: a retry or delta is a new invocation on the
  same lane with a new output path; earlier results are kept.
- Content review does not fail because commit or push is not yet authorized; a
  deploy request is not merge authority.
