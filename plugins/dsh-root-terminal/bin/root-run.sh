#!/usr/bin/env bash
# root-run.sh <jobdir> — runs inside the terminal window opened by dsh-root-terminal.
# jobdir holds: command (bash script text), reason (one line).
# Writes: pid (at start), approved (password accepted) or auth_failed, output.log, exit_code (atomically, at the end).
# The password is typed by the human into sudo in this window; it never passes through the plugin.
# The command runs under `script`, so it gets a real terminal (apt and friends must not be stopped for touching the
# terminal from a pipe) and its output is still recorded in output.log.
set -u
job="$1"
SUDO="${ROOT_RUN_SUDO:-sudo}"
B=$'\e[1m'; CY=$'\e[1;36m'; YE=$'\e[1;33m'; GR=$'\e[1;32m'; RD=$'\e[1;31m'; N=$'\e[0m'
echo "$$" > "$job/pid"
echo "${CY}== dsh agent asks to run a command as root ==${N}"
echo "${YE}Reason: $(cat "$job/reason")${N}"
echo "${CY}--- command ---${N}"
printf '%s' "$GR"; cat "$job/command"; printf '%s' "$N"
echo "${CY}---------------${N}"
echo "${RD}If you do not agree, close this window.${N}"
printf '%s' "$B"
"$SUDO" -k
if ! "$SUDO" -v; then
  : > "$job/auth_failed"
  echo "${RD}== sudo did not accept the password. Nothing was run. Press Enter to close ==${N}"
  read -r _ || true
  exit 1
fi
: > "$job/approved"
"$SUDO" script -q -e -c "bash $(printf '%q' "$job/command")" "$job/output.log"
code=$?
# output.log as recorded by script: drop its header/footer lines and the terminal's carriage returns
if [ -f "$job/output.log" ]; then
  sed -e 's/\r$//' -e '1{/^Script started on /d;}' -e '/^Script done on /d' "$job/output.log" | sed -e '${/^$/d;}' > "$job/output.clean" \
    && mv -f "$job/output.clean" "$job/output.log"
fi
echo "$code" > "$job/exit_code.tmp" && mv "$job/exit_code.tmp" "$job/exit_code"
if [ "$code" -eq 0 ]; then color="$GR"; else color="$RD"; fi
echo "${N}${color}== finished with exit code $code. Press Enter to close ==${N}"
read -r _ || true
