// dsh-root-terminal — run_as_root tool: a desktop terminal window where the user types the sudo password.
import { defineTool } from "@deepseek-ai/dsh-tools";
import { DESCRIPTION, TIMEOUT_MS, makeExecute, formatResult } from "./tool.js";

const name = "root-terminal";
const inject = ["tools"];

function apply(ctx, config = {}) {
  // Only inside the desktop app: headless tasks (manos) never get root.
  if (!process.versions.electron) return;
  const execute = makeExecute(config.argv ? { argvTemplate: config.argv } : {});
  ctx.tools.register(defineTool({
    name: "run_as_root",
    description: DESCRIPTION,
    parameters: {
      command: { type: "string", required: true, description: "The bash command(s) to run as root. Shown verbatim to the user." },
      reason: { type: "string", required: true, description: "One short sentence: why this needs root. Shown to the user." },
    },
    output: {
      schema: {
        type: "object",
        additionalProperties: false,
        properties: {
          status: { type: "string" },
          exitCode: { type: "number" },
          output: { type: "string" },
          truncated: { type: "boolean" },
        },
      },
      render: (_args, value) => [{ type: "text", text: formatResult(value) }],
    },
    timeoutMs: TIMEOUT_MS + 60000,
    execute,
  }));
}

export { name, inject, apply };
