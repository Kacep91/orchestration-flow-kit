---
name: technical-premortem
description: Native paired pre-mortem guidance for explicit strict flow.
---

# Technical Pre-Mortem

Use this skill only when the user explicitly selects strict flow or an agreed
high-risk boundary. Run `.pi/chains/strict-premortem.chain.json` once with Sol
and DeepSeek lanes. The packet is authoritative and must contain the design,
decisions, exact scope and non-scope, owners, evidence, risks, checks, and
unresolved facts.

Check identity, ownership, partial failure, security, data-loss, deployment
order, and rollback risks. Do not rediscover broadly, edit files, or redesign
the approved scope. A complete PASS permits final-plan preparation only;
REVISE requires a corrected plan and BLOCK stops the flow. Missing or malformed
external evidence is incomplete, never a fabricated pass. Fast and guarded do
not dispatch a pre-mortem.

Use the canonical schema and validator under
`skills/code-reviewer/references/` and `skills/code-reviewer/scripts/`.
