# Harness (dsh) issues that look like model issues

dsh = DeepSeek Harness (Node.js, Cordis plugin kernel, MIT). Used through the desktop app (Linux port); live config: `~/.local/share/deepseek-harness/profiles/desktop/cordis.patch.yml` (provider `llamacpp-local` → `http://127.0.0.1:8092/v1`, vision provider `llamacpp-vision` → imgproxy 8091). The old global npm install and `~/.dsh/profiles/web` are obsolete since 2026-11-06.

| Symptom | Real cause | Fix / status |
|---|---|---|
| "Output token limit reached" | context exhaustion (`truncated = 1` in server log) | align `contextWindow` with `-c` |
| Model thinks it's July 2026 and builds wrong conclusions on it | **dsh injects no current date**; model invents one and later "quotes" it as context | put the date in every prompt; candidate plugin (register a `date` variable, day granularity) |
| Effort selector changes nothing | selector is recorded but never reaches the llama.cpp template | set `--reasoning-effort` on the server |
| Image attachment → 400 `failed to decode webp buffer`, and every later turn fails | UI re-encodes large images (>~0.5–1 MB) to webp; llama.cpp can't decode it; webp stays in history | `~/bin/imgproxy.py` on 8091 rewrites to PNG; open a new session after a webp error |
| Search fails with "no API key" | native search uses DeepSeek's paid cloud API; installing a provider doesn't select it | dsh-free-search + `web.searchProvider` set; ddg rate-limited, bing works |
| Session takes 3 h | compaction loop: summaries are expensive *generation* (152k tokens of summaries in one session), compaction deletes a file the model re-reads | fixed in fork `github.com/jkzero87/dsh-compaction-select` (19/19 clean compactions, flat 12–15k floor) |
| Agent deletes/edits things nobody asked for | permission model is a boundary (where), not consent (whether); "cleanup" smells trigger `rm -rf` / `sed -i` | scope every task explicitly; consent plugin (`apply_pending` idea) pending |
| Big cold prompt killed after 5 min | `pi-ai stream idle timeout after 300000ms` | larger -ub or raise the timeout |
| `preserve_thinking` has no effect | adapter never sends `chat_template_kwargs` nor returns `reasoning_content` | candidate plugin |
| bash writes `/tmp/x`, read tool can't find it | sandbox gives bash a different /tmp | work inside the workspace |
| Skill announced but missing (`file-pdf`) | stale skill registry | — |

## Preset costs (prompt tokens before any work, Aug 2026)

Minimal ~1,130 · Standard ~7,771 · PTC ~9,049. The daily preset is `standard-light`.

## Benchmarking dsh

- Headless dsh skips the preset registry → it does not reproduce the desktop setup. The daily-work bench (`~/dailywork-bench/bench_run.py`, Nov 30) serves a bench copy of the desktop profile with `dsh web --no-open` and drives sessions over its local API (approvals `never`, Electron version spoofed so the profile picks desktop settings).
- Session logs: `session.v3.jsonl.zstd`; count with `zstd -dc f | python3 script.py` (write the script to a file; heredoc + pipe collide on stdin). Use `isError` for tool errors. `request/header` shows provider/model/effort (camelCase `reasoningEffort`).
