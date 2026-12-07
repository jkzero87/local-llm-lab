import { test } from "node:test";
import assert from "node:assert/strict";
import { createReporter } from "../lib/core.js";

const SESSION = { id: "sess-0000abcdef12345678" };
// last 8 chars: "12345678"
const TASK_BASE = "12345678";

function fakeNow() {
  let t = 1_767_225_600_000; // 2026-01-01T00:00:00.000Z
  return () => (t += 1_000);
}

function setup({ post } = {}) {
  const events = [];
  const reporter = createReporter({
    post: post ?? ((e) => events.push(e)),
    now: fakeNow(),
    repoOf: () => "dsh-tablero-repo",
  });
  return { events, reporter };
}

function session() {
  return { id: SESSION.id };
}

test("start -> 2 tool calls -> end posts start/progress/progress/end with seq 1..4", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c2", name: "run_command", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "completed" } } });

  assert.deepEqual(events.map((e) => e.kind), ["start", "progress", "progress", "end"]);
  assert.deepEqual(events.map((e) => e.seq), [1, 2, 3, 4]);
  assert.deepEqual(events.map((e) => e.task_id), [`${TASK_BASE}-1`, `${TASK_BASE}-1`, `${TASK_BASE}-1`, `${TASK_BASE}-1`]);
  assert.equal(events[0].repo, "dsh-tablero-repo");
  assert.equal(events[0].read_only, false);
  assert.equal(events[1].tool_calls, 1);
  assert.equal(events[1].last_tool, "read_file");
  assert.equal(events[2].tool_calls, 2);
  assert.equal(events[2].last_tool, "run_command");
  assert.equal(events[3].status, "done");
  assert.equal(events[3].tool_calls, 2);
  for (const e of events) {
    assert.equal(e.v, 1);
    assert.equal(e.source, "dsh");
    assert.match(e.ts, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
  }
});

test("second turn resets tool_calls", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "completed" } } });
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 2 } });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 2, step: 0, callId: "c2", name: "grep", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 2, reason: { kind: "completed" } } });

  assert.deepEqual(events.map((e) => e.kind), ["start", "progress", "end", "start", "progress", "end"]);
  assert.equal(events[1].tool_calls, 1);
  assert.equal(events[2].tool_calls, 1);
  assert.equal(events[4].tool_calls, 1);
  assert.equal(events[4].last_tool, "grep");
  assert.equal(events[5].tool_calls, 1);
  assert.equal(events[5].task_id, `${TASK_BASE}-2`);
  assert.deepEqual(events.map((e) => e.seq), [1, 2, 3, 4, 5, 6]);
});

test("aborted turn ends as stopped", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "aborted", reason: { kind: "cancel" } } } });

  assert.equal(events[2].kind, "end");
  assert.equal(events[2].status, "stopped");
  assert.equal(events[2].tool_calls, 1);
});

test("interrupted turn ends as stopped, error turn ends as failed, unknown ends as done", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "interrupted" } } });
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 2 } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 2, reason: { kind: "error", error: { message: "boom", code: "UNKNOWN" } } } });
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 3 } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 3, reason: { kind: "nonsense" } } });

  // Turns with no user/message, assistant/message or tool/call emit no start.
  assert.deepEqual(events.map((e) => e.kind), ["end", "end", "end"]);
  assert.equal(events[0].status, "stopped");
  assert.equal(events[1].status, "failed");
  assert.equal(events[2].status, "done");
});

test("blocked turn ends as stopped, max-tokens turn ends as failed", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "blocked" } } });
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 2 } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 2, reason: { kind: "max-tokens" } } });

  // Empty turns emit no start (see the test above).
  assert.equal(events[0].status, "stopped");
  assert.equal(events[1].status, "failed");
});

test("unrelated event types post nothing", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "assistant/message", data: { turn: 1, content: "hello" } });
  reporter.onSessionEvent(s, { type: "step/end", data: { turn: 1, step: 0 } });
  reporter.onSessionEvent(s, { type: "session/start", data: {} });

  assert.deepEqual(events, []);
});

test("a throwing post does not propagate", () => {
  const reporter = createReporter({
    post: () => { throw new Error("boom"); },
    now: () => 1_767_225_600_000,
    repoOf: () => "repo",
  });
  const s = session();
  assert.doesNotThrow(() => {
    reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
    reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });
    reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "completed" } } });
  });
});

test("malformed payloads are ignored and never throw", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: undefined });
  reporter.onSessionEvent(s, { type: "tool/call", data: undefined });
  reporter.onSessionEvent(s, { type: "turn/end", data: undefined });
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 }, extra: 1 });
  reporter.onSessionEvent(null, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, null);
  assert.ok(events.length >= 1);
});

// Real order (verified on session.v4 logs, 2026-12-07): turn/start fires
// BEFORE the turn's user/message, so the start event is held pending at
// turn/start and emitted when the user prompt arrives.

const PLAN_TEXT = "Task: fix the dsh-tablero plugin so the START event carries the prompt data.\nBudget: 5 min\n1. Verify the order [~1 min]\n2. Fix [~1.5 min]\n3. Tests [~2 min]\n4. Commit [~0.5 min]";

test("real order: turn/start then user/message -> one start with prompt_chars and plan fields", () => {
  const { events, reporter } = setup();
  const s = session();
  const T0 = 1_767_225_600_000;
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 }, time: T0 });
  // turn/start alone must not emit anything.
  assert.equal(events.length, 0);
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m1", role: "user", content: [{ type: "text", text: PLAN_TEXT }], source: { kind: "user" } },
    time: T0 + 114,
  });
  assert.equal(events.length, 1);
  const e = events[0];
  assert.equal(e.kind, "start");
  assert.equal(e.task_id, `${TASK_BASE}-1`);
  assert.equal(e.repo, "dsh-tablero-repo");
  assert.equal(e.read_only, false);
  assert.equal(e.prompt_chars, PLAN_TEXT.length);
  assert.equal(e.steps_total, 4);
  assert.equal(e.budget_s, 300);
  assert.deepEqual(e.step_budgets_s, [60, 90, 120, 30]);
  // ts is the turn/start timestamp, not the user/message one.
  assert.equal(e.ts, new Date(T0).toISOString());
});

test("no duplicate starts: later same-turn user/message, tool/call and turn/end do not re-emit", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m1", role: "user", content: [{ type: "text", text: "hola mundo" }], source: { kind: "user" } },
  });
  // A second user-source message in the same turn must not emit another start.
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m2", role: "user", content: [{ type: "text", text: "and more" }], source: { kind: "user" } },
  });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });
  reporter.onSessionEvent(s, { type: "turn/end", data: { turn: 1, reason: { kind: "completed" } } });

  assert.equal(events.filter((e) => e.kind === "start").length, 1);
  assert.deepEqual(events.map((e) => e.kind), ["start", "progress", "end"]);
  assert.equal(events[0].prompt_chars, 10);
});

test("turn without user/message: start is emitted at the first tool/call, without prompt or plan fields", () => {
  const { events, reporter } = setup();
  const s = session();
  const T0 = 1_767_225_600_000;
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 7 }, time: T0 });
  assert.equal(events.length, 0);
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 7, step: 0, callId: "c1", name: "grep", arguments: "{}" }, time: T0 + 50 });

  assert.equal(events.length, 2);
  assert.equal(events[0].kind, "start");
  assert.equal(events[0].task_id, `${TASK_BASE}-7`);
  assert.equal(events[0].ts, new Date(T0).toISOString());
  assert.ok(!("prompt_chars" in events[0]));
  assert.ok(!("steps_total" in events[0]));
  assert.ok(!("budget_s" in events[0]));
  assert.ok(!("step_budgets_s" in events[0]));
  assert.equal(events[1].kind, "progress");
  assert.equal(events[1].tool_calls, 1);
});

test("turn without user/message: assistant/message first also flushes the pending start", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 2 } });
  reporter.onSessionEvent(s, {
    type: "assistant/message",
    data: { turn: 2, step: 0, message: { id: "a1", role: "assistant", content: [{ type: "text", text: "STEP 1/2: working." }] } },
  });

  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "start");
  assert.equal(events[0].task_id, `${TASK_BASE}-2`);
  assert.ok(!("prompt_chars" in events[0]));
  assert.ok(!("steps_total" in events[0]));
});

test("user/message from another source (biblioteca-cue) does not flush the pending start", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m1", role: "user", content: [{ type: "text", text: "hola mundo" }], source: { kind: "biblioteca-cue" } },
  });
  assert.equal(events.length, 0);
  // A later user-source message is what flushes, with its own prompt_chars.
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m2", role: "user", content: [{ type: "text", text: "hola mundo" }], source: { kind: "user" } },
  });
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "start");
  assert.equal(events[0].prompt_chars, 10);
});

test("non-user user/message never leaks prompt_chars into a later fallback start", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m1", role: "user", content: [{ type: "text", text: "hola mundo" }], source: { kind: "biblioteca-cue" } },
  });
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, step: 0, callId: "c1", name: "read_file", arguments: "{}" } });

  assert.equal(events[0].kind, "start");
  assert.ok(!("prompt_chars" in events[0]));
});
