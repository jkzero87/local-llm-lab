import { fileURLToPath } from 'node:url'
import { runAsRoot, DEFAULT_ARGV } from './run.js'

export const SCRIPT = fileURLToPath(new URL('../bin/root-run.sh', import.meta.url))
export const TIMEOUT_MS = 30 * 60 * 1000
export const PASSWORD_WAIT_MS = 120000
export const STALL_MS = 180000

export const DESCRIPTION = [
  "Run a bash command as root on the user's machine.",
  "A terminal window opens on the user's desktop showing your reason and the exact command;",
  "the user reads it and types their sudo password there. The password never reaches you.",
  "Use it only for things that need root (apt, system services, files under /etc).",
  "sudo inside the bash tool does not work: the sandbox blocks it, so use this tool instead.",
  "Keep the command short and readable: the user must understand it to approve it."
].join(' ')

const MESSAGES = {
  rejected: "The user closed the window before entering the password. Nothing was run.",
  interrupted: "The window was closed after the password was accepted: the command may have run partially. Check the system state before retrying.",
  auth_failed: "sudo did not accept the password. Nothing was run.",
  not_opened: "No terminal window opened. Nothing was run.",
  timeout: "No result after 30 minutes; the window may still be open and the command may still be running.",
  aborted: "The call was cancelled while waiting; the window may still be open.",
  waiting_password: "The root window is open and waiting for the user's sudo password. Tell the user; the window stays open. Check progress later with: ls <jobDir> ; tail -20 <jobDir>/output.log ; cat <jobDir>/exit_code",
  stalled: "The command is still running but printed nothing new for N min. Last output below. The window stays open. Check later with: tail -20 <jobDir>/output.log ; cat <jobDir>/exit_code"
}

export function normalize(r) {
  if (r && r.status === 'done') {
    return { status: 'done', exitCode: r.exitCode, output: r.output, truncated: r.truncated }
  }
  const out = { status: r.status, exitCode: -1, output: '', truncated: false }
  if (r && (r.status === 'waiting_password' || r.status === 'stalled')) {
    out.output = r.output || ''
    out.truncated = Boolean(r.truncated)
    if (typeof r.jobDir === 'string') out.jobDir = r.jobDir
  }
  return out
}

export function formatResult(v) {
  if (v && v.status === 'done') {
    let s = `exit code ${v.exitCode}`
    if (v.truncated) s += ' (output truncated to the last lines)'
    if (v.output) s += '\n' + v.output
    return s
  }
  if (v && (v.status === 'waiting_password' || v.status === 'stalled')) {
    let msg = MESSAGES[v.status]
    if (v.status === 'stalled') msg = msg.replace('N min', `${Math.round(STALL_MS / 60000)} min`)
    if (typeof v.jobDir === 'string') msg = msg.split('<jobDir>').join(v.jobDir)
    let s = `${v.status}: ${msg}`
    if (v.status === 'stalled' && v.output) s += '\n' + v.output
    return s
  }
  return `${v.status}: ${MESSAGES[v.status] || 'unknown status'}`
}

export function makeExecute({ run = runAsRoot, argvTemplate = DEFAULT_ARGV } = {}) {
  return async function execute(args, exec) {
    const result = await run({
      command: String(args.command),
      reason: String(args.reason),
      script: SCRIPT,
      argvTemplate,
      timeoutMs: TIMEOUT_MS,
      passwordWaitMs: PASSWORD_WAIT_MS,
      stallMs: STALL_MS,
      signal: exec?.signal
    })
    return normalize(result)
  }
}
