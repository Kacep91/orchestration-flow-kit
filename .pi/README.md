# Pi Overlay

This directory is the portable project configuration for Pi. It targets Pi
0.81 or newer and `@gotgenes/pi-subagents` 21.4.0.

## Layout

- `settings.json` pins the Pi package. It contains no host credentials or
  provider settings.
- `subagents.json` holds supported project runtime settings: five concurrent
  background agents, background work preserved when the parent is interrupted,
  and mid-run updates enabled.
- `agents/*.md` defines the six OFK roles. The filename is the native role ID;
  each file uses only frontmatter supported by the current package.
- `skills/*/SKILL.md` adapts the shared OFK lifecycle to Pi. Root `skills/`
  remains canonical for scripts, schemas, validators, and result contracts.

The old `pi-subagents@0.40.0` overlay used `.pi/chains` and stored role overrides
inside `.pi/settings.json`. The current package has neither interface. Review
lanes are ordinary background `subagent` calls, and runtime tuning lives in
`.pi/subagents.json`.

## Native Dispatch

Call a role by its filename and keep the task packet in the prompt:

```text
subagent({
  subagent_type: "luna-worker",
  prompt: "<rendered worker packet>",
  description: "Implement the package",
  run_in_background: true
})
```

Collect a result with one blocking call when it is needed:

```text
get_subagent_result({ agent_id: "<id>", wait: true })
```

The role files lock model and thinking so a caller cannot silently downgrade a
worker or reviewer. They use `prompt_mode: replace`, which keeps the inherited
project identity as a cacheable prefix while giving the role body final control.
Workers have `bash`, `edit`, and `write`; explorers and reviewers do not.

## Review Routes

Fast dispatches `simple-code-reviewer` for the Sol Low lane. Guarded and strict
dispatch `code-reviewer` for the Sol High lane. Strict pre-mortem dispatches
`premortem`. DeepSeek and GLM lanes remain external: run the root usage
preflight, invoke `skills/pi-worker/scripts/run_pi_worker.py`, and validate the
report together with its `.meta.json`.

Subagent completion is transport only. OFK accepts work only after the root
worker or review schema validator confirms identity, scope, checks, and required
lane evidence.

## Local State

Provider keys, model authentication, global extensions, sessions, transcripts,
and private skills are host-owned. Do not add them here. Pi may write child
transcripts under `.pi/output` and install project packages under `.pi/npm`;
both directories are ignored by Git.
