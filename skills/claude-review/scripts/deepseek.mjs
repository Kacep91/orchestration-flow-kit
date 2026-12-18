import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { createInterface } from 'node:readline';
import { askFlash, rankWithFlash, withFlash } from './review_probe.mjs';

const tools = [
    ['find_references', 'symbol', 'Find usages and imports of a symbol or package in the launch directory inside a Git project. Only anonymous match features go to Flash. Partial results; verify locally.', 120],
    ['consult', 'question', 'Ask DeepSeek Flash for advice on an abstract engineering question. Sends the question externally. Never include code, paths, private names, logs, personal data or secrets.', 3000],
].map(([name, key, description, maxLength]) => ({ name, description,
    inputSchema: { type: 'object', additionalProperties: false, required: [key], properties: { [key]: { type: 'string', minLength: 1, maxLength } } },
}));

async function inProject(signal) {
    try {
        const { stdout } = await promisify(execFile)('/usr/bin/git', ['rev-parse', '--is-inside-work-tree'], { env: {}, signal });
        return stdout.trim() === 'true';
    } catch { return false; }
}

async function references(symbol, signal) {
    if (!await inProject(signal)) return { status: 'Start Claude inside a Git project.' };
    if (!/^[\p{L}\p{N}_$@./-]+$/u.test(symbol)) throw new Error();
    const identifierPart = String.raw`[\p{ID_Continue}$\x{200c}\x{200d}]`;
    const pattern = String.raw`(?<!${identifierPart})\Q${symbol}\E(?!${identifierPart})`;
    const child = spawn('rg', [
        '--no-config', '--json', '--pcre2', '--max-filesize', '1M', '--max-count', '10',
        '-g', '*.{js,jsx,ts,tsx,mjs,cjs,vue,svelte,py,go,rs,java,kt,cs,cpp,h,rb,php,swift,scala,sh,css,scss}',
        '-g', '!**/{node_modules,dist,build,vendor}/**', '--', pattern, '.',
    ], { env: { PATH: process.env.PATH ?? '/usr/bin:/bin' }, stdio: ['ignore', 'pipe', 'ignore'], signal });
    const exit = new Promise(resolve => {
        child.once('error', () => resolve(-1));
        child.once('close', resolve);
    });
    const locations = [], features = [];
    try {
        for await (const line of createInterface({ input: child.stdout })) {
            const { type, data } = JSON.parse(line);
            if (type !== 'match' || !data.path.text || !data.lines.text) continue;
            const source = data.lines.text;
            const suffix = Buffer.from(source).subarray(data.submatches[0].end).toString();
            locations.push({ path: data.path.text, line: data.line_number });
            features.push({ id: locations.length, call: /^\s*\(/u.test(suffix), import: /^\s*(import|from|require|use|include)\b/u.test(source) });
            if (locations.length === 40) break;
        }
    } catch (error) {
        child.kill();
        throw error;
    }
    if (locations.length === 40) child.kill();
    const code = await exit;
    signal.throwIfAborted();
    if (locations.length < 40 && code !== 0 && code !== 1) throw new Error();
    if (!locations.length) return { status: 'no_match', locations };
    let ids;
    try { ids = await rankWithFlash(features, signal); } catch { signal.throwIfAborted(); }
    const ranked = Array.isArray(ids) && ids.length > 0 && ids.length <= 8 && new Set(ids).size === ids.length &&
        ids.every(id => Number.isInteger(id) && id > 0 && id <= locations.length);
    return { status: ranked ? 'suggestions' : 'local_only', partial: true,
        locations: ranked ? ids.map(id => locations[id - 1]) : locations.slice(0, 8) };
}

async function call(params, signal) {
    const tool = tools.find(t => t.name === params?.name);
    const key = tool?.inputSchema.required[0];
    const value = params?.arguments?.[key];
    if (!tool || typeof value !== 'string' || !value.trim() || value.length > tool.inputSchema.properties[key].maxLength ||
        Object.keys(params.arguments).length !== 1) throw new Error();
    if (key === 'symbol') return references(value, signal);
    const prompt = 'Give concise engineering advice in the language of the question. You have no repository access. State assumptions and propose verification. Do not request private data.';
    const result = await withFlash((runtime, route) => askFlash(runtime, route, prompt, value, signal), signal);
    if (!result?.text) throw new Error();
    return { advice: result.text, truncated: Boolean(result.truncated) };
}

const active = new Map();
function send(id, data) {
    process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, ...data }) + '\n');
}
let initialized = false;
async function dispatch({ jsonrpc, id, method, params }) {
    if (jsonrpc !== '2.0' || typeof method !== 'string' ||
        (id !== undefined && typeof id !== 'string' && !Number.isSafeInteger(id))) {
        return send(null, { error: { code: -32600, message: 'Invalid request' } });
    }
    if (id === undefined) {
        if (method === 'notifications/cancelled') active.get(params?.requestId)?.abort();
        return;
    }
    if (!initialized && method === 'initialize') {
        initialized = true;
        return send(id, { result: {
            protocolVersion: ['2024-11-05', '2025-03-26', '2025-06-18'].includes(params?.protocolVersion) ? params.protocolVersion : '2025-11-25',
            capabilities: { tools: {} }, serverInfo: { name: 'deepseek', version: '1.0.0' },
        } });
    }
    if (method === 'ping') return send(id, { result: {} });
    if (!initialized) return send(id, { error: { code: -32002, message: 'Not initialized' } });
    if (method === 'tools/list') return send(id, { result: { tools } });
    if (method !== 'tools/call') return send(id, { error: { code: -32601, message: 'Unknown method' } });
    if (active.size >= 3 || active.has(id)) return send(id, { error: { code: -32000, message: 'Busy' } });
    const controller = new AbortController();
    active.set(id, controller);
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(600_000)]);
    try {
        const answer = await call(params, signal);
        signal.throwIfAborted();
        send(id, { result: { content: [{ type: 'text', text: JSON.stringify(answer) }] } });
    } catch {
        send(id, { result: { isError: true, content: [{ type: 'text', text: signal.aborted ? 'Cancelled' : 'Unavailable or invalid input; continue locally.' }] } });
    } finally { active.delete(id); }
}
const lines = createInterface({ input: process.stdin });
for await (const line of lines) {
    try { void dispatch(JSON.parse(line) ?? {}); } catch { send(null, { error: { code: -32700, message: 'Invalid JSON' } }); }
}
for (const controller of active.values()) controller.abort();
