import { readFileSync } from 'node:fs';
import { PassThrough } from 'node:stream';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const home = process.env.HOME;
const agent = join(home, '.pi', 'agent');
const version = readFileSync(join(agent, 'install', 'current-version'), 'utf8').trim();
const core = join(agent, 'install', 'releases', version, 'node_modules',
  '@earendil-works', 'pi-coding-agent', 'dist', 'core');
const { ModelRuntime } = await import(pathToFileURL(join(core, 'model-runtime.js')).href);
const mod = await import(new URL('./review_probe.mjs', import.meta.url).href);

const GO = { provider: 'opencode-go', id: 'deepseek-v4.1-flash',
  url: 'https://opencode.ai/inference/go/openai/v1' };
const FAKE_KEY = 'sk-fake-test-key-not-a-secret';
const DIFF = [
  'diff --git a/src/secret.py b/src/secret.py',
  '--- a/src/secret.py',
  '+++ b/src/secret.py',
  '@@ -1,2 +1,3 @@',
  '-def secret_symbol(x):',
  '+def secret_symbol(x, y):',
  '+    helper = secret_symbol(x, y)',
  '     return x',
  '@@ -20,2 +21,2 @@ def other():',
  '-    return secret_symbol(x)',
  '+    return secret_symbol(x, y)',
  '     return 0',
].join('\n');
const SYMBOL = 'secret_symbol';

async function makeRuntime() {
  return ModelRuntime.create({
    modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
    credentials: {
      read: async () => ({ type: 'api_key', key: FAKE_KEY }),
      list: async () => [],
    },
  });
}

function sse(content) {
  const chunk = delta => JSON.stringify({ id: 'chunk', object: 'chat.completion.chunk', created: 0,
    model: 'deepseek-v4.1-flash', choices: [{ index: 0, delta, finish_reason: null }] });
  const end = JSON.stringify({ id: 'chunk', object: 'chat.completion.chunk', created: 0,
    model: 'deepseek-v4.1-flash', choices: [{ index: 0, delta: {}, finish_reason: 'stop' }] });
  return 'data: ' + chunk({ content }) + '\n\ndata: ' + end + '\n\ndata: [DONE]\n\n';
}


function install(mode) {
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    const raw = opts?.headers;
    const headers = raw instanceof Headers ? Object.fromEntries(raw.entries()) : { ...(raw ?? {}) };
    calls.push({ url: String(url), headers, body: String(opts?.body ?? '') });
    if (mode === 'cancel' || mode === 'abort_pre') {
      return await new Promise((resolve, reject) => {
        const signal = opts?.signal;
        if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'));
        signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
        setTimeout(() => reject(new Error('fetch was not aborted')), 5000);
      });
    }
    if (mode === '429_quota') return new Response(JSON.stringify({ error: { type: 'GoUsageLimitError' } }),
      { status: 429, headers: { 'content-type': 'application/json' } });
    if (mode === '429_plain') return new Response(JSON.stringify({ error: { type: 'rate_limit_error', message: 'plain' } }),
      { status: 429, headers: { 'content-type': 'application/json' } });
    if (mode === '400') return new Response(JSON.stringify({ error: { type: 'invalid_request_error', message: 'missing x-opencode-session' } }),
      { status: 400, headers: { 'content-type': 'application/json' } });
    const content = { success: '[1,3]', unknown_id: '[1,99]', duplicate: '[1,1]', malformed: 'not json' }[mode];
    if (content === undefined) return new Promise(() => {});
    return new Response(sse(content), { status: 200, headers: { 'content-type': 'text/event-stream' } });
  };
  return calls;
}

async function serveRun(mode) {
  const input = new PassThrough();
  const output = new PassThrough();
  const longSpaces = ' '.repeat(95000);
  const longDiff = [
    'diff --git a/src/long.py b/src/long.py',
    '--- a/src/long.py',
    '+++ b/src/long.py',
    '@@ -1,1 +1,1 @@',
    '+foo(' + longSpaces + '{})',
  ].join('\n');
  let rankCalls = 0;
  const rank = async () => { rankCalls++; return [1]; };
  const virtualBudget = mode === 'serve_expired';
  const realNow = performance.now.bind(performance);
  const ownNow = Object.getOwnPropertyDescriptor(performance, 'now');
  const realSetTimeout = globalThis.setTimeout;
  let virtualOffset = 0;
  const timerDelays = [];
  if (virtualBudget) {
    performance.now = () => realNow() + virtualOffset;
    globalThis.setTimeout = (fn, delay, ...args) => {
      timerDelays.push(delay);
      return realSetTimeout(fn, delay, ...args);
    };
  }
  const loadDiff = virtualBudget
    ? () => { virtualOffset = 600001; return Promise.resolve(longDiff); }
    : async () => longDiff;
  globalThis.fetch = async () => { throw new Error('network forbidden'); };
  const started = Date.now();
  let buffer = '';
  let resolveResponse;
  const response = new Promise(r => { resolveResponse = r; });
  output.on('data', chunk => {
    buffer += String(chunk);
    let end;
    while ((end = buffer.indexOf('\n')) !== -1) {
      const line = buffer.slice(0, end);
      buffer = buffer.slice(end + 1);
      if (!line) continue;
      const msg = JSON.parse(line);
      if (msg.id === 2) resolveResponse(msg);
    }
  });
  const running = mod.serve(loadDiff, rank, input, output);
  const send = obj => input.write(JSON.stringify(obj) + '\n');
  send({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'synthetic', version: '0' } } });
  send({ jsonrpc: '2.0', method: 'notifications/initialized' });
  send({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'find_consumers', arguments: { symbol: 'foo' } } });
  try {
    const answer = await response;
    const elapsed = Date.now() - started;
    input.end();
    await running;
    return { answer, rankCalls, elapsed, timerDelays, virtualElapsed: virtualOffset,
      symbolLeaked: JSON.stringify(answer).includes('foo(') };
  } finally {
    if (virtualBudget) {
      if (ownNow) Object.defineProperty(performance, 'now', ownNow);
      else delete performance.now;
      globalThis.setTimeout = realSetTimeout;
    }
  }
}

const mode = process.argv[2];
const calls = install(mode);
const runtime = await makeRuntime();
const ctrl = new AbortController();
let outcome;
const SIGNALS = [{ id: 1, call: true, import: false, arity: 1, context: 'added' }];
if (mode === 'cancel') {
  setTimeout(() => ctrl.abort(), 30);
  const started = Date.now();
  try { outcome = { value: await mod.rankOn(runtime, GO, SIGNALS, ctrl.signal), ms: Date.now() - started }; }
  catch (err) { outcome = { rejected: true, name: err?.name, ms: Date.now() - started }; }
} else if (mode === 'abort_pre') {
  ctrl.abort();
  try { outcome = { value: await mod.rankOn(runtime, GO, SIGNALS, ctrl.signal) }; }
  catch (err) { outcome = { rejected: true, name: err?.name }; }
} else if (['429_quota', '429_plain', '400'].includes(mode)) {
  try { outcome = { value: await mod.rankOn(runtime, GO, SIGNALS, ctrl.signal) }; }
  catch (err) { outcome = { rejected: true, name: err?.name }; }
} else if (mode === 'serve_long' || mode === 'serve_expired') {
  outcome = { value: await serveRun(mode) };
} else {
  try {
    outcome = { value: await mod.probe(DIFF, SYMBOL,
      async (signals, signal) => (await mod.rankOn(runtime, GO, signals, signal)).ids, ctrl.signal) };
  } catch (err) { outcome = { rejected: true, name: err?.name }; }
}
console.log(JSON.stringify({ mode, calls, outcome }));
