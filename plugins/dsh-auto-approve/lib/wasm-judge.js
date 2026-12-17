/**
 * The WASM judge engine: the Rust dsh-guard rules (crates/dsh-guard in the
 * dsh-rs repository) compiled to WebAssembly, loaded from wasm/dsh_guard.wasm
 * (see wasm/BUILD.md for how the artifact is built).
 *
 * Selected by `DSH_AUTO_APPROVE_ENGINE=wasm` (see decideRequest in index.js).
 * It exposes the same judge signature as the pure-JS engine:
 * `decideRequestWasm(req) -> Promise<{ outcome, rule, target }>`.
 *
 * The module is loaded synchronously (fs.readFileSync + new WebAssembly.Module
 * + new WebAssembly.Instance) on first use and cached. On ANY load or runtime
 * error it falls back to the pure-JS judge (decideRequestJs) and appends one
 * diagnostic line to the plugin's decision log, so the answerer chain never
 * fails because of the WASM engine.
 *
 * Memory protocol (crates/dsh-guard/src/wasm.rs): the JS side allocates the
 * request buffer with `dsh_guard_alloc(len)` and writes the request JSON into
 * it; `dsh_guard_judge(ptr, len)` returns the verdict packed as
 * `(ptr << 32) | len` (`0` = could not judge), and both the input and the
 * output block must be returned with `dsh_guard_dealloc(ptr, len)`. The
 * module reads no environment and touches no filesystem — `homeDir` is passed
 * in as `os.homedir()`, exactly like the JS judge.
 * @module dsh-auto-approve/wasm-judge
 */

import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { decideRequestJs, logDecision, resolveArguments, resolveSessionCwd } from "./index.js";

const DEFAULT_WASM_PATH = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "wasm",
  "dsh_guard.wasm",
);

/**
 * The artifact path: wasm/dsh_guard.wasm, or `DSH_AUTO_APPROVE_WASM_PATH`
 * when set. The override exists ONLY for the test suite: it points the
 * fallback scenarios at missing/corrupt copies in a temp dir, so the tests
 * never move or overwrite the live artifact of the running plugin.
 * Production never sets it. Read per load(), not at import time, so a test
 * that sets the env before the first judge call still sees it.
 */
function wasmPath() {
  return process.env.DSH_AUTO_APPROVE_WASM_PATH || DEFAULT_WASM_PATH;
}

/** The instantiated module, or null until the first successful load. */
let instance = null;
/** The first load error, kept so a failed load is not retried per request. */
let loadError = null;

/**
 * Load wasm/dsh_guard.wasm synchronously, once. Never throws: a failed load
 * is remembered and every later request takes the JS fallback.
 */
function load() {
  if (instance !== null || loadError !== null) return;
  try {
    const bytes = readFileSync(wasmPath());
    const module = new WebAssembly.Module(bytes);
    instance = new WebAssembly.Instance(module, {});
  } catch (err) {
    loadError = err;
  }
}

/**
 * Judge one approval request with the WASM engine.
 *
 * Resolves the tool call's arguments and the session cwd exactly like
 * decideRequestJs does, then hands one JSON request to `dsh_guard_judge`.
 * Any load or runtime error falls back to decideRequestJs with one log line.
 * @param req - the approval request (agent, toolName, callId?, reason?).
 * @returns `{ outcome, rule, target }` — see decideRequestJs.
 */
export async function decideRequestWasm(req) {
  load();
  if (instance === null) return fallback(req, "load", loadError);
  try {
    const toolName = typeof req.toolName === "string" ? req.toolName : "unknown";
    const args = await resolveArguments(req);
    const sessionCwd = await resolveSessionCwd(req);
    const verdict = callJudge({
      toolName,
      // Absent or null arguments are the JS `undefined` (unresolvable).
      arguments: args === undefined ? null : args,
      reason: typeof req.reason === "string" ? req.reason : null,
      sessionCwd: typeof sessionCwd === "string" ? sessionCwd : null,
      homeDir: homedir(),
    });
    return { outcome: verdict.outcome, rule: verdict.rule, target: verdict.target };
  } catch (err) {
    return fallback(req, "runtime", err);
  }
}

/**
 * One alloc → write → judge → dealloc round trip against the module.
 * @param request - the request JSON object (wasm.rs module doc for the shape).
 * @returns the parsed verdict `{ outcome, rule, target }`.
 * @throws on alloc failure, a `0` verdict, or a malformed verdict — the
 *   caller turns any of those into the JS fallback.
 */
function callJudge(request) {
  const ex = instance.exports;
  const bytes = new TextEncoder().encode(JSON.stringify(request));
  const ptr = ex.dsh_guard_alloc(bytes.length);
  if (ptr === 0) throw new Error("dsh_guard_alloc returned 0");
  let packed;
  try {
    new Uint8Array(ex.memory.buffer, ptr, bytes.length).set(bytes);
    packed = ex.dsh_guard_judge(ptr, bytes.length);
  } finally {
    ex.dsh_guard_dealloc(ptr, bytes.length);
  }
  // The ABI returns a u64: BigInt in JS. 0 means "could not judge".
  const value = typeof packed === "bigint" ? packed : BigInt(packed);
  if (value === 0n) throw new Error("dsh_guard_judge returned 0");
  const outPtr = Number(value >> 32n);
  const outLen = Number(value & 0xffffffffn);
  try {
    // Re-read memory.buffer: the judge call may have grown the heap.
    const text = new TextDecoder().decode(new Uint8Array(ex.memory.buffer, outPtr, outLen));
    const verdict = JSON.parse(text);
    if (typeof verdict.outcome !== "string" || typeof verdict.rule !== "string") {
      throw new Error("malformed verdict from dsh_guard_judge");
    }
    return verdict;
  } finally {
    ex.dsh_guard_dealloc(outPtr, outLen);
  }
}

/**
 * The JS fallback: one diagnostic line in the plugin's decision log, then the
 * pure-JS judge decides.
 */
async function fallback(req, phase, error) {
  try {
    await logDecision({
      tool: typeof req?.toolName === "string" ? req.toolName : "unknown",
      target: "",
      decision: "wasm-fallback",
      rule: `wasm.${phase}-error`,
    });
  } catch {
    // A log failure must never break the answerer chain.
  }
  return decideRequestJs(req);
}