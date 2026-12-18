// Один необязательный совет Jev после завершённой разведки. Запускает только родитель.
// Использование: node jev-advice.mjs <путь к task.md или её каталогу>; сводка — на stdin.
// Форма ввода: {"change":"...","impact":{"scope":"...","consumers":[...],"contract":"...","dependency":"...","unresolved":[...]}}
// Требование непустое и есть хотя бы один подтверждённый факт, не равный unknown.
import { open, readFile, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const MODEL_PROVIDER = 'opencode-go';
const MODEL_ID = 'jev-1.14';
const EXPECTED_API = 'typesafe-system-one';
const EXPECTED_BASE_URL = 'https://opencode.ai/inference/go/systemone/v1';
const ENDPOINT = `${EXPECTED_BASE_URL}/systemone`;
const CLASSIFY_TIMEOUT_MS = 2000;
const DEADLINE_MS = 4000;
const MAX_STDIN_BYTES = 64 * 1024;
const RECEIPT_NAME = 'jev-advice.json';

export const QUESTIONS = {
  author: {
    type: 'choice',
    instructions: 'Кому поручить реализацию? Уровень ревью сам по себе не определяет сложность реализации.',
    criteria: {
      worker: 'GLM Flash Low: ограниченная реализация без сложного механизма.',
      super: 'Sol High: сложный механизм, общая архитектура или сложные инварианты.',
      abstain: 'Недостаточно сведений для решения.',
    },
  },
  tier: {
    type: 'choice',
    instructions: 'Назначь обязательный уровень независимого ревью по данным изменения.',
    criteria: {
      Strong: 'Деньги, доступ, авторизация, персональные или финансовые данные, безопасность, общие контракты, изменение полномочий или обязательных проверок.',
      Medium: 'Интеграция или расширенный круг потребителей.',
      Light: 'Локальная правка без признаков Strong и Medium.',
      abstain: 'Недостаточно сведений для решения.',
    },
  },
  architecture: {
    type: 'choice',
    instructions: 'Назначить отдельную архитектурную проверку?',
    criteria: {
      yes: 'Введение нового механизма или слоя, смена зависимостей или границ компонентов, перенос владения состоянием.',
      no: 'Изменение внутри существующего механизма, например только условие или формулировка.',
      abstain: 'Недостаточно сведений для решения.',
    },
  },
};

const ALLOWED_CHOICES = {
  author: ['worker', 'super', 'abstain'],
  tier: ['Light', 'Medium', 'Strong', 'abstain'],
  architecture: ['yes', 'no', 'abstain'],
};

const isFilled = (value) => typeof value === 'string' && value.trim().length > 0;
const isShort = (value) => typeof value === 'string' && value.length > 0 && value.length <= 1000;
const isFact = (value) => isFilled(value) && value.trim().toLowerCase() !== 'unknown';

export function parseSummary(raw) {
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error('Summary is not valid JSON');
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Summary must be an object');
  }
  if (Object.keys(parsed).sort().join(',') !== 'change,impact') throw new Error('Unexpected summary fields');
  if (!isFilled(parsed.change) || parsed.change.length > 2000) {
    throw new Error('Summary.change must be a non-empty requirement');
  }
  if (!isFact(parsed.change)) throw new Error('Summary.change must not be unknown');
  const impact = parsed.impact;
  if (impact === null || typeof impact !== 'object' || Array.isArray(impact)) {
    throw new Error('Summary.impact must be an object');
  }
  if (Object.keys(impact).sort().join(',') !== 'consumers,contract,dependency,scope,unresolved') {
    throw new Error('Unexpected summary.impact fields');
  }
  for (const field of ['scope', 'contract', 'dependency']) {
    if (!isShort(impact[field])) throw new Error(`Summary.impact.${field} must be a short string`);
  }
  for (const field of ['consumers', 'unresolved']) {
    const list = impact[field];
    if (!Array.isArray(list) || list.length > 50 || !list.every(isShort)) {
      throw new Error(`Summary.impact.${field} must be an array of short strings`);
    }
  }
  // Открытые вопросы в unresolved — не факты.
  const facts = [impact.scope, impact.contract, impact.dependency, ...impact.consumers];
  if (!facts.some(isFact)) throw new Error('No confirmed fact in the summary');
  return parsed;
}

export async function readSummary(stream, { signal } = {}) {
  if (signal) {
    if (signal.aborted) throw new Error('Deadline reached');
    signal.addEventListener('abort', () => stream.destroy(), { once: true });
  }
  const chunks = [];
  let total = 0;
  for await (const chunk of stream) {
    total += chunk.length;
    if (total > MAX_STDIN_BYTES) throw new Error('Summary is too large');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString('utf8');
}

// Одноразовый fetch на попытку: точный URL сверяется до отправки, только POST, redirect запрещён.
export function endpointFetch(fetchImpl = globalThis.fetch) {
  let used = false;
  return (input, init = {}) => {
    if (used) throw new Error('A second fetch is not allowed');
    if (init.method !== 'POST') throw new Error('Only POST is allowed');
    if (String(input) !== ENDPOINT) throw new Error('Unexpected classifier endpoint');
    used = true;
    return fetchImpl(input, { ...init, redirect: 'error' });
  };
}

export async function runAdvice({ summary, classify }) {
  const result = await classify({ state: summary, questions: QUESTIONS }, {
    timeoutMs: CLASSIFY_TIMEOUT_MS,
    maxRetries: 0,
  });
  if (result?.stopReason !== 'stop') throw new Error('Classifier did not stop cleanly');
  const answers = result.answers ?? {};
  if (Object.keys(answers).sort().join(',') !== 'architecture,author,tier') {
    throw new Error('Unexpected answer keys');
  }
  const decisions = {};
  for (const [question, allowed] of Object.entries(ALLOWED_CHOICES)) {
    const answer = result.answers?.[question];
    if (answer?.type !== 'choice' || !allowed.includes(answer.choice)) {
      throw new Error(`Invalid answer for ${question}`);
    }
    decisions[question] = answer.choice;
  }
  return decisions;
}

export function receiptPath(taskPath) {
  const abs = resolve(taskPath);
  return join(abs.endsWith('task.md') ? dirname(abs) : abs, RECEIPT_NAME);
}

async function syncDirectory(dir) {
  const handle = await open(dir, 'r');
  try {
    await handle.sync();
  } finally {
    await handle.close();
  }
}

async function main() {
  const controller = new AbortController();
  let exitCode = 1;
  const deadline = setTimeout(() => controller.abort(), DEADLINE_MS);
  deadline.unref();
  const kill = setTimeout(() => process.exit(exitCode), DEADLINE_MS + 500);
  kill.unref();
  try {
    await runPipeline(controller);
    exitCode = 0;
  } finally {
    clearTimeout(deadline);
    // kill-таймер не снимаем: SDK может оставить ресурсы, процесс после
    // завершения runPipeline способен висеть — принудительный выход остаётся.
  }
}

async function installedSdk() {
  let sdk;
  try {
    sdk = import.meta.resolve('@earendil-works/pi-coding-agent');
  } catch (error) {
    if (error.code !== 'ERR_MODULE_NOT_FOUND') throw error;
    const install = join(homedir(), '.pi', 'agent', 'install');
    const version = (await readFile(join(install, 'current-version'), 'utf8')).trim();
    if (!/^[\w+-][\w.+-]*$/.test(version)) throw new Error('Invalid Pi version marker');
    sdk = pathToFileURL(join(install, 'releases', version,
      'node_modules/@earendil-works/pi-coding-agent/dist/index.js')).href;
  }
  return import(sdk);
}

async function runPipeline(controller) {
  const arg = process.argv[2];
  if (!arg || process.argv.length !== 3) throw new Error('Usage: jev-advice.mjs <task.md path>');
  const abs = resolve(arg);
  const taskFile = abs.endsWith('task.md') ? abs : join(abs, 'task.md');
  await stat(taskFile);
  const receipt = receiptPath(taskFile);
  const summary = parseSummary(await readSummary(process.stdin, { signal: controller.signal }));

  // Один дескриптор на всю жизнь квитанции: создается исключительно до сети.
  const handle = await open(receipt, 'wx', 0o600);
  try {
    await writeAt(handle, JSON.stringify({ status: 'started' }) + '\n');
    await handle.sync();
    await syncDirectory(dirname(receipt));

    const { ModelRuntime, getAgentDir } = await installedSdk();
    const agent = process.env.PI_CODING_AGENT_DIR
      ? getAgentDir()
      : fileURLToPath(new URL('../../', import.meta.url));
    const models = await ModelRuntime.create({
      authPath: join(agent, 'auth.json'), modelsPath: join(agent, 'models.json'),
      allowModelNetwork: false, signal: controller.signal,
    });
    const available = await models.getAvailableOfType('classifier', MODEL_PROVIDER, { signal: controller.signal });
    const model = available.find((item) => item.provider === MODEL_PROVIDER && item.id === MODEL_ID);
    if (!model || model.api !== EXPECTED_API || model.baseUrl !== EXPECTED_BASE_URL) {
      throw new Error('Exact classifier model is not available');
    }

    const decisions = await runAdvice({
      summary,
      classify: (context, options) => models.classify(model, context, {
        ...options,
        signal: controller.signal,
        fetch: endpointFetch(),
      }),
    });

    await writeAt(handle, JSON.stringify({ status: 'advice', decisions }) + '\n');
    process.stdout.write(JSON.stringify(decisions) + '\n');
  } catch {
    await writeAt(handle, JSON.stringify({ status: 'error' }) + '\n');
    throw new Error('Advice failed');
  } finally {
    await handle.close();
  }
}

// Финал пишется с позиции 0: truncate не сбрасывает смещение файлового дескриптора.
async function writeAt(handle, text) {
  await handle.truncate(0);
  await handle.write(text, 0, 'utf8');
  await handle.sync();
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  main().catch(() => {
    console.error('Advice skipped: keep the normal route');
    process.exitCode = 1;
  });
}
