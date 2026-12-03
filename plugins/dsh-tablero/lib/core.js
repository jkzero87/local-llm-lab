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

export function createReporter({ post, now, repoOf }) {
  if (typeof post !== "function") throw new TypeError("createReporter: post must be a function");
  const clock = typeof now === "function" ? now : () => Date.now();
  const repoOfFn = typeof repoOf === "function" ? repoOf : () => "";
  /** Per session.id: { seq, toolCalls } */
  const sessions = new Map();

  const stateOf = (sessionId) => {
    let state = sessions.get(sessionId);
    if (state === undefined) {
      state = { seq: 0, toolCalls: 0 };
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
      if (event.type === TURN_START) {
        stateOf(session.id).toolCalls = 0;
        emit(session, data, { kind: "start", repo: safeRepoOf(session), read_only: false });
        return;
      }
      if (event.type === TOOL_CALL) {
        const state = stateOf(session.id);
        state.toolCalls += 1;
        emit(session, data, { kind: "progress", tool_calls: state.toolCalls, last_tool: toolNameOf(data) });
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
