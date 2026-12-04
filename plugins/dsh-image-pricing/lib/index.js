/**
 * dsh-image-pricing: gives the token meter the real cost of request images on configured routes.
 *
 * Without a price the meter counts an image as about 60 tokens, while llama-server spends about 1,400. Compaction
 * then fires too late: the real prompt reaches pi-ai's output limit (window - estimate - 4096, floor 1), and both the
 * agent and the compaction summarizer get one output token.
 *
 * llm-pi-ai exposes no `imageRequestPricing` in the installed runtime, so this plugin wraps the method on the live
 * `llm` service and restores it on disposal. Remove it once the runtime ships `requestImageTokens`.
 */
const name = "image-pricing";
const inject = ["llm"];

const OFFLOADED_TEXT = "[image removed from this request; call read_image to view it again]";

/**
 * Validate the configured routes. A route prices each image at a fixed `tokens`, per tile from the attachment's
 * size (`ceil(width / tilePx) * ceil(height / tilePx) + extraTokens`), or by Qwen's smart resize (`smartResize`:
 * the merged-token grid the server's encoder reads, plus `extraTokens`; see `fitSize`).
 * @param {{routes?: Array<{provider: string, model: string, tokens?: number, tilePx?: number, extraTokens?: number, smartResize?: {patch: number, merge: number, minTokens: number, maxTokens: number}}>}} [config] - the plugin row config.
 * @returns {Map<string, {tokens?: number, tilePx?: number, extraTokens?: number, smartResize?: object}>} the price rule per route.
 */
function resolveRoutes(config) {
  const routes = config?.routes;
  if (!Array.isArray(routes) || routes.length === 0) {
    throw new TypeError("image-pricing: config.routes must be a non-empty array");
  }
  const prices = new Map();
  for (const route of routes) {
    if (typeof route?.provider !== "string" || typeof route?.model !== "string") {
      throw new TypeError("image-pricing: each route needs provider and model");
    }
    const fixed = route.tokens !== undefined;
    const smart = route.smartResize !== undefined;
    const tiled = !smart && (route.tilePx !== undefined || route.extraTokens !== undefined);
    if (Number(fixed) + Number(tiled) + Number(smart) !== 1 || (smart && route.tilePx !== undefined)) {
      throw new TypeError("image-pricing: each route needs either tokens, tilePx and extraTokens, or smartResize and extraTokens");
    }
    if (fixed && (!Number.isInteger(route.tokens) || route.tokens < 1)) {
      throw new TypeError("image-pricing: tokens must be a positive integer");
    }
    if (tiled && (!Number.isInteger(route.tilePx) || route.tilePx < 1
      || !Number.isInteger(route.extraTokens) || route.extraTokens < 0)) {
      throw new TypeError("image-pricing: tilePx must be a positive integer and extraTokens a non-negative integer");
    }
    if (smart) {
      const g = route.smartResize;
      const ok = (v, min) => Number.isInteger(v) && v >= min;
      if (!ok(g?.patch, 1) || !ok(g?.merge, 1) || !ok(g?.minTokens, 0) || !ok(g?.maxTokens, 1)
        || !ok(route.extraTokens, 0)) {
        throw new TypeError("image-pricing: smartResize needs integer patch, merge, maxTokens >= 1 and minTokens, extraTokens >= 0");
      }
    }
    prices.set(JSON.stringify([route.provider, route.model]),
      fixed ? { tokens: route.tokens }
        : smart ? { smartResize: { ...route.smartResize }, extraTokens: route.extraTokens }
          : { tilePx: route.tilePx, extraTokens: route.extraTokens });
  }
  return prices;
}

/**
 * Round half to even, as C's nearbyint in the default rounding mode (and Python's round()).
 * @param {number} x - the value.
 * @returns {number} the nearest integer, ties to even.
 */
function roundHalfEven(x) {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

/**
 * The canvas a w x h picture is resized to: a port of Basalt's `fit_size` (src/vision/preprocess.cpp:62-103, the
 * reference smart_resize): sides a multiple of f = patch * merge, within [minTokens, maxTokens] merged tokens.
 * @param {number} w - the picture's width in pixels.
 * @param {number} h - the picture's height in pixels.
 * @param {{patch: number, merge: number, minTokens: number, maxTokens: number}} g - the encoder geometry.
 * @returns {{w: number, h: number}} the canvas size.
 */
function fitSize(w, h, g) {
  if (w <= 0 || h <= 0 || g.patch <= 0 || g.merge <= 0 || g.maxTokens <= 0) return { w: 0, h: 0 };
  const f = g.patch * g.merge;
  const minPx = Math.max(0, g.minTokens) * f * f;
  const maxPx = g.maxTokens * f * f;
  const roundF = (x) => roundHalfEven(x / f) * f;
  const ceilF = (x) => Math.ceil(x / f) * f;
  const floorF = (x) => Math.floor(x / f) * f;
  let wb = roundF(w);
  let hb = roundF(h);
  if (hb * wb > maxPx) {
    const beta = Math.sqrt((h * w) / maxPx);
    hb = Math.max(f, floorF(h / beta));
    wb = Math.max(f, floorF(w / beta));
  } else if (hb * wb < minPx) {
    const beta = Math.sqrt(minPx / (h * w));
    hb = ceilF(h * beta);
    wb = ceilF(w * beta);
  }
  hb = Math.max(f, hb);
  wb = Math.max(f, wb);
  // Clamping one axis up to f (or extreme aspect ratios) can push the product past maxTokens; shrink until it fits.
  while ((hb / f) * (wb / f) > g.maxTokens) {
    if (hb === f && wb === f) break;
    if (hb === f) {
      wb = Math.max(f, g.maxTokens * f);
    } else if (wb === f) {
      hb = Math.max(f, g.maxTokens * f);
    } else {
      const beta = Math.sqrt((hb * wb) / maxPx);
      const h2 = Math.max(f, floorF(hb / beta));
      const w2 = Math.max(f, floorF(wb / beta));
      if (h2 === hb && w2 === wb) {
        if (hb > wb) hb -= f; else wb -= f;
      } else {
        hb = h2;
        wb = w2;
      }
    }
  }
  return { w: wb, h: hb };
}

/**
 * Tokens one retained image costs on a route.
 * @param {{tokens?: number, tilePx?: number, extraTokens?: number}} rule - the route's price rule.
 * @param {{attachment?: {width?: number, height?: number}}} image - the request image block.
 * @returns {number} the image's visual tokens.
 */
function imageTokens(rule, image) {
  if (rule.tokens !== undefined) return rule.tokens;
  const { width, height } = image.attachment;
  if (rule.smartResize !== undefined) {
    const g = rule.smartResize;
    const f = g.patch * g.merge;
    const canvas = fitSize(width, height, g);
    return (canvas.w / f) * (canvas.h / f) + rule.extraTokens;
  }
  return Math.ceil(width / rule.tilePx) * Math.ceil(height / rule.tilePx) + rule.extraTokens;
}

/**
 * Wrap `imageRequestPricing` on the live llm service.
 * @param {object} ctx - the plugin context.
 * @param {object} config - the plugin row config.
 */
function apply(ctx, config) {
  const prices = resolveRoutes(config);
  ctx.effect(() => {
    const llm = ctx.get("llm");
    const original = llm.imageRequestPricing;
    llm.imageRequestPricing = function imageRequestPricing(provider, model) {
      const rule = prices.get(JSON.stringify([provider, model]));
      if (rule === undefined) return original.call(this, provider, model);
      return {
        priceImages: (images) => images.map((image) => (image.offloaded === true
          ? { visualTokens: 0, text: OFFLOADED_TEXT }
          : { visualTokens: imageTokens(rule, image), text: "" })),
      };
    };
    return () => { llm.imageRequestPricing = original; };
  });
}

export { name, inject, apply, imageTokens, fitSize };
