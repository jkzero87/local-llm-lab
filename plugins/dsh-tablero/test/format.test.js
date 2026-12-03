import { test } from "node:test";
import assert from "node:assert/strict";
import { lineFor } from "../client/format.js";

// Same fixtures and cases as tablero/tests/test_cli.py (test_render_line_exact).
const T = {
  source: "manos",
  task_id: "20261202-193710-ad0cb3",
  repo: "local-llm-lab",
  status: "running",
  pct: 0.42,
  eta_s: 130.0,
  eta_range: [60.0, 300.0],
  elapsed_s: 95.0,
  tool_calls: 12,
  step: 3,
  steps_total: 6,
};

test("render_line exact", () => {
  assert.equal(lineFor([T]), "manos > local-llm-lab 42% ~2m (3/6)");

  const t2 = { ...T, pct: null, eta_s: null, step: null, steps_total: null };
  assert.equal(lineFor([t2]), "manos > local-llm-lab ? 1m elapsed");

  const t3 = { ...T, source: "claude-code", repo: "es-audit", pct: 0.1, eta_s: 600, step: null, steps_total: null };
  assert.equal(lineFor([T, t3]), "manos > local-llm-lab 42% ~2m (3/6) | claude-code > es-audit 10% ~10m");

  assert.equal(lineFor([]), "tablero: idle");
  assert.equal(lineFor(null), "tablero: off");
});
