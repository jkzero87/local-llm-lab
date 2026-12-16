// Smoke test with a fake ctx: no app needed. Run: node test.mjs
import assert from 'node:assert/strict'
import { apply } from './lib/index.js'
const handlers = {}
const sent = []
apply({ on: (n, f) => { handlers[n] = f } }, { minTurnMs: 0, notify: (t, b) => sent.push([t, b]) })
const s = { id: 'abcdef1234', title: 'Fix the sidebar' }
handlers['session/event'](s, { type: 'user' })
handlers['session/event'](s, { type: 'turn/end', data: { reason: { kind: 'completed' } } })
assert.equal(sent.length, 1); assert.equal(sent[0][0], 'Agent finished'); assert.match(sent[0][1], /Fix the sidebar/)
handlers['session/event'](s, { type: 'user' })
handlers['session/event'](s, { type: 'turn/end', data: { reason: { kind: 'interrupted' } } })
assert.equal(sent.length, 1, 'interrupted turns do not notify')
const out = await handlers['approval/request']({ toolName: 'bash', displayReason: 'write outside workspace' }, async () => 'allowed-once')
assert.equal(out, 'allowed-once', 'approval listener passes the outcome through')
assert.equal(sent[1][0], 'Permission needed'); assert.match(sent[1][1], /bash: write outside workspace/)
const slow = []; const h2 = {}
apply({ on: (n, f) => { h2[n] = f } }, { minTurnMs: 60000, notify: (t, b) => slow.push(t) })
h2['session/event'](s, { type: 'user' }); h2['session/event'](s, { type: 'turn/end', data: { reason: { kind: 'completed' } } })
assert.equal(slow.length, 0, 'short turns do not notify')
const h3 = {}; const late = []
apply({ on: (n, f) => { h3[n] = f } }, { minTurnMs: 60000, notify: (t, b) => late.push(t) })
h3['session/event'](s, { type: 'session/end-seed' })
h3['session/event'](s, { type: 'turn/start' })
h3['session/event'](s, { type: 'turn/end', data: { reason: { kind: 'completed' } } })
assert.equal(late.length, 0, 'turn/start resets the clock, so an old idle session does not count as a long turn')
console.log('dsh-notify test: 7/7 ok')
