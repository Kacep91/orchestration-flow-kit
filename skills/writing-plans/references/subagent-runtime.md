# Subagent runtime

- Use native `subagent` with `inherit_context: false` and
  `run_in_background: true` for starts and resumes. State role, model, effort and
  assignment before dispatch.
- Global `subagents.json`: `maxConcurrent: 20`, `consumedSessionRetentionMinutes:
  120`; a project `.pi/subagents.json` may override. Count running and queued
  work, including external review, against the limit. Capacity is a limit, not a
  fanout target.
- Use completion notifications or one generous wait on returned IDs: when nothing
  else is ready, call `get_subagent_result` with `wait: true` and `timeout: 600`,
  never without `wait` just to see the status. Do not poll,
  interrupt for speed, or launch a duplicate of running work. Before blocking,
  dispatch other ready packages and do useful parent work.
- A missing, failed, cancelled or question-only child result is incomplete
  evidence, not delivered work. Retry the same owner with the current evidence,
  a falsifiable hypothesis and a bounded delta; do not restart the whole block.
  If the same failure recurs, a test expectation is disputed, or a proposed fix
  exceeds the contract, stop automatic retries. The parent checks the evidence
  against the contract before assigning the next step; follow
  [Blocker recovery](#blocker-recovery) for a real blocker.
- On interruption, reconcile baseline, diff, owner and settings once; invalidate
  only checks affected by later writes.
- Settings are read at session start. Never reload an active session or its
  children to apply changes.
- `codemode` may batch permitted tools for every profile. Read-only profiles
  carry the ban on `models.*`, `image()`, `store()`, other external calls and
  intentional file changes in their profile text; it is an instruction, not
  isolation.
- Worker results stay short: outcome, changed paths, analogs followed, reasons
  for new files/layers, checks actually run, gaps. Bulk logs stay in files.

## Blocker recovery

For a real blocker (not an expected negative probe), consult `astra-resolver`
before ending or asking the owner, with the failure evidence, prior attempts,
owner, scope and permissions. Exception: when the only missing input is the
owner's decision, business rule or consent, ask directly and continue other
authorized work. The resolver advises; the parent decides and the same owner
acts. Resume the same resolver with new facts instead of starting another.

A direct successor for a lost author is allowed only on confirmed retention
expiry, when the old owner is neither active nor queued: same profile, same
explicitly requested model, only the authorized scope, the current diff and open
checks, and the continuity break stated. This is new work, never a resume or an
approval transfer. Provider limits, runtime errors or unknown teardown use
ordinary resolver recovery.
