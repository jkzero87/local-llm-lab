// Tests for lib/index.js with a fake ctx (no dsh needed).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { apply, toolDefinition, name, inject } from '../lib/index.js'

function fakeCtx() {
  const registered = []
  return { registered, effect: (fn) => fn(), tools: { register: (d) => { registered.push(d); return () => {} } } }
}

test('exports name and inject', () => {
  assert.equal(name, 'root-terminal')
  assert.deepEqual(inject, ['tools'])
})

test('outside the desktop app nothing is registered', () => {
  const ctx = fakeCtx()
  apply(ctx, {}, false)
  assert.equal(ctx.registered.length, 0)
})

test('inside the desktop app run_as_root is registered once', () => {
  const ctx = fakeCtx()
  apply(ctx, {}, true)
  assert.equal(ctx.registered.length, 1)
  assert.equal(ctx.registered[0].name, 'run_as_root')
})

test('parameters are JSON Schema with both fields required', () => {
  const d = toolDefinition()
  assert.equal(d.parameters.type, 'object')
  assert.deepEqual(d.parameters.required, ['command', 'reason'])
  assert.deepEqual(Object.keys(d.parameters.properties), ['command', 'reason'])
})

test('output schema requires exactly the normalized fields', () => {
  const s = toolDefinition().output.schema
  assert.equal(s.additionalProperties, false)
  assert.deepEqual(s.required, ['status', 'exitCode', 'output', 'truncated'])
  assert.deepEqual(Object.keys(s.properties), [...s.required, 'jobDir'])
})

test('render produces one text block from formatResult', () => {
  const blocks = toolDefinition().output.render({}, { status: 'rejected', exitCode: -1, output: '', truncated: false })
  assert.equal(blocks.length, 1)
  assert.equal(blocks[0].type, 'text')
  assert.match(blocks[0].text, /^rejected: /)
})

test('execute rejects bad arguments before opening any window', async () => {
  const d = toolDefinition({ argv: ['/nonexistent/terminal'] })
  await assert.rejects(d.execute(null, {}), /arguments must be an object/)
  await assert.rejects(d.execute({ command: '  ', reason: 'r' }, {}), /command must be a non-empty string/)
  await assert.rejects(d.execute({ command: 'true' }, {}), /reason must be a non-empty string/)
})

test('index.js imports nothing from @deepseek-ai', () => {
  const src = readFileSync(new URL('../lib/index.js', import.meta.url), 'utf8')
  assert.ok(!src.includes('@deepseek-ai/'))
})

test('package.json has no peerDependencies and lists every runtime file', () => {
  const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'))
  assert.equal(pkg.peerDependencies, undefined)
  for (const f of ['lib/index.js', 'lib/tool.js', 'lib/run.js', 'bin/root-run.sh', 'cordis.patch.yml']) {
    assert.ok(pkg.files.includes(f), f)
  }
})
