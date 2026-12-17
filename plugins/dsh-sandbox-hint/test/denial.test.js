import assert from "node:assert/strict";
import { test } from "node:test";
import { apply, hintLine, inject, name, nextWiderMode } from "../lib/index.js";

/** A fake Cordis context: this plugin only needs `on`. */
function fakeContext() {
  const listeners = [];
  const ctx = { on: (event, listener) => listeners.push({ event, listener }) };
  return { ctx, listeners };
}

function exec(toolName = "write") {
  return { name: toolName, arguments: {}, agent: {}, signal: new AbortController().signal };
}

/** The exact denial texts of escalation.ts:108-110 and :121-123, as tool-fs maps them (sandbox.ts:176-177). */
function denial(mode, subject = "operation") {
  const marker = `[sandbox: file access denied under ${mode} mode]`;
  const hint = `[sandbox: escalation available — retry this exact ${subject} once with sandbox_permissions (the narrowest wider mode that suffices) + justification; the approval prompt asks the user]`;
  const message = `${marker}\n${hint}`;
  return {
    isError: true,
    error: { message, info: { name: "FsError", code: "FS_SANDBOX_DENIED" } },
    content: [{ type: "text", text: `Error: ${message}` }],
  };
}

const accept = { kind: "accept" };

test("exports and the ladder", () => {
  assert.equal(name, "sandbox-hint");
  assert.deepEqual(inject, []);
  assert.equal(nextWiderMode("read-only"), "workspace-write");
  assert.equal(nextWiderMode("workspace-write"), "danger-full-access");
  assert.equal(nextWiderMode("danger-full-access"), undefined);
});

test("a workspace-write denial names the mode and the next wider mode", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  assert.equal(listeners.length, 1);
  assert.equal(listeners[0].event, "tools/post-execute");
  const result = denial("workspace-write");
  const decision = await listeners[0].listener(exec(), result, async () => accept);
  assert.equal(decision.kind, "accept");
  const [text] = decision.content.map((block) => block.text);
  assert.equal(text, `${result.content[0].text}\n${hintLine("workspace-write")}`);
  assert.match(text, /current mode is workspace-write/u);
  assert.match(text, /requesting workspace-write again is a no-op/u);
  assert.match(text, /The next wider mode is danger-full-access/u);
  assert.match(text, /sandbox_permissions="danger-full-access" and a justification/u);
});

test("a read-only denial points at workspace-write", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const decision = await listeners[0].listener(exec(), denial("read-only", "command"), async () => accept);
  const [text] = decision.content.map((block) => block.text);
  assert.match(text, /current mode is read-only/u);
  assert.match(text, /requesting read-only again is a no-op/u);
  assert.match(text, /The next wider mode is workspace-write/u);
  assert.match(text, /sandbox_permissions="workspace-write" and a justification/u);
});

test("the widest mode says no wider mode exists", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const decision = await listeners[0].listener(exec(), denial("danger-full-access"), async () => accept);
  const [text] = decision.content.map((block) => block.text);
  assert.match(text, /current mode is danger-full-access/u);
  assert.match(text, /No wider sandbox mode exists/u);
  assert.doesNotMatch(text, /sandbox_permissions="/u);
});

test("non-denial errors and successful results are unchanged", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const listener = listeners[0].listener;
  const notFound = {
    isError: true,
    error: { message: "old_string was not found", info: { name: "FsError", code: "FS_EDIT_NOT_FOUND" } },
    content: [{ type: "text", text: "Error: old_string was not found" }],
  };
  const success = { isError: false, value: {}, content: [{ type: "text", text: "wrote 12 bytes" }] };
  const markerBearingSuccess = {
    isError: false,
    value: {},
    content: [{ type: "text", text: "file contents:\n[sandbox: file access denied under read-only mode]\n" }],
  };
  assert.equal(await listener(exec("edit"), notFound, async () => accept), accept);
  assert.equal(await listener(exec("write"), success, async () => accept), accept);
  assert.equal(await listener(exec("read"), markerBearingSuccess, async () => accept), accept);
});

test("a denial already carrying the line is not annotated twice", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const result = denial("workspace-write");
  result.content = [{ type: "text", text: `${result.content[0].text}\n${hintLine("workspace-write")}` }];
  assert.equal(await listeners[0].listener(exec(), result, async () => accept), accept);
});

test("downstream block and value replacements pass through", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const listener = listeners[0].listener;
  const block = { kind: "block", feedback: [{ type: "text", text: "no" }] };
  const value = { kind: "accept", value: 1 };
  assert.equal(await listener(exec(), denial("read-only"), async () => block), block);
  assert.equal(await listener(exec(), denial("read-only"), async () => value), value);
});

test("the line rides the block that carries the marker and keeps other blocks", async () => {
  const { ctx, listeners } = fakeContext();
  apply(ctx);
  const image = { type: "image", data: "x" };
  const result = denial("workspace-write");
  result.content = [image, ...result.content];
  const decision = await listeners[0].listener(exec(), result, async () => accept);
  assert.equal(decision.content[0], image);
  assert.match(decision.content[1].text, /current mode is workspace-write/u);
});
