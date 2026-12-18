import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { apply, inject, name } from "../lib/index.js";

const REAL_HOME = process.env.HOME;
const REAL_FLAG = process.env.DSH_TOOL_TIMING;

/** Run one test under a temporary $HOME (os.homedir() follows $HOME). */
function withTempHome(t) {
  const home = mkdtempSync(path.join(tmpdir(), "dsh-tool-timing-"));
  process.env.HOME = home;
  t.after(() => { process.env.HOME = REAL_HOME; });
  return home;
}

/** Set DSH_TOOL_TIMING for one test and restore it afterwards. */
function withFlag(t, value) {
  if (value === undefined) delete process.env.DSH_TOOL_TIMING;
  else process.env.DSH_TOOL_TIMING = value;
  t.after(() => {
    if (REAL_FLAG === undefined) delete process.env.DSH_TOOL_TIMING;
    else process.env.DSH_TOOL_TIMING = REAL_FLAG;
  });
}

/** A fake Cordis context: this plugin only needs `on` (and an optional logger). */
function fakeContext() {
  const listeners = [];
  const ctx = {
    on: (event, listener) => listeners.push({ event, listener }),
    logger: { warn: () => {} },
  };
  return { ctx, listeners };
}

const EVENTS = [
  "session/event", "tools/pre-execute", "approval/request",
  "tools/execute", "tools/post-execute", "tools/result",
];

function listenerFor(listeners, event) {
  const found = listeners.find((entry) => entry.event === event);
  assert.ok(found !== undefined, `listener for ${event} is registered`);
  return found.listener;
}

function exec(callId = "c1", tool = "bash") {
  return Object.freeze({ callId, name: tool, arguments: {}, agent: {}, signal: new AbortController().signal });
}

/** Drive one complete tool call through every listener; returns what each layer returned. */
async function runCall(listeners, { callId = "c1", tool = "bash", withApproval = true } = {}) {
  const seen = {};
  const session = Object.freeze({});
  await listenerFor(listeners, "session/event")(
    session, Object.freeze({ type: "tool/call", data: Object.freeze({ callId, name: tool }) }),
  );
  const allow = Object.freeze({ kind: "allow" });
  seen.pre = await listenerFor(listeners, "tools/pre-execute")(exec(callId, tool), async () => allow);
  if (withApproval) {
    const req = Object.freeze({ callId, toolName: tool, reason: "test" });
    seen.approval = await listenerFor(listeners, "approval/request")(req, async () => "allowed-once");
  }
  const result = Object.freeze({ content: Object.freeze([]), isError: false });
  seen.execute = await listenerFor(listeners, "tools/execute")(exec(callId, tool), async () => result);
  const accept = Object.freeze({ kind: "accept" });
  seen.post = await listenerFor(listeners, "tools/post-execute")(exec(callId, tool), { content: [] }, async () => accept);
  seen.resultEvent = await listenerFor(listeners, "tools/result")(exec(callId, tool), result);
  await listenerFor(listeners, "session/event")(
    session, Object.freeze({ type: "tool/result", data: Object.freeze({ message: Object.freeze({ toolCallId: callId }) }) }),
  );
  return seen;
}

function readLines(home) {
  const file = path.join(home, ".local", "share", "deepseek-harness", "tool-timing.jsonl");
  if (!existsSync(file)) return [];
  return readFileSync(file, "utf8").trim().split("\n").map((line) => JSON.parse(line));
}

const EXPECTED_POINTS = [
  "tool/call", "pre-execute-in", "pre-execute-out", "approval-in", "approval-out",
  "execute-in", "execute-out", "post-execute-in", "post-execute-out", "result", "tool/result",
];

test("exports the plugin name and no injections", () => {
  assert.equal(name, "tool-timing");
  assert.deepEqual(inject, []);
});

test("disabled (DSH_TOOL_TIMING unset) registers nothing and writes nothing", (t) => {
  const home = withTempHome(t);
  withFlag(t, undefined);
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  assert.equal(listeners.length, 0);
  assert.equal(existsSync(path.join(home, ".local")), false);
});

test("disabled (DSH_TOOL_TIMING=0 or any value but 1) registers nothing", (t) => {
  withTempHome(t);
  for (const value of ["0", "true", ""]) {
    withFlag(t, value);
    const { ctx, listeners } = fakeContext();
    apply(ctx);
    assert.equal(listeners.length, 0, `value ${JSON.stringify(value)} registers nothing`);
    listeners.length = 0;
  }
});

test("enabled (DSH_TOOL_TIMING=1) registers one listener per observed hook", (t) => {
  withTempHome(t);
  withFlag(t, "1");
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  assert.deepEqual(listeners.map((entry) => entry.event), EVENTS);
});

test("waterfall listeners never alter the payload: same objects, next called once", async (t) => {
  withTempHome(t);
  withFlag(t, "1");
  const { listeners: all } = fakeContext();
  apply({ on: (event, listener) => all.push({ event, listener }) });

  let calls = 0;
  const allow = Object.freeze({ kind: "allow" });
  const pre = await listenerFor(all, "tools/pre-execute")(exec(), async () => { calls++; return allow; });
  assert.equal(pre, allow, "pre-execute returns the downstream decision unchanged");
  assert.equal(calls, 1);

  calls = 0;
  const result = Object.freeze({ content: Object.freeze([]), isError: false });
  const executed = await listenerFor(all, "tools/execute")(exec(), async () => { calls++; return result; });
  assert.equal(executed, result, "execute returns the downstream result unchanged");
  assert.equal(calls, 1);

  calls = 0;
  const accept = Object.freeze({ kind: "accept" });
  const post = await listenerFor(all, "tools/post-execute")(exec(), { content: [] }, async () => { calls++; return accept; });
  assert.equal(post, accept, "post-execute returns the downstream decision unchanged");
  assert.equal(calls, 1);

  calls = 0;
  const outcome = await listenerFor(all, "approval/request")(
    Object.freeze({ callId: "c1", toolName: "bash" }), async () => { calls++; return "allowed-once"; },
  );
  assert.equal(outcome, "allowed-once", "approval returns the downstream outcome unchanged");
  assert.equal(calls, 1);
});

test("emit listeners return nothing and never mutate their arguments", async (t) => {
  withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });

  const result = Object.freeze({ content: Object.freeze([]), isError: false });
  assert.equal(await listenerFor(listeners, "tools/result")(exec(), result), undefined);

  const event = Object.freeze({ type: "user/message", data: Object.freeze({ text: "unrelated" }) });
  assert.equal(await listenerFor(listeners, "session/event")({}, event), undefined);
  assert.deepEqual(event, { type: "user/message", data: { text: "unrelated" } });
});

test("one complete call writes one line per point, in order, in a single append", async (t) => {
  const home = withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });

  // No file until the call's last point arrives: every earlier point is buffered.
  // The "warm" call never reaches its last point, so its points never reach disk.
  const warm = () => exec("warm");
  await listenerFor(listeners, "session/event")({}, { type: "tool/call", data: { callId: "warm", name: "bash" } });
  await listenerFor(listeners, "tools/pre-execute")(warm(), async () => ({ kind: "allow" }));
  await listenerFor(listeners, "tools/execute")(warm(), async () => ({ content: [], isError: false }));
  await listenerFor(listeners, "tools/post-execute")(warm(), { content: [] }, async () => ({ kind: "accept" }));
  listenerFor(listeners, "tools/result")(warm(), { content: [], isError: false });
  assert.equal(existsSync(path.join(home, ".local", "share", "deepseek-harness", "tool-timing.jsonl")), false,
    "no write before the call's last point");

  const seen = await runCall(listeners, { callId: "c1" });
  assert.equal(seen.pre.kind, "allow");
  assert.equal(seen.approval, "allowed-once");
  assert.equal(seen.execute.isError, false);
  assert.equal(seen.post.kind, "accept");

  const lines = readLines(home);
  assert.deepEqual(lines.map((line) => line.point), EXPECTED_POINTS);
  assert.ok(!lines.some((line) => line.callId === "warm"), "the call without a last point stays buffered");
  for (const line of lines) {
    assert.equal(line.callId, "c1");
    assert.equal(line.tool, "bash");
    assert.equal(typeof line.t, "number");
    assert.equal(line.t, Math.round(line.t * 1000) / 1000, "t keeps 3-decimal ms precision");
  }
  for (let i = 1; i < lines.length; i++) {
    assert.ok(lines[i].t >= lines[i - 1].t, "points are non-decreasing in time");
  }
});

test("a call without approval logs 9 points", async (t) => {
  const home = withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });
  await runCall(listeners, { callId: "c1", withApproval: false });
  const lines = readLines(home);
  assert.deepEqual(lines.map((line) => line.point), EXPECTED_POINTS.filter((p) => !p.startsWith("approval")));
});

test("an approval request without callId is not logged and does not break the call", async (t) => {
  const home = withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });
  await listenerFor(listeners, "approval/request")(
    Object.freeze({ toolName: "bash", reason: "no callId" }), async () => "allowed-once",
  );
  await runCall(listeners, { callId: "c1" });
  const lines = readLines(home);
  assert.deepEqual(lines.map((line) => line.point), EXPECTED_POINTS);
});

test("interleaved calls flush independently, grouped by callId", async (t) => {
  const home = withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });

  // Start both calls; interleave their points.
  await listenerFor(listeners, "session/event")({}, { type: "tool/call", data: { callId: "A", name: "bash" } });
  await listenerFor(listeners, "session/event")({}, { type: "tool/call", data: { callId: "B", name: "read" } });
  await listenerFor(listeners, "tools/pre-execute")({ callId: "A", name: "bash" }, async () => ({ kind: "allow" }));
  await listenerFor(listeners, "tools/pre-execute")({ callId: "B", name: "read" }, async () => ({ kind: "allow" }));
  // A finishes first.
  await listenerFor(listeners, "session/event")({}, { type: "tool/result", data: { message: { toolCallId: "A" } } });
  let lines = readLines(home);
  assert.ok(lines.every((line) => line.callId === "A"), "A flushed alone on its last point");
  assert.ok(lines.length > 0);
  // Then B.
  await listenerFor(listeners, "session/event")({}, { type: "tool/result", data: { message: { toolCallId: "B" } } });
  lines = readLines(home);
  assert.deepEqual([...new Set(lines.map((line) => line.callId))].sort(), ["A", "B"]);
  assert.equal(lines.filter((line) => line.callId === "A").length, 4);
  assert.equal(lines.filter((line) => line.callId === "B").length, 4);
});

test("unrelated session events never reach the file", async (t) => {
  const home = withTempHome(t);
  withFlag(t, "1");
  const { listeners } = fakeContext();
  apply({ on: (event, listener) => listeners.push({ event, listener }) });
  const sessionEvent = listenerFor(listeners, "session/event");
  await sessionEvent({}, { type: "user/message", data: { text: "hi" } });
  await sessionEvent({}, { type: "assistant/message", data: { message: {} } });
  await sessionEvent({}, { type: "tool/result", data: {} });
  assert.equal(existsSync(path.join(home, ".local")), false);
});
// 2026-12-17 regression: the post-execute listener was registered as (exec, next), so in
// the app `next` was the tool result object and every tool call failed with
// "next is not a function". Each listener's arity must match the harness signature
// (packages/core/tools/src/events.ts:18,29,41,49; user-approval index.ts:309;
// session index.ts:75): the delegate `next` is the LAST parameter of a waterfall.
test("listener arity matches the harness event signatures", (t) => {
  withTempHome(t);
  withFlag(t, "1");
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const expected = {
    "session/event": 2,        // (session, event)
    "tools/pre-execute": 2,    // (exec, next)
    "approval/request": 2,     // (req, next)
    "tools/execute": 2,        // (exec, next)
    "tools/post-execute": 3,   // (exec, result, next)
    "tools/result": 1,         // (exec, result) — the plugin only reads exec
  };
  for (const [event, arity] of Object.entries(expected)) {
    assert.equal(listenerFor(listeners, event).length, arity, `${event} listener takes ${arity} parameters`);
  }
});

test("post-execute calls the real next (third argument), not the result", async (t) => {
  withTempHome(t);
  withFlag(t, "1");
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const result = Object.freeze({ content: [{ type: "text", text: "ok" }] });
  let called = 0;
  const decision = { kind: "accept" };
  const out = await listenerFor(listeners, "tools/post-execute")(exec("c9"), result, async () => { called++; return decision; });
  assert.equal(called, 1);
  assert.equal(out, decision);
});
