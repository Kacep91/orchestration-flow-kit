# Change Review

Review is not a second planning system. It checks one completed task revision:
whether the result stays within the approved boundaries, whether related
behavior still works, and whether the evidence is sufficient. A reviewer should
not reconstruct the task from chat history or read the whole repository without
a reason.

## When Review Runs

| Mode | What happens | Possible result |
| --- | --- | --- |
| `fast` | Mandatory Sol Low `simple-code-reviewer` lane in wire mode `simple`. | `accepted`, `needs_changes`, or `incomplete` |
| `guarded` | Sol High plus DeepSeek V4 Pro Max in wire mode `ordinary`. | `accepted`, `needs_changes`, or `incomplete` |
| `strict` | Sol High plus DeepSeek V4 Pro Max plus GLM 5.2 Max in wire mode `strong`; pre-mortem is separate. | The group validator's decision |

Here a **lane** means one selected reviewer execution, and **wire mode** means
the result protocol that lane must use. The owner may explicitly waive a local
review step. That decision is recorded as `OWNER_OVERRIDE` or
`SKIPPED_BY_OWNER`, never as `PASS`.

## What The Reviewer Receives

The reviewer receives one prepared packet containing:

- `task_id`, `revision`, package, and permitted change scope;
- acceptance criteria and explicitly excluded work;
- the accepted worker result in `ofk.worker-result.v2` format;
- the actual changed files and the complete in-scope diff;
- exact check commands, exit codes, and evidence locations;
- relevant contracts, callers, and tests;
- browser evidence or an explicit `NOT APPLICABLE`;
- known gaps and remaining risks.

The reviewer is read-only. Every finding must identify a location, a concrete
risk, supporting evidence, and the smallest reasonable first fix. Findings are
ordered by severity. Unverified assumptions and matters of taste must not become
findings.

The packet is built by `skills/handoff/scripts/update_review_packet.py`. Machine-
owned sections come from the task JSON, accepted result, and diff; task-specific
context is supplied separately. The updater preserves the file's structure and
unchanged sections and publishes the update atomically.

The lifecycle is mode-sensitive: a `fast` task uses its complete `task.json`
without `plan.md` or a separate approval artifact, while `guarded` and `strict`
tasks retain their human plan and approval requirements. `flow_stage.py finish`
binds the stage to the canonical normalized-task digest, executes every declared
check from the repository root with its fixed internal timeout, and records the
command, exit code, output hashes, and telemetry before it computes the final
diff and inventory. A failed or timed-out check leaves finish telemetry and does
not publish an accepted result.

## The Exact Review Boundary

The reviewer starts with the diff but is not limited to it. The target is the
current task revision against the baseline captured before the work. It includes
every addition and deletion from that revision; unrelated and previously
accepted changes are excluded.

To understand the consequences of the diff, the packet also includes only the
necessary contracts, callers, tests, and risk information. This makes behavioral
review possible without asking the reviewer to repeat a full repository search.

For Git targets, use the exact task diff. For explicitly declared UTF-8 files
outside Git, capture a baseline first; then `no_git_diff.py` creates the unified
diff and actual changed-file inventory. The computed inventory is the source of
truth.

## How Criteria Map To Evidence

Every acceptance criterion must point to a check ID or an unambiguous evidence
location in the plan, result, diff, or reviewer packet. No separate duplicate
evidence schema is needed for this relationship.

The packet is assembled after integration, declared checks, and browser
validation when applicable. Evidence is coalesced once for each integration or
remediation wave. The reviewer does not try to repair an external model's
response and does not launch a semantic review retry. Findings return to the
main flow, where Sol decides whether a fix stays within the approved scope and
then reruns only the affected checks.

## Group Validator

`validate_review_lane_result.py group` is the one command that combines the
results from the selected reviewer lanes. It:

- accepts preflight output and checks the selected route and models;
- requires exactly the lane set selected for the mode;
- reports missing, invalid, and unexpected lanes;
- computes the verdict from the findings instead of trusting the submitted word;
- returns the structured status `accepted`, `needs_changes`, or `incomplete`.

The JSON Schema at
`skills/code-reviewer/references/review-lane-result.v1.schema.json` defines the
result structure. The Python validator checks semantic relationships, transport,
preflight, and the group result. An unknown optional field produces a warning
but does not weaken mandatory boundaries.

## Strict Mode Details

One preflight fixes the route and exact models for the whole group in advance.
After that, the flow does not try other models, switch providers during the run,
or perform an automatic semantic-review retry.

If a lane is missing, unavailable, or returns invalid JSON, the group is
`incomplete`, not a fabricated success. The `--gate` flag turns that structured
status into a nonzero process exit only when an explicit blocking strict check
was selected.

The Pi runner is responsible only for one isolated model call and its transport
metadata. Successful response delivery does not mean that the substantive review
was accepted.

## What Always Blocks Acceptance

Regardless of mode, these boundaries cannot be softened:

- a `task/revision/package` mismatch;
- a path or symlink escaping the permitted boundaries;
- an actual write outside the allowlist;
- a false `passed` check status;
- a security violation or data-loss risk;
- a destructive operation without the required user consent.

External reviewer problems, optional fields, and verdict spelling are returned as
warnings, `needs_changes`, or `incomplete`; they do not remove these boundaries.

## Check Evidence

For every check, record the exact command, `task/revision/package`, exit code,
and evidence location. The worker may report a declared check as `not_run`;
only the authoritative finish execution can replace that report with
passing evidence. After a file changes, rerun every affected check; an old
successful result is no longer evidence for the current state. A missing stage
start and a digest mismatch are distinct failures, and neither permits final
inventory or accepted-result publication.

Keep stable policy, tools, schemas, and result formats earlier in the context
than dynamic task and diff data. This improves prefix-cache reuse, but cache
presence proves nothing by itself. `fast` needs no magic approval wording; for
`guarded` and `strict`, an already-given owner instruction is recorded in the
task contract as `APPROVED` or `OWNER_OVERRIDE`.
