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
 * Validate the configured routes.
 * @param {{routes?: Array<{provider: string, model: string, tokens: number}>}} [config] - the plugin row config.
 * @returns {Map<string, number>} tokens per image, keyed by route.
 */
function resolveRoutes(config) {
  const routes = config?.routes;
  if (!Array.isArray(routes) || routes.length === 0) {
    throw new TypeError("image-pricing: config.routes must be a non-empty array");
  }
  const prices = new Map();
  for (const route of routes) {
    if (typeof route?.provider !== "string" || typeof route?.model !== "string"
      || !Number.isInteger(route?.tokens) || route.tokens < 1) {
      throw new TypeError("image-pricing: each route needs provider, model and a positive integer tokens");
    }
    prices.set(JSON.stringify([route.provider, route.model]), route.tokens);
  }
  return prices;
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
      const tokens = prices.get(JSON.stringify([provider, model]));
      if (tokens === undefined) return original.call(this, provider, model);
      return {
        priceImages: (images) => images.map((image) => (image.offloaded === true
          ? { visualTokens: 0, text: OFFLOADED_TEXT }
          : { visualTokens: tokens, text: "" })),
      };
    };
    return () => { llm.imageRequestPricing = original; };
  });
}

export { name, inject, apply };
