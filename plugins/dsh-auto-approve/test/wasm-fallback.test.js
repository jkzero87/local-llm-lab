import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

/**
 * The WASM engine must never break the answerer: a missing or corrupt
 * wasm/dsh_guard.wasm has to fall back to the pure-JS judge and append one
 * diagnostic line to the decision log.
 *
 * Each scenario imports a FRESH copy of lib/wasm-judge.js (the query string
 * busts the module cache, so every copy gets its own load state; the loader
 * resolves the wasm path from fileURLToPath, which strips the query).
 */

const PLUGIN_WASM = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "wasm",
  "dsh_guard.wasm",
);
const REAL_HOME = process.env.HOME;

/** Run one test under a temporary $HOME (os.homedir() follows $HOME). */
function withTempHome(t) {
  const home = mkdtempSync(path.join(tmpdir(), "dsh-wasm-fallback-"));
  process.env.HOME = home;
  t.after(() => {
    process.env.HOME = REAL_HOME;
    rmSync(home, { recursive: true, force: true });
  });
  return home;
}

function request(toolName, args) {
  return {
    toolName,
    callId: "c-fallback",
    agent: {
      session: {
        readEvents: async () => [
          {
            type: "tool/call",
            data: { turn: 1, step: 1, callId: "c-fallback", name: toolName, arguments: JSON.stringify(args) },
          },
        ],
      },
    },
  };
}

async function freshJudge(caseName) {
  const url = new URL("../lib/wasm-judge.js", import.meta.url);
  return import(`${url}?case=${caseName}`);
}

/** The one diagnostic line the fallback must append, parsed. */
function readFallbackLog(home) {
  const file = path.join(home, ".local/share/deepseek-harness/auto-approve.log");
  const lines = readFileSync(file, "utf8").trim().split("\n");
  assert.equal(lines.length, 1, "exactly one fallback log line");
  return JSON.parse(lines[0]);
}

test("a missing wasm file falls back to the JS judge with one log line", async (t) => {
  const home = withTempHome(t);
  // Registered after withTempHome's hook, so LIFO runs it before the temp
  // home is deleted: the artifact is always moved back. The hold file is a
  // sibling of the artifact: rename(2) cannot cross filesystems.
  const hold = `${PLUGIN_WASM}.hold`;
  renameSync(PLUGIN_WASM, hold);
  t.after(() => {
    renameSync(hold, PLUGIN_WASM);
  });

  const { decideRequestWasm } = await freshJudge("missing");
  const decision = await decideRequestWasm(request("write", { file_path: path.join(home, "notes/todo.md"), content: "hi" }));
  // The JS judge decides; the request is never dropped.
  assert.equal(decision.outcome, "allowed-once");
  assert.equal(decision.rule, "allow.write");
  const entry = readFallbackLog(home);
  assert.equal(entry.tool, "write");
  assert.equal(entry.decision, "wasm-fallback");
  assert.equal(entry.rule, "wasm.load-error");
});

test("a corrupt wasm file falls back to the JS judge with one log line", async (t) => {
  const home = withTempHome(t);
  const original = readFileSync(PLUGIN_WASM);
  writeFileSync(PLUGIN_WASM, Buffer.from("this is not a WebAssembly module"));
  t.after(() => {
    writeFileSync(PLUGIN_WASM, original);
  });

  const { decideRequestWasm } = await freshJudge("corrupt");
  const decision = await decideRequestWasm(request("read", { file_path: path.join(home, "notes.md") }));
  assert.equal(decision.outcome, "allowed-once");
  assert.equal(decision.rule, "allow.read");
  const entry = readFallbackLog(home);
  assert.equal(entry.tool, "read");
  assert.equal(entry.decision, "wasm-fallback");
  assert.equal(entry.rule, "wasm.load-error");
});

test("the wasm artifact is intact after the fallback scenarios", () => {
  const bytes = readFileSync(PLUGIN_WASM);
  // wasm magic number \0asm + version 1, and it still compiles.
  assert.deepEqual([...bytes.subarray(0, 8)], [0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00]);
  assert.doesNotThrow(() => new WebAssembly.Module(bytes));
});