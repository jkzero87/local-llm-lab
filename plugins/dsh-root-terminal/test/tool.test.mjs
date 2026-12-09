// Tests for lib/tool.js (the tool spec without dsh). run is faked.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { normalize, formatResult, makeExecute, SCRIPT, DESCRIPTION, TIMEOUT_MS, PASSWORD_WAIT_MS, STALL_MS } from '../lib/tool.js'

test('SCRIPT points at the real window script', () => {
  assert.ok(SCRIPT.endsWith('/bin/root-run.sh'))
  assert.ok(existsSync(SCRIPT))
})

test('description tells the model the password never reaches it and to avoid sudo in bash', () => {
  assert.match(DESCRIPTION, /password never reaches you/)
  assert.match(DESCRIPTION, /sudo inside the bash tool does not work/)
})

test('normalize: done keeps code and output', () => {
  assert.deepEqual(normalize({ status: 'done', job: '/j', exitCode: 2, output: 'x', truncated: true }),
    { status: 'done', exitCode: 2, output: 'x', truncated: true })
})

test('normalize: every other status has the same shape with exitCode -1', () => {
  for (const s of ['rejected', 'interrupted', 'auth_failed', 'not_opened', 'timeout', 'aborted']) {
    assert.deepEqual(normalize({ status: s, job: '/j' }), { status: s, exitCode: -1, output: '', truncated: false })
  }
})

test('formatResult: done with output and truncation note', () => {
  assert.equal(formatResult({ status: 'done', exitCode: 0, output: 'a\nb', truncated: true }),
    'exit code 0 (output truncated to the last lines)\na\nb')
  assert.equal(formatResult({ status: 'done', exitCode: 1, output: '', truncated: false }), 'exit code 1')
})

test('formatResult: interrupted warns about partial execution; rejected says nothing ran', () => {
  assert.match(formatResult(normalize({ status: 'interrupted' })), /^interrupted: .*may have run partially/)
  assert.match(formatResult(normalize({ status: 'rejected' })), /^rejected: .*Nothing was run\./)
  assert.match(formatResult(normalize({ status: 'auth_failed' })), /^auth_failed: .*Nothing was run\./)
})

test('normalize: waiting_password and stalled keep jobDir and exitCode -1', () => {
  assert.deepEqual(normalize({ status: 'waiting_password', job: '/j', exitCode: -1, output: '', truncated: false, jobDir: '/j' }),
    { status: 'waiting_password', exitCode: -1, output: '', truncated: false, jobDir: '/j' })
  assert.deepEqual(normalize({ status: 'stalled', job: '/j', exitCode: -1, output: 'a\nb', truncated: true, jobDir: '/j' }),
    { status: 'stalled', exitCode: -1, output: 'a\nb', truncated: true, jobDir: '/j' })
})

test('formatResult: waiting_password names the job folder and says the window stays open', () => {
  const s = formatResult(normalize({ status: 'waiting_password', job: '/j', jobDir: '/tmp/dsh-root-abc' }))
  assert.match(s, /^waiting_password: The root window is open and waiting for the user's sudo password\./)
  assert.match(s, /the window stays open/)
  assert.ok(s.includes('ls /tmp/dsh-root-abc ; tail -20 /tmp/dsh-root-abc/output.log ; cat /tmp/dsh-root-abc/exit_code'))
  assert.ok(!s.includes('<jobDir>'))
})

test('formatResult: stalled reports the stall minutes, the last output and the job folder commands', () => {
  const s = formatResult(normalize({ status: 'stalled', job: '/j', output: 'last line', truncated: false, jobDir: '/tmp/dsh-root-abc' }))
  assert.match(s, /^stalled: The command is still running but printed nothing new for 3 min\./)
  assert.match(s, /Last output below\./)
  assert.ok(s.includes('last line'))
  assert.ok(s.includes('tail -20 /tmp/dsh-root-abc/output.log ; cat /tmp/dsh-root-abc/exit_code'))
  assert.ok(!s.includes('<jobDir>'))
  assert.ok(!s.includes('N min'))
})

test('execute passes passwordWaitMs and stallMs to run', async () => {
  let got
  const run = async (o) => { got = o; return { status: 'done', job: '/j', exitCode: 0, output: 'ok', truncated: false } }
  await makeExecute({ run })({ command: 'true', reason: 'r' }, {})
  assert.equal(PASSWORD_WAIT_MS, 120000)
  assert.equal(STALL_MS, 180000)
  assert.equal(got.passwordWaitMs, PASSWORD_WAIT_MS)
  assert.equal(got.stallMs, STALL_MS)
})

test('execute passes command, reason, script, template, timeout and signal to run', async () => {
  let got
  const run = async (o) => { got = o; return { status: 'done', job: '/j', exitCode: 0, output: 'ok', truncated: false } }
  const ac = new AbortController()
  const exec = makeExecute({ run, argvTemplate: ['xterm', '-e', 'bash', '{script}', '{job}'] })
  const v = await exec({ command: 'apt update', reason: 'refresh lists' }, { signal: ac.signal })
  assert.deepEqual(v, { status: 'done', exitCode: 0, output: 'ok', truncated: false })
  assert.equal(got.command, 'apt update')
  assert.equal(got.reason, 'refresh lists')
  assert.equal(got.script, SCRIPT)
  assert.deepEqual(got.argvTemplate, ['xterm', '-e', 'bash', '{script}', '{job}'])
  assert.equal(got.timeoutMs, TIMEOUT_MS)
  assert.equal(got.signal, ac.signal)
})

test('execute defaults to gnome-terminal', async () => {
  let got
  const run = async (o) => { got = o; return { status: 'rejected', job: '/j' } }
  await makeExecute({ run })({ command: 'true', reason: 'r' }, {})
  assert.equal(got.argvTemplate[0], 'gnome-terminal')
})
