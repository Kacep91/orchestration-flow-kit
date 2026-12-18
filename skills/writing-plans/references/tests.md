# Tests

Acceptance order: code → check at the real boundary (browser, request) → tests
of the final behavior → final checks; the real-boundary check runs before the
final tests start. This is the acceptance sequence, not the authorship
schedule. Once the implementation is stable, tell the
owner what they can preview and which checks and review are still pending.
Continue authorized tests and review without waiting for feedback. Pause only
where the owner asked you to wait or the next step requires their decision.
Choose checks by changed behavior, not file type. Do not add a test when sufficient existing evidence covers the behavior.
Test plumbing (mocks, mock modes, switches) is not a test goal by itself. Config,
text or layout are tested when behavior depends on them (API selection, a
computed amount, an overlapped button). Mock external dependencies, never the
behavior under proof.

**Test author.** `test-worker` writes and changes tests, fixtures and test-only
helpers. Name the order in the assignment.

**One pass** when the requirements or an existing contract already name the
public functions or elements, inputs and results: start `worker` and
`test-worker` together once the plan entry decision is `План: ready` in the
card, or the owner explicitly waived it as
`План: пропущено по решению владельца`. `test-worker` writes the finished
tests from the requirements, without a separate scenario list and without
reading unfinished code. When both finish, the parent runs the suite; a wrong
test returns to `test-worker`, wrong code to `worker`. The check at the real
boundary still happens before review.

**Two steps** when the interface is still being designed:

1. Scenarios first: from the original requirements, without the new
   implementation, the scenario list goes to the parent for the card: each
   changed outcome with its inputs and the expected observable result at the
   user boundary, including outcomes that do not change state; when a result
   depends on state, the initial state and the expected transition.
2. Tests later: once the code is stable, it writes the tests and may read the
   implementation to integrate them. Expected values still come from step 1 and
   the requirements, never from current output.

In either mode, cover every changed outcome and transition from the
requirements — including outcomes that do not change state — and use an
existing scenario where one exists; the one-pass mode adds no separate
scenario list.

The production author or parent may edit a test only for a behavior-preserving
rename or move: a symbol name, an import path, a file location. Any change to
inputs, mocks, fixtures, conditions, the checked element or expectations changes
the scenario and goes to `test-worker`. Test fixes return to the same test author;
one owner per shared test file. Say why in one line if test changes duplicate a
risk already covered instead of each test covering a separate risk; it is a
signal, not a ban.

**Pre-existing behavioral bug** (the original violates an established
requirement or previously correct behavior): `test-worker` writes the regression
from the bug description; it must fail on the original for the expected reason
and pass on the fix. Production does not wait for it. Preserve the original
first: a pinned Git revision is enough for clean tracked files; copy dirty or
untracked originals into the task directory. Never reset, stash or revert the
shared work tree to get RED, and check that RED actually ran the original code
with its own dependencies, not the repaired code from the work tree. Reuse an existing failing test as RED. Only if
replaying the original after the edit is technically impossible, get the
smallest RED before editing that source and record why. Isolated wording or
visual defects with no logic, state or data effect may use a manual
before/after, unless a project gate requires an automated check.

**Unclear regression.** If a check fails and its origin is unclear, reuse
matching baseline evidence or run the same check once on the isolated original
code and its dependencies in comparable conditions. Do not disturb the shared
checkout or run the full baseline by default. Record the source, command,
conditions and result in the existing card. Call it pre-existing only when the
original fails for the same reason; otherwise distinguish a confirmed new
regression from an unresolved comparison. This neither replaces RED/GREEN for
an in-scope bug nor turns a required failing check into a pass.

**Not a bug path:** a new feature, an owner-approved requirement change, or a
defect introduced and fixed inside the unfinished task needs no original RED;
it needs meaningful checks and a final GREEN on final bytes. A proven-safe
formatter diff does not require repeating RED.

**Independent acceptance verification** is used only for a concrete evidence gap
or on request: an observation-only `worker` with an empty write scope, or
`test-worker` if tests are written. Expected outcomes come from the requirements;
the verifier never repairs production and reports verified, failed and
unverified criteria. It supplements review and never replaces it.

`test-worker` launches on its profile model; the same-session reserve chain is
the tests-only line in `extensions/fast-explorer-router.ts`, and the physical
effort is selected after changing model and must be supported by the model. Run
the independent-model check for the entire allowed chain before dispatch. If it
is exhausted, use blocker recovery; never substitute silently. DeepSeek screens
only in the advisory mini-review profiles in `handoff`, never as a canonical
reviewer. The test author follows [test-writer](../../test-writer/SKILL.md) and
uses the environment and commands required by the project. If the required
procedure is unavailable, report the checks as not performed; do not substitute
an unauthorized local run.
