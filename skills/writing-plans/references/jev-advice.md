# JEV advice call

Read this reference before making the single optional advice call after
completed scouting; nothing else uses this procedure.

After every scout has finished, the parent collects all scouting results and
pending clarifications into one summary — contradictions and gaps stay in
`unresolved`, not guessed away — then optionally requests a single advice call
before implementation:

```sh
node "${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/skills/writing-plans/jev-advice.mjs" \
  "$task_file"
```

Set `task_file` to the absolute path of the existing task card and provide the
summary on stdin. In a shell outside Pi, set `PI_CODING_AGENT_DIR` to the absolute
path of this slice if it is not installed at the default location.

- The summary is a hand-checked object with exactly `change` and `impact`
  (`scope`, `consumers`, `contract`, `dependency`, `unresolved`), e.g.
  `{"change":"Ограничить размер пачки в очереди","impact":{"scope":"модуль очереди","consumers":["уведомления"],"contract":"nextBatch забирает все элементы","dependency":"Отправители не проверяют остаток","unresolved":["Кто повторит отправку?"]}}`:
  the verified requirement and confirmed facts only — no secrets, personal
  data, logs, source fragments or quotes from private materials; if any
  outgoing field is in doubt, do not call. No scouting or no substantive
  summary means no call.
- The script creates the private receipt `jev-advice.json` next to `task.md`
  exclusively and synchronously before sending, so a concurrent start and a
  repeated run yield at most one attempt per task card regardless of failure;
  an existing, incomplete or unavailable receipt excludes a retry.
- The call uses only the exact available `opencode-go/jev-1.14` classifier
  (`typesafe-system-one` on the Go subscription endpoint), `timeoutMs` 2000,
  no retries, one hard overall deadline (~4 s), and a real endpoint check
  without redirects; it fails closed — a transport error, timeout, invalid
  answer or wrong stop reason is not an `abstain` answer and leaves the normal
  route without advice.
- Answers cover `author` (`worker|super|abstain`), the mandatory review tier
  (`Light|Medium|Strong|abstain`) and a separate architecture check
  (`yes|no|abstain`); the tier does not determine the author, and `worker`
  maps to the `worker` profile while `super` maps to `super-worker`.
- If a requirement-changing clarification arrives after the call, discard the
  advice without a new request. The advice on the author belongs before
  implementation; the author is never assigned after the diff. Splitting stays
  with the parent, who decides it as before. All original consent points,
  mandatory checks and review procedures keep their existing rules, including
  re-verification against the actual diff; the advice changes nothing
  mandatory and scout, reviewer profiles and routes do not change.
