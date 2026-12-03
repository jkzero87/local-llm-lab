// Tests for chipFor (client/format.js): the short text of the dsh header chip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { chipFor } from "../client/format.js";

const task = (o) => ({ source: "manos", repo: "es-audit", status: "running", pct: null, eta_s: null, elapsed_s: 30, ...o });

test("off when the service is unreachable, empty when nothing runs", () => {
  assert.equal(chipFor(null), "tablero: off");
  assert.equal(chipFor(undefined), "tablero: off");
  assert.equal(chipFor([]), "");
});

test("one task with percent and estimate", () => {
  assert.equal(chipFor([task({ pct: 0.42, eta_s: 180 })]), "▶ 42% ~3m");
});

test("one task without estimate shows elapsed; without percent leaves it out", () => {
  assert.equal(chipFor([task({ pct: 0.1, elapsed_s: 300 })]), "▶ 10% 5m");
  assert.equal(chipFor([task({ elapsed_s: 45 })]), "▶ 45s");
});

test("several tasks: count and the shortest time left", () => {
  assert.equal(chipFor([task({ eta_s: 600 }), task({ eta_s: 120 }), task({})]), "▶ 3 · ~2m");
});

test("several tasks without estimates: count and the longest elapsed", () => {
  assert.equal(chipFor([task({ elapsed_s: 60 }), task({ elapsed_s: 720 })]), "▶ 2 · 12m");
});

test("stale tasks never count", () => {
  assert.equal(chipFor([task({ status: "stale", elapsed_s: 5000 })]), "");
  assert.equal(chipFor([task({ status: "stale" }), task({ pct: 0.5, eta_s: 60 })]), "▶ 50% ~1m");
});

test("the chip stays short even for long runs", () => {
  const text = chipFor([task({ pct: 0.95, elapsed_s: 5040 }), task({ elapsed_s: 4980 })]);
  assert.equal(text, "▶ 2 · 1h24m");
  assert.ok(chipFor([task({ pct: 0.99, eta_s: 36000 })]).length <= 15);
});

test("late tasks (will not finish before stop_at) get a warning mark", () => {
  assert.equal(chipFor([task({ pct: 0.15, eta_s: 4020, late: true })]), "▶ 15% ~1h07m ⚠");
  assert.equal(chipFor([task({ pct: 0.15, eta_s: 4020, late: false })]), "▶ 15% ~1h07m");
  assert.equal(chipFor([task({ eta_s: 600 }), task({ eta_s: 4020, late: true })]), "▶ 2 · ~10m ⚠");
});
