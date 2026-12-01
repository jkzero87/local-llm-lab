/**
 * dsh-vision-context: tells the model whether the route of the current step accepts images.
 *
 * The answer comes from `llm.resolveModelInfo(...).inputModalities`, the same fact the `read_image` route gate
 * enforces. It reaches the model as one line of the runtime-context snapshot, which the agent loop logs and
 * re-sends after every compaction, and which is replaced when the route changes.
 *
 * Context text providers are synchronous, so the `system-prompt/assemble` listener resolves the route first and
 * the provider reads the stored answer. Contexts are rendered before that waterfall runs, so the listener also
 * rewrites its own contribution, the method dsh-working-directory uses.
 */
const name = "vision-context";
const inject = ["systemPrompt", "llm"];

const CONTEXT_NAME = "vision-context:image-input";
// After WEB_SURFACE (210), the last position the runtime allocates.
const CONTEXT_ORDER = 220;

const TEXT = {
  yes: "Current model image input: yes. You can see images: `read_image` returns the image itself, so use it to look at screenshots and image files.",
  no: "Current model image input: no. You cannot see images on this model and `read_image` is refused. To inspect an image, ask the user to switch to an image-capable model.",
  unknown: "Current model image input: unknown. Call `read_image` to find out; only its error means you cannot see images on this model.",
};

/**
 * Read the route of one assembly.
 * @param {object} context - the assembly context.
 * @returns {{provider: string, model: string} | undefined} the route, or undefined outside an agent step.
 */
function routeOf(context) {
  const provider = context.modelSelection?.provider ?? context.agent?.options?.provider;
  const model = context.modelSelection?.model ?? context.agent?.options?.model;
  return provider === undefined || model === undefined ? undefined : { provider, model };
}

/**
 * Register the context line and the listener that resolves it.
 * @param {object} ctx - the plugin context.
 */
function apply(ctx) {
  // Successful answers only, keyed by route, so a failed lookup is retried on the next step.
  const answers = new Map();
  const keyOf = (route) => JSON.stringify([route.provider, route.model]);

  const textFor = (context) => {
    const route = routeOf(context);
    if (route === undefined) return "";
    return TEXT[answers.get(keyOf(route)) ?? "unknown"];
  };

  ctx.systemPrompt.context({
    name: CONTEXT_NAME,
    order: CONTEXT_ORDER,
    required: true,
    interpolate: false,
    text: textFor,
  });

  ctx.on("system-prompt/assemble", async (_assembly, context, next) => {
    const route = routeOf(context);
    if (route !== undefined && !answers.has(keyOf(route))) {
      try {
        const info = await ctx.llm.resolveModelInfo(route.provider, route.model, context.signal);
        answers.set(keyOf(route), info.inputModalities?.includes("image") === true ? "yes" : "no");
      } catch (error) {
        context.signal?.throwIfAborted();
        // The step can still run; the line then tells the model to try read_image.
        ctx.logger?.warn?.(`vision-context: cannot resolve ${route.provider}/${route.model}: ${error}`);
      }
    }
    const assembly = await next();
    const contribution = assembly.contexts.find((entry) => entry.name === CONTEXT_NAME);
    if (contribution !== undefined) contribution.text = textFor(context);
    return assembly;
  }, { prepend: true });
}

export { name, inject, apply };
