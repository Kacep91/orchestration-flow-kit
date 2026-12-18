// Feed a task card's review receipts to the real session-metrics host parser.
// Usage (from the plugin root): vite-node <this file> <plugin-root> <run-id/task.md> <thread-id>
// Prints {"groups": [...]} as returned by host.ts `reviewReceipts`. Read-only:
// host data and temp dirs are created under the OS temp directory and removed.
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [pluginRoot, taskFile, threadId] = process.argv.slice(2);
if (!pluginRoot || !taskFile || !threadId) {
  console.error("usage: plugin_receipt_check.ts <plugin-root> <run-id/task.md> <thread-id>");
  process.exit(2);
}
const { experimental_createHostEntryHarness } = await import(
  pathToFileURL(join(pluginRoot, "node_modules/@get-bb/plugin-sdk/dist/testing/host.js")).href);
const hostEntry = (await import(pathToFileURL(join(pluginRoot, "host.ts")).href)).default;

const scratch = mkdtempSync(join(tmpdir(), "receipt-check-"));
try {
  const dataDir = join(scratch, "data");
  const tempDir = join(scratch, "tmp");
  mkdirSync(dataDir, { mode: 0o700 });
  mkdirSync(tempDir, { mode: 0o700 });
  const harness = experimental_createHostEntryHarness(hostEntry, { experimental_paths: { dataDir, tempDir } });
  const taskLocatorId = `task_${createHash("sha256").update(taskFile).digest("hex").slice(0, 20)}`;
  const facts = await harness.experimental_call("reviewReceipts", {
    threadId,
    collectionStartAtMs: Date.parse("2026-01-01T00:00:00.000Z"),
    taskFiles: [{ taskLocatorId, taskFile }],
  });
  console.log(JSON.stringify(facts));
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
