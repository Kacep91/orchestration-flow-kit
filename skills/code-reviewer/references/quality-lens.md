# Core Review Quality Lens

Use this lens inside the one selected correctness review. It does not create a
second reviewer, quality companion, or verdict.

## Goal and oracle

- Restate requested behavior and non-scope from the supplied evidence; identify
  the authoritative requirement or stable contract before treating current
  implementation output or an old test expectation as correct.
- Identify an independent oracle: focused test, type/build check, runtime
  observation, stable contract, or deterministic example. Resolve conflicting
  expectations from their source before declaring a regression.
- Check that tests assert behavior rather than implementation details or mocked
  self-confirmation.
- For authored/changed tests, check that the test author's model differs from
  every production author in this revision, including the parent. A production
  author or the parent may only rename or move tests without changing behavior
  (symbol name, import path, file location); any change to inputs, mocks,
  fixtures, conditions, the checked element or expectations by them is a finding.
  Check behavioral RED/GREEN for a pre-existing bug, or its exact limit.
  If mutation probes were selected, check isolated current copies, meaningful kills
  and separately reported survivors/equivalents/errors/timeouts/gaps. Expected RED
  and diagnostic mutations are not acceptance PASS. Sufficient existing proof needs
  no extra tests, paired author, verifier or mutation score gate.
- Treat missing evidence as a gap; tool success alone is not proof.
- Before reporting a material finding, try to disconfirm it: trace relevant
  callers and guards, check contradictory evidence and competing explanations,
  and compare the behavior with the authoritative contract. A finding must remain
  reproducible or follow unambiguously from code/contract after this check; record
  unresolved uncertainty as a material proof gap, not as a defect.
- A request for more tests must name a plausible uncovered defect, the smallest
  sufficient real boundary, and why existing evidence is inadequate. Reuse
  sufficient evidence; another test layer needs a distinct risk. Preserve
  required task/repository checks. For a test removal, name the surviving
  assertion that protects the same behavior in the same implementation, or
  establish that the contract no longer applies. Equal coverage percentages
  alone do not establish equivalent protection.

## Change surface

- Trace each changed behavior-bearing symbol, policy/configuration contract, or
  public boundary through relevant callers or consumers.
- Verify inputs, outputs, errors, state transitions, ordering, cleanup, and side
  effects at changed boundaries. Check the affected invariant beyond a single
  example: relevant flag entry points, late failures behind success markers,
  cancellation/cleanup, or distinct implementations behind similar tests.
  Stay within the changed contract and its affected consumers.
- Look for weakened types, validation, accessibility, security, data
  protection, meaningful errors, or test assertions.
- Inspect generated or mirrored artifacts only when the task owns them.

## Data and operation invariants

Apply these questions only to changed contracts and affected consumers; they
create no blanket refactor, test layer, or additional review pass.

- Can the data model represent a forbidden business state? Where a concrete
  invalid combination matters, prefer a discriminated union or another existing
  domain representation over independent flags. Do not introduce types for style
  or treat static types as runtime validation.
- Where does external API, storage, or user input become trusted domain data?
  Validate and normalize at that trust boundary; a type assertion is not a check.
  Reuse the validated representation internally instead of repeating identical
  parsing. Retain checks for new trust boundaries, authorization, mutable state,
  and invariants that can become stale; do not remove guards merely as duplication.
- Does one business fact or rule have multiple independently maintained owners?
  Identify the authoritative source and affected consumers before proposing
  consolidation. Similar-looking code is not evidence of the same domain rule
  and does not by itself justify a shared helper.
- For changed state, async calls and operations with effects, walk the order of
  events: a late or failed response, a repeat, a cancel, old data arriving after a
  new action, failure between effects. Can one of them overwrite newer state,
  duplicate an effect, lose progress or report success too early? Check the
  required final state. Do not demand idempotency from every function or add
  retries without a requirement.

## Function and system complexity

Inspect local readability and total system cost: obscured branches or state
combinations, cycles, duplicated rules, second sources of truth, broad change
surface, and helpers/layers/types/dependencies/flags without a current caller
or requirement. Consider dependencies, file navigation, and hidden usage
conditions a reader must track. A metric or line count is only an inspection
trigger, never a finding by itself.

## Replacement-first findings

Before reporting complexity, try in order:

1. delete unneeded behavior;
2. reuse repository prior art;
3. use native or standard-library behavior;
4. remove speculative flexibility under YAGNI;
5. shrink to an equivalent local implementation.

Report only when the replacement preserves requested behavior and materially
reduces defect risk, maintenance cost, or cognitive load. Include the exact
target, impact, evidence, and replacement, explaining the complexity it removes
and the contracts it preserves. Decomposition preferences without concrete
impact are nonblocking observations, not findings.

When an objective defect recurs and is cheaply detectable, recommend one
repository-native check. If it becomes authoritative, remove duplicated prose
enforcement rather than keeping two sources of truth.
