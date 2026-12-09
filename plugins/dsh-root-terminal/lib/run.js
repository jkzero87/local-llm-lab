import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import child_process from 'node:child_process'

export const DEFAULT_ARGV = ['gnome-terminal', '--', 'bash', '{script}', '{job}']

export function defaultBaseDir() {
  return process.env.XDG_RUNTIME_DIR || os.tmpdir()
}

export function makeJob(baseDir, command, reason) {
  const job = fs.mkdtempSync(path.join(baseDir, 'dsh-root-'))
  let cmd = command
  if (!cmd.endsWith('\n')) cmd += '\n'
  fs.writeFileSync(path.join(job, 'command'), cmd)
  fs.writeFileSync(path.join(job, 'reason'), reason)
  return job
}

export function buildArgv(template, script, job) {
  return template.map((el) =>
    el.split('{script}').join(script).split('{job}').join(job))
}

export function tail(text, n) {
  const lines = text.split('\n')
  if (lines.length && lines[lines.length - 1] === '') lines.pop()
  const out = lines.slice(-n).join('\n')
  return { output: out, truncated: lines.length > n }
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms))
}

function readFileOrNull(p) {
  try {
    return fs.readFileSync(p, 'utf8')
  } catch {
    return null
  }
}

function fileSizeOrNull(p) {
  try {
    return fs.statSync(p).size
  } catch {
    return null
  }
}

function pidAlive(pid) {
  try {
    process.kill(pid, 0)
    return true
  } catch (err) {
    return err && err.code === 'EPERM'
  }
}

export async function runAsRoot({ command, reason, script, baseDir = defaultBaseDir(), argvTemplate = DEFAULT_ARGV, env = process.env, spawn = child_process.spawn, timeoutMs = 1800000, openTimeoutMs = 60000, pollMs = 500, tailLines = 200, passwordWaitMs = 120000, stallMs = 180000, signal }) {
  const job = makeJob(baseDir, command, reason)
  const argv = buildArgv(argvTemplate, script, job)
  const child = spawn(argv[0], argv.slice(1), { detached: true, stdio: 'ignore', env })
  child.on('error', () => {})
  child.unref()

  const start = Date.now()
  let pidSeenAt = null
  let stallSince = null
  let stallSize = null
  while (true) {
    const exitCodeRaw = readFileOrNull(path.join(job, 'exit_code'))
    if (exitCodeRaw !== null) {
      const outputLog = readFileOrNull(path.join(job, 'output.log')) || ''
      const { output, truncated } = tail(outputLog, tailLines)
      return { status: 'done', job, exitCode: Number(exitCodeRaw.trim()), output, truncated }
    }

    if (readFileOrNull(path.join(job, 'auth_failed')) !== null) return { status: 'auth_failed', job }

    const pidRaw = readFileOrNull(path.join(job, 'pid'))
    if (pidRaw !== null && pidSeenAt === null) pidSeenAt = Date.now()
    if (pidRaw !== null) {
      const pid = Number(pidRaw.trim())
      if (!Number.isNaN(pid) && !pidAlive(pid)) {
        const again = readFileOrNull(path.join(job, 'exit_code'))
        if (again === null) {
          return readFileOrNull(path.join(job, 'approved')) !== null
            ? { status: 'interrupted', job }
            : { status: 'rejected', job }
        }
        continue
      }
    }

    const elapsed = Date.now() - start
    if (pidRaw === null && elapsed > openTimeoutMs) return { status: 'not_opened', job }
    if (elapsed > timeoutMs) return { status: 'timeout', job }
    if (signal && signal.aborted) return { status: 'aborted', job }

    // Early returns: the window and its command keep running; only this call returns.
    const approved = readFileOrNull(path.join(job, 'approved')) !== null
    if (pidSeenAt !== null && !approved && Date.now() - pidSeenAt >= passwordWaitMs) {
      return { status: 'waiting_password', job, exitCode: -1, output: '', truncated: false, jobDir: job }
    }
    if (approved) {
      const size = fileSizeOrNull(path.join(job, 'output.log'))
      if (stallSince === null) {
        stallSince = Date.now()
        stallSize = size
      } else if (size !== stallSize) {
        stallSize = size
        stallSince = Date.now()
      }
      if (Date.now() - stallSince >= stallMs) {
        const outputLog = readFileOrNull(path.join(job, 'output.log')) || ''
        const { output, truncated } = tail(outputLog, 40)
        return { status: 'stalled', job, exitCode: -1, output, truncated, jobDir: job }
      }
    }

    await sleep(pollMs)
  }
}
