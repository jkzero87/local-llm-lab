/**
 * dsh-tool-timing: measure where the per-call overhead of a tool call goes.
 *
 * Opt-in: with `DSH_TOOL_TIMING` unset or anything other than `"1"`, `apply`
 * registers NO listeners at all. With `DSH_TOOL_TIMING=1` it attaches observe-
 * only listeners on every point a plugin can see on the path of one tool call
 * (surveyed in the harness source; see scratch/tool-timing-hooks.md):
 *
 *   - `session/event`  tool/call append   (packages/core/tools/src/batch.ts:247)
 *   - `tools/pre-execute` waterfall        (packages/core/tools/src/pipeline.ts:314-317)
 *   - `approval/request` waterfall         (packages/interaction/user-approval/src/index.ts:307-311,
 *                                           only when pre-execute returned `ask`)
 *   - `tools/execute` waterfall            (packages/core/tools/src/pipeline.ts:425-429,
 *                                           entry + exit bracket the tool body)
 *   - `tools/post-execute` waterfall       (packages/core/tools/src/pipeline.ts:622-626)
 *   - `tools/result` emit                  (packages/core/tools/src/pipeline.ts:543-545)
 *   - `session/event`  tool/result append  (packages/core/tools/src/batch.ts:256) —
 *                                           the call's last point: the buffer flushes here
 *
 * (Subprocess spawn/exit inside the tool body has no cordis event — packages/shell
 * and packages/subprocess declare no `Events` — so it is not observable; `agent/
 * pre-step` is step-scoped and carries no callId, so it is off the per-call path
 * and also not recorded.)
 *
 * Every listener only observes and delegates: waterfalls call `next()` and return
 * its value unchanged; emits return nothing. Nothing on disk is written per event:
 * each call's points accumulate in one in-memory buffer and the whole call is
 * appended as ONE `appendFile` when its last point (`tool/result`) arrives. File
 * failures are logged and dropped — timing never breaks a tool call.
 *
 * One JSON line per point: `{ callId, tool, point, t }` with `t` =
 * `performance.timeOrigin + performance.now()` (epoch ms, 3 decimals) in
 * ~/.local/share/deepseek-harness/tool-timing.jsonl. Read it with
 * ~/local-llm-lab/tools/tool_timing.py.
 * @module dsh-tool-timing
 */

import { appendFile, mkdir } from "node:fs/promises";
import { homedir } from "node:os";
import path from "node:path";

const name = "tool-timing";
const inject = [];

/** The timing file, resolved from $HOME at call time (tests swap $HOME). */
function logFile() {
  return path.join(homedir(), ".local", "share", "deepseek-harness", "tool-timing.jsonl");
}

/** Epoch milliseconds with 3-decimal precision. */
function nowMs() {
  return Math.round((performance.timeOrigin + performance.now()) * 1000) / 1000;
}

/**
 * Install the observe-only timing listeners. Registers nothing unless
 * `DSH_TOOL_TIMING === "1"`.
 * @param ctx - the Cordis context.
 */
function apply(ctx) {
  if (process.env.DSH_TOOL_TIMING !== "1") return;

  /** callId → the tool name seen for it (the `tool/result` event carries none). */
  const tools = new Map();
  /** callId → buffered JSON lines, flushed as one append on the call's last point. */
  const buffers = new Map();

  /** Buffer one point; never throws into the pipeline (observation only). */
  const record = (callId, tool, point) => {
    try {
      if (callId === undefined || callId === null || callId === "") return;
      if (tool !== undefined && tool !== null && !tools.has(callId)) tools.set(callId, tool);
      let lines = buffers.get(callId);
      if (lines === undefined) {
        lines = [];
        buffers.set(callId, lines);
      }
      lines.push(JSON.stringify({ callId, tool: tools.get(callId) ?? null, point, t: nowMs() }));
    } catch (_error) {
      // A timing failure must never surface into the observed pipeline.
    }
  };

  /** Write the call's buffered points as one append; the last point calls this. */
  const flush = async (callId) => {
    const lines = buffers.get(callId);
    if (lines === undefined) return;
    buffers.delete(callId);
    tools.delete(callId);
    try {
      const file = logFile();
      await mkdir(path.dirname(file), { recursive: true });
      await appendFile(file, lines.map((line) => `${line}\n`).join(""), "utf8");
    } catch (error) {
      ctx.logger?.warn?.(`tool-timing: flush failed: ${String(error)}`);
    }
  };

  // The model's tool call as logged: the first per-call point.
  ctx.on("session/event", async (session, event) => {
    if (event.type === "tool/call") {
      record(event.data?.callId, event.data?.name, "tool/call");
    } else if (event.type === "tool/result") {
      // The call's last observable point: record it, then flush the whole call.
      const callId = event.data?.message?.toolCallId;
      if (callId === undefined || callId === null) return;
      record(callId, undefined, "tool/result");
      await flush(callId);
    }
  });

  ctx.on("tools/pre-execute", async (exec, next) => {
    record(exec.callId, exec.name, "pre-execute-in");
    const decision = await next();
    record(exec.callId, exec.name, "pre-execute-out");
    return decision;
  });

  ctx.on("approval/request", async (req, next) => {
    if (req.callId !== undefined && req.callId !== null) {
      record(req.callId, req.toolName, "approval-in");
    }
    const outcome = await next();
    if (req.callId !== undefined && req.callId !== null) {
      record(req.callId, req.toolName, "approval-out");
    }
    return outcome;
  });

  ctx.on("tools/execute", async (exec, next) => {
    record(exec.callId, exec.name, "execute-in");
    const result = await next();
    record(exec.callId, exec.name, "execute-out");
    return result;
  });

  // Signature (packages/core/tools/src/events.ts:41): (exec, result, next) — three arguments.
  ctx.on("tools/post-execute", async (exec, _result, next) => {
    record(exec.callId, exec.name, "post-execute-in");
    const decision = await next();
    record(exec.callId, exec.name, "post-execute-out");
    return decision;
  });

  // Emit observers: frozen final outcome, before the `tool/result` append.
  ctx.on("tools/result", (exec) => {
    record(exec.callId, exec.name, "result");
  });
}

export { apply, inject, name };