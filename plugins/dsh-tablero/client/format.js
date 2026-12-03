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

/** Same header render_table uses: SOURCE, REPO, STATUS, PCT, ELAPSED, ETA, RANGE, CALLS, STEP, TASK. */
const TABLE_HEADER = ["SOURCE", "REPO", "STATUS", "PCT", "ELAPSED", "ETA", "RANGE", "CALLS", "STEP", "TASK"];

/**
 * Render the table rows for tablero/cli.py render_table: one [SOURCE, REPO,
 * STATUS, PCT, ELAPSED, ETA, RANGE, CALLS, STEP, TASK] row per task, header first.
 * Cell text is identical to render_table's rows (Python str(None) -> "None").
 * @param {Array<object>|null|undefined} tasks - tasks, or null/[] for no rows.
 * @returns {string[][]} rows ([] when there are no tasks).
 */
export function tableRows(tasks) {
  if (tasks === null || tasks === undefined || tasks.length === 0) return [];
  const rows = [TABLE_HEADER.slice()];
  for (const t of tasks) {
    const source = t == null ? undefined : t.source;
    const repo = t == null ? undefined : t.repo;
    const status = t == null ? undefined : t.status;
    const pct = t == null ? undefined : t.pct;
    const elapsed = t == null ? undefined : t.elapsed_s;
    const eta = t == null ? undefined : t.eta_s;
    const range = t == null ? undefined : t.eta_range;
    const calls = t == null ? undefined : t.tool_calls;
    const step = t == null ? undefined : t.step;
    const stepsTotal = t == null ? undefined : t.steps_total;
    const taskId = t == null ? undefined : t.task_id;
    let etaStr;
    if (eta === null || eta === undefined) {
      etaStr = "-";
    } else if (eta > 0) {
      etaStr = `~${fmtDuration(eta)}`;
    } else {
      etaStr = fmtDuration(eta);
    }
    let rangeStr = "-";
    if (range !== null && range !== undefined && range.length >= 2) {
      rangeStr = `${fmtDuration(range[0])}-${fmtDuration(range[1])}`;
    }
    const callsStr = calls === null || calls === undefined ? "-" : String(calls);
    const stepStr = step !== null && step !== undefined && stepsTotal !== null && stepsTotal !== undefined
      ? `${step}/${stepsTotal}`
      : "-";
    rows.push([
      field(source),
      field(repo),
      field(status),
      pctStr(pct),
      fmtDuration(elapsed),
      etaStr,
      rangeStr,
      callsStr,
      stepStr,
      field(taskId),
    ]);
  }
  return rows;
}

/**
 * Short chip text for the dsh session header: at most ~15 characters.
 * One task: "▶ 42% ~3m" (or "▶ 5m" elapsed when there is no estimate; percent left out when unknown).
 * Several:  "▶ 3 · ~3m" (time left of the one that ends first), or "▶ 3 · 12m" (longest elapsed) without estimates.
 * "" when nothing is running (the chip hides), "tablero: off" when the service is unreachable (null).
 * Stale tasks never count. A trailing " ⚠" means some task will not finish before its stop_at (late).
 */
export function chipFor(tasks) {
  if (tasks === null || tasks === undefined) return "tablero: off";
  const list = tasks.filter((t) => t && t.status !== "stale");
  if (list.length === 0) return "";
  const has = (v) => v !== null && v !== undefined;
  if (list.length === 1) {
    const t = list[0];
    const parts = ["▶"];
    if (has(t.pct)) parts.push(pctStr(t.pct));
    parts.push(has(t.eta_s) ? `~${fmtDuration(t.eta_s)}` : fmtDuration(t.elapsed_s));
    if (t.late) parts.push("⚠");
    return parts.join(" ");
  }
  const etas = list.map((t) => t.eta_s).filter(has);
  const tail = etas.length
    ? `~${fmtDuration(Math.min(...etas))}`
    : fmtDuration(Math.max(...list.map((t) => t.elapsed_s ?? 0)));
  return `▶ ${list.length} · ${tail}${list.some((t) => t.late) ? " ⚠" : ""}`;
}
