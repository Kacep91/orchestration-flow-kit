# Strong Review

Strong review is one session-bounded dispatch containing exactly two independent lanes over the
same complete `.tasks/<slug>/reviewer.task.md`:

- one native `code-reviewer` on `gpt-5.6-sol` with reasoning `high`;
- one external `opencode-go/kimi-k3` lane with reasoning `max` and no tools.

Set the session-used flag before launching either lane. The native lane returns findings through
its subagent result. Kimi must return exactly one final line in the form
`Verdict: APPROVED|NEEDS_CHANGES|BLOCKED`. Launch it once with this deterministic direct invocation:

Both lanes read the same self-contained packet and, after correctness and contract checks, each
makes one compact replacement-first complexity pass over executable logic in scope. The pass asks
whether deletion, existing repository reuse, a standard-library or native capability, YAGNI removal,
or a smaller equivalent applies. A complexity finding must name a concrete target and replacement
(or `nothing` for deletion) and use one canonical tag: `delete`, `stdlib`, `native`, `yagni`, or
`shrink`. The packet keeps its existing section topology; relevant context and the Review Contract
carry this lens so the secondary lane is self-contained. This is not a new mode, packet heading,
parser field, or `ponytail-review` companion. Both lanes remain read-only, exact-target,
findings-first, and outside broad security analysis.

```bash
tmp_report=""
if pi_bin="$(command -v pi)" &&
  tmp_report="$(mktemp ".tasks/<slug>/.kimi-review.report.XXXXXX")" &&
  "$pi_bin" \
    -p \
    --model opencode-go/kimi-k3 \
    --thinking max \
    --no-tools \
    --no-extensions \
    --no-skills \
    --no-prompt-templates \
    --no-context-files \
    --no-session \
    "@.tasks/<slug>/reviewer.task.md" \
    >"$tmp_report" &&
  [[ -s "$tmp_report" ]] &&
  [[ "$(grep -Ec '^Verdict: (APPROVED|NEEDS_CHANGES|BLOCKED)[[:space:]]*$' "$tmp_report")" -eq 1 ]] &&
  mv -f "$tmp_report" ".tasks/<slug>/kimi-review.report.md"; then
  :
else
  echo "degraded strong review: Kimi transport failed; diagnostic output: ${tmp_report:-not-created}" >&2
fi
```

The orchestrator compares both findings against the packet and writes the aggregate only when an
artifact is needed. Any accepted material finding yields `NEEDS_CHANGES`. If Kimi fails, do not
retry or substitute a model; report degraded strong review and use the Sol findings plus the
transport limitation. Leave any rejected temporary report in place as diagnostic evidence; never
replace the accepted report with it. Do not schedule an automatic follow-up review after remediation.
