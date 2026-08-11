# Codex Portable Overlay

This directory is portable source for a host's `CODEX_HOME` configuration and
role files. It is not project-local auto-loading. Keep authentication,
credentials, MCP state, sessions, and host-only paths outside the repository.
The root `skills/` directory remains canonical for shared scripts, schemas, and
validators.

## Worker Lifecycle

Use the rendered packet as the task-local contract. Start one
`flow_stage.py start` stage, batch independent read-only calls, then keep writes
and declared checks sequential. Finish through `flow_stage.py finish`; its
baseline-derived NUL inventory and canonical `ofk.worker-result.v2` result are
authoritative. Fast flow has no external review.

## Verification

Record each check's exact command, task/revision/package identity, exit status,
and evidence location. After an in-scope write, rerun affected checks rather
than reusing a stale pass. Keep stable policy, tools, schemas, and output
contracts before dynamic task, diff, and evidence data for cache-prefix hygiene.
Bind dispatch to one explicit approval line: `Approval: APPROVED` or
`Approval: OWNER_OVERRIDE`.
