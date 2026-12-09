// Tests for lib/run.js. The "terminal" is plain bash and sudo is fake, so no window and no password.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync, readFileSync, chmodSync, statSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runAsRoot, buildArgv, makeJob, tail } from '../lib/run.js'

const SCRIPT = join(dirname(fileURLToPath(import.meta.url)), '..', 'bin', 'root-run.sh')
const BASH_ARGV = ['bash', '{script}', '{job}']

function fakeEnv({ failV = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'runjs-'))
  const fake = join(dir, 'fake-sudo')
  writeFileSync(fake, '#!/bin/sh\n[ "$1" = "-k" ] && exit 0\n' + `[ "$1" = "-v" ] && exit ${failV ? 1 : 0}\nexec "$@"\n`)
  chmodSync(fake, 0o755)
  return { dir, env: { ...process.env, ROOT_RUN_SUDO: fake } }
}

function run(command, { failV = false, ...opts } = {}) {
  const { dir, env } = fakeEnv({ failV })
  return runAsRoot({ command, reason: 'test', script: SCRIPT, baseDir: dir, argvTemplate: BASH_ARGV,
    env, pollMs: 50, ...opts })
}

test('buildArgv replaces {script} and {job} inside every element', () => {
  assert.deepEqual(buildArgv(['t', '--', 'bash', '{script}', 'x={job}'], '/s.sh', '/j'),
    ['t', '--', 'bash', '/s.sh', 'x=/j'])
})

test('makeJob writes command (newline-terminated) and reason in a private dir', () => {
  const base = mkdtempSync(join(tmpdir(), 'mk-'))
  const job = makeJob(base, 'echo "a b" | wc -c', 'why')
  assert.equal(readFileSync(join(job, 'command'), 'utf8'), 'echo "a b" | wc -c\n')
  assert.equal(readFileSync(join(job, 'reason'), 'utf8'), 'why')
  assert.equal(statSync(job).mode & 0o777, 0o700)
})

test('tail keeps the last n lines and flags truncation', () => {
  assert.deepEqual(tail('a\nb\nc\n', 2), { output: 'b\nc', truncated: true })
  assert.deepEqual(tail('a\nb\n', 5), { output: 'a\nb', truncated: false })
})

test('done: exit code 0 and the output', async () => {
  const r = await run('echo hello')
  assert.equal(r.status, 'done')
  assert.equal(r.exitCode, 0)
  assert.equal(r.output, 'hello')
  assert.equal(r.truncated, false)
})

test('done: non-zero exit code is reported', async () => {
  const r = await run('echo partial\nexit 3')
  assert.equal(r.status, 'done')
  assert.equal(r.exitCode, 3)
  assert.equal(r.output, 'partial')
})

test('done: long output keeps only the last tailLines lines', async () => {
  const r = await run('seq 1 500', { tailLines: 200 })
  const lines = r.output.split('\n')
  assert.equal(lines.length, 200)
  assert.equal(lines[0], '301')
  assert.equal(lines[199], '500')
  assert.equal(r.truncated, true)
})

test('rejected: window closed (pid gone) without exit_code', async () => {
  const r = await run('echo never', { argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid'] })
  assert.equal(r.status, 'rejected')
})

test('not_opened: no pid within openTimeoutMs', async () => {
  const r = await run('echo never', { argvTemplate: ['true'], openTimeoutMs: 300 })
  assert.equal(r.status, 'not_opened')
})

test('timeout: still running after timeoutMs', async () => {
  const r = await run('echo never', { argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; sleep 2'], timeoutMs: 300 })
  assert.equal(r.status, 'timeout')
})

test('aborted: signal aborts the wait', async () => {
  const ac = new AbortController()
  setTimeout(() => ac.abort(), 200)
  const r = await run('echo never', { argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; sleep 2'], signal: ac.signal })
  assert.equal(r.status, 'aborted')
})

test('a terminal that cannot be spawned ends as not_opened, not a crash', async () => {
  const r = await run('echo never', { argvTemplate: ['/nonexistent/terminal'], openTimeoutMs: 300 })
  assert.equal(r.status, 'not_opened')
})

test('interrupted: window closed after the password was accepted', async () => {
  const r = await run('echo never', { argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; : > {job}/approved'] })
  assert.equal(r.status, 'interrupted')
})

test('auth_failed: reported as soon as the file appears, even with the window still open', async () => {
  const t0 = Date.now()
  const r = await run('echo never', { argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; : > {job}/auth_failed; sleep 2'] })
  assert.equal(r.status, 'auth_failed')
  assert.ok(Date.now() - t0 < 1500)
})

test('auth_failed end to end with the real window script', async () => {
  const r = await run('echo never', { failV: true })
  assert.equal(r.status, 'auth_failed')
})

test('waiting_password: pid seen but no approved within passwordWaitMs; the fake window keeps running', async () => {
  const t0 = Date.now()
  const r = await run('echo never', {
    argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; sleep 2'],
    passwordWaitMs: 300
  })
  assert.equal(r.status, 'waiting_password')
  assert.equal(r.exitCode, -1)
  assert.equal(r.output, '')
  assert.equal(r.truncated, false)
  assert.equal(r.jobDir, r.job)
  // Early return: the window process is still alive after the call returned.
  assert.ok(Date.now() - t0 < 1500)
  const pid = Number(readFileSync(join(r.jobDir, 'pid'), 'utf8').trim())
  assert.doesNotThrow(() => process.kill(pid, 0))
})

test('stalled: approved but output.log not growing for stallMs returns the last 40 lines', async () => {
  const t0 = Date.now()
  const r = await run('echo never', {
    argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; : > {job}/approved; seq 1 60 > {job}/output.log; sleep 2'],
    stallMs: 300
  })
  assert.equal(r.status, 'stalled')
  assert.equal(r.exitCode, -1)
  assert.equal(r.jobDir, r.job)
  assert.equal(r.truncated, true)
  const lines = r.output.split('\n')
  assert.equal(lines.length, 40)
  assert.equal(lines[0], '21')
  assert.equal(lines[39], '60')
  assert.ok(Date.now() - t0 < 1500)
})

test('stalled: output.log keeps growing past stallMs is NOT stalled; later exit_code is done', async () => {
  const r = await run('echo never', {
    argvTemplate: ['bash', '-c', 'echo $$ > {job}/pid; : > {job}/approved; i=0; while [ $i -lt 35 ]; do printf "line-$i\\n" >> {job}/output.log; sleep 0.02; i=$((i+1)); done; echo 0 > {job}/exit_code'],
    stallMs: 300
  })
  assert.equal(r.status, 'done')
  assert.equal(r.exitCode, 0)
  const lines = r.output.split('\n')
  assert.equal(lines[lines.length - 1], 'line-34')
})
