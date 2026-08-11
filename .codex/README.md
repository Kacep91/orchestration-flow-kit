# Codex Overlay

This directory is tracked source material for a Codex host configuration. When
activating the flow, merge `config.toml`, `AGENTS.md`, and `agents/*.toml` into
the host's `CODEX_HOME`; these files do not auto-load from the project.

Only portable flow defaults and role policy belong here. Host authentication
and provider availability remain external, as do credentials, MCP servers,
plugins, memories, sessions, and host-specific paths. Root `skills/` is
canonical for shared skills, scripts, schemas, and validators; it is intentionally
not copied into this overlay because private host skills are excluded.

## Host Synchronization

Run the standard-library synchronizer from the repository root:

```bash
python3 -B scripts/sync_codex_home.py --check
python3 -B scripts/sync_codex_home.py --apply
```

`--check` reports drift without changing the host. `--apply` updates only the
public root `AGENTS.md`, the tracked `.codex/agents/*.toml` roles, and skills
listed by `manifest.json`. It never deletes extra host files or replaces
`config.toml`, authentication, plugins, sessions, or private skills. Pass
`--codex-home PATH` to inspect a different host directory.
