/**
 * tablero client/format.js — pure rendering of the one-line active-task view.
 *
 * lineFor(tasks) mirrors tablero/cli.py render_line exactly:
 *   "<source> > <repo> <pct>% ~<eta>" segments joined by " | ",
 *   "tablero: idle" for [], "tablero: off" for null.
 * Numbers are rounded Python-style (round half to even), matching the CLI.
 */

/** Python round(): round-half-even on abs semantics, matching tablero/cli.py. */
function pyRound(x) {
  const floor = Math.floor(x);
  const diff = x - floor;
  if (diff > 0.5) return floor + 1;
  if (diff < 0.5) return floor;
  // Exactly .5: banker's rounding, as Python's round().
  return floor % 2 === 0 ? floor : floor + 1;
}

/** Mirror fmt_duration from tablero/cli.py. */
export function fmtDuration(x) {
  if (x === null || x === undefined) return "?";
  const seconds = pyRound(x);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h${String(minutes % 60).padStart(2, "0")}m`;
}

/** Mirror _pct_str from tablero/cli.py. */
function pctStr(pct) {
  if (pct === null || pct === undefined) return "?";
  return `${pyRound(pct * 100)}%`;
}

/** Missing values render as Python's str(None) does, matching the CLI's f-strings. */
function field(value) {
  return value === null || value === undefined ? "None" : String(value);
}

/**
 * Render the one-line summary of active tasks.
 * @param {Array<object>|null} tasks - active task objects, or null for tablero off.
 * @returns {string}
 */
export function lineFor(tasks) {
  if (tasks === null || tasks === undefined) return "tablero: off";
  if (tasks.length === 0) return "tablero: idle";
  const segs = [];
  for (const t of tasks) {
    const source = t == null ? undefined : t.source;
    const repo = t == null ? undefined : t.repo;
    const pct = t == null ? undefined : t.pct;
    const eta = t == null ? undefined : t.eta_s;
    const elapsed = t == null ? undefined : t.elapsed_s;
    const step = t == null ? undefined : t.step;
    const stepsTotal = t == null ? undefined : t.steps_total;
    let seg = `${field(source)} > ${field(repo)} ${pctStr(pct)}`;
    if (eta !== null && eta !== undefined) {
      seg += ` ~${fmtDuration(eta)}`;
    } else {
      seg += ` ${fmtDuration(elapsed)} elapsed`;
    }
    if (step !== null && step !== undefined && stepsTotal !== null && stepsTotal !== undefined) {
      seg += ` (${step}/${stepsTotal})`;
    }
    segs.push(seg);
  }
  return segs.join(" | ");
}
