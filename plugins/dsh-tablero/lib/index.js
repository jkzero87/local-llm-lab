/**
 * dsh-tablero — report desktop dsh turns to tablero.
 *
 * Manos tasks are already reported by manos; this plugin is for desktop
 * (Electron) sessions only. Outside Electron, apply() is a no-op.
 */
import { basename } from "node:path";
import { createReporter } from "./core.js";

const name = "dsh-tablero";
const inject = ["workingDirectory"];

const DEFAULT_URL = "http://127.0.0.1:8097";
const TIMEOUT_MS = 500;

function createPost(url) {
  return async (event) => {
    try {
      await fetch(`${url.replace(/\/+$/, "")}/events`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(event),
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      // errors swallowed
    }
  };
}

function apply(ctx) {
  if (!process.versions.electron) return;
  const reporter = createReporter({
    post: createPost(process.env.TABLERO_URL || DEFAULT_URL),
    now: () => Date.now(),
    repoOf: (session) => {
      try {
        const directory = ctx.workingDirectory?.get?.(session);
        return directory ? basename(directory) : "";
      } catch {
        return "";
      }
    },
  });
  ctx.on("session/event", reporter.onSessionEvent);
}

export { name, inject, apply };
