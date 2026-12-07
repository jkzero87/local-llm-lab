/**
 * dsh-tablero core: pure, testable turn reporter.
 *
 * createReporter({post, now, repoOf}) returns { onSessionEvent(session, event) }.
 * onSessionEvent maps session/event payloads onto tablero events and POSTs them
 * via `post`. It never throws: any failure is swallowed. Other event types are ignored.
 *
 * Real session logs show user/message is committed AFTER turn/start for the
 * same turn, so the start event is NOT emitted at turn/start: it is held
 * pending and emitted when the turn's user/message arrives (with prompt_chars
 * and the plan fields) or, if the turn has no user/message, at the first
 * assistant/message or tool/call of that turn (without those fields). The
 * turn/start timestamp (event.time, epoch ms) is used as the start ts when
 * present.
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
  /** Per session.id: { seq, toolCalls, promptChars, promptText, step, stepsTotal, pendingStart } */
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
        // Start event held for the current turn: { turn, time } | null.
        pendingStart: null,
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

  /** Emit the held start event of a turn. `pending` ({ turn, time }) was
   * captured at turn/start; when it carries an epoch-ms `time`, that is used
   * as the event ts so the start keeps the turn's own start time, otherwise
   * the clock is used. */
  const emitPendingStart = (session, pending, fields) => {
    const state = stateOf(session.id);
    state.seq += 1;
    const ts = typeof pending?.time === "number"
      ? new Date(pending.time).toISOString()
      : new Date(clock()).toISOString();
    const event = {
      v: 1,
      ts,
      source: "dsh",
      task_id: `${String(session.id).slice(-8)}-${pending?.turn}`,
      seq: state.seq,
      ...fields,
    };
    deliver(event);
  };

  /** Flush the pending start of the current turn, if any. With `withPrompt`,
   * prompt_chars and the plan fields parsed from the prompt are included;
   * without them the start carries only kind/repo/read_only (turn had no
   * user/message). */
  const flushPendingStart = (session, withPrompt) => {
    const state = stateOf(session.id);
    if (state.pendingStart === null) return;
    const pending = state.pendingStart;
    state.pendingStart = null;
    const fields = { kind: "start", repo: safeRepoOf(session), read_only: false };
    if (withPrompt) {
      if (state.promptChars !== null) fields.prompt_chars = state.promptChars;
      Object.assign(fields, parsePromptPlan(state.promptText));
    }
    emitPendingStart(session, pending, fields);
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
          // The user's prompt just arrived: if this turn's start event is
          // still pending (turn/start fired before user/message), emit it now
          // with the prompt fields. Later same-turn messages find nothing
          // pending, so no duplicate start is emitted.
          flushPendingStart(session, true);
        }
        // Other-source user messages (biblioteca-cue et al.) are not the
        // user's own prompt: ignored.
        return;
      }
      if (event.type === TURN_START) {
        const state = stateOf(session.id);
        state.toolCalls = 0;
        // Do NOT emit here: user/message is committed after turn/start, so
        // the prompt is not known yet. Hold the start pending for this turn;
        // it is emitted at the turn's user/message, or at the first
        // assistant/message / tool/call if the turn has no user/message.
        state.pendingStart = { turn: data?.turn, time: event?.time };
        return;
      }
      if (event.type === ASSISTANT_MESSAGE) {
        // Turn had no user/message: flush the held start first (without
        // prompt or plan fields), then track steps.
        const state = stateOf(session.id);
        flushPendingStart(session, false);
        // Track the highest "STEP k/N" seen in assistant text; never decrease.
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
        // Turn had no user/message: flush the held start before this progress.
        flushPendingStart(session, false);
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
        // A turn that ended without user/message, assistant/message or
        // tool/call never emits a start: drop the pending one so it cannot
        // leak into a later turn.
        state.pendingStart = null;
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
