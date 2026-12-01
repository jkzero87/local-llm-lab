import assert from "node:assert/strict";
import { test } from "node:test";
import { apply, imageTokens } from "../lib/index.js";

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
  assert.throws(() => harness({ routes: [{ provider: "a", model: "b" }] }), /either tokens/);
  assert.throws(() => harness({ routes: [{ provider: "a", model: "b", tokens: 5, tilePx: 40, extraTokens: 3 }] }), /either tokens/);
  assert.throws(() => harness({ routes: [{ provider: "a", model: "b", tilePx: 0, extraTokens: 3 }] }), /tilePx/);
});

const TILED = { routes: [{ provider: "basalt-local", model: "inkling-2-mini-basalt", tilePx: 40, extraTokens: 3 }] };
const BASALT_SIZES = [[256, 256, 52], [512, 512, 172], [1024, 1024, 679], [1920, 1080, 1299], [3840, 2160, 5187], [933, 717, 435]];

test("prices basalt-local images per 40-pixel tile plus 3, matching measured deltas", () => {
  const { llm } = harness(TILED);
  const pricing = llm.imageRequestPricing("basalt-local", "inkling-2-mini-basalt");
  for (const [width, height, expected] of BASALT_SIZES) {
    const [price] = pricing.priceImages([{ type: "image", attachment: { width, height } }]);
    console.log(`basalt-local ${width}x${height} -> ${price.visualTokens} (expected ${expected})`);
    assert.equal(price.visualTokens, expected);
    assert.equal(imageTokens({ tilePx: 40, extraTokens: 3 }, { attachment: { width, height } }), expected);
  }
});

test("a fixed-token route ignores the image size", () => {
  assert.equal(imageTokens({ tokens: 1400 }, { attachment: { width: 3840, height: 2160 } }), 1400);
});
