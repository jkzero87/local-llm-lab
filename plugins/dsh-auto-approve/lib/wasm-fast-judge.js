/**
 * The fast WASM judge engine (dsh-rs piece 3d): the Rust-shaped dsh-guard
 * fast judge (`crates/dsh-guard` `src/fast`, dsh-rs repository) behind a thin
 * C ABI, loaded from wasm/dsh_guard_fast.wasm (wasm/BUILD.md).
 *
 * Selected by `DSH_AUTO_APPROVE_ENGINE=wasm-fast` (see decideRequest in
 * index.js). It exposes the same judge signature as the other engines:
 * `decideRequestWasmFast(req) -> Promise<{ outcome, rule, target }>`.
 *
 * The boundary (crates/dsh-guard `src/wasm.rs`, "fast-judge ABI") is thin on
 * purpose — the 3b JSON-in/JSON-out call lost to JS because of encode/decode
 * + alloc on every call:
 *   - The five input strings (tool name, the RAW `arguments` text exactly as
 *     logged, reason, session cwd, $HOME) are written with
 *     `TextEncoder.encodeInto` into ONE scratch buffer the loader allocates
 *     once from the module's heap and grows only when too small. No JSON
 *     crosses the boundary, no per-call alloc/dealloc: the Rust fast judge
 *     scans the raw arguments text itself.
 *   - `dsh_guard_judge_fast_raw(...)` returns one u32: the RuleId u16 in the
 *     low bits plus the allow bit (bit 16). `0xffffffff` is the error
 *     sentinel.
 *   - `dsh_guard_rule_names()` is read once at load: the rule-name table
 *     (NUL-joined, in RuleId order) that maps a verdict's u16 back to the
 *     logged rule string.
 *
 * `target` (the logged path/command) is computed here from the raw arguments
 * text with the same field scan the Rust judge uses — never a JSON.parse.
 *
 * On ANY load or runtime error it falls back to the pure-JS judge
 * (decideRequestJs) and appends one diagnostic line to the plugin's decision
 * log, so the answerer chain never fails because of this engine.
 * @module dsh-auto-approve/wasm-fast-judge
 */

import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { decideRequestJs, logDecision, resolveSessionCwd } from "./index.js";
import { patchFilePaths } from "./rules.js";

/**
 * Opt-in (dsh-rs piece 3e): `DSH_AUTO_APPROVE_WASM_EAGER=1` skips V8's
 * Liftoff baseline tier and compiles the module straight with TurboFan
 * (`--no-liftoff`). Measured only: the flag is set at module load, before
 * the first WebAssembly.Module compile in this process, and the default
 * engine is never changed by it.
 */
if (process.env.DSH_AUTO_APPROVE_WASM_EAGER === "1") {
  createRequire(import.meta.url)("node:v8").setFlagsFromString("--no-liftoff");
}

const DEFAULT_WASM_PATH = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "wasm",
  "dsh_guard_fast.wasm",
);

/**
 * The artifact path: wasm/dsh_guard_fast.wasm, or
 * `DSH_AUTO_APPROVE_WASM_FAST_PATH` when set. The override exists ONLY for the
 * test suite: it points the fallback scenarios at missing/corrupt copies in a
 * temp dir, so the tests never move or overwrite the live artifact of the
 * running plugin. Production never sets it. Read per load(), not at import
 * time, so a test that sets the env before the first judge call sees it.
 */
function wasmPath() {
  return process.env.DSH_AUTO_APPROVE_WASM_FAST_PATH || DEFAULT_WASM_PATH;
}

/** The instantiated module, or null until the first successful load. */
let instance = null;
/** The first load error, kept so a failed load is not retried per request. */
let loadError = null;
/** The rule names in RuleId order (28 entries), read once at load. */
let ruleNames = null;
/** The scratch buffer: one module-heap block, allocated once, grown rarely. */
let scratchPtr = 0;
let scratchCap = 0;

/**
 * The initial scratch size. Every arguments string of the real corpora fits
 * (the largest of 79493 cases is 36914 UTF-8 bytes); the grow path covers
 * anything bigger.
 */
const SCRATCH_INIT = 65536;

/** The error sentinel of dsh_guard_judge_fast_raw (u32; JS receives i32). */
const JUDGE_FAST_ERROR = 0xffffffff;

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder();

/**
 * Load wasm/dsh_guard_fast.wasm synchronously, once: compile, instantiate,
 * read the rule-name table, allocate the scratch buffer. Never throws: a
 * failed load is remembered and every later request takes the JS fallback.
 */
function load() {
  if (instance !== null || loadError !== null) return;
  try {
    const bytes = readFileSync(wasmPath());
    const module = new WebAssembly.Module(bytes);
    instance = new WebAssembly.Instance(module, {});
    const ex = instance.exports;
    // The rule-name table: (ptr << 32) | len (a u64, BigInt in JS) of the
    // NUL-joined names in RuleId order. Module-owned static data: read once,
    // never freed.
    const packed = ex.dsh_guard_rule_names();
    if (typeof packed !== "bigint") throw new Error("dsh_guard_rule_names did not return a u64");
    const namesPtr = Number(packed >> 32n);
    const namesLen = Number(packed & 0xffffffffn);
    if (namesPtr === 0 || namesLen === 0) throw new Error("dsh_guard_rule_names returned an empty blob");
    ruleNames = textDecoder.decode(new Uint8Array(ex.memory.buffer, namesPtr, namesLen)).split("\0");
    if (ruleNames.length === 0 || ruleNames.some((name) => name.length === 0)) {
      throw new Error("malformed rule-name table");
    }
    // The scratch buffer: one block from the module's heap, allocated once.
    scratchPtr = ex.dsh_guard_alloc(SCRATCH_INIT);
    if (scratchPtr === 0) throw new Error("dsh_guard_alloc returned 0");
    scratchCap = SCRATCH_INIT;
  } catch (err) {
    instance = null;
    loadError = err;
  }
}

/**
 * Grow the scratch buffer to at least `needed` bytes: allocate the new block
 * first, then free the old one. The contents do not carry across calls (every
 * call rewrites all five strings), so no copy is needed. This runs only when
 * an arguments string does not fit — never per call.
 */
function growScratch(needed) {
  const ex = instance.exports;
  const newCap = Math.max(scratchCap * 2, needed + 64);
  const newPtr = ex.dsh_guard_alloc(newCap);
  if (newPtr === 0) throw new Error("dsh_guard_alloc returned 0 while growing the scratch buffer");
  ex.dsh_guard_dealloc(scratchPtr, scratchCap);
  scratchPtr = newPtr;
  scratchCap = newCap;
}

/**
 * Write the five input strings into the scratch buffer with
 * `TextEncoder.encodeInto` and return their `[ptr, len]` pairs. Grows the
 * buffer (rarely) when a string does not fit: encodeInto consumes at most
 * what fits, so `read < s.length` means the destination ran out.
 */
function writeInputs(strings) {
  for (;;) {
    const ex = instance.exports;
    // A fresh view every call: a wasm call may have grown the heap, which
    // detaches the previous buffer.
    const view = new Uint8Array(ex.memory.buffer, scratchPtr, scratchCap);
    const pairs = [];
    let off = 0;
    let index = 0;
    for (; index < strings.length; index += 1) {
      const s = strings[index];
      const { read, written } = textEncoder.encodeInto(s, view.subarray(off));
      if (read < s.length) break; // the scratch ran out: grow and retry
      pairs.push([scratchPtr + off, written]);
      off += written;
    }
    if (index === strings.length) return pairs;
    // Worst case for the strings that did not fit: 3 UTF-8 bytes per code
    // unit (BMP), plus what is already written.
    let remaining = 0;
    for (let j = index; j < strings.length; j += 1) remaining += strings[j].length;
    growScratch(off + 3 * remaining);
  }
}

/**
 * One thin call against the module: write the inputs, judge, decode the u32.
 * @param strings - `[tool, rawArgs, reason, cwd, home]` (empty string = field
 *   absent, like the ABI's len-0 convention).
 * @returns `{ outcome, rule }` from the rule-name table and the allow bit.
 * @throws on the error sentinel or a rule id the table does not know — the
 *   caller turns any of those into the JS fallback.
 */
function judgeRaw(strings) {
  const ex = instance.exports;
  const pairs = writeInputs(strings);
  const [tool, args, reason, cwd, home] = pairs;
  const value = ex.dsh_guard_judge_fast_raw(
    tool[0], tool[1],
    args[0], args[1],
    reason[0], reason[1],
    cwd[0], cwd[1],
    home[0], home[1],
  );
  // u32 arrives as a signed i32 in JS: normalize before comparing.
  const u = value >>> 0;
  if (u === JUDGE_FAST_ERROR) throw new Error("dsh_guard_judge_fast_raw returned the error sentinel");
  const ruleId = u & 0xffff;
  const allow = (u >>> 16) & 1;
  const rule = ruleNames[ruleId];
  if (rule === undefined) throw new Error(`rule id ${ruleId} is out of range for the rule-name table`);
  return { outcome: allow === 1 ? "allowed-once" : "no-decision", rule };
}

/**
 * The tool call's arguments EXACTLY as logged: the raw `arguments` text of
 * the matching `tool/call` event, never re-serialized and never JSON.parse'd
 * here (the Rust fast judge scans it). The same event scan as
 * resolveArguments in index.js; `null` stands for the JS `undefined`
 * (unresolvable): no callId, no session, no matching event, or arguments
 * that are not a string.
 */
async function resolveRawArguments(req) {
  if (req.callId === undefined) return null;
  const session = req.agent?.session;
  if (session === null || typeof session !== "object" || typeof session.readEvents !== "function") return null;
  const events = await session.readEvents();
  if (!Array.isArray(events)) return null;
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event?.type !== "tool/call" || event.data?.callId !== req.callId) continue;
    const raw = event.data?.arguments;
    return typeof raw === "string" ? raw : null;
  }
  return null;
}

/**
 * Scan the three top-level string fields the judge and the target read
 * (`command`, `file_path`, `input`) out of the raw arguments text — the same
 * scan semantics as `crates/dsh-guard` `src/fast/args.rs` (top-level keys
 * only; malformed text yields no fields; duplicate keys keep the last value;
 * escaped values are unescaped with JSON.parse, the exact oracle). Returns
 * `{ command, file_path, input }` with `undefined` for absent fields.
 */
function scanTopLevelStringFields(raw) {
  const empty = { command: undefined, file_path: undefined, input: undefined };
  if (typeof raw !== "string") return empty;
  const scanned = scanObject(raw);
  return scanned === null ? empty : scanned;
}

function scanObject(raw) {
  const n = raw.length;
  let i = 0;
  const codeAt = (j) => (j < n ? raw.charCodeAt(j) : -1);
  const skipWs = () => {
    while (i < n) {
      const c = raw.charCodeAt(i);
      if (c === 0x20 || c === 0x09 || c === 0x0a || c === 0x0d) i += 1;
      else break;
    }
  };
  // Scan the JSON string at i (pointing at the opening quote). Returns the
  // decoded value, or null when malformed (unterminated, raw control char,
  // invalid escape). A body with escapes is unescaped with JSON.parse on the
  // full literal — the exact JSON.parse semantics.
  const scanString = () => {
    const start = i;
    let j = i + 1;
    let escaped = false;
    while (j < n) {
      const c = raw.charCodeAt(j);
      if (c === 0x22) break; // '"'
      if (c === 0x5c) { escaped = true; j += 2; continue; } // '\' skips the next char
      if (c < 0x20) return null;
      j += 1;
    }
    if (j >= n || raw.charCodeAt(j) !== 0x22) return null; // unterminated
    const literal = raw.slice(start, j + 1);
    i = j + 1;
    if (!escaped) return literal.slice(1, -1);
    try {
      return JSON.parse(literal);
    } catch {
      return null;
    }
  };
  const matchWord = (word) => {
    if (raw.startsWith(word, i)) {
      i += word.length;
      return true;
    }
    return false;
  };
  const skipNumber = () => {
    if (codeAt(i) === 0x2d) i += 1; // '-'
    const c = codeAt(i);
    if (c === 0x30) {
      i += 1; // '0'
    } else if (c >= 0x31 && c <= 0x39) {
      i += 1;
      while (codeAt(i) >= 0x30 && codeAt(i) <= 0x39) i += 1;
    } else {
      return false;
    }
    if (codeAt(i) === 0x2e) {
      // '.'
      i += 1;
      let digits = 0;
      while (codeAt(i) >= 0x30 && codeAt(i) <= 0x39) {
        i += 1;
        digits += 1;
      }
      if (digits === 0) return false;
    }
    const c2 = codeAt(i);
    if (c2 === 0x65 || c2 === 0x45) {
      // 'e' | 'E'
      i += 1;
      const c3 = codeAt(i);
      if (c3 === 0x2b || c3 === 0x2d) i += 1; // '+' | '-'
      let digits = 0;
      while (codeAt(i) >= 0x30 && codeAt(i) <= 0x39) {
        i += 1;
        digits += 1;
      }
      if (digits === 0) return false;
    }
    return true;
  };
  const skipObject = () => {
    i += 1; // '{'
    skipWs();
    if (codeAt(i) === 0x7d) {
      i += 1; // '}'
      return true;
    }
    for (;;) {
      skipWs();
      if (codeAt(i) !== 0x22 || scanString() === null) return false;
      skipWs();
      if (codeAt(i) !== 0x3a) return false; // ':'
      i += 1;
      if (!skipValue()) return false;
      skipWs();
      const c = codeAt(i);
      if (c === 0x2c) { i += 1; continue; } // ','
      if (c === 0x7d) { i += 1; return true; } // '}'
      return false;
    }
  };
  const skipArray = () => {
    i += 1; // '['
    skipWs();
    if (codeAt(i) === 0x5d) {
      i += 1; // ']'
      return true;
    }
    for (;;) {
      if (!skipValue()) return false;
      skipWs();
      const c = codeAt(i);
      if (c === 0x2c) { i += 1; continue; } // ','
      if (c === 0x5d) { i += 1; return true; } // ']'
      return false;
    }
  };
  const skipValue = () => {
    skipWs();
    const c = codeAt(i);
    if (c === 0x22) return scanString() !== null; // '"'
    if (c === 0x7b) return skipObject(); // '{'
    if (c === 0x5b) return skipArray(); // '['
    if (matchWord("true") || matchWord("false") || matchWord("null")) return true;
    if (c === 0x2d || (c >= 0x30 && c <= 0x39)) return skipNumber(); // '-' | digit
    return false;
  };
  // scan_object: a top-level object, exactly like args.rs. Any malformed part
  // fails the whole scan (null): the judge then sees no fields at all, like
  // the Rust scanner.
  const fields = { command: undefined, file_path: undefined, input: undefined };
  skipWs();
  if (codeAt(i) !== 0x7b) return null; // '{'
  i += 1;
  skipWs();
  if (codeAt(i) === 0x7d) {
    i += 1; // '}' — empty object
  } else {
    for (;;) {
      skipWs();
      if (codeAt(i) !== 0x22) return null;
      const key = scanString();
      if (key === null) return null;
      skipWs();
      if (codeAt(i) !== 0x3a) return null; // ':'
      i += 1;
      skipWs();
      if (key === "command" || key === "file_path" || key === "input") {
        if (codeAt(i) === 0x22) {
          const value = scanString();
          if (value === null) return null;
          fields[key] = value;
        } else if (!skipValue()) {
          return null;
        }
      } else if (!skipValue()) {
        return null;
      }
      skipWs();
      const c = codeAt(i);
      if (c === 0x2c) { i += 1; continue; } // ','
      if (c === 0x7d) { i += 1; break; } // '}'
      return null;
    }
  }
  skipWs();
  if (i !== n) return null; // trailing garbage
  return fields;
}

/**
 * The logged target of one request (index.js:68-71): the tool's target paths
 * joined with " + ", else the command string, else "". Computed from the RAW
 * arguments text — never a JSON.parse — with the same field semantics as the
 * Rust judge (scanTopLevelStringFields) and the same targetPathsOf rules.
 */
function targetOfRawArgs(toolName, rawArgs) {
  const fields = scanTopLevelStringFields(rawArgs);
  let paths;
  if (toolName === "write" || toolName === "edit" || toolName === "read") {
    paths =
      typeof fields.file_path === "string" && fields.file_path.length > 0
        ? [fields.file_path]
        : undefined;
  } else if (toolName === "apply_patch") {
    paths = patchFilePaths(fields.input);
  }
  const command = typeof fields.command === "string" ? fields.command : undefined;
  return paths !== undefined ? paths.join(" + ") : (command ?? "");
}

/**
 * Judge one approval request with the fast WASM engine.
 *
 * Resolves the raw arguments text and the session cwd exactly like
 * decideRequestJs does, writes the five strings into the scratch buffer and
 * decodes the u32 verdict. Any load or runtime error falls back to
 * decideRequestJs with one log line.
 * @param req - the approval request (agent, toolName, callId?, reason?).
 * @returns `{ outcome, rule, target }` — see decideRequestJs.
 */
export async function decideRequestWasmFast(req) {
  load();
  if (instance === null) return fallback(req, "load", loadError);
  try {
    const toolName = typeof req.toolName === "string" ? req.toolName : "unknown";
    const rawArgs = await resolveRawArguments(req);
    const sessionCwd = await resolveSessionCwd(req);
    const target = targetOfRawArgs(toolName, rawArgs);
    const verdict = judgeRaw([
      toolName,
      rawArgs === null ? "" : rawArgs,
      typeof req.reason === "string" ? req.reason : "",
      typeof sessionCwd === "string" ? sessionCwd : "",
      homedir(),
    ]);
    return { outcome: verdict.outcome, rule: verdict.rule, target };
  } catch (err) {
    return fallback(req, "runtime", err);
  }
}

/**
 * The JS fallback: one diagnostic line in the plugin's decision log, then the
 * pure-JS judge decides.
 */
async function fallback(req, phase, error) {
  try {
    await logDecision({
      tool: typeof req?.toolName === "string" ? req.toolName : "unknown",
      target: "",
      decision: "wasm-fallback",
      rule: `wasm-fast.${phase}-error`,
    });
  } catch {
    // A log failure must never break the answerer chain.
  }
  return decideRequestJs(req);
}
