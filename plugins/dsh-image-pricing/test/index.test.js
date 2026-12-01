import assert from "node:assert/strict";
import { test } from "node:test";
import { apply } from "../lib/index.js";

const ROUTES = { routes: [{ provider: "vision", model: "m", tokens: 1400 }] };

function harness(config = ROUTES) {
  const sentinel = { priceImages: () => [] };
  const llm = { imageRequestPricing: () => sentinel };
  const original = llm.imageRequestPricing;
  let dispose;
  apply({ get: () => llm, effect: (fn) => { dispose = fn(); } }, config);
  return { llm, original, sentinel, dispose };
}

test("prices retained images at the configured tokens", () => {
  const { llm } = harness();
  const [price] = llm.imageRequestPricing("vision", "m").priceImages([{ type: "image" }]);
  assert.equal(price.visualTokens, 1400);
});

test("prices offloaded images as their text only", () => {
  const { llm } = harness();
  const [price] = llm.imageRequestPricing("vision", "m").priceImages([{ type: "image", offloaded: true }]);
  assert.equal(price.visualTokens, 0);
  assert.ok(price.text.length > 0);
});

test("answers one price per occurrence", () => {
  const { llm } = harness();
  assert.equal(llm.imageRequestPricing("vision", "m").priceImages([{}, {}, { offloaded: true }]).length, 3);
});

test("leaves other routes and models to the runtime", () => {
  const { llm, sentinel } = harness();
  assert.equal(llm.imageRequestPricing("local", "m"), sentinel);
  assert.equal(llm.imageRequestPricing("vision", "other"), sentinel);
});

test("disposal restores the runtime method", () => {
  const { llm, original, dispose } = harness();
  dispose();
  assert.equal(llm.imageRequestPricing, original);
});

test("rejects invalid config at load", () => {
  assert.throws(() => harness({}), /routes/);
  assert.throws(() => harness({ routes: [{ provider: "a", model: "b", tokens: 0 }] }), /positive integer/);
});
