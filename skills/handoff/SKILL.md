---
name: handoff
description: Prepare one packet-first reviewer handoff with an exact complete diff and relevant context. Use after implementation, integration, and applicable browser validation, then update the same packet after remediation or late evidence.
---

# Reviewer Handoff

Classify the change before entering this skill. A Mechanical change has no
review packet; only Simple, Ordinary, or Strong reviewable changes use the
deterministic handoff below.

## Worker Result Projection

The selected worker packet's Output Contract is authoritative.
`writing-plans` validates the mandatory `ofk.worker-result.v1` result against
the selected `ofk.task-contract.v1` package before this skill uses its changed
files, behavior, checks, or failure state. Handoff projects accepted facts into
one generic review packet; it does not define or revalidate either versioned
schema, reinterpret JSON versus prose, or duplicate their field tables.

The deterministic updater owns this review-packet boundary. It does not provide
an alternate worker-packet contract or change the task/result validation path.

## Diff selection

- Use `git diff` first for targets inside a Git worktree. Use the no-Git tool only for an
  explicitly declared set of targets that Git cannot diff.
- Capture the task-local baseline before edits, including declared paths that do not yet exist:

  ```bash
  python3 skills/handoff/scripts/no_git_diff.py capture \
    --baseline .tasks/<slug>/no-git-baseline.json \
    --target path/to/changed.txt \
    --target path/to/future.txt
  ```

- After edits, build the exact diff atomically. `diff` is an alias for `build`; target declarations
  must match the baseline path set exactly, and output is sorted by path. Unchanged targets are
  validated but omitted entirely from the emitted unified diff.

  ```bash
  python3 skills/handoff/scripts/no_git_diff.py build \
    --baseline .tasks/<slug>/no-git-baseline.json \
    --output .tasks/<slug>/current.diff \
    --target path/to/changed.txt \
    --target path/to/future.txt
  ```

- The tool accepts only regular UTF-8 text targets, never writes target files, rejects duplicate
  or drifting declarations and malformed baselines, and atomically publishes baseline and diff
  artifacts. Do not declare `.tasks` lifecycle artifacts by default; keep them out of the target
  manifest unless a task explicitly requires one.
- Capture and build must run from the same cwd when declarations use relative targets. Prefer
  absolute target paths for global configuration or workflows that can change cwd.
- The review target is the current approved task-contract revision against its captured baseline.
  Exclude changes already accepted under an earlier revision; do not let a cumulative worktree
  diff silently reintroduce them into the review.

## Ownership and timing

- The main thread creates and updates exactly one `.tasks/<slug>/reviewer.task.md` by running
  `scripts/update_review_packet.py`; do not spend a model call on packet assembly.
- Create the initial packet only after implementation, integration checks, and applicable browser
  validation are complete.
- Reviewers consume the packet, return findings to the orchestrator, and write no files.
- Coalesce implementation, validation, integration, and browser evidence, then update the
  deterministic packet once per integration wave or remediation wave rather than once per evidence
  file. After remediation or late evidence, update the existing sections in place and append a
  short entry to `## Update Log`. Never create a second packet or silently replace the target.

## Deterministic update

Write a small JSON update file, then run:

```bash
python3 skills/handoff/scripts/update_review_packet.py \
  --packet .tasks/<slug>/reviewer.task.md \
  --updates .tasks/<slug>/reviewer.update.json
```

JSON keys are the exact section names below without the `##` prefix. A string replaces one section
body; `{"append": "..."}` appends evidence to an existing section; and
`{"file": "/absolute/current.diff"}` is valid only for `Current Diff` and embeds that file in a
`diff` fence. Initial creation requires every section. Later updates supply only affected sections.
The script validates topology and atomically replaces the packet while preserving untouched
sections byte-for-byte. The temporary JSON update is task-local evidence, not a second packet.

Record successful validation logs by exact command, result, and path reference. Do not embed full
successful transcripts in the packet.

## Stable packet sections

Keep these headings stable and complete:

1. `# Reviewer Task`
2. `## Task Contract` - goal, acceptance criteria, explicit non-scope, assumptions, and selected
   mutually exclusive review mode.
3. `## Completed Packages` - package IDs, owners, behavior delivered, and handoff status.
4. `## Change Inventory` - ordered exact target and purpose of each added, changed, or deleted file.
5. `## Relevant Contracts And Callers` - only target-bound instructions, callers, tests, types,
   configuration, and other evidence needed to judge the change, including the replacement-first
   complexity lens, concrete target/replacement rule, canonical tags, and security-out-of-scope
   boundary when required.
6. `## Current Diff` - the complete current diff, including additions and deletions; for a no-Git
   target, the exact unified diff built from the captured baseline. Unchanged declared targets are
   omitted after validation; never substitute full snapshots or a summary.
7. `## Validation Ledger` - exact commands, results, provenance, covered scope, and freshness.
8. `## Browser Evidence` - exact scenario and result, or `NOT APPLICABLE` with a reason.
9. `## Known Gaps And Risks` - residual risks plus `Missing fact: NONE`, or one precise missing fact
   with one exact allowed search/check.
10. `## Review Contract` - read-only boundary, verdicts, findings fields, one compact
    replacement-first complexity pass after correctness/contract checks, canonical tags, no separate
    mode or companion, and return owner.
11. `## Update Log` - section-level remediation or late-evidence updates.

Reviewers may search only for the one missing fact named in `## Known Gaps And Risks`. Keep stable
contract evidence unchanged. Merge file entries, replace only `## Current Diff`, update only stale
validation rows, and append the reason to `## Update Log` after remediation or late evidence.
