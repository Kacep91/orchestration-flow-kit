import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const DEFAULT_INTERVAL_MS = 300_000;
const ACTIVE_AGENT_TAG = "<active_agent name=";

export default function (pi: ExtensionAPI): void {
  let startedAt: number | undefined;
  let intervalMs = DEFAULT_INTERVAL_MS;
  let notifiedBucket = 0;

  const clearState = (): void => {
    startedAt = undefined;
    intervalMs = DEFAULT_INTERVAL_MS;
    notifiedBucket = 0;
  };

  pi.on("agent_start", (_event, ctx) => {
    if (ctx.getSystemPrompt().includes(ACTIVE_AGENT_TAG)) return;

    const configured = Number(process.env.SMOKE_BREAK_INTERVAL_MS);
    intervalMs = Number.isSafeInteger(configured) && configured > 0
      ? configured
      : DEFAULT_INTERVAL_MS;
    startedAt = Date.now();
    notifiedBucket = 0;
  });

  pi.on("tool_result", (event) => {
    if (startedAt === undefined) return;

    const elapsedMs = Math.max(0, Date.now() - startedAt);
    const bucket = Math.floor(elapsedMs / intervalMs);
    if (bucket <= 0 || bucket <= notifiedBucket) return;

    notifiedBucket = bucket;
    const elapsedMinutes = Math.max(1, Math.round((bucket * intervalMs) / 60_000));
    const minuteLabel = elapsedMinutes === 1 ? "minute" : "minutes";
    const text =
      `Smoke break: this turn has been running for about ${elapsedMinutes} ${minuteLabel}. ` +
      "This is only a gentle checkpoint. Consider whether the work is progressing reasonably and " +
      "roughly according to plan. If so, or if any deviation seems modest, simply continue. " +
      "Only if it appears substantially off course or the time spent feels disproportionate, " +
      "consider whether changing approach or asking the user would help.";

    return { content: [...event.content, { type: "text", text }] };
  });

  pi.on("agent_end", clearState);
  pi.on("session_shutdown", clearState);
}
