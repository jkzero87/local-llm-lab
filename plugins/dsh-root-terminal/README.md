# dsh-root-terminal

A dsh desktop plugin that gives the agent one tool, `run_as_root(command, reason)`, for the few jobs that need root
(apt, system services, files under /etc). The agent's bash tool runs in a sandbox that blocks `sudo`; this tool does not
open that sandbox. It asks the human instead.

## How it works

1. The plugin writes the command to a private job folder (`$XDG_RUNTIME_DIR`, mode 0700), so quoting never breaks it.
2. It opens a terminal window (`gnome-terminal` by default, configurable with `argv`) running `bin/root-run.sh`, which
   shows the reason and the exact command.
3. The human reads it and types the sudo password **in that window**. The password goes from the keyboard to `sudo`;
   it never reaches the plugin or the model. `sudo -k` runs first, so the password is always asked.
4. The plugin watches the job folder and returns one of:

| status | meaning |
|---|---|
| `done` | finished; exit code and the last 200 lines of output |
| `rejected` | window closed before the password: nothing ran |
| `interrupted` | window closed after the password: the command may have run partially |
| `auth_failed` | sudo did not accept the password: nothing ran |
| `not_opened` | no window opened within 60 s: nothing ran |
| `timeout` / `aborted` | no result after 30 min / call cancelled |

## Safety

- Registered only inside the desktop app (`process.versions.electron`). Headless runs never get the tool.
- No dsh imports: the tool is a plain object in the shape shared by dsh-tools 0.1.7 and 0.2.x, so app updates do not break it.

## Tests

`node --test test/*.test.mjs` (38 tests; fake `sudo`, no window, no password needed).
