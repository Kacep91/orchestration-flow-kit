---
name: technical-premortem
description: Native paired pre-mortem guidance for explicit strict flow.
---

# Technical Pre-Mortem

Use this skill only when the user explicitly selects strict flow or an agreed
high-risk boundary. Dispatch the native `premortem` role for the Sol lane and
the external runner for the DeepSeek lane. The packet is authoritative and must
contain the design, decisions, exact scope and non-scope, owners, evidence,
risks, checks, and unresolved facts.

Before dispatch, require the shared skill's Packet Assembly: build one
full packet once with `skills/handoff/scripts/update_review_packet.py --updates -`
using all ten section mappings, then render separate Sol and DeepSeek tasks with
`skills/code-reviewer/scripts/render_review_lane_task.py --mode premortem` and
the same packet and canonical schema. The native role consumes the Sol envelope;
the DeepSeek runner consumes its separate envelope. Do not assemble lane-specific
packets.

Check identity, ownership, partial failure, security, data-loss, deployment
order, and rollback risks. Do not rediscover broadly, edit files, or redesign
the approved scope. A complete PASS permits final-plan preparation only;
REVISE requires a corrected plan and BLOCK stops the flow. Missing or malformed
external evidence is incomplete, never a fabricated pass. Fast and guarded do
not dispatch a pre-mortem.

Run `skills/pi-worker/scripts/check_review_usage.py` once before the external
DeepSeek lane, then dispatch it through
`skills/pi-worker/scripts/run_pi_worker.py` using the selected model and
`--thinking max`. Guarded and pre-mortem direct fallback is allowed when
preflight selects it; strict review still requires OpenCode. Preserve and
validate the runner metadata. Native subagent completion is transport only.

Use the canonical schema and validator under
`skills/code-reviewer/references/` and `skills/code-reviewer/scripts/`.
