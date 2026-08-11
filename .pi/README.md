# Pi Overlay

This directory is the trusted project overlay for Pi and `pi-subagents`.
Trusted Pi loads `.pi/settings.json` as project-local configuration; it names
the required package, anchors project discovery at the repository root, and
pins the flow's portable role overrides. Native roles and saved chains are
discovered directly from `.pi/agents` and `.pi/chains`.

Host authentication and provider availability remain external, as do sessions,
extensions, memories, and host-wide settings. `.pi/skills/` contains only thin
native guidance for this flow. Shared scripts, schemas, and validators remain
canonical under root `skills/` and are not duplicated; private host skills are
excluded.

## Review Routes

Fast runs the mandatory Sol Low `simple-code-reviewer` lane in simple wire mode.
Guarded runs Sol High plus DeepSeek V4 Pro Max in ordinary wire mode. Strict
code review runs Sol High, DeepSeek V4 Pro Max, and GLM 5.2 Max in strong wire
mode. Strict pre-mortem remains a separate Sol plus DeepSeek premortem group.

Before dispatching a review group's external lanes, run
`skills/pi-worker/scripts/check_review_usage.py` once for the group and treat
its route and model IDs as authoritative. Dispatch DeepSeek and GLM through
`skills/pi-worker/scripts/run_pi_worker.py`, preserving the runner's `.meta.json`
transport metadata for the root review validator. Guarded and pre-mortem accept
the preflight-selected direct DeepSeek fallback; strict strong review requires
OpenCode for both external lanes. A native chain's successful transport is not
semantic review acceptance.
