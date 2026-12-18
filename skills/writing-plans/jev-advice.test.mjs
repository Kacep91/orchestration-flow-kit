// Offline contract tests for the optional Jev advice CLI.
// Run: node --test skills/writing-plans/jev-advice.test.mjs
//
// The real `node` CLI runs here; only the Pi SDK is replaced by a private stub
// under a fake HOME, so no model, no network and no real Pi installation is
// touched. Expectations come from the accepted plan and the frozen scenarios:
// one attempt per task card, a private receipt without raw errors, valid choices
// (abstain included), a refusal instead of a crash, and no substitute endpoint
// or redirect. A summary whose only non-unknown value is an open question in
// `unresolved` is not enough to spend a classifier call.

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdir, mkdtemp, readFile, rm, stat, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { endpointFetch, parseSummary, QUESTIONS, receiptPath, runAdvice } from './jev-advice.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const script = join(here, 'jev-advice.mjs');

const SENTINEL = 'PRIVATE_SUMMARY_SENTINEL_4C1F';
const ENDPOINT = 'https://opencode.ai/inference/go/systemone/v1/systemone';

const summary = {
  change: `Trim whitespace before joining words (${SENTINEL})`,
  impact: {
    scope: 'slugify', consumers: ['tests/test_slug.py'], contract: 'stable',
    dependency: 'none', unresolved: [],
  },
};

const decisions = { author: 'worker', tier: 'Medium', architecture: 'yes' };

// The stub exposes only the documented classifier surface and records what the
// real CLI asked it for. Keys of the answer come from STUB_MODE.
const STUB_SDK = `
import { appendFile, readFile } from 'node:fs/promises';
const log = process.env.STUB_LOG;
const mode = process.env.STUB_MODE || 'ok';
const choice = (value) => ({ type: 'choice', choice: value, confidence: 0.9 });
const record = (entry) => appendFile(log, JSON.stringify(entry) + '\\n');
const model = { provider: 'opencode-go', id: 'jev-1.14', api: 'typesafe-system-one',
  baseUrl: 'https://opencode.ai/inference/go/systemone/v1' };

export class ModelRuntime {
  static async create(options) {
    await record({ event: 'create', allowModelNetwork: options?.allowModelNetwork === true });
    if (mode === 'leak-interval') {
      setInterval(() => {}, 1000);
      throw new Error('create failed: RAW_STUB_ERROR must not leak');
    }
    return new ModelRuntime();
  }
  async getAvailableOfType(type, provider) {
    await record({ event: 'catalog', type, provider });
    return [{ ...model, provider }];
  }
  async classify(target, context, options) {
    await record({ event: 'classify', provider: target.provider, model: target.id,
      api: target.api, state: context.state, questions: context.questions,
      timeoutMs: options?.timeoutMs, maxRetries: options?.maxRetries,
      hasFetch: typeof options?.fetch === 'function' });
    if (mode === 'throw') throw new Error('classifier transport is down');
    if (mode === 'slow') await new Promise((resolve, reject) => {
      const timer = setTimeout(resolve, 20000);
      options?.signal?.addEventListener('abort', () => { clearTimeout(timer); reject(new Error('aborted')); }, { once: true });
    });
    if (mode === 'delay') await new Promise((resolve) => setTimeout(resolve, 400));
    if (mode === 'leak-after') setInterval(() => {}, 1000);
    if (mode === 'probe') {
      let refused = false;
      try { await options.fetch('https://example.invalid/v1/systemone', { method: 'POST' }); }
      catch { refused = true; }
      await record({ event: 'probe', refused });
    }
    const base = { author: choice('worker'), tier: choice('Medium'), architecture: choice('yes') };
    if (mode === 'abstain') return { stopReason: 'stop', answers: {
      author: choice('abstain'), tier: choice('abstain'), architecture: choice('abstain') } };
    if (mode === 'stop') return { stopReason: 'error', answers: base };
    if (mode === 'invalid') return { stopReason: 'stop', answers: { ...base, tier: choice('Huge') } };
    if (mode === 'partial') return { stopReason: 'stop', answers: { author: choice('worker') } };
    if (mode === 'empty') return { stopReason: 'stop', answers: {} };
    return { stopReason: 'stop', answers: base };
  }
}
`;

let homeCounter = 0;

async function fakeHome(t, mode = 'ok') {
  homeCounter += 1;
  const root = await mkdtemp(join(tmpdir(), 'jev-pi-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const home = join(root, `home-${homeCounter}`);
  const sdk = join(home, '.pi', 'agent', 'install', 'releases', '1.0.0', 'node_modules',
    '@earendil-works', 'pi-coding-agent', 'dist');
  await mkdir(sdk, { recursive: true, mode: 0o700 });
  await writeFile(join(home, '.pi', 'agent', 'install', 'current-version'), '1.0.0\n');
  await writeFile(join(sdk, 'index.js'), STUB_SDK);
  return { root, home, log: join(root, 'stub.jsonl'), mode };
}

async function card(root, name = 'card') {
  const dir = join(root, name);
  await mkdir(dir, { recursive: true, mode: 0o700 });
  await writeFile(join(dir, 'task.md'), '# card\n');
  return dir;
}

function runCli(fixture, dir, input, extraEnv = {}, killAfterMs = 15000) {
  return new Promise((resolve, reject) => {
    const env = { ...process.env, HOME: fixture.home, STUB_LOG: fixture.log,
      STUB_MODE: fixture.mode, ...extraEnv };
    delete env.NODE_OPTIONS;
    const started = Date.now();
    const child = spawn(process.execPath, [script, dir], { env, stdio: 'pipe' });
    let stdout = '', stderr = '', killed = false;
    // The test never hangs on a child that refuses to end: it kills it and
    // reports that the cleanup was needed.
    const guard = setTimeout(() => { killed = true; child.kill('SIGKILL'); }, killAfterMs);
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('error', reject);
    child.on('close', (code) => {
      clearTimeout(guard);
      resolve({ code, stdout, stderr, elapsed: Date.now() - started, killed });
    });
    child.stdin.end(input);
  });
}

// Keeps stdin open on purpose: a summary that never arrives must not keep the
// CLI alive, and nothing may be sent.
function runCliNoEnd(fixture, dir, first = '') {
  return new Promise((resolve, reject) => {
    const env = { ...process.env, HOME: fixture.home, STUB_LOG: fixture.log,
      STUB_MODE: fixture.mode };
    delete env.NODE_OPTIONS;
    const started = Date.now();
    const child = spawn(process.execPath, [script, dir], { env, stdio: 'pipe' });
    let stdout = '', stderr = '';
    const guard = setTimeout(() => child.kill('SIGKILL'), 12000);
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('error', reject);
    child.on('close', (code) => {
      clearTimeout(guard);
      resolve({ code, stdout, stderr, elapsed: Date.now() - started });
    });
    if (first) child.stdin.write(first);
  });
}

async function stubCalls(fixture) {
  try {
    return (await readFile(fixture.log, 'utf8')).trim().split('\n').filter(Boolean).map((line) => JSON.parse(line));
  } catch {
    return [];
  }
}

const classifyCalls = async (fixture) => (await stubCalls(fixture)).filter((entry) => entry.event === 'classify');

async function receipt(fixture, dir) {
  const path = join(dir, 'jev-advice.json');
  const [text, info] = await Promise.all([readFile(path, 'utf8'), stat(path)]);
  return { path, text, mode: info.mode & 0o777, value: JSON.parse(text) };
}

describe('summary validation happens before any classifier call', () => {
  it('accepts the documented change and impact fields', () => {
    assert.deepEqual(parseSummary(JSON.stringify(summary)), summary);
  });

  it('rejects unknown, extra and nested fields', () => {
    const cases = {
      'not JSON': 'change: trim',
      'a list': '[]',
      'an extra top-level field': JSON.stringify({ ...summary, answer: 'worker' }),
      'an extra impact field': JSON.stringify({ ...summary, impact: { ...summary.impact, tier: 'Strong' } }),
      'a missing impact field': JSON.stringify({ change: summary.change, impact: { scope: 'slugify' } }),
      'a non-string fact': JSON.stringify({ ...summary, impact: { ...summary.impact, consumers: [7] } }),
      'a nested card': JSON.stringify({ ...summary, impact: { ...summary.impact, scope: { text: 'x' } } }),
    };
    for (const [name, raw] of Object.entries(cases)) {
      assert.throws(() => parseSummary(raw), `${name} must be refused`);
    }
  });

  it('refuses a summary whose only open value is a question in unresolved', () => {
    // unresolved carries questions, not confirmed facts: three unknowns, no
    // consumers and one open question cannot justify a classifier call.
    const open = {
      change: summary.change,
      impact: { scope: 'unknown', contract: 'unknown', dependency: 'unknown',
        consumers: [], unresolved: ['Should trimming also drop tabs?'] },
    };
    assert.throws(() => parseSummary(JSON.stringify(open)));
  });
});

describe('classifier answers and the endpoint guard', () => {
  const classify = (result) => async () => result;

  it('accepts the three documented choices and an abstain', async () => {
    const answers = {
      author: { type: 'choice', choice: 'super' },
      tier: { type: 'choice', choice: 'abstain' },
      architecture: { type: 'choice', choice: 'no' },
    };
    assert.deepEqual(await runAdvice({ summary, classify: classify({ stopReason: 'stop', answers }) }),
      { author: 'super', tier: 'abstain', architecture: 'no' });
  });

  it('refuses a non-stop result, a missing answer or an unknown choice', async () => {
    const good = {
      author: { type: 'choice', choice: 'worker' },
      tier: { type: 'choice', choice: 'Medium' },
      architecture: { type: 'choice', choice: 'yes' },
    };
    const cases = {
      'non-stop': { stopReason: 'length', answers: good },
      'missing tier': { stopReason: 'stop', answers: { ...good, tier: undefined } },
      'unknown choice': { stopReason: 'stop', answers: { ...good, tier: { type: 'choice', choice: 'Huge' } } },
      'extra answer': { stopReason: 'stop', answers: { ...good, team: { type: 'choice', choice: 'one' } } },
    };
    for (const [name, result] of Object.entries(cases)) {
      await assert.rejects(runAdvice({ summary, classify: classify(result) }), `${name} is a failure`);
    }
  });

  it('pins the exact endpoint, the method and the single attempt', async () => {
    const seen = [];
    const fetchImpl = async (input, init) => { seen.push({ input, init }); return { ok: true, status: 200 }; };
    const guarded = endpointFetch(fetchImpl);
    await guarded(ENDPOINT, { method: 'POST' });
    assert.deepEqual(seen[0].init.redirect, 'error', 'redirects must never be followed');
    const foreign = endpointFetch(fetchImpl);
    assert.throws(() => foreign('https://example.invalid/v1/systemone', { method: 'POST' }));
    const wrongMethod = endpointFetch(fetchImpl);
    assert.throws(() => wrongMethod(ENDPOINT, { method: 'GET' }));
    assert.equal(seen.length, 1, 'a foreign endpoint or method is refused before any request is sent');
    assert.throws(() => guarded(ENDPOINT, { method: 'POST' }), /second fetch/, 'one fetch per attempt');
  });

  it('keeps the receipt next to task.md', () => {
    assert.equal(receiptPath('/tmp/card/task.md'), '/tmp/card/jev-advice.json');
    assert.equal(receiptPath('/tmp/card'), '/tmp/card/jev-advice.json');
  });
});

describe('the real CLI boundary', () => {
  it('delivers one advice and a private receipt', async (t) => {
    const fixture = await fakeHome(t, 'ok');
    const dir = await card(fixture.root);
    const result = await runCli(fixture, dir, JSON.stringify(summary));
    assert.equal(result.stdout.trim(), JSON.stringify(decisions), result.stderr);

    const calls = await classifyCalls(fixture);
    assert.equal(calls.length, 1, 'one attempt per task card');
    assert.deepEqual([calls[0].provider, calls[0].model], ['opencode-go', 'jev-1.14']);
    assert.equal(calls[0].api, 'typesafe-system-one');
    assert.equal(calls[0].timeoutMs, 2000);
    assert.equal(calls[0].maxRetries, 0);
    assert.equal(calls[0].hasFetch, true, 'the classify call must carry the guarded fetch');
    assert.deepEqual(calls[0].state, summary, 'the summary is sent unchanged and alone');
    assert.deepEqual(calls[0].questions, QUESTIONS, 'the three documented questions are sent');
    assert.equal((await stubCalls(fixture)).find((entry) => entry.event === 'create')?.allowModelNetwork, false);

    const saved = await receipt(fixture, dir);
    assert.equal(saved.mode, 0o600, 'the receipt is private');
    assert.equal(saved.value.status, 'advice');
    assert.deepEqual(saved.value.decisions, decisions);
    assert.ok(!saved.text.includes('\u0000'), 'the receipt is plain JSON without padding bytes');
    assert.ok(!saved.text.includes(SENTINEL), 'the receipt stores outcomes, not the summary');
  });

  it('treats a delivered abstain as a decision', async (t) => {
    const fixture = await fakeHome(t, 'abstain');
    const dir = await card(fixture.root);
    const result = await runCli(fixture, dir, JSON.stringify(summary));
    assert.deepEqual(JSON.parse(result.stdout), { author: 'abstain', tier: 'abstain', architecture: 'abstain' });
    assert.equal((await receipt(fixture, dir)).value.status, 'advice');
  });

  it('refuses a broken answer without advice or a retry', async (t) => {
    for (const mode of ['throw', 'stop', 'invalid', 'partial', 'empty']) {
      const fixture = await fakeHome(t, mode);
      const dir = await card(fixture.root, mode);
      const first = await runCli(fixture, dir, JSON.stringify(summary));
      assert.equal(first.stdout, '', `${mode} must deliver no advice`);
      const saved = await receipt(fixture, dir);
      assert.ok(['started', 'error'].includes(saved.value.status), `${mode}: ${saved.text}`);
      assert.ok(!saved.text.includes('transport is down'), 'no raw transport error reaches the receipt');
      assert.ok(!saved.text.includes('    at '), 'no stack trace reaches the receipt');
      const before = (await classifyCalls(fixture)).length;
      const second = await runCli(fixture, dir, JSON.stringify(summary));
      assert.equal(second.stdout, '');
      assert.equal((await classifyCalls(fixture)).length, before, 'an existing receipt excludes a repeat');
    }
  });

  it('finishes a slow classifier without advice and without hanging', async (t) => {
    const fixture = await fakeHome(t, 'slow');
    const dir = await card(fixture.root);
    const result = await runCli(fixture, dir, JSON.stringify(summary));
    assert.equal(result.stdout, '');
    assert.ok(result.elapsed < 15000, `the CLI must bound its own wait: ${result.elapsed} ms`);
    const saved = await receipt(fixture, dir);
    assert.ok(['started', 'error'].includes(saved.value.status));
    assert.ok(!saved.text.includes('    at '));
  });

  it('never reaches a substitute endpoint', async (t) => {
    const fixture = await fakeHome(t, 'probe');
    const dir = await card(fixture.root);
    const result = await runCli(fixture, dir, JSON.stringify(summary));
    assert.equal(result.stdout.trim(), JSON.stringify(decisions));
    const probe = (await stubCalls(fixture)).find((entry) => entry.event === 'probe');
    assert.deepEqual(probe?.refused, true, 'a foreign URL is refused before dispatch');
  });

  it('refuses an insufficient summary before any model call', async (t) => {
    const fixture = await fakeHome(t, 'ok');
    const dir = await card(fixture.root);
    const open = {
      change: summary.change,
      impact: { scope: 'unknown', contract: 'unknown', dependency: 'unknown',
        consumers: [], unresolved: ['Should trimming also drop tabs?'] },
    };
    const result = await runCli(fixture, dir, JSON.stringify(open));
    assert.equal(result.stdout, '');
    assert.equal((await classifyCalls(fixture)).length, 0, 'no classifier call without a confirmed fact');
  });

  it('exits after a failed SDK create that leaves a timer behind', async (t) => {
    const fixture = await fakeHome(t, 'leak-interval');
    const dir = await card(fixture.root);
    const first = await runCli(fixture, dir, JSON.stringify(summary), {}, 8000);
    assert.equal(first.killed, false, 'the CLI must finish on its own; the test only cleans up');
    assert.ok(first.elapsed <= 6000, `the CLI must give up in time: ${first.elapsed} ms`);
    assert.equal(first.stdout, '', 'a failed create delivers no advice');
    const saved = await receipt(fixture, dir);
    assert.equal(saved.value.status, 'error');
    assert.ok(!saved.text.includes('RAW_STUB_ERROR'), 'no raw SDK text reaches the receipt');
    assert.ok(!saved.text.includes('    at '), 'no stack trace reaches the receipt');
    assert.ok(!first.stderr.includes('RAW_STUB_ERROR'), 'no raw SDK text is echoed');
    const creates = async () => (await stubCalls(fixture)).filter((entry) => entry.event === 'create').length;
    const before = await creates();
    const second = await runCli(fixture, dir, JSON.stringify(summary), {}, 8000);
    assert.equal(second.killed, false, 'the repeated run ends on its own too');
    assert.equal(second.stdout, '');
    assert.equal(await creates(), before, 'the existing receipt excludes a repeat');
  });

  it('delivers the advice and still exits when the SDK leaves a timer', async (t) => {
    const fixture = await fakeHome(t, 'leak-after');
    const dir = await card(fixture.root);
    const result = await runCli(fixture, dir, JSON.stringify(summary), {}, 8000);
    assert.equal(result.killed, false, 'the CLI must finish on its own');
    assert.ok(result.elapsed <= 6000, `a delivered advice must not hang: ${result.elapsed} ms`);
    assert.equal(result.code, 0, 'a delivered advice exits successfully');
    assert.deepEqual(JSON.parse(result.stdout), decisions);
    const saved = await receipt(fixture, dir);
    assert.equal(saved.value.status, 'advice');
    assert.deepEqual(saved.value.decisions, decisions);
    assert.ok(!saved.text.includes('\u0000'));
  });

  it('gives up on a summary that never arrives', async (t) => {
    const fixture = await fakeHome(t, 'ok');
    const dir = await card(fixture.root);
    const result = await runCliNoEnd(fixture, dir, '{"change":"trim whitespace",');
    assert.ok(result.elapsed <= 6000, `the CLI must stop waiting: ${result.elapsed} ms`);
    assert.equal(result.stdout, '', 'no advice from a summary that was never completed');
    assert.equal((await classifyCalls(fixture)).length, 0, 'nothing is sent');
  });

  it('starts exactly one attempt for concurrent runs on one card', async (t) => {
    const fixture = await fakeHome(t, 'delay');
    const dir = await card(fixture.root);
    const input = JSON.stringify(summary);
    const [first, second] = await Promise.all([runCli(fixture, dir, input), runCli(fixture, dir, input)]);
    assert.equal((await classifyCalls(fixture)).length, 1, 'concurrent starts share one attempt');
    const delivered = [first, second].filter((result) => result.stdout.trim().length > 0);
    assert.equal(delivered.length, 1, 'exactly one run delivers the advice');
    const saved = await receipt(fixture, dir);
    assert.equal(saved.value.status, 'advice');
    assert.ok(!saved.text.includes('\u0000'));
  });
});
