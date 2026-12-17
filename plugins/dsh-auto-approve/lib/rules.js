/**
 * dsh-auto-approve rule tables — the whole policy in one place.
 *
 * Every list is a plain array at the top of this file: change the policy by
 * editing these arrays, nothing else. The helpers below are pure functions
 * the listener (lib/index.js) calls; they read no state and touch no files.
 *
 * Decision order (see decideRequest in lib/index.js):
 *   1. ALWAYS_USER_TOOLS, dangerous bash commands, sensitive paths, and
 *      danger-full-access escalations outside $HOME stay with the user
 *      (no decision — the listener delegates with next()).
 *   2. A danger-full-access bash escalation is allowed once when the command
 *      parses (shell-quote aware) and every path-like token stays inside $HOME
 *      — relative tokens resolving against the session cwd or a `cd <path>`
 *      segment (see judgeBashEscalation below); otherwise it stays with the
 *      user.
 *   3. ALLOW_ONCE_TOOLS with no rule above matching are allowed once.
 *   4. Everything else stays with the user (no decision).
 * @module dsh-auto-approve/rules
 */

import { homedir } from "node:os";
import path from "node:path";

// ---------------------------------------------------------------------------
// RULE LISTS — edit these.
// ---------------------------------------------------------------------------

/** Tools that are never auto-answered; their requests always go to the user. */
export const ALWAYS_USER_TOOLS = [
  "run_as_root",
];

/** Tools allowed once when no dangerous rule matched. */
export const ALLOW_ONCE_TOOLS = [
  "write",
  "edit",
  "apply_patch",
  "read",
  "grep",
  "glob",
  "web_fetch",
  "web_search",
  "bash",
];

/**
 * The escalation mode whose requests stay with the user unless the target is
 * provably inside $HOME. Sandbox escalation asks carry the reason
 * `escalate sandbox to <mode>: <justification>` (packages/sandbox/sandbox/
 * src/escalation.ts:253-255).
 */
export const USER_ESCALATION_MODE = "danger-full-access";

/**
 * $HOME subdirectories where every target stays with the user, whatever the
 * tool. Compared as directory prefixes of the resolved absolute path.
 */
export const SENSITIVE_HOME_DIRS = [
  ".ssh",
  ".gnupg",
  ".config/gh",
  ".local/share/keyrings",
];

/**
 * Basename matchers for files that stay with the user whatever the tool:
 * `.env*`, `*.pem`, `*key*`, `*credential*`. Each `test` receives the
 * lowercased basename of a path.
 */
export const SENSITIVE_BASENAME_MATCHERS = [
  { description: ".env*", test: (base) => base.startsWith(".env") },
  { description: "*.pem", test: (base) => base.endsWith(".pem") },
  { description: "*key*", test: (base) => base.includes("key") },
  { description: "*credential*", test: (base) => base.includes("credential") },
];

/**
 * Bash command rules that stay with the user whatever else is true. Each
 * entry: `rule` (the logged rule id), `description`, and a `test` that
 * receives the full command string.
 */
export const DANGEROUS_BASH_RULES = [
  {
    rule: "defer.bash.rm-recursive-force",
    description: "rm -rf / rm -fr with any target (also -r -f and --recursive --force)",
    test: (command) => matchRmRecursiveForce(command),
  },
  {
    rule: "defer.bash.git-push-force",
    description: "git push with --force, --force-with-lease or -f",
    test: (command) => segments(command).some((segment) =>
      /(^|\s)git\s+push(\s|$)/.test(segment)
      && /(^|\s)(--force(-with-lease)?|-f)(\s|$)/.test(segment)),
  },
  {
    rule: "defer.bash.git-reset-hard",
    description: "git reset --hard",
    test: (command) => segments(command).some((segment) =>
      /(^|\s)git\s+reset\b/.test(segment) && /(^|\s)--hard(\s|$)/.test(segment)),
  },
  {
    rule: "defer.bash.dd",
    description: "dd",
    test: (command) => /(^|\s)dd(\s|$)/.test(command),
  },
  {
    rule: "defer.bash.mkfs",
    description: "mkfs (any filesystem variant)",
    test: (command) => /(^|\s)mkfs(\.\w+)?(\s|$)/.test(command),
  },
  {
    rule: "defer.bash.chmod-chown-R-outside-home",
    description: "chmod -R / chown -R with an absolute target outside $HOME",
    test: (command) => matchRecursiveChmodChownOutsideHome(command),
  },
  {
    rule: "defer.bash.pipe-to-shell",
    description: "curl or wget piped into sh or bash (sudo in between does not help)",
    test: (command) => /(^|\s)(curl|wget)\b[\s\S]*\|\s*(sudo\s+)?(\S*\/)?(ba)?sh(\s|$)/.test(command),
  },
  {
    rule: "defer.bash.sudo",
    description: "sudo",
    test: (command) => /(^|\s)sudo(\s|$)/.test(command),
  },
  {
    rule: "defer.bash.sensitive-path",
    description: "command referencing a sensitive path — the path rule read over commands",
    test: (command) => commandTouchesSensitivePath(command),
  },
];

// ---------------------------------------------------------------------------
// PURE HELPERS.
// ---------------------------------------------------------------------------

/** The reason prefix an escalation ask carries (escalation.ts:253-255). */
const ESCALATION_REASON = /^escalate sandbox to ([a-z-]+)(?=[\s:]|$)/u;

/** File headers of the apply_patch patch format (fs-patch/src/parse.ts:12-15). */
const PATCH_FILE_HEADERS = [
  "*** Add File: ",
  "*** Update File: ",
  "*** Delete File: ",
  "*** Move to: ",
];

/** Split a command into pipeline/chain segments (`|`, `;`, `&`, newline). */
export function segments(command) {
  return String(command).split(/[|;&\n]+/);
}

/**
 * The sandbox mode an approval request escalates to, or undefined when the
 * reason is not a sandbox escalation ask. Matches both the plain reason
 * (`escalate sandbox to <mode>: ...`) and the remote-host form
 * (`escalate sandbox to <mode> on <host> in <dir>: ...`).
 */
export function escalationMode(reason) {
  if (typeof reason !== "string") return undefined;
  const match = ESCALATION_REASON.exec(reason);
  return match === null ? undefined : match[1];
}

/**
 * Expand a leading `~` to $HOME. Absolute paths are normalized (`.` and `..`
 * resolve: `/home/x/./../y/../../etc/z` reads as `/etc/z`), so a `..`
 * segment cannot smuggle a target outside $HOME past the containment
 * checks; relative paths resolve to undefined (unresolvable without a cwd).
 */
export function resolvePath(target) {
  if (typeof target !== "string" || target.length === 0) return undefined;
  if (target === "~") return homedir();
  if (target.startsWith("~/")) return path.join(homedir(), target.slice(2));
  if (target.startsWith("/")) return path.resolve(target);
  return undefined;
}

/** True when the target resolves to $HOME itself or a path below it. */
export function isInsideHome(target) {
  const resolved = resolvePath(target);
  if (resolved === undefined) return false;
  const home = homedir();
  return resolved === home || resolved.startsWith(home + path.sep);
}

/** True when the target resolves to an absolute path that is not inside $HOME. */
export function isOutsideHome(target) {
  const resolved = resolvePath(target);
  return resolved !== undefined && !isInsideHome(resolved);
}

/**
 * True for paths under a sensitive $HOME directory (SENSITIVE_HOME_DIRS) or
 * with a sensitive basename (SENSITIVE_BASENAME_MATCHERS). Relative paths
 * are checked by basename only.
 */
export function isSensitivePath(target) {
  if (typeof target !== "string" || target.trim().length === 0) return false;
  const resolved = resolvePath(target);
  if (resolved !== undefined) {
    for (const dir of SENSITIVE_HOME_DIRS) {
      const prefix = path.join(homedir(), dir);
      if (resolved === prefix || resolved.startsWith(prefix + path.sep)) return true;
    }
  }
  // The basename matchers run over the raw target and the normalized path:
  // `.` and `..` segments can hide a sensitive basename from a raw-only
  // check, and normalization can reveal one.
  const candidates = [target];
  if (resolved !== undefined && resolved !== target) candidates.push(resolved);
  return candidates.some((candidate) => {
    const base = path.basename(candidate).toLowerCase();
    return SENSITIVE_BASENAME_MATCHERS.some((matcher) => matcher.test(base));
  });
}

/**
 * The file paths an apply_patch `input` touches (Add/Update/Delete/Move
 * headers), or undefined when the text carries no file header.
 */
export function patchFilePaths(input) {
  if (typeof input !== "string") return undefined;
  const paths = [];
  for (const line of input.split("\n")) {
    for (const header of PATCH_FILE_HEADERS) {
      if (line.startsWith(header)) {
        const target = line.slice(header.length).trim();
        if (target.length > 0) paths.push(target);
        break;
      }
    }
  }
  return paths.length > 0 ? paths : undefined;
}

/**
 * True when a bash command references a sensitive path. The path rule is
 * read over commands: every path-like token (absolute, ~-rooted, relative
 * with a slash, or a bare `.env*`) is checked with {@link isSensitivePath}.
 * Plain words ("key", "monkey") are not paths and never match.
 */
export function commandTouchesSensitivePath(command) {
  return String(command)
    .split(/[\s;|&()'"`<>]+/)
    .some((token) => {
      if (token.length === 0) return false;
      const pathLike = token.startsWith("/") || token.startsWith("~")
        || token.startsWith("./") || token.startsWith("../") || token.includes("/");
      if (!pathLike && !token.startsWith(".env")) return false;
      return isSensitivePath(token);
    });
}

// ---------------------------------------------------------------------------
// BASH ESCALATION SAFETY.
//
// A danger-full-access bash escalation carries no target path, so the command
// itself is the target. `judgeBashEscalation` parses it (shell-quote aware,
// conservative) and decides whether every path-like token stays inside $HOME.
// Dangerous commands never reach it: DANGEROUS_BASH_RULES runs first in
// decideRequest (condition a of the rule).
// ---------------------------------------------------------------------------

/** Marks a character the tokenizer escaped, so expansion keeps it literal. */
const SHELL_ESCAPE = "\u0000";

/**
 * Judge a danger-full-access bash escalation.
 *
 * Allows (`allow.bash-escalation-inside-home`) only when ALL of these hold:
 *   a) the command matches none of DANGEROUS_BASH_RULES — the caller checks
 *      that before calling this (decideRequest step 1b);
 *   b) no path-like token (nor any variable assigned a path-like value) refers
 *      to a sensitive path (isSensitivePath);
 *   c) every path-like token resolves inside $HOME after expanding `~`, $HOME
 *      and same-command `VAR=value` assignments; variables that cannot be
 *      resolved defer;
 *   d) no redirection or argument targets an absolute path outside $HOME
 *      (redirect targets are path-like tokens, so c covers d);
 *   e) commands with no path-like tokens at all pass c/d.
 *
 * A path-like token starts with /, ~, ./ or ../, or contains a / and an
 * extension. Anything that does not parse (unbalanced quotes, command
 * substitution, subshells, heredocs) defers as `defer.bash-unparseable`.
 *
 * Relative path tokens resolve against a base directory: the session cwd
 * (`sessionCwd`, when the caller knows it) or the target of a `cd <path>`
 * segment that resolves inside $HOME. A resolved path must still pass the
 * sensitive check and stay inside $HOME. With no base directory a relative
 * token defers, as before. The /dev pseudo-paths (/dev/null, /dev/stdout,
 * /dev/stderr, /dev/fd/N) are harmless and never read as outside $HOME.
 * @param command - the bash command string.
 * @param [sessionCwd] - the session's working directory, when known.
 * @returns `{ ok: true }` when safe to allow once, else `{ ok: false, rule }`.
 */
export function judgeBashEscalation(command, sessionCwd) {
  const parsed = tokenizeShellCommand(command);
  if (parsed === undefined) return { ok: false, rule: "defer.bash-unparseable" };
  const vars = new Map();
  // Base directory for relative tokens: the session cwd, moved by every
  // `cd <path>` segment that resolves inside $HOME. undefined = unknown.
  let baseDir =
    typeof sessionCwd === "string" && sessionCwd.startsWith("/")
      ? sessionCwd
      : undefined;
  for (const segment of parsed) {
    if (segment.length === 0) continue;
    // Assignment prefixes at the head of a segment: `F=x cmd args`.
    let at = 0;
    while (at < segment.length && segment[at].kind === "word") {
      const assignment = /^([A-Za-z_][A-Za-z0-9_]*)=([\s\S]*)$/.exec(segment[at].raw);
      if (assignment === null) break;
      const expanded = expandShellWord(assignment[2], vars);
      if (!expanded.ok) return { ok: false, rule: "defer.escalation-target-unknown" };
      const verdict = judgePathValue(expanded.value, baseDir);
      if (!verdict.ok) return verdict;
      vars.set(assignment[1], expanded.value);
      at += 1;
    }
    // A `cd <path>` segment moves the base directory for later segments. A
    // target that cannot be expanded, or does not resolve inside $HOME,
    // defers with the existing rule names.
    if (
      at === 0 &&
      segment[0]?.kind === "word" &&
      segment[0].raw === "cd" &&
      segment.length >= 2 &&
      segment[1].kind === "word"
    ) {
      const expanded = expandShellWord(segment[1].raw, vars);
      if (!expanded.ok) return { ok: false, rule: "defer.escalation-target-unknown" };
      const verdict = judgeCwdTarget(expanded.value, baseDir);
      if (!verdict.ok) return verdict;
      baseDir = verdict.value;
      at = 2; // the target is consumed; further words are checked normally.
    } else if (
      // A bare `cd` goes to $HOME, which is inside $HOME by definition.
      at === 0 &&
      segment.length === 1 &&
      segment[0]?.kind === "word" &&
      segment[0].raw === "cd"
    ) {
      baseDir = homedir();
      continue;
    }
    // Every remaining word, and every redirection target, is path-checked.
    for (; at < segment.length; at += 1) {
      const expanded = expandShellWord(segment[at].raw, vars);
      if (!expanded.ok) return { ok: false, rule: "defer.escalation-target-unknown" };
      const verdict = judgePathValue(expanded.value, baseDir);
      if (!verdict.ok) return verdict;
    }
  }
  return { ok: true };
}

/**
 * Resolve a `cd` target: it must be inside $HOME and not a sensitive path, so
 * the base directory the command moves to is one the rest of the judge
 * accepts. Flags (`cd -`) cannot be resolved and defer.
 */
function judgeCwdTarget(value, baseDir) {
  if (value.length === 0 || value.startsWith("-")) {
    return { ok: false, rule: "defer.escalation-target-unknown" };
  }
  let target = value;
  if (!target.startsWith("/")) {
    if (baseDir === undefined) return { ok: false, rule: "defer.escalation-target-unknown" };
    target = path.resolve(baseDir, target);
  }
  if (isSensitivePath(target)) return { ok: false, rule: "defer.bash.sensitive-path" };
  if (!isInsideHome(target)) return { ok: false, rule: "defer.escalation-outside-home" };
  return { ok: true, value: target };
}

/**
 * Check one expanded word: sensitive path → defer; a /dev pseudo-path →
 * harmless; absolute path outside $HOME → defer; a relative path resolves
 * against `baseDir` when one is known, and the resolved path must still pass
 * the sensitive check and stay inside $HOME. Without a base directory a
 * relative path defers (conservative). Non-path-like words pass.
 */
function judgePathValue(value, baseDir) {
  if (!isPathLikeToken(value)) return { ok: true };
  if (isSensitivePath(value)) return { ok: false, rule: "defer.bash.sensitive-path" };
  if (isHarmlessDevPath(value)) return { ok: true };
  if (value.startsWith("/")) {
    return isInsideHome(value)
      ? { ok: true }
      : { ok: false, rule: "defer.escalation-outside-home" };
  }
  if (baseDir === undefined) return { ok: false, rule: "defer.escalation-target-unknown" };
  const resolved = path.resolve(baseDir, value);
  if (isSensitivePath(resolved)) return { ok: false, rule: "defer.bash.sensitive-path" };
  return isInsideHome(resolved)
    ? { ok: true }
    : { ok: false, rule: "defer.escalation-outside-home" };
}

/**
 * True for the /dev pseudo-paths that are never "outside $HOME": /dev/null,
 * /dev/stdout, /dev/stderr and /dev/fd/N.
 */
function isHarmlessDevPath(value) {
  return /^\/dev\/(null|stdout|stderr)$/.test(value) || /^\/dev\/fd\/\d+$/.test(value);
}

/**
 * True for tokens that name a filesystem path: they start with /, ~, ./ or
 * ../, or contain a / and an extension. `scheme://` URLs are not filesystem
 * paths and never match.
 */
function isPathLikeToken(value) {
  if (value.length === 0) return false;
  if (/^[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(value)) return false;
  if (value.startsWith("/") || value.startsWith("~")
    || value.startsWith("./") || value.startsWith("../")) return true;
  const base = value.slice(value.lastIndexOf("/") + 1);
  return value.includes("/") && /\.[A-Za-z0-9]+$/.test(base);
}

/**
 * Expand one token's shell syntax against the same-command assignments:
 * a leading `~`, `$HOME`, `$VAR` and `${VAR}` resolve; an escaped character
 * (SHELL_ESCAPE sentinel from the tokenizer) stays literal. `$1`, bare `$`
 * and unknown variables are unresolvable → `{ ok: false }`.
 */
function expandShellWord(raw, vars) {
  let out = "";
  let i = 0;
  while (i < raw.length) {
    const c = raw[i];
    if (c === SHELL_ESCAPE) {
      if (i + 1 >= raw.length) return { ok: false };
      out += raw[i + 1];
      i += 2;
      continue;
    }
    if (c === "~" && i === 0) {
      if (raw.length === 1 || raw[1] === "/") {
        out += homedir();
        i += 1;
        continue;
      }
      return { ok: false }; // `~user` forms: not ours to resolve.
    }
    if (c === "$") {
      if (raw[i + 1] === "{") {
        const end = raw.indexOf("}", i + 2);
        if (end === -1) return { ok: false };
        const name = raw.slice(i + 2, end);
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) return { ok: false };
        const value = lookupShellVar(name, vars);
        if (value === undefined) return { ok: false };
        out += value;
        i = end + 1;
        continue;
      }
      const match = /^\$([A-Za-z_][A-Za-z0-9_]*)/.exec(raw.slice(i));
      if (match === null) return { ok: false }; // bare `$` or `$1`: unresolvable.
      const value = lookupShellVar(match[1], vars);
      if (value === undefined) return { ok: false };
      out += value;
      i += match[0].length;
      continue;
    }
    out += c;
    i += 1;
  }
  return { ok: true, value: out };
}

/** $HOME comes from the environment; other names from the command's assignments. */
function lookupShellVar(name, vars) {
  if (name === "HOME") return homedir();
  return vars.get(name);
}

/**
 * Split a command into unquoted segments (`|`, `;`, `&`, newline) and tokens,
 * honouring single quotes, double quotes and backslash escapes. Returns
 * `[{ kind: "word" | "redirect", raw }]` per segment, or undefined when the
 * command does not parse: unbalanced quotes, command substitution `$(`,
 * subshell parentheses, backticks, comments or heredocs.
 */
function tokenizeShellCommand(command) {
  if (typeof command !== "string" || command.length === 0) return undefined;
  if (command.includes("`") || command.includes("$(")) return undefined;
  const segments = [[]];
  let i = 0;
  while (i < command.length) {
    const c = command[i];
    if (c === " " || c === "\t" || c === "\r") { i += 1; continue; }
    if (c === "|" || c === ";" || c === "&" || c === "\n") {
      // `&&`, `||`, `;;` collapse into the empty segment, dropped later.
      segments.push([]);
      i += 1;
      continue;
    }
    if (c === "(" || c === ")" || c === "#") return undefined;
    if (c === ">" || c === "<") {
      let op = c;
      i += 1;
      while (command[i] === c && op.length < 3) { op += c; i += 1; }
      if (op.startsWith("<<")) return undefined; // heredoc: body not parsed.
      if (command[i] === "&") { op += "&"; i += 1; } // `>&2` fd duplication.
      while (isShellWhitespace(command[i])) i += 1; // `> file` and `>file`.
      const target = readShellWord(command, i);
      if (target === undefined) return undefined;
      segments[segments.length - 1].push({ kind: "redirect", raw: target.raw });
      i = target.end;
      continue;
    }
    const word = readShellWord(command, i);
    if (word === undefined) return undefined;
    segments[segments.length - 1].push({ kind: "word", raw: word.raw });
    i = word.end;
  }
  return segments;
}

/**
 * Read one word starting at `start` (quote-aware), returning `{ raw, end }`
 * or undefined when it cannot be read (unbalanced quote, `$(`, subshell).
 * Escaped characters are stored as SHELL_ESCAPE + the escaped character.
 */
function readShellWord(command, start) {
  let i = start;
  let raw = "";
  let started = false;
  while (i < command.length) {
    const c = command[i];
    if (isShellWhitespace(c)) break;
    if (c === "'" || c === '"') {
      const section = readShellQuoted(command, i);
      if (section === undefined) return undefined;
      raw += section.text;
      i = section.end;
      started = true;
      continue;
    }
    if (c === "\\") {
      if (i + 1 >= command.length) return undefined;
      raw += SHELL_ESCAPE + command[i + 1];
      i += 2;
      started = true;
      continue;
    }
    if (c === "|" || c === ";" || c === "&" || c === "\n" || c === "<" || c === ">") break;
    if (c === "(" || c === ")") return undefined; // subshell: not parsed.
    if (c === "$" && command[i + 1] === "(") return undefined; // command substitution.
    raw += c;
    i += 1;
    started = true;
  }
  if (!started) return undefined;
  return { raw, end: i };
}

/**
 * Read a quoted section starting at `start`. Single quotes are literal — but
 * `$` and a leading `~` are escaped so expansion keeps them literal. Inside
 * double quotes, backslash escapes `$ " \`` and the expansion of `$VAR` is
 * left to expandShellWord. Returns `{ text, end }` or undefined when the
 * quote is unbalanced.
 */
function readShellQuoted(command, start) {
  const quote = command[start];
  if (quote === "'") {
    let i = start + 1;
    let text = "";
    while (i < command.length && command[i] !== "'") {
      text += command[i] === "$" ? SHELL_ESCAPE + "$" : command[i];
      i += 1;
    }
    if (i >= command.length) return undefined; // unbalanced.
    if (text.startsWith("~")) text = SHELL_ESCAPE + text; // literal `~'…'`.
    return { text, end: i + 1 };
  }
  // Double quotes.
  let i = start + 1;
  let text = "";
  while (i < command.length) {
    const c = command[i];
    if (c === '"') return { text, end: i + 1 };
    if (c === "\\" && i + 1 < command.length && "$\\\"`".includes(command[i + 1])) {
      text += SHELL_ESCAPE + command[i + 1];
      i += 2;
      continue;
    }
    text += c;
    i += 1;
  }
  return undefined; // unbalanced.
}

function isShellWhitespace(c) {
  return c === " " || c === "\t" || c === "\r";
}

/**
 * True when any segment runs `rm` with both recursive and force flags
 * (`-rf`, `-fr`, `-r -f`, combined short flags, `--recursive --force`).
 */
function matchRmRecursiveForce(command) {
  for (const segment of segments(command)) {
    const tokens = segment.split(/\s+/);
    const at = tokens.indexOf("rm");
    if (at === -1) continue;
    let recursive = false;
    let force = false;
    for (const token of tokens.slice(at + 1)) {
      if (token === "--") break;
      if (token.startsWith("--")) {
        if (token.startsWith("--recursive")) recursive = true;
        else if (token.startsWith("--force")) force = true;
        continue;
      }
      if (token.startsWith("-") && token.length > 1) {
        if (token.includes("r")) recursive = true;
        if (token.includes("f")) force = true;
        continue;
      }
      break;
    }
    if (recursive && force) return true;
  }
  return false;
}

/**
 * True when any segment runs `chmod -R` or `chown -R` with an absolute
 * target outside $HOME. Relative targets (a project directory) are assumed
 * to stay inside the workspace and do not match.
 */
function matchRecursiveChmodChownOutsideHome(command) {
  for (const segment of segments(command)) {
    const tokens = segment.split(/\s+/);
    const at = tokens.findIndex((token) => token === "chmod" || token === "chown");
    if (at === -1) continue;
    let recursive = false;
    const targets = [];
    for (const token of tokens.slice(at + 1)) {
      if (token === "-R" || token === "--recursive" || /^-\w*R\w*$/.test(token)) {
        recursive = true;
        continue;
      }
      if (token.startsWith("-")) continue;
      targets.push(token);
    }
    if (!recursive) continue;
    if (targets.some((target) => isOutsideHome(target))) return true;
  }
  return false;
}
