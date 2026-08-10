---
name: technical-premortem
description: Optional packet-first review for an explicitly strict change.
---

# Technical Pre-Mortem

Use this skill only when the user explicitly selects `strict` flow or the
change has an agreed high-risk boundary. A packet contains the exact objective,
scope, non-scope, design, owners, selected evidence, risks, checks, and
unresolved facts. Consume that packet; do not rediscover the repository.

Run the explicitly requested paired Sol and DeepSeek lanes once. The strict
group may return `accepted`, `needs_changes`, or `incomplete`; `PASS` is not
invented when a lane or provider is missing. The group preflight is the source
of route and model identity. A pre-mortem is advisory evidence and never
authorizes implementation by itself.

Check only relevant identity, ownership, partial-failure, security, data-loss,
deployment-order, and rollback risks. Return structured findings with concrete
evidence and the smallest mitigation. Fast and guarded flows do not dispatch a
pre-mortem.
