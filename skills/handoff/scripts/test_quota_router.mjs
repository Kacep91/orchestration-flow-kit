#!/usr/bin/env node
/**
 * Isolated SDK checks for the Pi subscription-quota router
 * (`extensions/fast-explorer-router.ts`).
 *
 * These run the real extension inside a native Pi agent session with faux
 * providers: no network, no credentials, no files touched outside a private
 * temporary agent directory. Expectations come from the approved route matrix,
 * not from the router's current behaviour:
 *
 *   * a confirmed subscription quota before a material answer moves the same
 *     request to the next allowed subscription line, and only that;
 *   * an ordinary 429, an auth failure, a format error, an abort and a partial
 *     answer never switch lines;
 *   * the exhausted chain stops once per line, without cycling, and records an
 *     empty target;
 *   * the assignment's first line `Pi quota exclusions: none` (or a comma list
 *     of model ids) gates cross-model reserves, and an excluded primary is not
 *     called at all;
 *   * a quota cooldown returns to the primary line after its reset;
 *   * tool side effects run exactly once across a switch;
 *   * the tests chain is Command Code DeepSeek Low -> OpenCode Go DeepSeek Low ->
 *     `openai-codex/gpt-5.6-luna` Medium;
 *   * worker and pilot-worker run Command Code `z-ai/glm-5.3-flash` Low ->
 *     OpenCode Go `glm-5.3-flash` Low -> `openai-codex/gpt-6-luna` Medium;
 *   * docs-updater keeps the same GLM primary line but ends on
 *     `openai-codex/gpt-6.1-terra` High;
 *   * ordinary code-reviewer-prepass runs OpenCode Go DeepSeek High -> Command
 *     Code DeepSeek High -> `openai-codex/gpt-5.6-luna` High, and the Luna line
 *     needs the assignment's exclusions metadata and must not be excluded;
 *   * general-purpose is OpenCode Go DeepSeek High -> Command Code DeepSeek
 *     High -> `openai-codex/gpt-6.1-terra` High;
 *   * the draft-only plan-reviewer is OpenCode Go GLM 5.3 Max and may switch
 *     only to Astra 6.3 Medium on confirmed Go quota, with an exclusions line
 *     present and Astra not excluded;
 *   * an image request skips a reserve that cannot accept images;
 *   * canonical reviewer lines never fall back silently.
 *
 * Run from the repository root: `node skills/handoff/scripts/test_quota_router.mjs`
 */

import { test } from 'node:test';
import { strict as assert } from 'node:assert';
import { registerHooks } from 'node:module';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const POLICY_ROOT = process.env.PI_POLICY_ROOT
  ? process.env.PI_POLICY_ROOT
  : dirname(dirname(dirname(dirname(fileURLToPath(import.meta.url)))));

function installRoot() {
  if (process.env.PI_INSTALL_ROOT) return process.env.PI_INSTALL_ROOT;
  const releases = join(POLICY_ROOT, "install", "releases");
  const version = name => name.split(/[.\-]/).map(part => (/^\d+$/.test(part) ? Number(part) : part));
  const found = readdirSync(releases, { withFileTypes: true })
    .filter(entry => entry.isDirectory())
    .map(entry => entry.name)
    .sort((left, right) => {
      const a = version(left), b = version(right);
      for (let i = 0; i < Math.max(a.length, b.length); i++) {
        if (a[i] === b[i]) continue;
        if (a[i] === undefined) return -1;
        if (b[i] === undefined) return 1;
        return a[i] > b[i] ? -1 : 1;
      }
      return 0;
    })
    .map(name => join(releases, name, "node_modules"))
    .find(path => {
      try {
        readFileSync(join(path, "@earendil-works", "pi-ai", "package.json"));
        return true;
      } catch {
        return false;
      }
    });
  if (!found) throw new Error("no Pi installation with @earendil-works/pi-ai found");
  return found;
}

const MODULES = installRoot();

// The policy tree has no node_modules of its own, so bare specifiers used by the
// extension are resolved against the installed release before the extension and
// the harness are imported.
const barePackage = specifier => {
  if (specifier.startsWith(".") || specifier.startsWith("/") || specifier.includes(":")) return undefined;
  const parts = specifier.split("/");
  return specifier.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0];
};
registerHooks({
  resolve(specifier, context, nextResolve) {
    try {
      return nextResolve(specifier, context);
    } catch (missing) {
      const pkg = barePackage(specifier);
      if (!pkg) throw missing;
      let manifest;
      try {
        manifest = JSON.parse(readFileSync(join(MODULES, pkg, "package.json"), "utf8"));
      } catch {
        throw missing;
      }
      const key = "." + specifier.slice(pkg.length);
      const entries = manifest.exports || { ".": manifest.module || manifest.main || "./index.js" };
      const pick = value => value.import || value.default || value;
      let target;
      if (entries[key]) target = pick(entries[key]);
      else {
        for (const [pattern, value] of Object.entries(entries)) {
          const head = pattern.split("*")[0];
          if (!pattern.includes("*") || !key.startsWith(head)) continue;
          target = pick(value).replace("*", key.slice(head.length));
          break;
        }
      }
      if (!target) throw missing;
      return {
        url: new URL(pkg + "/" + target.replace(/^\.\//, ""), pathToFileURL(MODULES + "/")).href,
        shortCircuit: true,
        format: "module",
      };
    }
  },
});

const {
  fauxProvider, fauxAssistantMessage: reply, fauxToolCall, fauxText,
  InMemoryCredentialStore, getSupportedThinkingLevels,
} = await import("@earendil-works/pi-ai");
const {
  createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager,
} = await import("@earendil-works/pi-coding-agent");
const { Type } = await import("typebox");
const router = (await import(pathToFileURL(join(POLICY_ROOT, "extensions", "fast-explorer-router.ts")).href)).default;

const CC = "command-code";
const GO = "opencode-go";
const CODEX = "openai-codex";
const CC_DEEPSEEK = "deepseek/deepseek-v4.1-flash";
const EMBER = "meta/muse-ember-1.1";
const GO_DEEPSEEK = "deepseek-v4.1-flash";
const CC_GLM = "z-ai/glm-5.3-flash";
const GO_GLM_FULL = "glm-5.3";
const GO_GLM_FLASH = "glm-5.3-flash";
const MINIMAX = "minimax-m3.1-flash";
const ASTRA = "gpt-6.3-astra";
const TERRA = "gpt-6.1-terra";
const LUNA = "gpt-6-luna";
const LUNA56 = "gpt-5.6-luna";
const SOL = "gpt-6.2-sol";
const CC_URL = "https://api.commandcode.ai/provider/v1";
const GO_URL = "https://opencode.ai/inference/go/openai/v1";
const CODEX_URL = "https://chatgpt.com/backend-api";

const BASE = Date.UTC(2026, 0, 5, 9, 0, 0);
let now = BASE;
Date.now = () => now;
globalThis.fetch = () => { throw new Error("network is not allowed in this test"); };

const error = (text, blocks = []) => reply(blocks, { stopReason: "error", errorMessage: text });
const ordinary429 = '429: {"message":"Too many requests","type":"rate_limit_error","code":"RATE_LIMITED"}';
const goQuota = '429: {"error":{"type":"GoUsageLimitError"}}';
const weeklyQuota = () => `429: ${JSON.stringify({
  message: `You've reached your weekly usage limit for your plan. Your limit resets at ${new Date(now + 60_000).toISOString()}. Please wait for the window to reset or upgrade your plan to continue.`,
  type: "rate_limit_error",
  code: "RATE_LIMITED",
})}`;
const png = {
  type: "image", mimeType: "image/png",
  data: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
};

function pricingMap(model) {
  return getSupportedThinkingLevels(model).includes("xhigh") ? { xhigh: "xhigh" } : undefined;
}

/**
 * Run one fresh session. `responses` maps a provider to its scripted replies,
 * `prompts` are sent in order, and everything the router did is returned:
 * the served attempts, the tool executions, the quota trace and the state the
 * session settled in.
 */
async function runScenario({ role, initial, thinking = "low", responses = {}, prompts, goImages = true, emberImages = true, markerImages = false, afterAttempt }) {
  now = BASE;
  const agentDir = mkdtempSync(join(tmpdir(), "quota-router-agent-"));
  writeFileSync(join(agentDir, "auth.json"), "{}");
  writeFileSync(join(agentDir, "models-store.json"), "{}");
  // The router records provider cooldowns in the agent directory; keep that file
  // inside the private fixture so no run can observe or change the real one.
  const previousAgentDir = process.env.PI_CODING_AGENT_DIR;
  process.env.PI_CODING_AGENT_DIR = agentDir;
  const attempts = [];
  let tools = 0;
  const events = [];
  const credentials = new InMemoryCredentialStore();
  await credentials.modify(CODEX, async () => ({
    type: "oauth", access: "fixture", refresh: "fixture", expires: now + 3_600_000,
  }));
  const runtime = await ModelRuntime.create({ credentials, modelsPath: null, refreshOnCreate: false });
  const providers = {
    [CC]: fauxProvider({
      provider: CC,
      models: [
        { id: CC_DEEPSEEK, reasoning: true, input: ["text", "image"] },
        { id: CC_GLM, reasoning: true, input: ["text", "image"] },
        { id: EMBER, reasoning: true, input: emberImages ? ["text", "image"] : ["text"] },
      ],
    }),
    [GO]: fauxProvider({
      provider: GO,
      models: [
        { id: GO_DEEPSEEK, reasoning: true, input: goImages ? ["text", "image"] : ["text"] },
        { id: GO_GLM_FULL, reasoning: true, input: ["text", "image"] },
        { id: MINIMAX, reasoning: true, input: goImages ? ["text", "image"] : ["text"] },
        { id: GO_GLM_FLASH, reasoning: true, input: ["text", "image"] },
      ],
    }),
    [CODEX]: fauxProvider({
      provider: CODEX,
      models: [
        { id: LUNA, reasoning: true, input: ["text", "image"] },
        { id: LUNA56, reasoning: true, input: ["text", "image"] },
        { id: SOL, reasoning: true, input: ["text", "image"] },
        { id: ASTRA, reasoning: true, input: ["text", "image"] },
        { id: TERRA, reasoning: true, input: ["text", "image"] },
      ],
    }),
  };
  const register = (provider, baseUrl, thinkingLevelMap) => {
    const faux = providers[provider];
    const models = faux.models.map(model => ({ ...model, baseUrl, thinkingLevelMap }));
    const upstream = faux.provider;
    runtime.registerNativeProvider({
      ...upstream,
      getModels: () => models,
      getAllModels: () => models,
      auth: provider === CODEX
        ? {
            oauth: {
              name: "fixture", isSubscription: true,
              toAuth: async () => ({ auth: { apiKey: "fixture" } }),
              login: async () => { throw new Error("login is not allowed in this test"); },
              refresh: async () => { throw new Error("refresh is not allowed in this test"); },
            },
          }
        : upstream.auth,
      streamSimple(model, context, options) {
        attempts.push({
          provider: model.provider,
          model: model.id,
          thinking: options?.reasoning,
          toolResults: context.messages.filter(item => item.role === "toolResult" && item.toolCallId === "marker_1").length,
          hasImage: context.messages.some(item => Array.isArray(item.content)
            && item.content.some(block => block.type === "image")),
        });
        afterAttempt?.({ agentDir, model, attempt: attempts.at(-1) });
        return upstream.streamSimple(model, context, options);
      },
    });
  };
  register(CC, CC_URL);
  register(GO, GO_URL, { max: "max" });
  register(CODEX, CODEX_URL, { xhigh: "xhigh" });
  await runtime.refresh({ allowNetwork: false });
  assert(runtime.isUsingOAuth(CODEX), "the fixture must authenticate as a subscription");
  for (const [provider, script] of Object.entries(responses)) providers[provider].setResponses(script);

  const settingsManager = SettingsManager.inMemory({
    retry: { enabled: true, baseDelayMs: 10, maxRetries: 1 },
    compaction: { enabled: false },
    promptCacheWarming: { enabled: false },
  });
  const cwd = process.cwd();
  const loader = new DefaultResourceLoader({
    cwd, agentDir, settingsManager, noExtensions: true, noContextFiles: true, noSkills: true,
    systemPromptOverride: () => `<active_agent name="${role}"/>\n\n# Environment\nFixture only`,
    extensionFactories: [
      { factory: router },
      {
        factory: pi => pi.registerTool({
          name: "marker", label: "Marker", description: "count executions", parameters: Type.Object({}),
          async execute() {
            tools++;
            return {
              content: markerImages
                ? [{ type: "text", text: "tool-result" }, png]
                : [{ type: "text", text: "tool-result" }],
              details: undefined,
            };
          },
        }),
      },
    ],
  });
  await loader.reload();
  const initialModel = initial[0] === "scout"
    ? {
        provider: "scout", id: "fast-explorer", api: "pi-virtual", name: "Fast Explorer",
        reasoning: true, input: ["text", "image"], baseUrl: "",
        thinkingLevelMap: { low: "low" },
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        contextWindow: 0, maxTokens: 0,
      }
    : runtime.getModel(...initial);
  const { session } = await createAgentSession({
    cwd, agentDir, settingsManager, modelRuntime: runtime,
    model: initialModel, thinkingLevel: thinking,
    resourceLoader: loader, sessionManager: SessionManager.inMemory(cwd),
  });
  session.subscribe(event => {
    if (event.type === "auto_retry_start" || event.type === "agent_end") events.push(event.type);
  });
  await session.bindExtensions({ onError: console.error });
  const steps = [];
  const quota = () => session.sessionManager.getEntries()
    .filter(entry => entry.customType === "subscription-quota-route")
    .map(entry => entry.data);
  try {
    for (const prompt of prompts) {
      if (typeof prompt === "string") await session.prompt(prompt, {});
      else {
        if (prompt.advanceMs) now += prompt.advanceMs;
        await session.prompt(prompt.text, { images: prompt.images });
      }
      steps.push({ attempts: attempts.length, quota: quota().length });
    }
    return {
      attempts, tools, events, steps,
      quota: quota(),
      settled: { provider: session.model.provider, model: session.model.id, thinking: session.thinkingLevel },
    };
  } finally {
    session.dispose();
    if (previousAgentDir === undefined) delete process.env.PI_CODING_AGENT_DIR;
    else process.env.PI_CODING_AGENT_DIR = previousAgentDir;
    rmSync(agentDir, { recursive: true, force: true });
  }
}

const none = "Pi quota exclusions: none\n";

test("a confirmed weekly quota moves the tests chain Command Code -> Go -> Luna 5.6", async () => {
  const run = await runScenario({
    role: "test-worker",
    initial: [CC, CC_DEEPSEEK],
    goImages: true,
    responses: {
      [CC]: [error(weeklyQuota()), reply("primary recovered")],
      [GO]: [error(goQuota), reply("go recovered")],
      [CODEX]: [reply("luna worked")],
    },
    prompts: [none + "author the assigned tests"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
    [[CC, CC_DEEPSEEK, "low"], [GO, GO_DEEPSEEK, "low"], [CODEX, LUNA56, "medium"]],
    "the same request runs on the next allowed subscription line, with Luna 5.6 launched at medium");
  assert.deepEqual(run.quota, [
    { reason: "weekly-plan", from: `${CC}/${CC_DEEPSEEK}`, to: `${GO}/${GO_DEEPSEEK}` },
    { reason: "go-plan", from: `${GO}/${GO_DEEPSEEK}`, to: `${CODEX}/${LUNA56}` },
  ], "each switch is recorded with the confirmed reason and the chosen line");
  for (const entry of run.quota) {
    for (const field of ["from", "reason", "to"]) {
      assert(Object.hasOwn(entry, field), `the trace names ${field}: ${JSON.stringify(entry)}`);
    }
  }
  assert(!run.events.includes("auto_retry_start"), "a confirmed quota is not a blind retry");
  assert.deepEqual(run.settled, { provider: CC, model: CC_DEEPSEEK, thinking: "low" },
    "the session returns to its primary line after the answer");
});

test("worker and pilot-worker run GLM Flash CC -> Go -> Luna 6 medium", async () => {
  for (const role of ["worker", "pilot-worker"]) {
    const run = await runScenario({
      role,
      initial: [CC, CC_GLM],
      thinking: "low",
      responses: {
        [CC]: [error(weeklyQuota())],
        [GO]: [error(goQuota)],
        [CODEX]: [reply("luna served the coding task")],
      },
      prompts: [none + "write the production change"],
    });
    assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
      [[CC, CC_GLM, "low"], [GO, GO_GLM_FLASH, "low"], [CODEX, LUNA, "medium"]],
      `${role}: GLM Flash tries the other provider before Luna 6 at medium`);
    assert.deepEqual(run.quota, [
      { reason: "weekly-plan", from: `${CC}/${CC_GLM}`, to: `${GO}/${GO_GLM_FLASH}` },
      { reason: "go-plan", from: `${GO}/${GO_GLM_FLASH}`, to: `${CODEX}/${LUNA}` },
    ], `${role}: each switch records the confirmed quota and the next line`);
  }
});

test("the ordinary prepass chain runs Go DeepSeek -> Command Code DeepSeek -> Luna 5.6 high", async () => {
  const run = await runScenario({
    role: "code-reviewer-prepass",
    initial: [GO, GO_DEEPSEEK],
    thinking: "high",
    responses: {
      [GO]: [error(goQuota)],
      [CC]: [error(weeklyQuota())],
      [CODEX]: [reply("luna served the prepass")],
    },
    prompts: [none + "review the assigned aspect"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
    [[GO, GO_DEEPSEEK, "high"], [CC, CC_DEEPSEEK, "high"], [CODEX, LUNA56, "high"]],
    "the prepass chain keeps high effort across both DeepSeek aliases and Luna 5.6");
  assert.deepEqual(run.quota, [
    { reason: "go-plan", from: `${GO}/${GO_DEEPSEEK}`, to: `${CC}/${CC_DEEPSEEK}` },
    { reason: "weekly-plan", from: `${CC}/${CC_DEEPSEEK}`, to: `${CODEX}/${LUNA56}` },
  ], "each switch records the confirmed quota and the chosen line");
  assert.deepEqual(run.settled, { provider: GO, model: GO_DEEPSEEK, thinking: "high" },
    "the prepass returns to its primary line after the answer");
});

test("the prepass shares Luna only when it is not excluded", async () => {
  const excluded = await runScenario({
    role: "code-reviewer-prepass",
    initial: [GO, GO_DEEPSEEK],
    thinking: "high",
    responses: {
      [GO]: [error(goQuota)],
      [CC]: [error(weeklyQuota())],
      [CODEX]: [reply("excluded Luna must not answer")],
    },
    prompts: ["Pi quota exclusions: gpt-5.6-luna\nreview the assigned aspect"],
  });
  assert.deepEqual(excluded.attempts.map(a => [a.provider, a.model]),
    [[GO, GO_DEEPSEEK], [CC, CC_DEEPSEEK]],
    "the excluded last line is omitted and the request stops on the DeepSeek chain");
  assert.deepEqual(excluded.quota.at(-1),
    { reason: "weekly-plan", from: `${CC}/${CC_DEEPSEEK}`, to: null },
    "the exhausted route names no replacement after the excluded Luna line");
});

test("the prepass does not switch to Luna without an exclusions line", async () => {
  const run = await runScenario({
    role: "code-reviewer-prepass",
    initial: [GO, GO_DEEPSEEK],
    thinking: "high",
    responses: {
      [GO]: [error(goQuota)],
      [CC]: [error(weeklyQuota())],
      [CODEX]: [reply("Luna needs the exclusions metadata")],
    },
    prompts: ["review the assigned aspect"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model]),
    [[GO, GO_DEEPSEEK], [CC, CC_DEEPSEEK]],
    "the same-model alias may serve, but Luna is not chosen without the first line");
  assert.deepEqual(run.quota.at(-1),
    { reason: "weekly-plan", from: `${CC}/${CC_DEEPSEEK}`, to: null },
    "the cross-model reserve is closed without the exclusions line");
});

test("docs-updater keeps Terra high at the end of the GLM chain", async () => {
  const run = await runScenario({
    role: "docs-updater",
    initial: [CC, CC_GLM],
    thinking: "high",
    responses: {
      [CC]: [error(weeklyQuota())],
      [GO]: [error(goQuota)],
      [CODEX]: [reply("terra updated the docs")],
    },
    prompts: [none + "update the assigned documentation"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
    [[CC, CC_GLM, "high"], [GO, GO_GLM_FLASH, "high"], [CODEX, TERRA, "high"]],
    "docs-updater shares the GLM chain but its final reserve stays Terra at high");
  assert.deepEqual(run.quota, [
    { reason: "weekly-plan", from: `${CC}/${CC_GLM}`, to: `${GO}/${GO_GLM_FLASH}` },
    { reason: "go-plan", from: `${GO}/${GO_GLM_FLASH}`, to: `${CODEX}/${TERRA}` },
  ], "the docs chain records its GLM switches and the Terra reserve");
});

test("the general-purpose chain runs Go DeepSeek -> Command Code DeepSeek -> Terra", async () => {
  const run = await runScenario({
    role: "general-purpose",
    initial: [GO, GO_DEEPSEEK],
    thinking: "high",
    responses: {
      [GO]: [error(goQuota)],
      [CC]: [error(weeklyQuota())],
      [CODEX]: [reply("terra served the general task")],
    },
    prompts: [none + "handle the general task"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
    [[GO, GO_DEEPSEEK, "high"], [CC, CC_DEEPSEEK, "high"], [CODEX, TERRA, "high"]],
    "the general-purpose chain keeps high effort on each subscription line");
  assert.deepEqual(run.quota, [
    { reason: "go-plan", from: `${GO}/${GO_DEEPSEEK}`, to: `${CC}/${CC_DEEPSEEK}` },
    { reason: "weekly-plan", from: `${CC}/${CC_DEEPSEEK}`, to: `${CODEX}/${TERRA}` },
  ], "each switch records the confirmed quota and the chosen line");
  assert.deepEqual(run.settled, { provider: GO, model: GO_DEEPSEEK, thinking: "high" },
    "the session returns to its primary line after the answer");
});

test("an ordinary 429 stays on the primary line", async () => {
  const run = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: { [CC]: [error(ordinary429), error(ordinary429), reply("recovered after retry")] },
    prompts: [none + "author the assigned tests"],
  });
  assert(run.attempts.length >= 1, run);
  assert(run.attempts.every(a => a.provider === CC), "throttling is not an exhausted subscription");
  assert.deepEqual(run.quota, [], "no line was chosen");
});

test("auth, format, abort and partial answers never switch lines", async () => {
  const cases = {
    auth: [error('401 {"error":{"code":"insufficient_quota"}}'), reply("unused")],
    format: [error("429 {invalid GoUsageLimitError"), reply("unused")],
    abort: [reply([], { stopReason: "aborted", errorMessage: weeklyQuota() })],
    partial: [error(weeklyQuota(), [fauxText("partial answer")])],
    // Same 429 code, but without the complete weekly-plan sentence: not a confirmed quota.
    nearMiss: [error(`429: ${JSON.stringify({
      message: "You've reached your weekly usage limit.", type: "rate_limit_error", code: "RATE_LIMITED",
    })}`), reply("unused")],
    serverError: [error(`500: ${JSON.stringify({
      message: "internal error", type: "rate_limit_error", code: "RATE_LIMITED",
    })}`), reply("unused")],
  };
  for (const [name, script] of Object.entries(cases)) {
    await test(name, async () => {
      const run = await runScenario({
        role: "test-worker", initial: [CC, CC_DEEPSEEK],
        responses: { [CC]: script, [GO]: [reply("go must not be used")] },
        prompts: [none + "author the assigned tests"],
      });
      assert(run.attempts.length >= 1, run);
      assert(run.attempts.every(a => a.provider === CC), `${name}: only the primary line may serve`);
      assert.deepEqual(run.quota, [], `${name}: no quota switch may be recorded`);
    });
  }
});

test("the single-element Go quota array is recognised", async () => {
  const arrayForm = await runScenario({
    role: "test-worker", initial: [GO, GO_DEEPSEEK],
    responses: {
      [GO]: [error('429: [{"type":"GoUsageLimitError"}]'), reply("unused")],
      [CC]: [reply("command code served the same request")],
      [CODEX]: [reply("unused")],
    },
    prompts: [none + "author the assigned tests"],
  });
  assert.equal(arrayForm.attempts[0].provider, GO, arrayForm);
  assert.equal(arrayForm.attempts.at(-1).provider, CC,
    "the single-element GoUsageLimitError array is confirmed quota, so the next line serves");
  assert.deepEqual(arrayForm.quota, [{ reason: "go-plan", from: `${GO}/${GO_DEEPSEEK}`, to: `${CC}/${CC_DEEPSEEK}` }]);
});

test("the plain-text ChatGPT limit is recognised", async () => {
  const chatgpt = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: {
      [CC]: [error(weeklyQuota())],
      [GO]: [error(goQuota)],
      [CODEX]: [error("You have hit your ChatGPT usage limit (plus plan). Try again in ~40 min."), reply("unused")],
    },
    prompts: [none + "author the assigned tests"],
  });
  assert.deepEqual(chatgpt.attempts.slice(0, 3).map(a => a.provider), [CC, GO, CODEX], chatgpt);
  assert.deepEqual(chatgpt.quota.at(-1), { reason: chatgpt.quota.at(-1).reason, from: `${CODEX}/${LUNA56}`, to: null },
    "the plain-text ChatGPT limit is confirmed quota and leaves the chain exhausted");
  assert.equal(chatgpt.attempts.slice(2).every(a => a.provider === CODEX), true,
    "no further line is called after the confirmed Codex quota");
});

test("the exhausted chain stops once per line without cycling", async () => {
  const run = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: {
      [CC]: [error(weeklyQuota()), reply("primary after the recorded reset")],
      [GO]: [error(goQuota), reply("unused")],
      [CODEX]: [error('429 {"error":{"code":"insufficient_quota"}}'), reply("unused")],
    },
    prompts: [none + "author the assigned tests", none + "second turn before any reset",
      { text: none + "third turn after the primary reset", advanceMs: 61_000 }],
  });
  assert.deepEqual(run.attempts.map(a => a.provider), [CC, GO, CODEX, CC],
    "each line is tried once, the paused primary is refused before any model call, and it returns after its reset");
  assert.equal(run.steps[1].attempts, run.steps[0].attempts,
    "a request made while every line is paused reaches no model");
  assert.equal(run.quota.at(-1).to, null, "the refused request records its reason and an empty target");
  assert.deepEqual(run.quota.slice(0, 3).map(entry => [entry.reason, entry.to ?? null]), [
    ["weekly-plan", `${GO}/${GO_DEEPSEEK}`],
    ["go-plan", `${CODEX}/${LUNA56}`],
    ["insufficient-quota", null],
  ], "the exhausted chain states that no line is left");
  assert.equal(run.quota.at(-1).to, null, "the refused turn records an empty target");
  assert.equal(run.quota.at(-1).from, `${CC}/${CC_DEEPSEEK}`, "the refused turn comes from the paused primary");
});

test("the assignment's exclusions gate the cross-model reserves", async () => {
  const limited = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: {
      [CC]: [error(weeklyQuota())],
      [GO]: [error(goQuota)],
      [CODEX]: [reply("excluded line must not answer")],
    },
    prompts: ["Pi quota exclusions: gpt-5.6-luna\nauthor the assigned tests"],
  });
  assert.deepEqual(limited.attempts.map(a => a.provider), [CC, GO], "the excluded model is not called");
  assert.deepEqual(limited.quota.at(-1), { reason: "go-plan", from: `${GO}/${GO_DEEPSEEK}`, to: null });

  const barred = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: { [CC]: [reply("excluded primary must not answer")], [GO]: [reply("unused")] },
    prompts: ["Pi quota exclusions: deepseek/deepseek-v4.1-flash\nauthor the assigned tests"],
  });
  assert.deepEqual(barred.attempts, [], "an excluded primary is refused before any model call");
  assert.deepEqual(barred.quota, [{ reason: "excluded-primary", from: `${CC}/${CC_DEEPSEEK}` }]);
});

test("the quota cooldown returns to the primary line after its reset", async () => {
  const run = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: {
      [CC]: [error(weeklyQuota()), reply("primary after reset")],
      [GO]: [reply("go after the quota"), reply("go during cooldown")],
      [CODEX]: [reply("unused")],
    },
    prompts: [none + "first turn", none + "second turn during cooldown",
      { text: none + "third turn after reset", advanceMs: 61_000 }],
  });
  assert.deepEqual(run.attempts.map(a => a.provider), [CC, GO, GO, CC],
    "the reserve serves the failed turn and the cooldown turn, and the primary returns once the reset passes");
  assert.deepEqual(run.quota.map(entry => entry.reason), ["weekly-plan", "cooldown"],
    "the cooldown decision is visible, not silently re-applied");
});

test("a switch after a tool call keeps exactly one tool execution", async () => {
  const run = await runScenario({
    role: "test-worker", initial: [CC, CC_DEEPSEEK],
    responses: {
      [CC]: [reply(fauxToolCall("marker", {}, { id: "marker_1" })), error(weeklyQuota())],
      [GO]: [reply("go continued with the tool result")],
      [CODEX]: [reply("unused")],
    },
    prompts: [none + "author the assigned tests"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.toolResults]),
    [[CC, 0], [CC, 1], [GO, 1]],
    "the reserve receives the existing tool result instead of repeating the tool");
  assert.equal(run.tools, 1, "the tool ran once");
});

test("scout rechecks its selected line before an image continuation", async () => {
  const run = await runScenario({
    role: "explorer", initial: ["scout", "fast-explorer"], goImages: false, emberImages: false, markerImages: true,
    responses: {
      [CC]: [reply(fauxToolCall("marker", {}, { id: "marker_1" }))],
      [CODEX]: [reply("terra handled the image")],
    },
    prompts: ["find the requested information"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.toolResults]), [
    [CC, EMBER, 0], [CODEX, TERRA, 1],
  ], `the image continuation skips the text-only Ember line and the text-only reserve: ${JSON.stringify(run.attempts)}`);
  assert.equal(run.attempts[1].hasImage, true, "the continuation must carry the tool image");
  assert.equal(run.tools, 1, "the tool ran once while the route was reselected");
});

test("scout rereads a valid provider pause between text continuations", async () => {
  const run = await runScenario({
    role: "explorer", initial: ["scout", "fast-explorer"], goImages: false, markerImages: false,
    responses: {
      [CC]: [reply(fauxToolCall("marker", {}, { id: "marker_1" }))],
      [GO]: [reply("minimax handled the continuation")],
    },
    afterAttempt: ({ agentDir, model }) => {
      if (model.provider === CC) {
        assert.equal(statSync(agentDir).mode & 0o777, 0o700, "the isolated agent directory must be private");
        const cooldownPath = join(agentDir, "subscription-quota.tsv");
        writeFileSync(cooldownPath, `${CC}\t${BASE + 60_000}\n`, { mode: 0o600 });
        chmodSync(cooldownPath, 0o600);
        assert.equal(statSync(cooldownPath).mode & 0o777, 0o600, "the shared cooldown file must be private");
      }
    },
    prompts: ["find the requested information"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.toolResults]), [
    [CC, EMBER, 0], [GO, MINIMAX, 1],
  ], "the next text request leaves the paused Ember line without probing it again");
  assert.equal(run.tools, 1, "the tool ran once while the paused line was skipped");
});

test("scout records a quota on Terra and stops without an eligible reserve", async () => {
  const run = await runScenario({
    role: "explorer", initial: ["scout", "fast-explorer"], goImages: false, emberImages: false, markerImages: true,
    responses: {
      [CC]: [reply(fauxToolCall("marker", {}, { id: "marker_1" }))],
      [CODEX]: [error("You have hit your ChatGPT usage limit (plus plan). Try again in ~40 min.")],
    },
    prompts: ["find the requested information"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.toolResults]), [
    [CC, EMBER, 0], [CODEX, TERRA, 1],
  ], "Terra is the only image-capable line after Ember and Minimax are filtered");
  assert.deepEqual(run.quota.at(-1), {
    reason: "codex-plan", from: `${CODEX}/${TERRA}`, to: null,
  }, "agent_before_settle records the new line quota and the absence of a reserve");
});

test("plan-reviewer switches from Go GLM max to Astra medium on confirmed Go quota with exclusions", async () => {
  const run = await runScenario({
    role: "plan-reviewer", initial: [GO, GO_GLM_FULL], thinking: "max",
    responses: {
      [GO]: [error(goQuota)],
      [CODEX]: [reply("astra reviewed the draft")],
    },
    prompts: [none + "review the plan draft"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model, a.thinking]),
    [[GO, GO_GLM_FULL, "max"], [CODEX, ASTRA, "medium"]],
    "the draft reviewer falls from OpenCode Go GLM max to Astra medium on confirmed Go quota");
  assert.deepEqual(run.quota, [
    { reason: "go-plan", from: `${GO}/${GO_GLM_FULL}`, to: `${CODEX}/${ASTRA}` },
  ], "the switch records the confirmed Go quota and the Astra lane");
});

test("plan-reviewer does not switch when Astra is excluded", async () => {
  const run = await runScenario({
    role: "plan-reviewer", initial: [GO, GO_GLM_FULL], thinking: "max",
    responses: {
      [GO]: [error(goQuota)],
      [CODEX]: [reply("excluded Astra must not answer")],
    },
    prompts: ["Pi quota exclusions: gpt-6.3-astra\nreview the plan draft"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model]), [[GO, GO_GLM_FULL]],
    "the excluded Astra lane is not called");
  assert.deepEqual(run.quota.at(-1),
    { reason: "go-plan", from: `${GO}/${GO_GLM_FULL}`, to: null },
    "the route is exhausted without naming a replacement");
});

test("plan-reviewer does not switch without an exclusions line", async () => {
  const run = await runScenario({
    role: "plan-reviewer", initial: [GO, GO_GLM_FULL], thinking: "max",
    responses: {
      [GO]: [error(goQuota)],
      [CODEX]: [reply("Astra needs the exclusions metadata")],
    },
    prompts: ["review the plan draft"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model]), [[GO, GO_GLM_FULL]],
    "no cross-model reserve is chosen without the exclusions line");
  assert.deepEqual(run.quota.at(-1),
    { reason: "go-plan", from: `${GO}/${GO_GLM_FULL}`, to: null });
});

test("plan-reviewer does not switch on an ordinary 429", async () => {
  const run = await runScenario({
    role: "plan-reviewer", initial: [GO, GO_GLM_FULL], thinking: "max",
    responses: {
      [GO]: [error(ordinary429), error(ordinary429), reply("recovered after retry")],
      [CODEX]: [reply("ordinary throttling is not a confirmed quota")],
    },
    prompts: [none + "review the plan draft"],
  });
  assert(run.attempts.length >= 1, run);
  assert(run.attempts.every(a => a.provider === GO), "ordinary throttling stays on GLM");
  assert.deepEqual(run.quota, [], "no quota switch is recorded");
});

test("a canonical reviewer line does not fall back on its own", async () => {
  const run = await runScenario({
    role: "code-reviewer", initial: [CODEX, SOL], thinking: "medium",
    responses: {
      [CC]: [reply("unused")], [GO]: [reply("unused")],
      [CODEX]: [error('429 {"error":{"code":"insufficient_quota"}}'), reply("unused")],
    },
    prompts: [none + "review the change"],
  });
  assert.deepEqual(run.attempts.map(a => [a.provider, a.model]), [[CODEX, SOL]],
    "the canonical reviewer is not silently replaced by another model");
  assert(run.quota.every(entry => entry.to === null), "the router never names a replacement reviewer");
});
