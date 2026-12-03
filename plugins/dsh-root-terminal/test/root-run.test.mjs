// Tests for bin/root-run.sh. A fake sudo is used, so no password is needed.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, writeFileSync, readFileSync, existsSync, chmodSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const SCRIPT = join(dirname(fileURLToPath(import.meta.url)), '..', 'bin', 'root-run.sh')

function setup(command, reason = 'test reason', { failV = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'rootrun-'))
  const job = join(dir, 'job')
  spawnSync('mkdir', [job])
  writeFileSync(join(job, 'command'), command)
  writeFileSync(join(job, 'reason'), reason)
  const fake = join(dir, 'fake-sudo')
  writeFileSync(fake, '#!/bin/sh\necho "$@" >> "$(dirname "$0")/sudo-calls"\n[ "$1" = "-k" ] && exit 0\n'
    + `[ "$1" = "-v" ] && exit ${failV ? 1 : 0}\nexec "$@"\n`)
  chmodSync(fake, 0o755)
  const r = spawnSync('bash', [SCRIPT, job], {
    input: '', encoding: 'utf8', env: { ...process.env, ROOT_RUN_SUDO: fake },
  })
  return { dir, job, r }
}

test('runs the command, logs output and writes exit_code 0', () => {
  const { job, r } = setup('echo hello\necho world\n')
  assert.equal(r.status, 0)
  assert.equal(readFileSync(join(job, 'output.log'), 'utf8'), 'hello\nworld\n')
  assert.equal(readFileSync(join(job, 'exit_code'), 'utf8').trim(), '0')
  assert.ok(!existsSync(join(job, 'exit_code.tmp')))
})

test('reports the command exit code, not tee\'s', () => {
  const { job } = setup('echo partial\nexit 7\n')
  assert.equal(readFileSync(join(job, 'exit_code'), 'utf8').trim(), '7')
  assert.equal(readFileSync(join(job, 'output.log'), 'utf8'), 'partial\n')
})

test('stderr goes to the log too', () => {
  const { job } = setup('echo err-line 1>&2\n')
  assert.equal(readFileSync(join(job, 'output.log'), 'utf8'), 'err-line\n')
})

test('shows reason and exact command before running, and asks sudo -k first', () => {
  const cmd = 'grep -e "x\\|y" /etc/hostname || true\n'
  const { dir, r } = setup(cmd, 'update packages')
  assert.match(r.stdout, /Reason: update packages/)
  assert.ok(r.stdout.includes(cmd), 'command text shown verbatim')
  assert.ok(r.stdout.indexOf('close this window') < r.stdout.indexOf('finished with exit code'))
  const calls = readFileSync(join(dir, 'sudo-calls'), 'utf8').trim().split('\n')
  assert.equal(calls[0], '-k')
  assert.equal(calls[1], '-v')
  assert.match(calls[2], /^script -q -e -c bash \S*\/job\/command \S*\/job\/output\.log$/)
})

test('writes its pid at start', () => {
  const { job } = setup('true\n')
  assert.match(readFileSync(join(job, 'pid'), 'utf8').trim(), /^\d+$/)
})

test('writes approved after sudo -v accepts the password', () => {
  const { job } = setup('true\n')
  assert.ok(existsSync(join(job, 'approved')))
  assert.ok(!existsSync(join(job, 'auth_failed')))
})

test('auth failure: auth_failed written, command not run, no exit_code', () => {
  const { dir, job, r } = setup('echo should-not-run\n', 'x', { failV: true })
  assert.ok(existsSync(join(job, 'auth_failed')))
  assert.ok(!existsSync(join(job, 'approved')))
  assert.ok(!existsSync(join(job, 'exit_code')))
  assert.ok(!existsSync(join(job, 'output.log')))
  assert.ok(!r.stdout.includes('should-not-run\n=='))
  const calls = readFileSync(join(dir, 'sudo-calls'), 'utf8').trim().split('\n')
  assert.deepEqual(calls, ['-k', '-v'])
})

test('a background child that keeps the output open does not block the result', () => {
  const dir = mkdtempSync(join(tmpdir(), 'rootrun-'))
  const job = join(dir, 'job')
  spawnSync('mkdir', [job])
  writeFileSync(join(job, 'command'), '(sleep 20 &)\necho done\n')
  writeFileSync(join(job, 'reason'), 'hang check')
  const fake = join(dir, 'fake-sudo')
  writeFileSync(fake, '#!/bin/sh\n[ "$1" = "-k" ] && exit 0\n[ "$1" = "-v" ] && exit 0\nexec "$@"\n')
  chmodSync(fake, 0o755)
  const t0 = Date.now()
  spawnSync('bash', [SCRIPT, job], { input: '', stdio: ['pipe', 'ignore', 'ignore'], env: { ...process.env, ROOT_RUN_SUDO: fake } })
  assert.ok(Date.now() - t0 < 10000, `took ${Date.now() - t0} ms`)
  assert.equal(readFileSync(join(job, 'exit_code'), 'utf8').trim(), '0')
  assert.match(readFileSync(join(job, 'output.log'), 'utf8'), /done/)
})

test('the window uses colours: command in green, warning in red, success line in green', () => {
  const { r } = setup('echo hi\n', 'colour check')
  assert.ok(r.stdout.includes('\u001b[1;32mecho hi\n'), 'command in green')
  assert.ok(r.stdout.includes('\u001b[1;31mIf you do not agree, close this window.'), 'warning in red')
  assert.ok(r.stdout.includes('\u001b[1;32m== finished with exit code 0'), 'success in green')
  const bad = setup('exit 4\n')
  assert.ok(bad.r.stdout.includes('\u001b[1;31m== finished with exit code 4'), 'failure in red')
})
