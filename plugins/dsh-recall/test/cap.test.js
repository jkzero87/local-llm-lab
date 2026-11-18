import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { capSession, CAP_HEAD_CHARS, CAP_TAIL_CHARS, CAP_THRESHOLD_CHARS } from "../lib/cap.js";

/** Minimal in-memory session: an append-only log plus a surface that honours replace ops. */
function fakeSession() {
  const events = [];
  const surface = { nodes: [] };
  return {
    events,
    surface,
    snapshotEvents: () => events.slice(),
    eventAt: (seq) => events[seq],
    append(type, data, opts) {
      const seq = events.length;
      const event = { type, seq, time: seq, data, ...(opts ?? {}) };
      events.push(event);
      const op = opts?.surfaceOp;
      if (op === "append") surface.nodes.push(seq);
      else if (op?.op === "replace") {
        const i = surface.nodes.indexOf(op.startSeq);
        assert.notEqual(i, -1, `replace target ${op.startSeq} must be on the surface`);
        surface.nodes.splice(i, op.endSeq - op.startSeq + 1, seq);
      }
      return event;
    },
  };
}

const meter = { estimateMessage: (m) => Math.ceil(JSON.stringify(m).length / 4) };

function callAndResult(session, name, text) {
  const callId = `call-${session.events.length}`;
  session.append("tool/call", { callId, name, arguments: "{}" });
  const call = session.events.length - 1;
  const result = session.append(
    "tool/result",
    { message: { role: "tool", toolCallId: callId, content: [{ type: "text", text }], isError: false } },
    { surfaceOp: "append", sourceEventSeqs: [call] },
  );
  return result.seq;
}

const textOf = (event) => event.data.message.content.map((b) => b.text).join("");
const surfaceTexts = (s) => s.surface.nodes.map((seq) => s.eventAt(seq)).filter((e) => e.type === "tool/result").map(textOf);
const prunes = (s) => s.events.filter((e) => e.type === "compaction/prune");
const big = (n, tag) => Array.from({ length: n }, (_, i) => String.fromCharCode(97 + ((i + tag) % 26))).join("");

test("a recall result over the threshold is never pruned, with no exemption configured", () => {
  const s = fakeSession();
  const seq = callAndResult(s, "recall", big(23295, 0));
  capSession(meter, s, new Set());
  assert.equal(prunes(s).length, 0);
  assert.deepEqual(s.surface.nodes.slice(-1), [seq]);
  assert.equal(surfaceTexts(s)[0].length, 23295);
});

test("a recall result stays uncapped even when the configured list omits it", () => {
  const s = fakeSession();
  callAndResult(s, "recall", big(CAP_THRESHOLD_CHARS + 1, 1));
  capSession(meter, s, new Set(["web_fetch"]));
  assert.equal(prunes(s).length, 0);
});

for (const tool of ["bash", "job_output"]) {
  test(`a ${tool} result over the threshold gets head ${CAP_HEAD_CHARS} + tail ${CAP_TAIL_CHARS} and a marker at its own seq`, () => {
    const s = fakeSession();
    const original = big(23224, 3);
    const seq = callAndResult(s, tool, original);
    capSession(meter, s, new Set(["web_fetch"]));
    assert.equal(prunes(s).length, 1);
    assert.deepEqual(prunes(s)[0].data.shadowedSeqs, [seq]);
    const shown = surfaceTexts(s)[0];
    const marker = `\n\n[... ${23224 - CAP_HEAD_CHARS - CAP_TAIL_CHARS} characters removed. call recall with startSeq=${seq} endSeq=${seq} for the full original ...]\n\n`;
    assert.equal(shown, original.slice(0, CAP_HEAD_CHARS) + marker + original.slice(23224 - CAP_TAIL_CHARS));
    const replacement = s.eventAt(s.surface.nodes.at(-1));
    assert.deepEqual(replacement.sourceEventSeqs, [seq]);
    assert.deepEqual(replacement.surfaceOp, { op: "replace", startSeq: seq, endSeq: seq });
  });
}

test("capping an oversized replacement points the marker at the original result, not the replacement", () => {
  const s = fakeSession();
  const first = callAndResult(s, "bash", big(9000, 5));
  const callId = s.eventAt(first).data.message.toolCallId;
  // Another producer replaced the result with a still-oversized copy.
  const second = s.append(
    "tool/result",
    { message: { role: "tool", toolCallId: callId, content: [{ type: "text", text: big(12000, 7) }], isError: false } },
    { surfaceOp: { op: "replace", startSeq: first, endSeq: first }, sourceEventSeqs: [first] },
  ).seq;
  capSession(meter, s, new Set());
  assert.deepEqual(prunes(s)[0].data.shadowedSeqs, [second]);
  assert.match(surfaceTexts(s)[0], new RegExp(`call recall with startSeq=${first} endSeq=${first} for`));
});

test("configured exemptions and small results are left alone; a second pass changes nothing", () => {
  const s = fakeSession();
  callAndResult(s, "web_fetch", big(20000, 9));
  callAndResult(s, "bash", big(CAP_THRESHOLD_CHARS, 2));
  callAndResult(s, "bash", big(10000, 4));
  capSession(meter, s, new Set(["web_fetch"]));
  assert.equal(prunes(s).length, 1);
  const after = s.events.length;
  capSession(meter, s, new Set(["web_fetch"]));
  assert.equal(s.events.length, after);
});

test("the old loop no longer happens: recalling a capped result surfaces the full text", () => {
  const s = fakeSession();
  const original = big(23224, 11);
  const seq = callAndResult(s, "job_output", original);
  capSession(meter, s, new Set(["web_fetch"]));
  // The model follows the marker; recall returns the original event's full text.
  const marker = surfaceTexts(s)[0].match(/startSeq=(\d+) endSeq=(\d+)/);
  assert.equal(Number(marker[1]), seq);
  const recalled = `recall: 1 recalled, 0 missing, 0 empty, truncated=false (seq ${seq}..${seq})\n${textOf(s.eventAt(seq))}`;
  callAndResult(s, "recall", recalled);
  capSession(meter, s, new Set(["web_fetch"]));
  assert.equal(prunes(s).length, 1);
  assert.equal(surfaceTexts(s).at(-1), recalled);
  assert.ok(surfaceTexts(s).at(-1).includes(original));
});

test("index.js wires the pre-step cap with the context token meter and the configured exemptions", async () => {
  const stubs = {
    "@deepseek-ai/dsh-tools": "export const defineTool = (t) => t;",
    "@deepseek-ai/dsh-session": "export const SessionSeq = (n) => n;",
  };
  const hooks = registerHooks({
    resolve(specifier, context, next) {
      if (specifier in stubs) return { url: `data:text/javascript,${encodeURIComponent(stubs[specifier])}`, shortCircuit: true };
      return next(specifier, context);
    },
  });
  try {
    const plugin = await import("../lib/index.js");
    let preStep;
    const registered = [];
    const ctx = {
      tokenMeter: meter,
      tools: { register: (tool) => { registered.push(tool.name); return () => {}; } },
      effect: (fn) => fn(),
      on: (name, fn) => { if (name === "agent/pre-step") preStep = fn; },
      logger: { warn: (m) => assert.fail(`unexpected warning: ${m}`) },
    };
    plugin.apply(ctx, { capExemptTools: ["web_fetch"] });
    assert.deepEqual(registered, ["recall", "recall_index"]);
    const s = fakeSession();
    callAndResult(s, "recall", big(20000, 13));
    callAndResult(s, "web_fetch", big(20000, 15));
    callAndResult(s, "bash", big(20000, 17));
    let nextCalled = false;
    await preStep({ agent: { session: s }, signal: { aborted: false } }, async () => { nextCalled = true; });
    assert.ok(nextCalled);
    assert.equal(prunes(s).length, 1);
    assert.equal(s.eventAt(prunes(s)[0].data.shadowedSeqs[0]).data.message.toolCallId, s.events[4].data.callId);
  } finally {
    hooks.deregister();
  }
});
