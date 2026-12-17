/**
 * dsh-auto-approve: an `approval/request` answerer that decides routine
 * approvals itself and leaves dangerous ones to the user.
 *
 * The approval seam composes answerers as waterfall listeners on
 * `approval/request` (packages/interaction/user-approval/src/index.ts:294-319,
 * event declaration in src/types.ts:78-92): a listener returns an outcome to
 * claim the request, or calls `next()` to delegate. This plugin registers one
 * such listener. For every ask it resolves the tool call's arguments from the
 * session log — `tool/call` events carry the raw model arguments and are
 * appended before execution (packages/core/tools/src/batch.ts:243-250; the
 * request itself carries no arguments, src/index.ts:126-127) — applies the
 * rule tables in lib/rules.js, logs the decision as one JSON line to
 * ~/.local/share/deepseek-harness/auto-approve.log, and then either claims
 * the ask with `allowed-once` or delegates with `next()` — the normal prompt
 * still appears for every request the plugin does not claim (a deployment
 * with no downstream answerer fails closed to `unavailable`, src/index.ts:310).
 *
 * Fail-safe: any internal failure (session read, argument parse, log write)
 * delegates to `next()` instead of claiming or failing the question closed —
 * a throwing answerer would be normalized to `unavailable` (src/index.ts:316-318).
 * @module dsh-auto-approve
 */

import { appendFile, mkdir } from "node:fs/promises";
import { homedir } from "node:os";
import path from "node:path";
import {
  ALWAYS_USER_TOOLS,
  ALLOW_ONCE_TOOLS,
  DANGEROUS_BASH_RULES,
  USER_ESCALATION_MODE,
  escalationMode,
  judgeBashEscalation,
  isInsideHome,
  isOutsideHome,
  isSensitivePath,
  patchFilePaths,
} from "./rules.js";

const name = "auto-approve";
const inject = [];

/** Rule id logged when a request cannot be judged because arguments are missing or unparseable. */
const DEFER_NO_ARGUMENTS = "defer.arguments-unresolvable";

/** File tools whose decision depends on a target path. */
const PATH_TOOLS = ["write", "edit", "read", "apply_patch"];

/**
 * The pure-JavaScript judge: decide one approval request against the rule
 * tables in lib/rules.js.
 *
 * Reads the tool call's arguments from the request agent's session log when
 * the request carries a `callId`. Never throws for a well-formed request:
 * unreadable sessions and unparseable arguments degrade to "no decision".
 *
 * This is the fallback engine and the default: with `DSH_AUTO_APPROVE_ENGINE`
 * unset or `"js"` it is the whole judge path, byte-for-byte as before. The WASM
 * engine (lib/wasm-judge.js) delegates back to it on any load/runtime error.
 * @param req - the approval request (agent, toolName, callId?, reason?).
 * @returns `{ outcome, rule, target }` — `allowed-once` claims the ask,
 *   `no-decision` delegates it; `target` is the logged path or command.
 */
export async function decideRequestJs(req) {
  const toolName = typeof req.toolName === "string" ? req.toolName : "unknown";
  const args = await resolveArguments(req);
  const paths = targetPathsOf(toolName, args);
  // The logged target: the tool's paths, or its command (bash, run_as_root, …).
  const command = args !== undefined && typeof args.command === "string" ? args.command : undefined;
  const target = paths !== undefined ? paths.join(" + ") : (command ?? "");

  // 1a. Tools that always stay with the user.
  if (ALWAYS_USER_TOOLS.includes(toolName)) {
    return { outcome: "no-decision", rule: "defer.always-user-tool", target };
  }

  // 1b. Dangerous bash commands (any bash ask, escalation or not).
  if (toolName === "bash") {
    if (command === undefined) {
      return { outcome: "no-decision", rule: DEFER_NO_ARGUMENTS, target };
    }
    for (const rule of DANGEROUS_BASH_RULES) {
      if (rule.test(command)) {
        return { outcome: "no-decision", rule: rule.rule, target };
      }
    }
  }

  // 1c. Sensitive paths: under a sensitive $HOME directory or a sensitive basename.
  if (paths !== undefined && paths.some((p) => isSensitivePath(p))) {
    return { outcome: "no-decision", rule: "defer.sensitive-path", target };
  }

  // 1d/2. Sandbox escalations (reason: `escalate sandbox to <mode>: ...`).
  const mode = escalationMode(req.reason);
  if (mode !== undefined) {
    if (mode !== USER_ESCALATION_MODE) {
      return { outcome: "no-decision", rule: "defer.escalation-mode", target };
    }
    if (toolName === "bash") {
      // Bash carries no target paths: the command itself is the target.
      // Dangerous commands never reach here (step 1b) and the mode check
      // above limited this to danger-full-access.
      // Relative path tokens in the command resolve against the session cwd
      // (and any `cd <path>` segment); see judgeBashEscalation in rules.js.
      const verdict = judgeBashEscalation(command, await resolveSessionCwd(req));
      if (verdict.ok) {
        return { outcome: "allowed-once", rule: "allow.bash-escalation-inside-home", target };
      }
      return { outcome: "no-decision", rule: verdict.rule, target };
    }
    if (paths === undefined) {
      return { outcome: "no-decision", rule: "defer.escalation-target-unknown", target };
    }
    if (paths.every((p) => isInsideHome(p))) {
      return { outcome: "allowed-once", rule: "allow.escalation-inside-home", target };
    }
    if (paths.some((p) => isOutsideHome(p))) {
      return { outcome: "no-decision", rule: "defer.escalation-outside-home", target };
    }
    return { outcome: "no-decision", rule: "defer.escalation-target-unknown", target };
  }

  // 2. Routine tools with no dangerous rule matched.
  if (ALLOW_ONCE_TOOLS.includes(toolName)) {
    // File tools whose arguments could not be resolved cannot be checked
    // for sensitive targets; delegate instead of guessing.
    if (PATH_TOOLS.includes(toolName) && (args === undefined || paths === undefined)) {
      return { outcome: "no-decision", rule: DEFER_NO_ARGUMENTS, target };
    }
    return { outcome: "allowed-once", rule: `allow.${toolName}`, target };
  }

  // 3. Everything else stays with the user.
  return { outcome: "no-decision", rule: "defer.unknown-tool", target };
}

/** The WASM judge module, dynamically imported once and cached. */
let wasmJudgePromise;
function wasmJudgeModule() {
  if (wasmJudgePromise === undefined) wasmJudgePromise = import("./wasm-judge.js");
  return wasmJudgePromise;
}

/** The fast WASM judge module, dynamically imported once and cached. */
let wasmFastJudgePromise;
function wasmFastJudgeModule() {
  if (wasmFastJudgePromise === undefined) wasmFastJudgePromise = import("./wasm-fast-judge.js");
  return wasmFastJudgePromise;
}

/**
 * Judge selection: the approval entry point used by `apply` and the tests.
 *
 * `DSH_AUTO_APPROVE_ENGINE=wasm` routes every request to lib/wasm-judge.js
 * (the Rust dsh-guard rules compiled to WebAssembly, crates/dsh-guard in the
 * dsh-rs repository). `DSH_AUTO_APPROVE_ENGINE=wasm-fast` routes every
 * request to lib/wasm-fast-judge.js (the same crate's fast judge behind a
 * thin pointer/u32 ABI, piece 3d). Any other value — including unset and
 * `"js"` — keeps the pure-JS path (decideRequestJs) byte-for-byte; the WASM
 * modules are loaded only on their own paths, so the default never touches
 * WebAssembly.
 * @param req - the approval request (agent, toolName, callId?, reason?).
 * @returns `{ outcome, rule, target }` — see decideRequestJs.
 */
export async function decideRequest(req) {
  if (process.env.DSH_AUTO_APPROVE_ENGINE === "wasm") {
    try {
      const { decideRequestWasm } = await wasmJudgeModule();
      return await decideRequestWasm(req);
    } catch {
      // The WASM engine module itself could not load; fall back to JS.
      try {
        await logDecision({
          tool: typeof req?.toolName === "string" ? req.toolName : "unknown",
          target: "",
          decision: "wasm-fallback",
          rule: "wasm.engine-load-error",
        });
      } catch {
        // A log failure must never break the answerer chain.
      }
      return decideRequestJs(req);
    }
  }
  if (process.env.DSH_AUTO_APPROVE_ENGINE === "wasm-fast") {
    try {
      const { decideRequestWasmFast } = await wasmFastJudgeModule();
      return await decideRequestWasmFast(req);
    } catch {
      // The fast WASM engine module itself could not load; fall back to JS.
      try {
        await logDecision({
          tool: typeof req?.toolName === "string" ? req.toolName : "unknown",
          target: "",
          decision: "wasm-fallback",
          rule: "wasm-fast.engine-load-error",
        });
      } catch {
        // A log failure must never break the answerer chain.
      }
      return decideRequestJs(req);
    }
  }
  return decideRequestJs(req);
}

/**
 * The parsed arguments of the tool call this request is about, resolved from
 * the session log's `tool/call` events (appended before execution —
 * packages/core/tools/src/batch.ts:243-250; the request itself carries no
 * arguments — packages/interaction/user-approval/src/index.ts:126-127).
 * Undefined when the request has no callId, the session cannot be read, or
 * the logged arguments do not parse.
 *
 * Exported for lib/wasm-judge.js, which resolves arguments the same way
 * before handing them to the Rust judge.
 */
export async function resolveArguments(req) {
  if (req.callId === undefined) return undefined;
  const session = req.agent?.session;
  if (session === null || typeof session !== "object" || typeof session.readEvents !== "function") return undefined;
  const events = await session.readEvents();
  if (!Array.isArray(events)) return undefined;
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event?.type !== "tool/call" || event.data?.callId !== req.callId) continue;
    try {
      return JSON.parse(event.data.arguments);
    } catch {
      return undefined;
    }
  }
  return undefined;
}

/**
 * The session's working directory, or undefined when it cannot be read.
 *
 * The live Session exposes it as `session.header.cwd` (SessionHeader.cwd,
 * packages/core/session/src/types.ts; the raw session log stores the same
 * value as its first `type: "session"` record, whose top-level `cwd` field
 * tools/token_stats.py:52-64 reads). readEvents() does not replay that
 * header record, so as a fallback this scans the events for a `session`
 * record carrying `cwd` (top level or under `data`), in case a deployment
 * surfaces it there.
 *
 * Exported for lib/wasm-judge.js, which resolves the cwd the same way before
 * handing it to the Rust judge.
 */
export async function resolveSessionCwd(req) {
  const session = req.agent?.session;
  if (session === null || typeof session !== "object") return undefined;
  const headerCwd = session.header?.cwd;
  if (typeof headerCwd === "string" && headerCwd.length > 0) return headerCwd;
  if (typeof session.readEvents !== "function") return undefined;
  let events;
  try {
    events = await session.readEvents();
  } catch {
    return undefined;
  }
  if (!Array.isArray(events)) return undefined;
  for (const event of events) {
    if (event?.type !== "session") continue;
    const cwd = event.data?.cwd ?? event.cwd;
    if (typeof cwd === "string" && cwd.length > 0) return cwd;
  }
  return undefined;
}

/** The target paths a file tool's arguments name, or undefined for other tools. */
function targetPathsOf(toolName, args) {
  if (args === undefined || typeof args !== "object" || args === null) return undefined;
  switch (toolName) {
    case "write":
    case "edit":
    case "read":
      return typeof args.file_path === "string" && args.file_path.length > 0
        ? [args.file_path]
        : undefined;
    case "apply_patch":
      return patchFilePaths(args.input);
    default:
      return undefined;
  }
}

/** The log file path, resolved from $HOME at call time. */
function logFile() {
  return path.join(homedir(), ".local", "share", "deepseek-harness", "auto-approve.log");
}

/**
 * Append one decision as a single JSON line to
 * ~/.local/share/deepseek-harness/auto-approve.log.
 * @param entry - `{ tool, target, decision, rule }`.
 */
export async function logDecision(entry) {
  const file = logFile();
  await mkdir(path.dirname(file), { recursive: true });
  await appendFile(file, `${JSON.stringify({
    time: new Date().toISOString(),
    tool: entry.tool,
    target: entry.target,
    decision: entry.decision,
    rule: entry.rule,
  })}\n`, "utf8");
}

/**
 * Install the `approval/request` answerer.
 * @param ctx - the Cordis context.
 */
function apply(ctx) {
  ctx.on("approval/request", async (req, next) => {
    let decision;
    try {
      decision = await decideRequest(req);
    } catch {
      // Contain internal failure: delegate like any answerer instead of
      // letting a throw fail the question closed (src/index.ts:316-318).
      decision = { outcome: "no-decision", rule: "error.internal", target: "" };
    }
    try {
      await logDecision({
        tool: typeof req?.toolName === "string" ? req.toolName : "unknown",
        target: decision.target.slice(0, 200),
        decision: decision.outcome,
        rule: decision.rule,
      });
    } catch {
      // A log failure must never break the answerer chain.
    }
    if (decision.outcome === "allowed-once") return "allowed-once";
    return next();
  });
}

export { name, inject, apply };
