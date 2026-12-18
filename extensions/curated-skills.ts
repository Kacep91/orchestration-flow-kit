import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const CREATE_BLOCK_REASON = "Creating new skill identities is prohibited by the current owner policy.";

export default function curatedSkills(pi: ExtensionAPI): void {
  pi.on("tool_call", (event) => {
    if (event.toolName !== "skill_manage" || event.input.action !== "create") return;

    return { block: true, reason: CREATE_BLOCK_REASON };
  });
}
