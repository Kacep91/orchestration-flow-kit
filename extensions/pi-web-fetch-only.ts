import {
  registerWebFetchTool,
  registerWebSearchConfigCommand,
} from "../npm/node_modules/@juicesharp/rpiv-web-tools/web-tools.ts";
import { buildInterceptors } from "../npm/node_modules/@juicesharp/rpiv-web-tools/providers/interceptors/index.ts";

type ExtensionAPI = Parameters<typeof registerWebFetchTool>[0];

export default function registerWebFetchOnly(pi: ExtensionAPI): void {
  buildInterceptors();
  registerWebFetchTool(pi);
  registerWebSearchConfigCommand(pi);
}
