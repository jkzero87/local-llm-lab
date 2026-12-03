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
 * Validate the configured routes. A route prices each image either at a fixed `tokens`, or per tile from the
 * attachment's size: `ceil(width / tilePx) * ceil(height / tilePx) + extraTokens`.
 * @param {{routes?: Array<{provider: string, model: string, tokens?: number, tilePx?: number, extraTokens?: number}>}} [config] - the plugin row config.
 * @returns {Map<string, {tokens?: number, tilePx?: number, extraTokens?: number}>} the price rule per route.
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
    const tiled = route.tilePx !== undefined || route.extraTokens !== undefined;
    if (fixed === tiled) {
      throw new TypeError("image-pricing: each route needs either tokens or tilePx and extraTokens");
    }
    if (fixed && (!Number.isInteger(route.tokens) || route.tokens < 1)) {
      throw new TypeError("image-pricing: tokens must be a positive integer");
    }
    if (tiled && (!Number.isInteger(route.tilePx) || route.tilePx < 1
      || !Number.isInteger(route.extraTokens) || route.extraTokens < 0)) {
      throw new TypeError("image-pricing: tilePx must be a positive integer and extraTokens a non-negative integer");
    }
    prices.set(JSON.stringify([route.provider, route.model]),
      fixed ? { tokens: route.tokens } : { tilePx: route.tilePx, extraTokens: route.extraTokens });
  }
  return prices;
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

export { name, inject, apply, imageTokens };
