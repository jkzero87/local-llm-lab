/**
 * dsh-sandbox-hint: one `tools/post-execute` listener that names, for every
 * sandbox denial the model sees, the mode the denied call ran under and the
 * next wider mode of the escalation ladder.
 *
 * Upstream ends a denial with a static hint (packages/sandbox/sandbox/src/
 * escalation.ts:121-123) that never names the effective mode, so the model
 * sometimes asks for the mode it is already in — a no-op (packages/fs/
 * tool-fs/src/sandbox.ts:124, escalation.ts:225) — and is denied again.
 *
 * The listener matches the shared denial marker verbatim
 * (`[sandbox: file access denied under <mode> mode]`, escalation.ts:108-110),
 * which embeds the per-call effective mode, and appends ONE line after it:
 * the current mode, the no-op warning, and the next wider mode from the
 * ladder (escalation.ts:64-67). At the widest mode nothing is wider, so the
 * line says the denial cannot be escalated.
 *
 * Only failed results carrying the marker are touched: non-denial errors and
 * successful results pass through byte-for-byte, and a denial that already
 * carries the appended line is never annotated twice.
 * @module dsh-sandbox-hint
 */

const name = "sandbox-hint";
const inject = [];

/** The narrowest wider mode per mode, mirroring WIDER_MODES (escalation.ts:64-67). */
const NEXT_WIDER_MODE = {
  "read-only": "workspace-write",
  "workspace-write": "danger-full-access",
};

/** The shared denial marker (sandboxDenialMarker, escalation.ts:108-110), capturing its mode. */
const DENIAL_MARKER = /\[sandbox: file access denied under (read-only|workspace-write|danger-full-access) mode\]/;

/** Prefix of the appended line; doubles as the idempotence sentinel. */
const HINT_PREFIX = "Sandbox: current mode is";

/**
 * The next wider mode of the ladder, or `undefined` at the widest.
 * @param {string} mode - a sandbox mode.
 * @returns {string | undefined} the narrowest strictly wider mode.
 */
export function nextWiderMode(mode) {
  return NEXT_WIDER_MODE[mode];
}

/**
 * The one line appended to a denial.
 * @param {string} mode - the mode the denied call ran under.
 * @returns {string} the model-facing hint line.
 */
export function hintLine(mode) {
  const next = NEXT_WIDER_MODE[mode];
  if (next === undefined) {
    return `${HINT_PREFIX} ${mode}; requesting ${mode} again is a no-op. `
      + `No wider sandbox mode exists — this denial cannot be escalated; stop and explain instead of working around it.`;
  }
  return `${HINT_PREFIX} ${mode}; requesting ${mode} again is a no-op. `
    + `The next wider mode is ${next} — retry once with sandbox_permissions="${next}" and a justification, or work inside the workspace.`;
}

/**
 * Append the hint to the first text block carrying the denial marker.
 * @param {object[]} content - tool result content blocks.
 * @returns {object[] | undefined} the new content, or `undefined` when no block needed the line.
 */
function annotate(content) {
  const index = content.findIndex((block) => block.type === "text" && DENIAL_MARKER.test(block.text));
  if (index === -1) return undefined;
  const block = content[index];
  if (block.text.includes(HINT_PREFIX)) return undefined;
  const mode = DENIAL_MARKER.exec(block.text)[1];
  const next = [...content];
  next[index] = { ...block, text: `${block.text}\n${hintLine(mode)}` };
  return next;
}

function apply(ctx) {
  ctx.on("tools/post-execute", async (exec, result, next) => {
    const downstream = await next();
    if (downstream.kind !== "accept" || Object.hasOwn(downstream, "value")) return downstream;
    // A denial is a failed result; successful results never carry the line.
    if (!result.isError) return downstream;
    const content = downstream.content ?? result.content;
    if (!Array.isArray(content)) return downstream;
    const annotated = annotate(content);
    return annotated === undefined ? downstream : { ...downstream, content: annotated };
  });
}

export { name, inject, apply };
