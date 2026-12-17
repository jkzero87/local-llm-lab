import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

/**
 * The fast WASM engine must never break the answerer: a missing or corrupt
 * wasm/dsh_guard_fast.wasm has to fall back to the pure-JS judge and append
 * one diagnostic line to the decision log.
 *
 * The scenarios never touch the live artifact: lib/wasm-fast-judge.js reads
 * the optional override DSH_AUTO_APPROVE_WASM_FAST_PATH (test-only), so each
 * scenario points it at a missing path or at a corrupt copy in a temp dir.
 *
 * Each scenario imports a FRESH copy of lib/wasm-fast-judge.js (the query
 * string busts the module cache, so every copy gets its own load state; the
 * loader resolves the wasm path from fileURLToPath, which strips the query).
 */

const PLUGIN_WASM_FAST = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "wasm",
  "dsh_guard_fast.wasm",
);
const REAL_HOME = process.env.HOME;
const REAL_WASM_FAST_PATH = process.env.DSH_AUTO_APPROVE_WASM_FAST_PATH;

/** Run one test under a temporary $HOME (os.homedir() follows $HOME). */
function withTempHome(t) {
  const home = mkdtempSync(path.join(tmpdir(), "dsh-wasm-fast-fallback-"));
  process.env.HOME = home;
  t.after(() => {
    process.env.HOME = REAL_HOME;
    rmSync(home, { recursive: true, force: true });
  });
  return home;
}

/** Point DSH_AUTO_APPROVE_WASM_FAST_PATH at `p` for this test; restore after. */
function withWasmFastPath(t, p) {
  process.env.DSH_AUTO_APPROVE_WASM_FAST_PATH = p;
  t.after(() => {
    if (REAL_WASM_FAST_PATH === undefined) delete process.env.DSH_AUTO_APPROVE_WASM_FAST_PATH;
    else process.env.DSH_AUTO_APPROVE_WASM_FAST_PATH = REAL_WASM_FAST_PATH;
  });
}

function request(toolName, args) {
  return {
    toolName,
    callId: "c-fallback-fast",
    agent: {
      session: {
        readEvents: async () => [
          {
            type: "tool/call",
            data: { turn: 1, step: 1, callId: "c-fallback-fast", name: toolName, arguments: JSON.stringify(args) },
          },
        ],
      },
    },
  };
}

async function freshJudge(caseName) {
  const url = new URL("../lib/wasm-fast-judge.js", import.meta.url);
  return import(`${url}?case=${caseName}`);
}

/** The one diagnostic line the fallback must append, parsed. */
function readFallbackLog(home) {
  const file = path.join(home, ".local/share/deepseek-harness/auto-approve.log");
  const lines = readFileSync(file, "utf8").trim().split("\n");
  assert.equal(lines.length, 1, "exactly one fallback log line");
  return JSON.parse(lines[0]);
}

test("a missing fast-wasm file falls back to the JS judge with one log line", async (t) => {
  const home = withTempHome(t);
  // A path inside the temp dir that is never created: the load fails with
  // ENOENT. The live wasm/dsh_guard_fast.wasm is never moved.
  const missing = path.join(home, "no-such-dsh_guard_fast.wasm");
  withWasmFastPath(t, missing);

  const { decideRequestWasmFast } = await freshJudge("missing");
  const decision = await decideRequestWasmFast(request("write", { file_path: path.join(home, "notes/todo.md"), content: "hi" }));
  // The JS judge decides; the request is never dropped.
  assert.equal(decision.outcome, "allowed-once");
  assert.equal(decision.rule, "allow.write");
  const entry = readFallbackLog(home);
  assert.equal(entry.tool, "write");
  assert.equal(entry.decision, "wasm-fallback");
  assert.equal(entry.rule, "wasm-fast.load-error");
});

test("a corrupt fast-wasm file falls back to the JS judge with one log line", async (t) => {
  const home = withTempHome(t);
  // A corrupt COPY in the temp dir: the live artifact is read-only here.
  const corrupt = path.join(home, "dsh_guard_fast.corrupt.wasm");
  writeFileSync(corrupt, Buffer.from("this is not a WebAssembly module"));
  withWasmFastPath(t, corrupt);

  const { decideRequestWasmFast } = await freshJudge("corrupt");
  const decision = await decideRequestWasmFast(request("read", { file_path: path.join(home, "notes.md") }));
  assert.equal(decision.outcome, "allowed-once");
  assert.equal(decision.rule, "allow.read");
  const entry = readFallbackLog(home);
  assert.equal(entry.tool, "read");
  assert.equal(entry.decision, "wasm-fallback");
  assert.equal(entry.rule, "wasm-fast.load-error");
});

test("the live fast-wasm artifact is untouched by the fallback scenarios", () => {
  const bytes = readFileSync(PLUGIN_WASM_FAST);
  // wasm magic number \0asm + version 1, and it still compiles.
  assert.deepEqual([...bytes.subarray(0, 8)], [0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00]);
  assert.doesNotThrow(() => new WebAssembly.Module(bytes));
});