[Русский](README.md) · **English**

![Orchestration Flow Kit — code, test, and review tracks converge into one result](docs/hero.en.svg)

# A Team of AI Agents for Pi

<a id="orchestration-flow-kit"></a>

**You state the task once. One model writes the code, another writes the tests, a third checks the result.**

So the work gets an outside look, not just its author’s. Models are picked with quotas in mind, and important changes go through independent review. If the existing tests are enough, no new ones get written. A skipped check never counts as passed.

[How it works](#how-it-works) · [A bug we caught](#what-if-the-model-cant-see-the-screenshot) · [Example prompts](#example-prompts) · [Getting started](#getting-started) · [Reference](#reference)

**21 roles** · **6 procedures** · **5 local extensions** · **19 npm packages**

## How it works

1. **Understand.** The lead Pi pins down the goal and constraints. When facts are needed, an explorer digs them out of the code and sources.
2. **Plan.** Substantive work gets a plan, and a separate role checks that the task can actually be done from it and the result accepted against it.
3. **Change and verify.** A worker writes the code. The real scenario is checked before the final tests; when those need extending, a dedicated `test-worker` does it.
4. **Get an outside look.** Independent reviewers check a specific revision of the changes. The lead Pi consolidates their findings and reports what was done, what was verified, and what is still open.

A question with no changes, or a simple wording fix, doesn’t need the full route. **Fast** mode turns on only at the owner’s direct request, and it grants no extra permissions. See the [rules (Russian)](AGENTS.md) ([English](AGENTS.en.md)), the [planning procedure](skills/writing-plans/SKILL.md), and the [review procedure](skills/handoff/SKILL.md) for details.

<a id="scout-story"></a>

## What if the model can't see the screenshot?

An independent review caught a bug in `scout`, which picks the model for search. A request would start as text, but a tool could return an image. And `scout` stayed on the original model even if that model only understood text. On top of that, it could miss a provider pause that had just kicked in.

After the fix, three scenarios went into the [router tests](skills/handoff/scripts/test_quota_router.mjs):

- **A tool returns an image.** The follow-up goes to a model that can handle images.
- **A provider is paused.** The next request goes to an available fallback and leaves the paused provider alone.
- **The new model runs out of quota.** The error is recorded against that model, and if there’s no suitable fallback, work stops.

The [router](extensions/fast-explorer-router.ts) now checks the input and provider pauses before the next request. The tests run on mocked responses, so they don’t prove that real subscriptions are available.

## Example prompts

> Find out why saving the form fails, fix the problem, and verify the user scenario. Preserve the existing contract and tell me separately what you couldn’t verify.

> Look into request routing: where is the model selected, how does quota affect that choice, and what happens if the fallback is unavailable? Don’t change anything yet.

> Prepare a plan for changing the API, have it reviewed independently, and spell out what’s in and out of scope. Don’t install dependencies or publish changes.

You can specify permissions and acceptance criteria directly in the prompt. Installing dependencies, publishing, and other actions listed in the [rules (Russian)](AGENTS.md) ([English](AGENTS.en.md)) require explicit consent.

## Getting started

This is a portable Pi configuration, not a ready-to-run installation. [manifest.json](manifest.json) lists what’s included, [settings.json](settings.json) holds the configuration, and [AGENTS.md](AGENTS.md) ([English](AGENTS.en.md)) sets out the rules and permissions. Access to models and external tools depends on your environment.

The kit targets **Pi 1.10.0**, **Node.js 22.19.0 or later**, and Python 3 for scripts and checks. Read the [safe setup](#safe-setup-in-a-separate-directory) first: it makes a separate copy and leaves your existing configuration untouched. Packages are installed only with separate permission, and resource loading and model access have to be verified separately.

## Reference

Expand a section for configuration details, commands, and what each check verifies.

<details>
<summary><strong>Safe setup and local checks</strong></summary>

## Safe setup in a separate directory

This configuration targets Pi **1.10.0**. Pi requires Node.js 22.19.0 or later. Node also runs the `.mjs` checks; Python 3 runs the review scripts and Python checks. The packages listed in `settings.json` are not bundled in the repository.

Don’t experiment in your active Pi configuration directory or copy anyone else’s credentials, sessions, or permissions into the new directory. Don’t use the repository itself to store your personal state. From the root of a repository you’ve verified, choose a **new absolute path** for `PI_AGENT_DIR` that does not yet exist, in a private location. Then copy only the files and directories listed below:

```sh
PI_AGENT_DIR="$HOME/pi-agent-copy"
umask 077
mkdir -m 700 "$PI_AGENT_DIR" &&
  cp -R .gitignore AGENTS.md AGENTS.en.md LICENSE README.md README.en.md manifest.json settings.json subagents.json agents docs extensions skills tests "$PI_AGENT_DIR/"
```

If creating the directory or copying the files fails, don’t use that path. Choose another new path and repeat the setup. Inspect the copy before using it. The command copies only the listed files and directories; don’t rerun it over an existing directory. The owner configures permissions, project trust, authentication, package installation, and external calls separately; copying the files does not carry any of that over. You’ll need a compatible Pi installation, access to the providers, and the packages in [settings.json](settings.json). Review the settings and package sources, then, with separate permission, install the packages using Pi in the new directory. A normal Pi launch may try to install missing packages over the network. The help command below won’t. The local `pi-web-fetch-only` extension imports code from `rpiv-web-tools` installed in the same directory. Don’t copy the `npm` directory from your active Pi setup. Once the owner has approved it, verify resource loading in the isolated environment.

To view help for the installed Pi without loading extensions, skills, or project context, run this from a neutral working directory:

```sh
pi --agent-dir "$PI_AGENT_DIR" --offline --no-session --no-extensions --no-skills --no-prompt-templates --no-themes --no-context-files --no-approve --help
```

This command does not load the kit’s resources or verify that the configuration or models work. `--agent-dir` selects a separate directory for settings and state, `--no-session` prevents the session from being saved, and `--offline` disables automatic network activity. Seeing the help text without errors doesn’t mean the whole workflow works.

Once dependencies are set up separately and loading extensions has been authorized, run this from a neutral working directory:

```sh
pi --agent-dir "$PI_AGENT_DIR" --offline --no-session --no-approve
```

Offline mode skips missing packages. Check the startup messages: a partial startup does not establish that the workflow works. `--offline` is not consent for any subsequent calls to models or external services. Don’t allow those calls automatically.

### Local checks

From the repository root, you can check the file inventory, the structure of the rules, communication with a stand-in for the Claude CLI, and the router. For the router check, set `PI_INSTALL_ROOT` to the absolute path of the **installed Pi 1.10.0 `node_modules` directory** that contains `@earendil-works/pi-ai`. This is not the agent directory, and there’s nothing to install in the repository for this check. The checks create temporary files and need no live model calls.

```sh
python3 -B tests/test_manifest.py
python3 -B skills/handoff/scripts/test_policy_structure.py
python3 -B skills/claude-review/scripts/test_run_claude_review.py
node --test skills/writing-plans/jev-advice.test.mjs
PI_INSTALL_ROOT="$PI_INSTALL_ROOT" node --test skills/handoff/scripts/test_quota_router.mjs
```

Check the result of each command separately. These checks do not confirm that providers are available for live requests, and they don’t replace review. The optional `skills/handoff/scripts/test_review_round.py` checks review receipts in temporary repositories. Its compatibility tests for the external `session-metrics` plugin are skipped if the plugin or Node is missing. Use a separate, private `HOME` for these tests: if the plugin is present, they also create a temporary task card in its task-storage.

</details>

<details>
<summary><strong>Workflow stages and repository contents</strong></summary>

## Workflow stages

| Stage | Purpose, who, and output | When it doesn’t apply |
|---|---|---|
| Task and facts | The lead Pi clarifies the goal and permissions. If needed, an explorer or documentation reader reports findings with sources. | A separate explorer isn’t needed for a specific fact that’s already known. |
| Task card and plan | For substantive work, the lead Pi keeps a private task card and a todo list. `Plan` drafts the plan, and `plan-reviewer` checks it independently. The result is a reviewed plan with an execution route and acceptance criteria. | A read-only answer and a straightforward wording edit take the short path. The owner may explicitly waive the plan within the rules. |
| Implementation | The assigned worker changes only the agreed scope. The lead Pi integrates the result with the rest of the work. | There’s nothing to implement, or the owner explicitly assigns the lead Pi to implement the change. |
| Verification and tests | First, check the real user scenario. Then test the final behavior. If the existing tests aren’t enough, `test-worker` writes the additional tests. | Don’t add tests when the existing ones are sufficient. A skipped check doesn’t count as a pass. |
| Prepass and independent review | After verification, the prepass surfaces findings. Independent reviewers then assess a specific revision and report their verdict. | No review is needed for a read-only answer or an unambiguous wording change that preserves meaning. A prepass does not replace independent review. |
| Acceptance | The lead Pi checks the result and reports what was done, what passed, what failed, and what wasn’t verified. An unavailable lane or missing evidence is not a PASS. | Don’t declare the work done until the mandatory conditions are met. |

See [writing-plans](skills/writing-plans/SKILL.md), [handoff](skills/handoff/SKILL.md), and [AGENTS.md](AGENTS.md) ([English](AGENTS.en.md)) for the exact conditions, including exceptions and what to do when blocked. **Fast** mode is enabled only when the owner explicitly requests it for the current task. It shortens the process, but it grants no permissions and doesn’t close out earlier obligations. The rules spell out the exceptions.

## What’s in the repository

- [agents/](agents/) — role profiles: purpose, model, thinking level, tools, and locked fields
- [skills/](skills/) — planning, testing, and review procedures, with supporting files
- [extensions/](extensions/) — local extensions; [settings.json](settings.json) — settings and pinned package sources; [subagents.json](subagents.json) — a limit of 20 concurrent subagents and 120 minutes of retention for used sessions
- `manifest.json` — the file inventory. An entry here or in the settings does not mean the resource is installed and loaded.

The repository contains no credentials, sessions, personal permissions, or `node_modules`. The settings do not grant access to models or subscriptions. `openai-codex` is a Pi provider, not a separate Codex process. BB, its plugins, and the external Claude lane are not part of this kit; they’re available only with separate setup and permissions.

</details>

<details>
<summary><strong>Roles and models</strong></summary>

## Roles and models

The table lists the `model` and `thinking` settings from the profiles. It does not guarantee access or establish what actually runs. The external Claude lane is not a Pi profile. Check the profile files themselves for each role’s purpose, locked fields, and permitted tools.

| Profile | Purpose | Model; thinking level |
|---|---|---|
| [fast-explorer](agents/fast-explorer.md) | straightforward fact-finding | `scout/fast-explorer`; low |
| [explorer](agents/explorer.md) | specific questions about the code | `command-code/meta/muse-ember-1.1`; low |
| [hard-explorer](agents/hard-explorer.md) | complex call chains or contracts | `openai-codex/gpt-6.1-terra`; low |
| [docs-reader](agents/docs-reader.md) / [docs-updater](agents/docs-updater.md) | read / update documentation | `command-code/z-ai/glm-5.3-flash`; high |
| [Plan](agents/Plan.md) | draft the plan | `openai-codex/gpt-6.2-sol`; high |
| [plan-reviewer](agents/plan-reviewer.md) | independently review the draft plan | `opencode-go/glm-5.3`; max |
| [plan-simplicity](agents/plan-simplicity.md) | advise on how to simplify the plan | `openai-codex/gpt-6.3-astra`; medium |
| [worker](agents/worker.md) / [pilot-worker](agents/pilot-worker.md) | implementation / only for a pilot specified by the owner | `command-code/z-ai/glm-5.3-flash`; low |
| [super-worker](agents/super-worker.md) | complex implementation | `openai-codex/gpt-6.2-sol`; high |
| [astra-worker](agents/astra-worker.md) | implementation by explicit assignment | `openai-codex/gpt-6.3-astra`; medium |
| [test-worker](agents/test-worker.md) | tests, fixtures, and test helpers | `command-code/deepseek/deepseek-v4.1-flash`; low |
| [code-reviewer-prepass](agents/code-reviewer-prepass.md) | preliminary review of an assigned aspect | `opencode-go/deepseek-v4.1-flash`; high |
| [simplicity-review-prepass](agents/simplicity-review-prepass.md) | preliminary review focused on simplifying the code | `opencode-go/deepseek-v4.1-flash`; max |
| [architecture-review-prepass](agents/architecture-review-prepass.md) | preliminary review of the mechanism that changed | `openai-codex/gpt-6.3-astra`; medium |
| [simple-code-reviewer](agents/simple-code-reviewer.md) / [code-reviewer](agents/code-reviewer.md) | independent Light lane / fallback Medium lane | `openai-codex/gpt-6.2-sol`; medium |
| [astra-reviewer](agents/astra-reviewer.md) | independent Strong lane and permitted substitutions | `openai-codex/gpt-6.3-astra`; medium |
| [astra-resolver](agents/astra-resolver.md) | investigate a confirmed blocker, not review | `openai-codex/gpt-6.3-astra`; medium |
| [general-purpose](agents/general-purpose.md) | general multi-step tasks without additional permissions | `opencode-go/deepseek-v4.1-flash`; high |

The main session’s model is selected at launch; the default in the settings is `openai-codex/gpt-6.3-astra`. The general `defaultThinkingLevel` is high, but `modelThinkingLevels` sets Astra to low, so a new session with this model starts at low under the default settings. For a coordinator with no profile, the router has a dedicated fallback chain specifically for Astra at low. Before assigning a role, check its fallbacks and exceptions in [routes-and-reserves](skills/writing-plans/references/routes-and-reserves.md) and [fast-explorer-router.ts](extensions/fast-explorer-router.ts). The virtual scout follows `scoutLines`: Command Code Ember → OpenCode Go MiniMax → OpenAI Codex Terra. Other fallbacks depend on the role, a confirmed quota error, an available subscription, the first `Pi quota exclusions` line, and whether the underlying models are independent. Using the same model through different providers doesn’t make the runs independent. The router does not grant the lead Pi permission to implement changes or silently replace the independent reviewer assigned to final review. Don’t promise access or savings based on configuration alone.

</details>

<details>
<summary><strong>Subscriptions and providers</strong></summary>

## Subscriptions and providers

The table explains what the configuration uses each provider for. It does not confirm active subscriptions or available quotas. The owner must verify the model, authentication, and permission to use it in their own environment.

| Provider | What it’s used for |
|---|---|
| `openai-codex` with OAuth | Astra, Sol, Terra, and Luna for the lead Pi, planning, complex implementation, independent review, and some fallbacks. The default configuration does not grant access. |
| Command Code GOAT (`command-code`) | Ember for discovery, GLM 5.3 **Flash** for implementation and documentation, and DeepSeek for tests. This is a separate provider from OpenCode Go. |
| OpenCode Go (`opencode-go`) | Full `glm-5.3` for `plan-reviewer`, DeepSeek for prepasses and general-purpose work, and MiniMax for scout. `glm-5.3-flash` is a fallback for Flash, not full GLM. For full GLM, the `plan-reviewer` fallback is Astra, not Flash, provided the routing conditions are met. |
| Claude CLI | A separate `claude` installation with an existing sign-in, used for external review with Claude Opus 5.5 at Medium. The owner can also explicitly assign it implementation work under a separate procedure, but never as the reviewer of its own work. |

When the fallback conditions are met, the Flash chain for `worker` and `pilot-worker` is Command Code GLM Flash → OpenCode Go GLM Flash → Codex Luna Medium. Documentation roles have a different final fallback. A fallback doesn’t guarantee access or a switch. Check quota restrictions, independence, and the specific role against the [routes](skills/writing-plans/references/routes-and-reserves.md) and the router source.

</details>

<details>
<summary><strong>Review and procedures</strong></summary>

## Review and procedures

[handoff](skills/handoff/SKILL.md) explains how to keep reviewers independent and prepare the materials they need. Light uses `simple-code-reviewer`, Medium uses an external Claude reviewer, and Strong uses both `astra-reviewer` and an external Claude reviewer. The procedure also covers when substitutions are allowed and what to do if a reviewer is unavailable. By default, `plan-reviewer` checks the draft plan, but that does not replace the final independent review. The required prepass takes place before final review and does not decide whether to accept the work.

| Procedure | Purpose |
|---|---|
| [writing-plans](skills/writing-plans/SKILL.md) | task cards, plans, assignments, tests, parallel work, and recovery |
| [handoff](skills/handoff/SKILL.md) | review tiers, independent lanes, review packets, receipts, and consolidation |
| [code-reviewer](skills/code-reviewer/SKILL.md) | how to review a specific revision and report the findings |
| [claude-review](skills/claude-review/SKILL.md) | external review through the installed Claude CLI and a trusted runner |
| [claude-worker](skills/claude-worker/SKILL.md) | external implementation only on explicit assignment by the owner, not review |
| [test-writer](skills/test-writer/SKILL.md) | designing and checking tests |


`session-metrics` is an external BB plugin for measurement and compatibility checks. It is not part of this kit and is not needed to record a receipt with `review_round.py record`. If the plugin is unavailable, measurement and compatibility remain unverified; they do not count as passed.

</details>

<details>
<summary><strong>Extensions and packages</strong></summary>

## Extensions and packages

Pi can discover local extensions in `extensions/` if extension loading is enabled. Whether they actually load depends on the environment:

| File | Purpose |
|---|---|
| [fast-explorer-router.ts](extensions/fast-explorer-router.ts) | virtual scout and permitted fallbacks when quota is exhausted |
| [curated-skills.ts](extensions/curated-skills.ts) | blocks creation of new skills through `skill_manage` |
| [prompt-context.ts](extensions/prompt-context.ts) | transforms parts of the system context and skill descriptions |
| [pi-web-fetch-only.ts](extensions/pi-web-fetch-only.ts) | registers fetch and a configuration command from `rpiv-web-tools` |
| [smoke-break.ts](extensions/smoke-break.ts) | unobtrusive check-in on how a long main turn is going |

[settings.json](settings.json) pins the npm sources below. These are declarations, not proof that the packages are installed or loaded. The three marked packages have `extensions: []`, which disables their own extensions but does not, by itself, block other resource types in those packages. The local `pi-web-fetch-only` extension uses `rpiv-web-tools`, while `pi-codex-native-search` is declared separately for search.

In one isolated SDK discovery check, `diagram`, `plannotator`, and `parse-document` appeared among the skills even though the Plannotator package’s extension was filtered out. That result does not establish that an extension, a model, or every resource will work in another installation.

| Package and version | Purpose |
|---|---|
| `@gotgenes/pi-subagents@26.0.2` | subagents |
| `@juicesharp/rpiv-ask-user-question@2.16.0` | structured questions for the owner |
| `@juicesharp/rpiv-web-tools@2.16.0` | web tools; package extensions filtered out |
| `@plannotator/pi-extension@0.29.30` | interactive review; package extensions filtered out |
| `@siva-sub/pi-docparser@3.3.0` | local document parsing |
| `codex-dollar-autcomplete@0.1.2` | reference skills with `$` |
| `pi-cc-header@1.1.1` | header; package extensions filtered out |
| `pi-hermes-memory@0.11.0` | memory and session search when configured |
| `pi-live-theme@1.0.1` | theme selection |
| `@zhcsyncer/pi-tool-display-intent@0.10.1` | displays tool activity |
| `@juicesharp/rpiv-advisor@2.16.0` | a second opinion from a model |
| `@juicesharp/rpiv-btw@2.16.0` | side questions via `/btw` |
| `pi-codex-native-search@0.1.0` | native search from the Codex provider |
| `@99percentpeople/pi-todo@1.2.10` | todo list |
| `pi-powerline-footer@0.22.0` | status line |
| `@mjfuertesf/pi-quota-status@0.2.0` | quota status for supported providers |
| `pi-blackhole@0.5.20` | context compaction and observational memory |
| `pi-codemode-compact@0.5.2` | compact display for codemode |
| `pi-tps-footer@1.2.0` | generation speed in the status line |

The settings also enable the built-in `codemode`. Packages and external services may need separate configuration, dependencies, and permissions. Being on the list doesn’t mean they work. Check [settings.json](settings.json) for versions and filters, and `manifest.json` for the exact file inventory.

</details>
