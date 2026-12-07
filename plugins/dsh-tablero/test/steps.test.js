import { test } from "node:test";
import assert from "node:assert/strict";
import { createReporter } from "../lib/core.js";

const SESSION = { id: "sess-0000abcdef12345678" };

function fakeNow() {
  let t = 1_767_225_600_000; // 2026-01-01T00:00:00.000Z
  return () => (t += 1_000);
}

function setup() {
  const events = [];
  const reporter = createReporter({
    post: (e) => events.push(e),
    now: fakeNow(),
    repoOf: () => "repo",
  });
  return { events, reporter };
}

function session() {
  return { id: SESSION.id };
}

// The 2026-12-07 dsh-tablero task prompt: "Budget: N min" line plus step
// lines carrying "[~N min]" markers (new prompt format). Backslashes are
// doubled because this is a template literal.
const PROMPT = `Today is Monday, December 7, 2026.
Budget: 5 min
Task: make the dsh-tablero plugin send step progress and the task budget to the tablero, in the repo only. Do NOT install the plugin, do not restart the app, do not touch ~/.local/share/deepseek-harness or ~/.dsh. Modify only files under ~/local-llm-lab/plugins/dsh-tablero/ (source + tests + built lib if the repo keeps it built). No cleanup. No push.

Context: tablero store accepts these event fields (tablero/store.py:119-136): steps_total, step (kept as max), budget_s; unknown fields are ignored by the tasks row but kept verbatim in the events table. manos already parses steps with these regexes (manos/tablero_emit.py:16-17):
  prompt total: STEP\\s+(?:\\d+|k)\\s*/\\s*(\\d+)|STEPS\\s*\\(\\s*(\\d+)\\s*\\)   (IGNORECASE)
  progress:     STEP\\s+(\\d+)\\s*/\\s*(\\d+)
New prompt format (this prompt uses it): a line "Budget: N min", and step lines that end with "[~N min]".

Steps:
1. CHECKPOINT [~1 min]. Locate the plugin's event emitter (grep -rn "kind\\|start\\|progress" ~/local-llm-lab/plugins/dsh-tablero --include=*.js --include=*.ts | grep -v "lib/client.js\\|\\.map" | head -40) and read the hook handlers around the start/progress/end emits. Report, with file:line: (a) does the start handler have the user prompt TEXT (not only its length)? (b) does any handler receive the ASSISTANT's message text (or a transcript/session it can read)? If (b) is no, STOP after step 1 and report what data each hook receives.
2. Start event [~1 min]: from the prompt text add steps_total (same rule as manos: max N found), budget_s (from "Budget: N min" -> N*60; absent -> omit), and step_budgets_s (list of the "[~N min]" values in order, *60; absent -> omit).
3. Progress [~1.5 min]: when assistant text contains "STEP k/N", send step=k and steps_total=N with the next progress event (highest k seen so far; never decrease).
4. Tests [~1 min]: add tests in the plugin's existing test folder for 2 and 3 using this prompt's own text as the fixture (expect steps_total=6, budget_s=300, step_budgets_s=[60,60,90,60,30,30]), plus one prompt with no budget and no steps. Run the plugin's test command; paste the summary.
5. Commit [~0.5 min]: git add <exact changed files> && git commit -m "dsh-tablero: send steps_total, step, budget_s, step_budgets_s" && git show --stat HEAD (must list only dsh-tablero files).
6. Report [~0.5 min]: answers to 1a/1b with file:line, the diff summary, test summary, commit stat.

Done when: step 4 tests pass (or step 1 stopped with 1a/1b answered), and step 5 shows only dsh-tablero files. Report in English.`;

function userMessage(reporter, s, text) {
  reporter.onSessionEvent(s, {
    type: "user/message",
    data: { id: "m1", role: "user", content: [{ type: "text", text }], source: { kind: "user" } },
  });
}

function assistantMessage(reporter, s, text, turn = 1) {
  reporter.onSessionEvent(s, {
    type: "assistant/message",
    data: {
      turn,
      step: 0,
      message: { id: "a1", role: "assistant", content: [{ type: "text", text }] },
    },
  });
}

test("start event carries steps_total, budget_s and step_budgets_s parsed from the prompt", () => {
  const { events, reporter } = setup();
  const s = session();
  // Real order (session logs, 2026-12-07): turn/start fires before user/message.
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  userMessage(reporter, s, PROMPT);

  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "start");
  assert.equal(events[0].steps_total, 6);
  assert.equal(events[0].budget_s, 300);
  assert.deepEqual(events[0].step_budgets_s, [60, 60, 90, 60, 30, 30]);
  // pre-existing field still there
  assert.equal(events[0].prompt_chars, PROMPT.length);
});

test("steps_total uses the manos max-N rule when the prompt has STEP k/N", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  userMessage(reporter, s, "Do it.\nSTEP 3/8 done\nSTEPS(4)");

  assert.equal(events[0].steps_total, 8);
  assert.ok(!("budget_s" in events[0]));
  assert.ok(!("step_budgets_s" in events[0]));
});

test("prompt with no budget and no steps adds none of the new fields", () => {
  const { events, reporter } = setup();
  const s = session();
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  userMessage(reporter, s, "Please summarize the README.");

  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "start");
  assert.equal(events[0].prompt_chars, "Please summarize the README.".length);
  assert.ok(!("steps_total" in events[0]));
  assert.ok(!("budget_s" in events[0]));
  assert.ok(!("step_budgets_s" in events[0]));
});

test("progress carries step and steps_total from assistant STEP k/N, never decreasing", () => {
  const { events, reporter } = setup();
  const s = session();
  // Real order (session logs, 2026-12-07): turn/start fires before user/message.
  reporter.onSessionEvent(s, { type: "turn/start", data: { turn: 1 } });
  userMessage(reporter, s, PROMPT);

  // No assistant STEP yet: progress has no step fields.
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, callId: "c1", name: "grep" } });
  assert.equal(events[1].kind, "progress");
  assert.ok(!("step" in events[1]));
  assert.ok(!("steps_total" in events[1]));

  // Assistant announces STEP 2/6 -> next progress carries step=2, steps_total=6.
  assistantMessage(reporter, s, "Starting.\nSTEP 2/6: implementing the parser.");
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, callId: "c2", name: "edit" } });
  assert.equal(events[2].kind, "progress");
  assert.equal(events[2].step, 2);
  assert.equal(events[2].steps_total, 6);

  // A lower STEP never decreases the reported step.
  assistantMessage(reporter, s, "STEP 1/6 was done earlier.");
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, callId: "c3", name: "read" } });
  assert.equal(events[3].step, 2);
  assert.equal(events[3].steps_total, 6);

  // A higher STEP updates both.
  assistantMessage(reporter, s, "STEP 4/6: running the tests.");
  reporter.onSessionEvent(s, { type: "tool/call", data: { turn: 1, callId: "c4", name: "run" } });
  assert.equal(events[4].step, 4);
  assert.equal(events[4].steps_total, 6);
});
