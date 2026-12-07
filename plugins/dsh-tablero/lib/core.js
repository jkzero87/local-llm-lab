/**
 * dsh-tablero core: pure, testable turn reporter.
 *
 * createReporter({post, now, repoOf}) returns { onSessionEvent(session, event) }.
 * onSessionEvent maps session/event payloads onto tablero events and POSTs them
 * via `post`. It never throws: any failure is swallowed. Other event types are ignored.
 */

const TURN_START = "turn/start";
const TOOL_CALL = "tool/call";
const TURN_END = "turn/end";
const USER_MESSAGE = "user/message";
const ASSISTANT_MESSAGE = "assistant/message";

/** Map a TurnEndReason kind (see packages/core/session/src/types.ts) onto an end status. */
function statusFor(reason) {
  switch (reason?.kind) {
    case "completed": return "done";
    case "aborted":
    case "interrupted":
    case "blocked": return "stopped";
    case "error":
    case "max-tokens": return "failed";
    default: return "done";
  }
}

/** The tool name lives on the tool/call payload as `name`. */
function toolNameOf(data) {
  const name = data?.name;
  return typeof name === "string" ? name : "";
}

/** Total character length of a user message's text blocks. Only text blocks
 * count; anything else (reasoning, images, …) is ignored. */
function textCharsOf(data) {
  const content = Array.isArray(data?.content) ? data.content : [];
  let total = 0;
  for (const block of content) {
    if (block && block.type === "text" && typeof block.text === "string") {
      total += block.text.length;
    }
  }
  return total;
}

/** Joined text of the text blocks of a message (same block shape as user messages). */
function textOf(content) {
  if (!Array.isArray(content)) return "";
  const parts = [];
  for (const block of content) {
    if (block && block.type === "text" && typeof block.text === "string") {
      parts.push(block.text);
    }
  }
  return parts.join("\n");
}

/** "N min" -> seconds (keeps integers whole; rounds fractional results to 2dp). */
function secondsOf(minutes) {
  const s = Number(minutes) * 60;
  return Number.isInteger(s) ? s : Math.round(s * 100) / 100;
}

/**
 * Plan fields parsed from the user prompt text. Only keys that were found are
 * set ("absent -> omit"):
 *  - steps_total: max N of "STEP k/N" / "STEPS(N)" (manos rule, manos/tablero_emit.py).
 *    New prompt format fallback: one step per line carrying a "[~N min]" marker.
 *  - budget_s: from a "Budget: N min" line (N*60).
 *  - step_budgets_s: the "[~N min]" values in order (N*60).
 */
function parsePromptPlan(text) {
  const fields = {};
  if (typeof text !== "string" || text === "") return fields;
  let stepsTotal = null;
  for (const m of text.matchAll(/STEP\s+(?:\d+|k)\s*\/\s*(\d+)|STEPS\s*\(\s*(\d+)\s*\)/gi)) {
    const n = parseInt(m[1] ?? m[2], 10);
    if (stepsTotal === null || n > stepsTotal) stepsTotal = n;
  }
  if (stepsTotal === null) {
    const stepLines = text.split("\n").filter((line) => /\[~\d+(?:\.\d+)?\s*min\]/.test(line));
    if (stepLines.length > 0) stepsTotal = stepLines.length;
  }
  if (stepsTotal !== null) fields.steps_total = stepsTotal;
  const budget = text.match(/budget:\s*(\d+(?:\.\d+)?)\s*min/i);
  if (budget) fields.budget_s = secondsOf(budget[1]);
  const budgets = [...text.matchAll(/\[~(\d+(?:\.\d+)?)\s*min\]/g)].map((m) => secondsOf(m[1]));
  if (budgets.length > 0) fields.step_budgets_s = budgets;
  return fields;
}

export function createReporter({ post, now, repoOf }) {
  if (typeof post !== "function") throw new TypeError("createReporter: post must be a function");
  const clock = typeof now === "function" ? now : () => Date.now();
  const repoOfFn = typeof repoOf === "function" ? repoOf : () => "";
  /** Per session.id: { seq, toolCalls, promptChars, promptText, step, stepsTotal } */
  const sessions = new Map();

  const stateOf = (sessionId) => {
    let state = sessions.get(sessionId);
    if (state === undefined) {
      state = {
        seq: 0,
        toolCalls: 0,
        promptChars: null,
        promptText: null,
        step: null,
        stepsTotal: null,
      };
      sessions.set(sessionId, state);
    }
    return state;
  };

  const safeRepoOf = (session) => {
    try {
      const repo = repoOfFn(session);
      return typeof repo === "string" ? repo : "";
    } catch {
      return "";
    }
  };

  const deliver = (event) => {
    try {
      const result = post(event);
      if (result !== undefined && result !== null && typeof result.then === "function") {
        result.catch(() => {});
      }
    } catch {
      // never propagate
    }
  };

  const emit = (session, data, fields) => {
    const state = stateOf(session.id);
    state.seq += 1;
    const event = {
      v: 1,
      ts: new Date(clock()).toISOString(),
      source: "dsh",
      task_id: `${String(session.id).slice(-8)}-${data?.turn}`,
      seq: state.seq,
      ...fields,
    };
    deliver(event);
  };

  function onSessionEvent(session, event) {
    try {
      if (session === null || typeof session !== "object") return;
      if (event === null || typeof event !== "object") return;
      if (typeof session.id !== "string" || session.id === "") return;
      const data = event.data ?? {};
      if (event.type === USER_MESSAGE) {
        const source = data?.source;
        if (source && source.kind === "user") {
          const state = stateOf(session.id);
          state.promptChars = textCharsOf(data);
          state.promptText = textOf(data?.content);
        }
        // Other-source user messages (biblioteca-cue et al.) are not the
        // user's own prompt: ignored.
        return;
      }
      if (event.type === TURN_START) {
        const state = stateOf(session.id);
        state.toolCalls = 0;
        const fields = { kind: "start", repo: safeRepoOf(session), read_only: false };
        if (state.promptChars !== null) fields.prompt_chars = state.promptChars;
        Object.assign(fields, parsePromptPlan(state.promptText));
        emit(session, data, fields);
        return;
      }
      if (event.type === ASSISTANT_MESSAGE) {
        // Track the highest "STEP k/N" seen in assistant text; never decrease.
        const state = stateOf(session.id);
        const text = textOf(data?.message?.content);
        for (const m of text.matchAll(/STEP\s+(\d+)\s*\/\s*(\d+)/g)) {
          const k = parseInt(m[1], 10);
          if (k > (state.step ?? 0)) {
            state.step = k;
            state.stepsTotal = parseInt(m[2], 10);
          }
        }
        return;
      }
      if (event.type === TOOL_CALL) {
        const state = stateOf(session.id);
        state.toolCalls += 1;
        const fields = { kind: "progress", tool_calls: state.toolCalls, last_tool: toolNameOf(data) };
        if (state.step !== null) {
          fields.step = state.step;
          if (state.stepsTotal !== null) fields.steps_total = state.stepsTotal;
        }
        emit(session, data, fields);
        return;
      }
      if (event.type === TURN_END) {
        const state = stateOf(session.id);
        emit(session, data, { kind: "end", status: statusFor(data.reason), tool_calls: state.toolCalls });
        return;
      }
      // Other event types: ignored.
    } catch {
      // never throw
    }
  }

  return { onSessionEvent };
}
