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
 *   2. ALLOW_ONCE_TOOLS with no rule above matching are allowed once.
 *   3. Everything else stays with the user (no decision).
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
 * Expand a leading `~` to $HOME. Absolute paths pass through; relative
 * paths resolve to undefined (unresolvable without a cwd).
 */
export function resolvePath(target) {
  if (typeof target !== "string" || target.length === 0) return undefined;
  if (target === "~") return homedir();
  if (target.startsWith("~/")) return path.join(homedir(), target.slice(2));
  if (target.startsWith("/")) return target;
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
  const base = path.basename(target).toLowerCase();
  return SENSITIVE_BASENAME_MATCHERS.some((matcher) => matcher.test(base));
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
