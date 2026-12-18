import { getSupportedThinkingLevels, type Api, type AssistantMessage, type Model, type ModelThinkingLevel } from "@earendil-works/pi-ai";
import { closeSync, constants, fstatSync, lstatSync, openSync, readFileSync, writeSync } from "node:fs";
import { join } from "node:path";
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";

const CC = "command-code";
const GO = "opencode-go";
const CODEX = "openai-codex";
const SCOUT = "scout/fast-explorer";
const EMBER = "meta/muse-ember-1.1";
const CC_DEEPSEEK = "deepseek/deepseek-v4.1-flash";
const GO_DEEPSEEK = "deepseek-v4.1-flash";
const CC_GLM = "z-ai/glm-5.3-flash";
const GO_GLM = "glm-5.3-flash";
const GO_GLM_FULL = "glm-5.3";
const MINIMAX = "minimax-m3.1-flash";
const TERRA = "gpt-6.1-terra";
const LUNA = "gpt-6-luna";
const LUNA56 = "gpt-5.6-luna";
const UNKNOWN_RESET_MS = 15 * 60_000;
const CC_QUOTA_PREFIX = "Command Code subscription quota exceeded: ";
const CODEX_QUOTA_PREFIX = "Codex subscription quota exceeded: ";
const FIXED_ROLES = new Set([
  "astra-reviewer", "code-reviewer", "simple-code-reviewer",
]);
const SCOUT_ROLES = new Set(["docs-reader", "explorer", "hard-explorer"]);

type Line = { provider: string; id: string; level: ModelThinkingLevel };
type Target = { model: Model<Api>; line: Line };
type Quota = { reason: "weekly-plan" | "go-plan" | "insufficient-quota" | "codex-plan"; resetAt?: number };
const line = (provider: string, id: string, level: ModelThinkingLevel): Line => ({ provider, id, level });
const key = (model: { provider: string; id: string }) => `${model.provider}/${model.id}`;
const identity = (id: string) => {
  const model = id.split("/").at(-1)!;
  return /^deepseek-v4\.1-flash-(?:ultra)?fast$/u.test(model) ? GO_DEEPSEEK : model;
};
const scoutPrimary = line(CC, EMBER, "low");
const scoutLines = [scoutPrimary, line(GO, MINIMAX, "low"), line(CODEX, TERRA, "low")];

function withCooldownFile(flags: number, use: (fd: number) => void): void {
  const dir = getAgentDir();
  const owner = process.getuid?.();
  let fd: number | undefined;
  try {
    const parent = lstatSync(dir);
    if (!parent.isDirectory() || (parent.mode & 0o077) !== 0 || (owner !== undefined && parent.uid !== owner)) return;
    fd = openSync(join(dir, "subscription-quota.tsv"), flags | constants.O_NOFOLLOW, 0o600);
    const file = fstatSync(fd);
    if (!file.isFile() || file.nlink !== 1 || (file.mode & 0o077) !== 0 || (owner !== undefined && file.uid !== owner)) return;
    use(fd);
  } catch {
    // если общий файл недоступен, держим паузу хотя бы в текущей сессии
  } finally {
    if (fd !== undefined) closeSync(fd);
  }
}

function readCooldowns(cooldown: Map<string, number>, now: number): void {
  for (const [provider, reset] of cooldown) if (reset <= now) cooldown.delete(provider);
  withCooldownFile(constants.O_RDONLY | constants.O_NONBLOCK, fd => {
    for (const row of readFileSync(fd, "utf8").split("\n")) {
      const record = /^(command-code|opencode-go|openai-codex)\t([0-9]+)$/u.exec(row);
      if (!record) continue;
      const reset = Number(record[2]);
      if (Number.isSafeInteger(reset) && reset > Math.max(now, cooldown.get(record[1]) ?? 0)) cooldown.set(record[1], reset);
    }
  });
}

function rememberCooldown(cooldown: Map<string, number>, provider: string, resetAt: number | undefined): void {
  const now = Date.now();
  readCooldowns(cooldown, now);
  if (provider !== CC && provider !== GO && provider !== CODEX) return;
  const resume = resetAt && Number.isSafeInteger(resetAt) && resetAt > now
    ? resetAt : cooldown.get(provider) ?? now + UNKNOWN_RESET_MS;
  if (resume <= (cooldown.get(provider) ?? 0)) return;
  cooldown.set(provider, resume);
  // пишем строку одним O_APPEND, чтобы процессы не затирали записи друг друга
  withCooldownFile(constants.O_WRONLY | constants.O_CREAT | constants.O_APPEND | constants.O_NONBLOCK,
    fd => { writeSync(fd, `${provider}\t${resume}\n`); });
}

function asObject(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : undefined;
}

function quotaFor(message: AssistantMessage): Quota | undefined {
  if (message.stopReason !== "error" || !message.errorMessage) return;
  const text = message.errorMessage.replace(CC_QUOTA_PREFIX, "").replace(CODEX_QUOTA_PREFIX, "").trim();
  const bodyText = text.replace(/^429(?:\s*:\s*|\s+)/u, "");
  if (message.provider === CODEX) {
    // Pi пишет "usage limit" и для обычного 429, поэтому нужны и план, и время сброса
    const reset = /^You have hit your ChatGPT usage limit \([a-z0-9 _-]+ plan\)\. Try again in ~([0-9]{1,6}) min\.$/u.exec(bodyText);
    // Pi округляет время до минут - держим паузу с запасом в минуту
    if (reset) return { reason: "codex-plan", resetAt: Date.now() + (Number(reset[1]) + 1) * 60_000 };
  }
  if (message.provider === GO && bodyText === "GoUsageLimitError") return { reason: "go-plan" };
  if (text === "insufficient_quota") return { reason: "insufficient-quota" };
  let body: unknown;
  try { body = JSON.parse(bodyText); } catch { return; }
  const nested = asObject(body)?.error;
  const list = Array.isArray(nested) ? nested : body;
  if (message.provider === GO && Array.isArray(list) && list.length === 1 && asObject(list[0])?.type === "GoUsageLimitError") {
    return { reason: "go-plan" };
  }
  const error = asObject(nested) ?? asObject(body);
  if (!error) return;
  if (error.code === "insufficient_quota" || error.type === "insufficient_quota") return { reason: "insufficient-quota" };
  if (message.provider === CC) {
    // RATE_LIMITED is also used for throttling. Require the complete weekly-plan signal.
    if (error.type !== "rate_limit_error" || error.code !== "RATE_LIMITED" || typeof error.message !== "string") return;
    const reset = /^You've reached your weekly usage limit for your plan\. Your limit resets at (\S+)\. Please wait for the window to reset or upgrade your plan to continue\.$/u.exec(error.message);
    const resetAt = reset && Date.parse(reset[1]);
    if (typeof resetAt === "number" && Number.isFinite(resetAt)) return { reason: "weekly-plan", resetAt };
    return;
  }
  if (message.provider === GO && error.type === "GoUsageLimitError") return { reason: "go-plan" };
  if (message.provider === CODEX && ["usage_limit_reached", "subscription_sharing_usage_limit_exceeded", "subscription_sharing_workplace_individual_usage_limit_exceeded"].some(code => code === error.type || code === error.code)) {
    return { reason: "codex-plan", resetAt: typeof error.resets_at === "number" ? error.resets_at * 1000 : undefined };
  }
}

function subscriptionModel(model: Model<Api>, ctx: ExtensionContext): boolean {
  const base = model.baseUrl.replace(/\/$/u, "");
  if (model.provider === CC) return base === "https://api.commandcode.ai/provider/v1";
  if (model.provider === GO) return base.startsWith("https://opencode.ai/inference/go/") || base === "https://opencode.ai/zen/go/v1";
  return model.provider === CODEX && base === "https://chatgpt.com/backend-api" && ctx.modelRegistry.isUsingOAuth(model);
}

function roleFromPrompt(prompt: string): string {
  return [...prompt.matchAll(/^<active_agent name="([\w-]+)"\/>\n\n# Environment$/gmu)].at(-1)?.[1] ?? "";
}

function exclusionsFromPrompt(prompt: string): Set<string> | undefined {
  const match = /^Pi quota exclusions: (none|[\w./-]+(?:, [\w./-]+)*)(?:\r?\n|$)/u.exec(prompt);
  return match && match[1] !== "none" ? new Set(match[1].split(", ").map(identity)) : match ? new Set() : undefined;
}

function reserves(primary: Line, role: string, exclusions: Set<string> | undefined): Line[] {
  const { provider, id, level } = primary;
  // Cross-model candidates in assignments need the parent's exclusions. Same-model aliases
  // preserve the planner/author/reviewer identity even without task metadata.
  const cross = exclusions !== undefined || SCOUT_ROLES.has(role);
  if (role === "plan-reviewer") {
    return cross && provider === GO && id === GO_GLM_FULL ? [line(CODEX, "gpt-6.3-astra", "medium")] : [];
  }
  if (FIXED_ROLES.has(role)) return [];
  if (!role && provider === CODEX && id === "gpt-6.3-astra" && level === "low") {
    return [line(GO, GO_DEEPSEEK, "low"), line(CC, CC_GLM, "high")];
  }
  if (provider === GO && id === GO_DEEPSEEK && role === "simplicity-review-prepass") {
    return cross ? [line(CC, CC_GLM, "max"), line(CODEX, TERRA, "max")] : [];
  }
  if (provider === CC && id === CC_DEEPSEEK && role === "test-worker") {
    return [line(GO, GO_DEEPSEEK, "low"), ...(cross ? [line(CODEX, LUNA56, "medium")] : [])];
  }
  const terra = cross ? [line(CODEX, TERRA, level)] : [];
  if (provider === GO && id === GO_DEEPSEEK && role === "code-reviewer-prepass") {
    return [line(CC, CC_DEEPSEEK, level), ...(cross ? [line(CODEX, LUNA56, "high")] : [])];
  }
  if (provider === CC && id === CC_DEEPSEEK) return [line(GO, GO_DEEPSEEK, level), ...terra];
  if (provider === GO && id === GO_DEEPSEEK) return [line(CC, CC_DEEPSEEK, level), ...terra];
  const glmTail = role === "worker" || role === "pilot-worker"
    ? (cross ? [line(CODEX, LUNA, "medium")] : [])
    : terra;
  if (provider === CC && id === CC_GLM) return [line(GO, GO_GLM, level), ...glmTail];
  if (provider === GO && id === GO_GLM) return [line(CC, CC_GLM, level), ...glmTail];
  if (provider === CC && id === EMBER && cross) return [line(GO, GO_DEEPSEEK, "low"), line(CODEX, TERRA, "low")];
  if (provider === CODEX && cross) {
    const effort = level === "high" ? "high" : "low";
    return [line(GO, GO_DEEPSEEK, effort), line(CC, CC_DEEPSEEK, effort)];
  }
  return [];
}

export default function (pi: ExtensionAPI) {
  const cooldown = new Map<string, number>();
  const visited = new Set<string>();
  let primary: Target | undefined;
  let physicalSwitch: Target | undefined;
  let scoutLine: Line | undefined;
  let configuredReserves: Line[] = [];
  let exclusions: Set<string> | undefined;
  let streamed = false;
  let cooldownError: string | undefined;

  function candidate(lines: Line[], images: boolean, ctx: ExtensionContext): Target | undefined {
    const available = ctx.modelRegistry.getAvailable();
    for (const next of lines) {
      if (visited.has(next.provider) || (cooldown.get(next.provider) ?? 0) > Date.now() || exclusions?.has(identity(next.id))) continue;
      const model = available.find(item => key(item) === key(next));
      if (!model || !subscriptionModel(model, ctx) || !getSupportedThinkingLevels(model).includes(next.level) || (images && !model.input.includes("image"))) continue;
      return { model, line: next };
    }
  }

  async function select(target: Target, ctx: ExtensionContext): Promise<boolean> {
    if (ctx.model && key(ctx.model) === SCOUT) {
      scoutLine = target.line;
      return true;
    }
    if (!(await pi.setModel(target.model))) return false;
    physicalSwitch = target;
    pi.setThinkingLevel(target.line.level);
    return true;
  }

  pi.registerVirtualModel({
    provider: "scout",
    id: "fast-explorer",
    name: "Fast Explorer (Ember → MiniMax)",
    thinkingLevels: ["low"],
    route(request, ctx) {
      readCooldowns(cooldown, Date.now());
      const images = request.messages.some(message => Array.isArray(message.content) && message.content.some(block => block.type === "image"));
      const lines = scoutLine ? [scoutLine, ...scoutLines.filter(item => item !== scoutLine)] : scoutLines;
      const target = candidate(lines, images, ctx);
      if (!target) throw new Error("Fast Explorer: no available subscription line for this request.");
      // сводка для сжатия контекста не должна менять линию, по которой учитываем квоту основного запроса
      if (request.reason !== "direct") scoutLine = target.line;
      return { model: target.model, thinkingLevel: target.line.level };
    },
  });

  pi.on("input", (event, ctx) => {
    const model = ctx.model;
    if (!model || key(model) === SCOUT || !exclusionsFromPrompt(event.text)?.has(identity(model.id))) return;
    // Do not call even the primary model when the assignment explicitly excludes its identity.
    pi.appendEntry("subscription-quota-route", { reason: "excluded-primary", from: key(model) });
    if (ctx.hasUI) ctx.ui.notify("Pi quota: the assignment excludes the selected model.", "error");
    return { action: "handled" };
  });

  pi.on("session_before_compact", (_event, ctx) => {
    // Pi может начать сжимать контекст до before_agent_start - не отправляем его на остывающую линию
    const model = ctx.model;
    if (!model || !subscriptionModel(model, ctx)) return;
    const now = Date.now();
    readCooldowns(cooldown, now);
    if ((cooldown.get(model.provider) ?? 0) > now) return { cancel: true };
  });

  pi.on("before_agent_start", async (event, ctx) => {
    cooldownError = undefined;
    visited.clear();
    physicalSwitch = undefined;
    scoutLine = undefined;
    const role = roleFromPrompt(event.systemPrompt);
    // Native child continuations reuse the last explicit assignment; a fresh user assignment replaces it.
    if (event.messageType === "user") exclusions = exclusionsFromPrompt(event.prompt);
    const model = ctx.model;
    const virtual = model && key(model) === SCOUT;
    primary = model && { model, line: line(model.provider, model.id, pi.getThinkingLevel()) };
    configuredReserves = virtual ? scoutLines : primary ? reserves(primary.line, role, exclusions) : [];
    if (!primary || (!virtual && !subscriptionModel(primary.model, ctx))) {
      configuredReserves = [];
      return;
    }
    const now = Date.now();
    readCooldowns(cooldown, now);
    const route = virtual ? scoutPrimary : primary.line;
    const resetAt = cooldown.get(route.provider);
    const cooling = resetAt !== undefined && resetAt > now;
    if (!virtual && !cooling) return;
    const images = (event.messageType === "user" ? !!event.images?.length
      : Array.isArray(event.message.content) && event.message.content.some(block => block.type === "image"))
      || ctx.sessionManager.buildSessionProjection().messages.some(message => "content" in message && Array.isArray(message.content) && message.content.some(block => block.type === "image"));
    const next = candidate(configuredReserves, images, ctx);
    let selected = false;
    if (next) {
      try { selected = await select(next, ctx); } catch { /* резерв мог стать недоступен после проверки каталога */ }
    }
    if (next && selected) {
      if (key(next.line) !== key(route)) {
        pi.appendEntry("subscription-quota-route", { reason: cooling ? "cooldown" : "unavailable", from: key(route), to: key(next.line) });
      }
    } else if (!virtual && cooling) {
      const reset = new Date(resetAt).toJSON() ?? "its reset";
      cooldownError = `Pi quota: ${key(route)} is on cooldown until ${reset}; no ${next ? "selectable" : "eligible"} reserve.`;
      ctx.abort();
      pi.appendEntry("subscription-quota-route", {
        reason: next ? "cooldown-reserve-selection-failed" : "cooldown-no-reserve",
        from: key(route), to: null, resetAt,
      });
    }
  });

  pi.on("turn_start", () => { streamed = false; });
  pi.on("message_update", event => {
    if (/^(text|thinking|toolcall)_/u.test(event.assistantMessageEvent.type)) streamed = true;
  });
  pi.on("message_end", (event, ctx) => {
    const message = event.message;
    if (message.role !== "assistant") return;
    if (cooldownError && message.stopReason === "aborted") return { message: { ...message, errorMessage: cooldownError } };
    if (message.provider !== CC && message.provider !== CODEX) return;
    const quota = quotaFor(message);
    const prefix = quota?.reason === "weekly-plan" ? CC_QUOTA_PREFIX : quota?.reason === "codex-plan" ? CODEX_QUOTA_PREFIX : undefined;
    if (!prefix || message.errorMessage?.startsWith(prefix)) return;
    const model = ctx.modelRegistry.find(message.provider, message.model);
    if (!model || !subscriptionModel(model, ctx)) return;
    // Pi повторяет обычный 429 до agent_before_settle - помечаем только подтвержденную квоту
    return { message: { ...message, errorMessage: prefix + message.errorMessage } };
  });

  pi.on("agent_before_settle", async (event, ctx) => {
    if (event.outcome !== "error" || streamed || ctx.signal?.aborted) return;
    const target = event.context.contextEntries.findLast(entry => entry.messages.length)?.sourceEntry;
    if (target?.type !== "message" || target.message.role !== "assistant" || target.message.content.length) return;
    const message = target.message;
    const expected = ctx.model && key(ctx.model) === SCOUT ? scoutLine : physicalSwitch?.line ?? primary?.line;
    if (!expected || key(expected) !== `${message.provider}/${message.model}`) return;
    const failed = ctx.modelRegistry.find(message.provider, message.model);
    const quota = quotaFor(message);
    if (!quota || !failed || !subscriptionModel(failed, ctx)) return;
    visited.add(message.provider);
    rememberCooldown(cooldown, message.provider, quota.resetAt);
    const previous = event.context.llmMessages.at(-2);
    if (event.continue || event.context.pendingMessages.length || !previous || (previous.role !== "user" && previous.role !== "toolResult")) return;
    const images = event.context.llmMessages.some(item => Array.isArray(item.content) && item.content.some(block => block.type === "image"));
    const next = candidate(configuredReserves, images, ctx);
    if (!next || !(await select(next, ctx))) {
      pi.appendEntry("subscription-quota-route", { reason: quota.reason, from: key(expected), to: null });
      return;
    }
    // Remove just the failed response from model context; retain the transcript and any tool results.
    return {
      entries: [...event.entries,
        { type: "context_edit", targetId: target.id, replacement: null },
        { type: "custom", customType: "subscription-quota-route", data: { reason: quota.reason, from: key(expected), to: key(next.line) } },
      ],
      continue: true,
    };
  });

  pi.on("agent_settled", async (_event, ctx) => {
    const restore = primary;
    const switched = physicalSwitch;
    physicalSwitch = undefined;
    if (restore && switched && ctx.model && key(ctx.model) === key(switched.line) && await pi.setModel(restore.model)) {
      pi.setThinkingLevel(restore.line.level);
    }
  });
}
