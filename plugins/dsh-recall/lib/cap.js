/**
 * Arrival cap for oversized tool results: shadow the original with a head+tail
 * copy and a marker naming the seq that `recall` restores in full. Kept free of
 * harness imports so it can be tested without a dsh runtime.
 */

export const RECALL_TOOL_NAME = "recall";
export const CAP_THRESHOLD_CHARS = 8192;
export const CAP_HEAD_CHARS = 4096;
export const CAP_TAIL_CHARS = 1024;

/** Count Unicode code points in text; non-text blocks cost zero. */
export function measureBlocks(blocks) {
  let chars = 0;
  for (const block of blocks) if (block.type === "text") chars += Array.from(block.text).length;
  return chars;
}

/**
 * The seq of the first tool/result in a chain of surface replacements ending at `seq`.
 * A replacing tool/result cites the result it shadows in `sourceEventSeqs`; a first
 * arrival cites its tool/call instead, which ends the walk.
 * @param session - session whose log is read.
 * @param seq - seq of the tool/result being capped.
 * @returns the original tool/result seq, which `recall` returns uncapped.
 */
export function originalResultSeq(session, seq) {
  let current = seq;
  const seen = new Set();
  while (!seen.has(current)) {
    seen.add(current);
    const event = session.eventAt(current);
    const op = event?.surfaceOp;
    const cited = event?.sourceEventSeqs;
    if (op === undefined || op === "append" || op?.op !== "replace" || !Array.isArray(cited) || cited.length === 0) break;
    const source = session.eventAt(cited[0]);
    if (source?.type !== "tool/result") break;
    current = cited[0];
  }
  return current;
}

/**
 * Cap oversized tool results on the surface, shadowing the originals so
 * recall can restore them. Results of `recall` itself are never capped: the
 * model asked for that text explicitly and a capped copy could only point back
 * at itself.
 * @param tokenMeter - meter that estimates the shadowed message's tokens.
 * @param session - session whose current surface is rewritten.
 * @param exempt - configured tool names whose results are never capped.
 */
export function capSession(tokenMeter, session, exempt) {
  const toolNames = new Map();
  for (const event of session.snapshotEvents()) {
    if (event?.type === "tool/call") toolNames.set(event.data.callId, event.data.name);
  }
  const candidates = [];
  for (const seq of [...session.surface.nodes]) {
    const event = session.eventAt(seq);
    if (event?.type === "tool/result") candidates.push({ seq, event });
  }
  for (const { seq, event } of candidates) {
    // V4 (dsh 0.1.7): role "tool" with the result blocks directly in content.
    // V3 (dsh 0.1.5): role "user" wrapping them in one tool-result block.
    const original = event.data.message;
    const wrapped = original.role !== "tool";
    const result = wrapped ? original.content[0] : undefined;
    const blocks = wrapped ? result.content : original.content;
    if (!Array.isArray(blocks)) continue;
    const callId = original.toolCallId ?? result?.toolCallId ?? result?.callId;
    const toolName = toolNames.get(callId);
    if (toolName === RECALL_TOOL_NAME || exempt.has(toolName)) continue;
    const totalChars = measureBlocks(blocks);
    if (totalChars <= CAP_THRESHOLD_CHARS) continue;
    const originSeq = originalResultSeq(session, seq);
    const removed = totalChars - CAP_HEAD_CHARS - CAP_TAIL_CHARS;
    const removedStart = CAP_HEAD_CHARS;
    const removedEnd = totalChars - CAP_TAIL_CHARS;
    const replaced = [];
    let consumed = 0;
    let markerInserted = false;
    for (const block of blocks) {
      if (block.type !== "text") {
        replaced.push(block);
        continue;
      }
      const points = Array.from(block.text);
      const blockStart = consumed;
      const blockEnd = blockStart + points.length;
      const headEnd = Math.min(points.length, Math.max(0, removedStart - blockStart));
      const tailStart = Math.min(points.length, Math.max(0, removedEnd - blockStart));
      const marker =
        blockStart < removedEnd && blockEnd > removedStart && !markerInserted
          ? `\n\n[... ${removed} characters removed. call recall with startSeq=${originSeq} endSeq=${originSeq} for the full original ...]\n\n`
          : "";
      if (marker.length > 0) markerInserted = true;
      const text = points.slice(0, headEnd).join("") + marker + points.slice(tailStart).join("");
      if (text.length > 0) replaced.push({ ...block, text });
      consumed = blockEnd;
    }
    if (!markerInserted) continue;
    const charsAfter = measureBlocks(replaced);
    if (charsAfter >= totalChars) continue;
    const message = wrapped
      ? { ...original, content: [{ ...result, content: replaced }] }
      : { ...original, content: replaced };
    session.append("compaction/prune", {
      shadowedRange: { start: seq, end: seq },
      shadowedSeqs: [seq],
      shadowedTokenCount: tokenMeter.estimateMessage(original),
    });
    session.append("tool/result", { ...event.data, message }, {
      surfaceOp: { op: "replace", startSeq: seq, endSeq: seq },
      sourceEventSeqs: [seq],
    });
  }
}
