# TOGGLES.md — what is on by default and how to turn the heavy stuff on (2026-12-10)

Working branches: `fast-default` (local-llm-lab) and `fast-start` (biblioteca). Everything heavy is opt-in.

| Feature | By default | How to turn it on |
|---|---|---|
| Report template + visual render loop (scratch/answer.md + render_answer.py + read_image) | OFF: answers are direct | Juan's message contains `#informe` (rule 16 of ~/.dsh/AGENTS.md) |
| Biblioteca: MCP server `library_server.py` + `dsh-biblioteca-cue` | OFF in the default preset `standard-light-qwen4` | Pick the preset `completo-qwen4` (Standard Light · Qwen4 · completo) in the app |
| Tree auto-update at biblioteca server start | OFF | Environment variable `BIBLIOTECA_ARBOL_AUTOUPDATE=1` when starting the server, or manually: `.venv/bin/python src/arbol_update.py` (in ~/biblioteca) |

## How to undo everything

Backups created before editing (files outside the repos):

- `~/.dsh/AGENTS.md.bak-20261210-fast`
- `~/.local/share/deepseek-harness/profiles/desktop/cordis.patch.yml.bak-20261210-fast`
- `~/.local/share/deepseek-harness/profiles/desktop/package.json.bak-20261210-fast`

To revert: restore those three files over their originals (`cp <bak> <file>`), and in the repos
go back to `main` (`git checkout main` in ~/local-llm-lab and ~/biblioteca; the commits stay on
`fast-default` and `fast-start`). Then restart the dsh app.