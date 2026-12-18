import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { userInfo } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const MAX_DIFF = 512 * 1024;
const MAX_FRAME = 16 * 1024;
const MAX_CANDIDATES = 40;
const MAX_ARITY_CHARS = 256;
const MAX_RESULTS = 8;
const MAX_MODEL_TOKENS = 1024;
const TIMEOUT_MS = 600_000;
const SYMBOL = /^[A-Za-z_$][A-Za-z0-9_$]{0,79}$/u;
const TOOL = 'find_consumers';
const GAP = 'Suggestions are limited to the frozen diff, may miss consumers, and are not a review verdict.';
const GO = { provider: 'opencode-go', id: 'deepseek-v4.1-flash', url: 'https://opencode.ai/inference/go/openai/v1' };
const CC = { provider: 'command-code', id: 'deepseek/deepseek-v4.1-flash', url: 'https://api.commandcode.ai/provider/v1' };
const TOOL_SPEC = {
    name: TOOL,
    description: 'Suggest locations for one exact ASCII symbol in the pinned diff; verify manually.',
    inputSchema: {
        type: 'object', additionalProperties: false, required: ['symbol'],
        properties: { symbol: { type: 'string', pattern: SYMBOL.source, maxLength: 80 } },
    },
};

function patchPath(value, prefix) {
    if (!value.startsWith(prefix)) return null;
    const path = value.slice(prefix.length).replace(/\t$/u, '');
    return path && !/[\x00-\x1f\x7f\\]/u.test(path) &&
        path.split('/').every(part => part && part !== '.' && part !== '..') ? path : null;
}

export function collectCandidates(diff, symbol) {
    if (typeof symbol !== 'string' || !SYMBOL.test(symbol) || Buffer.byteLength(diff) > MAX_DIFF) return [];
    const escaped = symbol.replace(/\$/gu, '\\$');
    const identifierPart = '[\\p{ID_Continue}$\\u200c\\u200d]';
    const exact = new RegExp(`(?<!${identifierPart})${escaped}(?!${identifierPart})`, 'u');
    const candidates = [];
    const seen = new Set();
    let oldPath, newPath, oldLine, newLine, oldLeft = 0, newLeft = 0, inFile = false, skip = false;
    for (const line of diff.split('\n')) {
        if (line.startsWith('diff --git ')) {
            oldPath = newPath = null;
            oldLeft = newLeft = 0;
            inFile = true;
            skip = false;
            continue;
        }
        if (!inFile) continue;
        if (!oldLeft && !newLeft) {
            if (/^(?:index |(?:new file |deleted file |old |new )mode ).*\b(?:120000|160000)\b/u.test(line)) skip = true;
            if (line.startsWith('--- ')) oldPath = patchPath(line.slice(4), 'a/');
            if (line.startsWith('+++ ')) newPath = patchPath(line.slice(4), 'b/');
            const hunk = /^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@/u.exec(line);
            if (hunk && !skip && (oldPath || newPath)) {
                oldLine = Number(hunk[1]);
                oldLeft = Number(hunk[2] ?? 1);
                newLine = Number(hunk[3]);
                newLeft = Number(hunk[4] ?? 1);
            }
            continue;
        }
        if (line === '\\ No newline at end of file') continue;
        const mark = line[0];
        const onOld = mark === '-' || mark === ' ';
        const onNew = mark === '+' || mark === ' ';
        if ((!onOld && !onNew) || (onOld && !oldLeft) || (onNew && !newLeft)) {
            oldLeft = newLeft = 0;
            continue;
        }
        const path = onNew ? newPath : oldPath;
        const number = onNew ? newLine : oldLine;
        if (onOld) { oldLine++; oldLeft--; }
        if (onNew) { newLine++; newLeft--; }
        if (!path || path.length > 240) continue;
        const text = line.slice(1);
        const match = exact.exec(text);
        if (!match) continue;
        const side = onNew ? 'new' : 'old';
        const key = `${side}:${number}:${path}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const suffix = text.slice(match.index + symbol.length);
        const usesCallSyntax = /^\s*\(/u.test(suffix);
        const simpleArgs = usesCallSyntax && /^\s*\(\s*(?:([A-Za-z0-9_$]+(?:\s*,\s*[A-Za-z0-9_$]+){0,15})\s*)?\)/u
            .exec(suffix.slice(0, MAX_ARITY_CHARS));
        candidates.push({ path, line: number, side, signals: {
            id: candidates.length + 1,
            call: usesCallSyntax,
            import: /^\s*(?:import\b|from\b|#\s*include\b)/u.test(text),
            arity: simpleArgs ? (simpleArgs[1] ? simpleArgs[1].split(',').length : 0) : null,
            context: mark === ' ' ? 'context' : mark === '+' ? 'added' : 'removed',
        } });
        if (candidates.length === MAX_CANDIDATES) break;
    }
    return candidates;
}

export function goQuota(message) {
    if (typeof message !== 'string' || message.length > 4096) return false;
    const text = message.trim().replace(/^429(?:\s*:\s*|\s+)/u, '');
    if (text === 'GoUsageLimitError') return true;
    try {
        const parsed = JSON.parse(text);
        const error = parsed?.error ?? parsed;
        return (Array.isArray(error) ? error.length === 1 && error[0]?.type : error?.type) === 'GoUsageLimitError';
    } catch { return false; }
}

export async function rankOn(runtime, route, signals, signal) {
    const prompt = 'Rank likely consumer sites using only the supplied lexical signals. Return only a JSON array of up to 8 distinct candidate IDs, highest priority first. Do not invent IDs.';
    const { text, quota, truncated } = await askFlash(runtime, route, prompt, JSON.stringify(signals), signal);
    if (quota) return { quota };
    if (truncated || !text || text.length > 512) return {};
    try { return { ids: JSON.parse(text) }; } catch { return {}; }
}

export async function askFlash(runtime, route, systemPrompt, content, signal) {
    signal.throwIfAborted();
    const model = runtime.getPhysicalModel(route.provider, route.id);
    if (model?.api !== 'openai-completions' || model.baseUrl.replace(/\/$/u, '') !== route.url) return {};
    let status;
    let partial = false;
    const stream = runtime.streamSimple(model, {
        systemPrompt,
        messages: [{ role: 'user', content, timestamp: Date.now() }],
    }, {
        signal, maxRetries: 0, maxTokens: MAX_MODEL_TOKENS, cacheRetention: 'none',
        sessionId: randomUUID(),
        onPayload: payload => route.provider === GO.provider ? { ...payload, thinking: { type: 'disabled' } } : payload,
        onResponse: response => { status = response.status; },
        fetch: (url, options) => {
            if (String(url) !== `${route.url}/chat/completions`) throw new Error('Unexpected provider URL');
            return fetch(url, { ...options, redirect: 'error' });
        },
    });
    for await (const event of stream) {
        if (/^(?:text|thinking|toolcall)_/u.test(event.type)) partial = true;
    }
    const response = await stream.result();
    signal.throwIfAborted();
    if (route.provider === GO.provider && status === 429 && !partial && response.content.length === 0 &&
        response.stopReason === 'error' && goQuota(response.errorMessage)) return { quota: true };
    if (!['stop', 'length'].includes(response.stopReason)) return {};
    const text = response.content.filter(block => block.type === 'text').map(block => block.text).join('');
    return { text, truncated: response.stopReason === 'length' };
}

export function registerCommandCode(runtime, config) {
    const model = Array.isArray(config?.models) && config.models.find(entry => entry?.id === CC.id);
    if (!model || (model.baseUrl ?? config.baseUrl)?.replace(/\/$/u, '') !== CC.url ||
        (model.api ?? config.api) !== 'openai-completions') return false;
    runtime.registerProvider(CC.provider, {
        baseUrl: CC.url, api: 'openai-completions', models: [{
            id: CC.id, name: CC.id, input: ['text'], reasoning: false,
            contextWindow: 16_384, maxTokens: MAX_MODEL_TOKENS,
            cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
            compat: { supportsStore: false, maxTokensField: 'max_tokens' },
        }],
    });
    return true;
}

async function installedSdk() {
    let sdk;
    try {
        sdk = import.meta.resolve('@earendil-works/pi-coding-agent');
    } catch (error) {
        if (error.code !== 'ERR_MODULE_NOT_FOUND') throw error;
        const install = join(userInfo().homedir, '.pi', 'agent', 'install');
        const version = readFileSync(join(install, 'current-version'), 'utf8').trim();
        if (!/^\d+\.\d+\.\d+$/u.test(version)) return;
        sdk = pathToFileURL(join(install, 'releases', version, 'node_modules',
            '@earendil-works', 'pi-coding-agent', 'dist', 'index.js')).href;
    }
    return import(sdk);
}

export async function withFlash(request, signal) {
    const sdk = await installedSdk();
    if (!sdk) return;
    const { ModelRuntime, readStoredCredential } = sdk;
    // The pinned probe starts with an empty environment. Use the config next
    // to the trusted runner, not the home config that supplied the SDK binary.
    const agent = fileURLToPath(new URL('../../../', import.meta.url));
    let route = GO;
    let configuredKey;
    const runtime = await ModelRuntime.create({
        modelsPath: null, allowModelNetwork: false, refreshOnCreate: false, signal,
        credentials: {
            read: async (provider, options) => {
                options?.signal?.throwIfAborted();
                if (provider !== route.provider) return;
                const stored = readStoredCredential(provider, join(agent, 'auth.json'));
                const key = stored?.type === 'api_key' ? (stored.key ?? configuredKey) : configuredKey;
                if (typeof key === 'string' && /^[\x21-\x7e]+$/u.test(key) && !/^[!$]/u.test(key)) {
                    return { type: 'api_key', key };
                }
            },
            list: async () => [],
        },
    });
    const primary = await request(runtime, GO, signal);
    if (!primary.quota) return primary;

    // Command Code is not a builtin in this Pi release. Reuse its configured
    // subscription identity, not the general custom-provider/request settings.
    const config = JSON.parse(readFileSync(join(agent, 'models.json'), 'utf8')).providers?.[CC.provider];
    signal.throwIfAborted();
    route = CC;
    configuredKey = config?.apiKey;
    if (!registerCommandCode(runtime, config)) return;
    return request(runtime, CC, signal);
}

export async function rankWithFlash(signals, signal) {
    const result = await withFlash((runtime, route) => rankOn(runtime, route, signals, signal), signal);
    return result?.ids;
}

export async function probe(diff, symbol, rank, signal) {
    const candidates = collectCandidates(diff, symbol);
    if (!candidates.length) return { status: 'no_match', locations: [], gap: GAP };
    let ids;
    try { ids = await rank(candidates.map(candidate => candidate.signals), signal); } catch { /* review continues */ }
    const valid = Array.isArray(ids) && ids.length <= MAX_RESULTS && new Set(ids).size === ids.length &&
        ids.every(id => Number.isInteger(id) && id > 0 && id <= candidates.length);
    const chosen = valid ? ids.map(id => candidates[id - 1]) : candidates.slice(0, MAX_RESULTS);
    return {
        status: valid ? 'suggestions' : 'local_only',
        locations: chosen.map(({ path, line, side }) => ({ path, line, side })),
        gap: GAP,
    };
}

export async function serve(loadDiff, rank = rankWithFlash, input = process.stdin, output = process.stdout) {
    let initialized = false;
    let used = false;
    let active;
    let pending = Buffer.alloc(0);
    let closed = false;
    const send = (id, value) => {
        if (!closed) output.write(`${JSON.stringify({ jsonrpc: '2.0', id, ...value })}\n`);
    };
    const error = (id, code, message) => send(id, { error: { code, message } });
    const result = (id, value) => send(id, { result: value });
    const toolResult = (id, value, isError = false) => result(id, {
        content: [{ type: 'text', text: JSON.stringify(value) }], ...(isError ? { isError } : {}),
    });
    const unavailable = (id, status) => toolResult(id, { status, locations: [], gap: GAP }, true);

    function dispatch(frame) {
        let msg;
        try { msg = JSON.parse(frame.toString('utf8')); } catch { return error(null, -32700, 'Invalid JSON'); }
        if (msg?.jsonrpc !== '2.0' || typeof msg.method !== 'string') return error(null, -32600, 'Invalid request');
        const { id, method, params } = msg;
        if (method === 'notifications/cancelled' && id === undefined) {
            if (active && params?.requestId === active.id) active.controller.abort();
            return;
        }
        if (id === undefined) return;
        if (!(typeof id === 'string' || Number.isSafeInteger(id))) return error(null, -32600, 'Invalid ID');
        if (method === 'initialize' && !initialized) {
            initialized = true;
            const protocolVersion = ['2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05'].includes(params?.protocolVersion)
                ? params.protocolVersion : '2025-11-25';
            return result(id, { protocolVersion, capabilities: { tools: {} }, serverInfo: { name: 'review_probe', version: '1.0.0' } });
        }
        if (method === 'ping') return result(id, {});
        if (!initialized) return error(id, -32002, 'Not initialized');
        if (method === 'tools/list') return result(id, { tools: [TOOL_SPEC] });
        if (method !== 'tools/call') return error(id, -32601, 'Method not found');
        if (params?.name !== TOOL) return error(id, -32602, 'Unknown tool');
        if (used) return unavailable(id, 'already_used');
        const args = params.arguments;
        if (!args || Object.keys(args).length !== 1 || typeof args.symbol !== 'string' || !SYMBOL.test(args.symbol)) {
            return unavailable(id, 'invalid_symbol');
        }
        used = true;
        const controller = new AbortController();
        active = { id, controller };
        const deadline = performance.now() + TIMEOUT_MS;
        const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
        const checkBudget = () => {
            if (performance.now() >= deadline) controller.abort();
            controller.signal.throwIfAborted();
        };
        controller.signal.addEventListener('abort', () => unavailable(id, 'cancelled'), { once: true });
        void (async () => {
            try {
                const diff = await loadDiff(controller.signal);
                checkBudget();
                const answer = await probe(diff, args.symbol, (signals, signal) => {
                    checkBudget();
                    return rank(signals, signal);
                }, controller.signal);
                checkBudget();
                toolResult(id, answer);
            } catch {
                if (!controller.signal.aborted) unavailable(id, 'unavailable');
            } finally {
                clearTimeout(timer);
                active = undefined;
            }
        })();
    }

    try {
        for await (const chunk of input) {
            pending = Buffer.concat([pending, Buffer.from(chunk)]);
            let end;
            while ((end = pending.indexOf(10)) !== -1) {
                if (end > MAX_FRAME) return;
                dispatch(pending.subarray(0, end));
                pending = pending.subarray(end + 1);
            }
            if (pending.length > MAX_FRAME) return;
        }
    } finally {
        closed = true;
        active?.controller.abort();
    }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
    const [python, runner, scratch, digest, claim] = process.argv.slice(2);
    process.chdir('/');
    const loadDiff = async signal => {
        const { stdout } = await exec(python, ['-I', '-S', '-B', runner, '--review-probe-input', scratch, digest, claim], {
            cwd: '/', env: {}, signal, maxBuffer: MAX_DIFF, encoding: 'buffer',
        });
        return new TextDecoder('utf-8', { fatal: true }).decode(stdout);
    };
    const closeInput = () => process.stdin.destroy();
    process.once('SIGTERM', closeInput);
    process.once('SIGINT', closeInput);
    process.stdout.once('error', closeInput);
    try { await serve(loadDiff); } catch { process.exitCode = 1; }
}
