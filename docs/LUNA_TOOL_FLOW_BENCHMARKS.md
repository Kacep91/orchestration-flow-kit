# Luna tool-flow benchmarks

This log records controlled experiments before any workflow policy is changed.
An experiment marked `positive` is evidence for a follow-up decision, not an
automatic rollout approval.

## Test 1: batch independent read-only tool calls

- Date: 2026-08-10
- Status: positive
- Model: `gpt-5.6-luna`
- Reasoning effort: `max`
- Harness: `ForrestGrump/codex-batch-bench` at
  `59b36eac03093e923a879e3a0ddbe3a2f4a1fda8`
- Workload: frozen large synthetic repository, 48 Python modules
- Design: three paired trials per arm, alternating `A/B, B/A, A/B`; fresh
  read-only sessions; MCP, plugins, memories, and multi-agent disabled
- A: presentation-only placebo instruction
- B: batch known-independent reads in one `exec` call with
  `Promise.allSettled`; keep dependent calls and writes sequential

| Metric | A mean | B mean | B change |
|---|---:|---:|---:|
| Model cycles | 9.0 | 7.0 | -22.2% |
| Total tokens | 313,012 | 253,537 | -19.0% |
| Weighted credits | 18.27 | 14.93 | -18.2% |
| Duration | 212.0 s | 182.8 s | -13.8% |
| Exec cells | 8.0 | 6.0 | -25.0% |
| Tool calls | 15.0 | 9.3 | -37.8% |

All six answers passed the same ground truth: 48/48 modules and 40/40 unused
config keys. The batching arm ingested more unique tool-output evidence on
average (74,937 vs 61,796 characters), so the saving was not caused by reading
less evidence. Batching reduced cycles, weighted credits, and duration in all
three pairs. One pair used 5.3% more total tokens, so the result is directional
rather than statistically conclusive at `n=3`.

## Real-repository screening design

Tests 2-5 used fresh `gpt-5.6-luna` sessions at `max` effort. Each comparison
used one A/B pair, so percentages are screening evidence rather than confidence
intervals. The local profile was a disposable local frontend checkout; the
remote profile was an SMB-hosted frontend checkout, with all repository commands
executed on its canonical remote Mac through the repository's remote runner.
The repositories were read-only. Disposable runners, logs, and the local FTS
database stayed under the benchmark cache.

## Test 2: reusable repository CLI

- Status: positive on both profiles
- A: batched primitive git, environment, filesystem, and socket commands
- B: existing `codex:*` or `utils:*` repository commands, with primitives only
  for facts not covered by the CLI

| Profile | Duration | Cycles | Tokens | Credits | Quality |
|---|---:|---:|---:|---:|---|
| Local | -41.2% | -33.3% | -38.4% | -41.2% | equal |
| Remote | -52.4% | -37.5% | -45.5% | -43.6% | equal |

The first local run also asked for port state. `codex:doctor` ran inside the
read-only sandbox and reported occupied ports as free, while the direct control
observed them as occupied. That run was rejected. The accepted local run
excluded socket state, which is not observable reliably from this sandbox.

## Test 3: warm index instead of `rg`

- Status: negative as a universal replacement
- Local index: disposable SQLite FTS over 805 tracked JS/TS files and 159,923
  lines; build time 0.44 s outside the repository
- Remote index: repository-owned CodeGraph after a required sync; 2,891 files,
  42,093 nodes, and 137,745 edges; incremental sync time 4.2 s

| Profile | Duration | Cycles | Tokens | Credits | Quality |
|---|---:|---:|---:|---:|---|
| Local batched FTS vs `rg` | +45.9% | +40.0% | +40.5% | +20.1% | equal |
| Remote CodeGraph vs text scan | -32.7% | -36.0% | -53.9% | -43.5% | lower |

The improved local FTS accepted four terms in one process, so its loss was not
caused by one-process-per-term overhead. A 30-run command benchmark also favored
`rg`: median 16.66 ms versus 52.37 ms for the warm FTS query, before charging
the index build. The FTS located text but did not provide ownership or call
relationships, so Luna still needed more reasoning and reads.

CodeGraph greatly reduced the remote search cost, but its answer omitted a
direct `RepeatTransfer` test found by the text-scan arm. The supported conclusion
is CodeGraph-first structural discovery plus mandatory targeted literal/test
verification, not replacement of every `rg` call. That hybrid remains unproven
as an equal-quality A/B treatment.

## Test 4: explicit ownership and frozen inputs

- Status: positive on both profiles after allowlist correction
- A: discover ownership from the repository under normal read-only uncertainty
- B: exact read allowlist, pinned HEAD, and an explicit no-concurrent-writer
  guarantee; no final git revalidation

| Profile | Duration | Cycles | Tokens | Credits | Quality |
|---|---:|---:|---:|---:|---|
| Local | -13.9% | -20.0% | -18.8% | -29.5% | equal |
| Remote | -40.9% | -52.0% | -75.6% | -56.3% | equal |

The first remote allowlist omitted three FRKK/channel route tests and therefore
produced an incomplete answer. It was rejected and the allowlist was corrected.
The corrected treatment retained all five relevant tests. Luna still performed
some overlapping range reads, so the observed gain comes mainly from accurate
ownership boundaries, not from perfect obedience to a "read once" sentence.

## Test 5: combined confirmed treatments

- Status: positive on both profiles
- B combines Test 1 batching, Test 2 repository CLI, and the corrected Test 4
  scope/frozen-input contract
- Test 3 indexes were excluded because equal quality was not established

| Profile | Duration | Cycles | Tokens | Credits | Tool calls | Quality |
|---|---:|---:|---:|---:|---:|---|
| Local | -21.3% | 0.0% | -10.6% | -17.7% | 0.0% | equal |
| Remote | -45.0% | -69.0% | -72.6% | -50.8% | -68.3% | equal |

The local effects overlap and therefore do not add linearly. On the remote
profile, the combined treatment ingested slightly more unique tool output than baseline
(262,535 vs 261,792 characters), so the large reduction did not come from
discarding evidence. The first remote combined treatment reused the incomplete
allowlist and was rejected; the corrected run included all route and test
owners.

## Screening conclusion

| Hypothesis | Result |
|---|---|
| Batch known-independent reads | positive |
| Reuse bounded repository CLIs | positive, but only for sandbox-observable facts |
| Replace all `rg` with an index | rejected |
| Supply an accurate ownership boundary and frozen-input guarantee | positive |
| Compose confirmed treatments | positive, strongest on remote repositories |

No workflow policy was changed by these tests. Promotion requires a separate
decision and should preserve targeted `rg` verification for literals and tests.
