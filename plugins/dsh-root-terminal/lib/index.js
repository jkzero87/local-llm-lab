// dsh-root-terminal — run_as_root tool: a desktop terminal window where the user types the sudo password.
// It imports nothing from dsh: the tool is a plain object in the shape shared by dsh-tools 0.1.7 and 0.2.x
// (same approach as dsh-preset-standard-light/lib/web-fetch-focus.mjs), so app updates do not break it.
import { DESCRIPTION, TIMEOUT_MS, makeExecute, formatResult } from './tool.js'

export const name = 'root-terminal'
export const inject = ['tools']

export function toolDefinition(config = {}) {
  const run = makeExecute(config.argv ? { argvTemplate: config.argv } : {})
  return {
    name: 'run_as_root',
    description: DESCRIPTION,
    parameters: {
      type: 'object',
      properties: {
        command: { type: 'string', description: 'The bash command(s) to run as root. Shown verbatim to the user.' },
        reason: { type: 'string', description: 'One short sentence: why this needs root. Shown to the user.' },
      },
      required: ['command', 'reason'],
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          status: { type: 'string' },
          exitCode: { type: 'integer' },
          output: { type: 'string' },
          truncated: { type: 'boolean' },
          jobDir: { type: 'string' },
        },
        required: ['status', 'exitCode', 'output', 'truncated'],
      },
      render: (_args, value) => [{ type: 'text', text: formatResult(value) }],
    },
    timeoutMs: TIMEOUT_MS + 60000,
    async execute(args, exec) {
      if (args === null || typeof args !== 'object') throw new Error('run_as_root: arguments must be an object with command and reason')
      if (typeof args.command !== 'string' || !args.command.trim()) throw new Error('run_as_root: command must be a non-empty string')
      if (typeof args.reason !== 'string' || !args.reason.trim()) throw new Error('run_as_root: reason must be a non-empty string')
      return run(args, exec)
    },
  }
}

/** Plugin entry. Only inside the desktop app: headless tasks (manos) never get root. */
export function apply(ctx, config = {}, isDesktop = Boolean(process.versions.electron)) {
  if (!isDesktop) return
  ctx.effect(() => ctx.tools.register(toolDefinition(config)))
}
