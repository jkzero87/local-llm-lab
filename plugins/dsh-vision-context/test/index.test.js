import assert from "node:assert/strict";
import { test } from "node:test";
import { apply } from "../lib/index.js";

const NAME = "vision-context:image-input";

/** Build the plugin with a stub llm; `assemble` runs the listener the way the runtime does. */
function harness(resolve) {
  let provider;
  let listener;
  const calls = [];
  apply({
    systemPrompt: { context: (entry) => { provider = entry; } },
    on: (_event, fn) => { listener = fn; },
    llm: { resolveModelInfo: async (p, m) => { calls.push(`${p}/${m}`); return resolve(p, m); } },
  });
  const assemble = async (context) => {
    // The runtime renders contexts before the waterfall, so this first text can be stale.
    const assembly = { contexts: [{ name: NAME, text: provider.text(context) }] };
    const out = await listener(assembly, context, async () => assembly);
    return out.contexts[0].text;
  };
  return { assemble, refresh: (context) => provider.text(context), provider, calls };
}

const route = (p, m) => ({ modelSelection: { provider: p, model: m } });
const byModel = (_p, m) => ({ inputModalities: m === "vision" ? ["text", "image"] : ["text"] });

test("states yes on a route that declares image input", async () => {
  const h = harness(byModel);
  assert.match(await h.assemble(route("a", "vision")), /image input: yes/);
});

test("states no on a text-only route and on undeclared modalities", async () => {
  assert.match(await harness(byModel).assemble(route("a", "text")), /image input: no/);
  assert.match(await harness(() => ({})).assemble(route("a", "x")), /image input: no/);
});

test("follows a route change within one plugin instance", async () => {
  const h = harness(byModel);
  assert.match(await h.assemble(route("a", "vision")), /yes/);
  assert.match(await h.assemble(route("a", "text")), /image input: no/);
  assert.match(await h.assemble(route("a", "vision")), /yes/);
});

test("the admission refresh reads the resolved answer without a new lookup", async () => {
  const h = harness(byModel);
  await h.assemble(route("a", "vision"));
  assert.match(h.refresh(route("a", "vision")), /yes/);
  await h.assemble(route("a", "vision"));
  assert.deepEqual(h.calls, ["a/vision"]);
});

test("falls back to the agent options when no selection is recorded", async () => {
  const h = harness(byModel);
  const text = await h.assemble({ agent: { options: { provider: "a", model: "vision" } } });
  assert.match(text, /yes/);
});

test("a failed lookup says unknown, keeps the step alive and retries", async () => {
  let fail = true;
  const h = harness((p, m) => {
    if (fail) throw new Error("catalog offline");
    return byModel(p, m);
  });
  assert.match(await h.assemble(route("a", "vision")), /unknown/);
  fail = false;
  assert.match(await h.assemble(route("a", "vision")), /yes/);
});

test("an aborted step stops instead of reporting unknown", async () => {
  const controller = new AbortController();
  controller.abort(new Error("stopped"));
  const h = harness(() => { throw new Error("aborted lookup"); });
  await assert.rejects(h.assemble({ ...route("a", "vision"), signal: controller.signal }), /stopped/);
});

test("contributes nothing outside an agent step", async () => {
  const h = harness(byModel);
  assert.equal(await h.assemble({}), "");
  assert.deepEqual(h.calls, []);
});

test("stays in the snapshot when optional runtime context is disabled, as literal text", () => {
  const { provider } = harness(byModel);
  assert.equal(provider.required, true);
  assert.equal(provider.interpolate, false);
});
