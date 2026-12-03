// Tests for lib/tool.js (the tool spec without dsh). run is faked.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { normalize, formatResult, makeExecute, SCRIPT, DESCRIPTION, TIMEOUT_MS } from '../lib/tool.js'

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
