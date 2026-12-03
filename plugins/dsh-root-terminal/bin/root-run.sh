#!/usr/bin/env bash
# root-run.sh <jobdir> — runs inside the terminal window opened by dsh-root-terminal.
# jobdir holds: command (bash script text), reason (one line).
# Writes: pid (at start), approved (password accepted) or auth_failed, output.log, exit_code (atomically, at the end).
# The password is typed by the human into sudo in this window; it never passes through the plugin.
set -u
job="$1"
SUDO="${ROOT_RUN_SUDO:-sudo}"
echo "$$" > "$job/pid"
echo "== dsh agent asks to run a command as root =="
echo "Reason: $(cat "$job/reason")"
echo "--- command ---"
cat "$job/command"
echo "---------------"
echo "If you do not agree, close this window."
"$SUDO" -k
if ! "$SUDO" -v; then
  : > "$job/auth_failed"
  echo "== sudo did not accept the password. Nothing was run. Press Enter to close =="
  read -r _ || true
  exit 1
fi
: > "$job/approved"
"$SUDO" bash "$job/command" 2>&1 | tee "$job/output.log"
code=${PIPESTATUS[0]}
echo "$code" > "$job/exit_code.tmp" && mv "$job/exit_code.tmp" "$job/exit_code"
echo "== finished with exit code $code. Press Enter to close =="
read -r _ || true
