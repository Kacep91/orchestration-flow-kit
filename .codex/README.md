# Codex Overlay

This directory is tracked source material for a Codex host configuration. When
activating the flow, merge `config.toml`, `AGENTS.md`, and `agents/*.toml` into
the host's `CODEX_HOME`; these files do not auto-load from the project.

Only portable flow defaults and role policy belong here. Host authentication
and provider availability remain external, as do credentials, MCP servers,
plugins, memories, sessions, and host-specific paths. Root `skills/` is
canonical for shared skills, scripts, schemas, and validators; it is intentionally
not copied into this overlay because private host skills are excluded.
