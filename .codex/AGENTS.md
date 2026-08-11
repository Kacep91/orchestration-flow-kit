# Codex Portable Overlay

This directory is portable source for a host's `CODEX_HOME` configuration and
role files. It is not project-local auto-loading. Keep authentication,
credentials, MCP state, sessions, and host-only paths outside the repository.
The root `skills/` directory remains canonical for shared scripts, schemas, and
validators.

## Worker Lifecycle

Use the rendered packet as the task-local contract. Exact bounded `fast` work
uses `task.json` without `plan.md` or approval; guarded and strict retain both.
Start one `flow_stage.py start` stage, batch independent read-only calls, then
keep writes sequential. Finish through `flow_stage.py finish`; it verifies the
canonical task digest, reruns declared checks from the repository root, and
only then publishes the baseline-derived NUL inventory and canonical
`ofk.worker-result.v2` result. A failed or timed-out check leaves finish
telemetry and cannot publish accepted output. Fast flow runs the mandatory Sol
Low `simple-code-reviewer` lane; guarded runs Sol High plus DeepSeek V4 Pro Max
in ordinary wire mode; strict code review runs Sol High, DeepSeek V4 Pro Max,
and GLM 5.2 Max in strong wire mode. Strict pre-mortem remains a separate Sol
plus DeepSeek group.

## Verification

Record each check's exact command, task/revision/package identity, exit status,
and evidence location. After an in-scope write, rerun affected checks rather
than reusing a stale pass. Keep stable policy, tools, schemas, and output
contracts before dynamic task, diff, and evidence data for cache-prefix hygiene.
Fast dispatch does not require a plan or approval token; guarded and strict
record an already-given owner instruction in the task contract as `APPROVED` or
`OWNER_OVERRIDE`.
