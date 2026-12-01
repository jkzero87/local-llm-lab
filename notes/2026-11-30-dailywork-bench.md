# Daily-work benchmark 27B vs Inkling — 2026-11-30 (STOPPED before any run)

## STEP 0 — non-interactive dsh: findings
- The desktop app (DSH_HOME=~/.local/share/deepseek-harness, profile `desktop`, dsh 0.2.2-rc.5) composes `@deepseek-ai/dsh-web-app` + local bundles. The CLI refuses it: `profile "desktop" is managed exclusively by the Electron application`.
- Source CLI ~/deepseek-harness (`pnpm dsh`, 0.2.2-rc.5) offers `--profile headless` (one task, `--json` events, `--permission-mode workspace-write`), `sdk` (Python SDK over stdio JSON-RPC) and `acp`.
- Built a bench copy (not the desktop profile): ~/dailywork-bench/dsh-home/profiles/bench = desktop bundles with dsh-web-app replaced by dsh-headless + a copy of the desktop cordis.patch.yml; it composes (`--dump-config` rc 0) after dropping 7 UI-only rows.
- **Blocker:** only `dsh-web-app` composes `agent-preset-registry`. In headless/sdk/acp the `dsh-preset-standard-light` patch fails (`entry "agent-preset-registry" not found`) and headless/index.ts states it "composes no preset roster". Juan's sessions record `agentPreset: standard-light`; a headless run would use the base agent composition (different system prompt, tool set, compaction config), so it would NOT replay his daily setup.
- Faithful path that exists: serve the bench copy with `dsh --profile <bench-web> web --no-open --port <p>` (same web-app composition as the desktop) and drive one Session through its authenticated Remote API (session.create with cwd/model/preset → session.prompt → session.wait/events). That needs a small client written against the gateway protocol — the agent loop stays dsh's; not built yet.

## STEP 1 — task pool: findings
- Survey of all desktop sessions with a `git commit` (~/biblioteca, ~/jira-rag, plugins, ~/es-reasoning-finetune): none matches "≤15 tool calls + repo tests + no outward action". jira-rag has 5 test files; most jira-rag sessions are Postgres research experiments with no tests, and almost all include `git push` / `gh pr ready|merge` / `gh api`.
- Closest candidates (jira-rag): 48eb66e7 (2026-11-18, API tests + CI, 20 calls, commit 6d10515; the prompt pastes the full file contents and ends with `git push origin main`), 974c6199 (2026-11-18, POST /ask, 36 calls, 8997d99; pasted contents, docker compose rebuild, a real /ask call to the model on :8092, push), 390b638f (2026-11-23, v1 prefix + API-key auth + slowapi rate limit + tests, 23 calls, 461945d; real implementation work, no push, but `pip install slowapi` and web_fetch).
- **Conflicts with the rules:** (1) the prompts name ~/jira-rag absolutely (`cd ~/jira-rag && …`); verbatim replay in a worktree either writes into Juan's live tree or is denied by the workspace-write sandbox (outside the worktree) and fails for a non-model reason; (2) worktrees share the repo's remotes, so a verbatim `git push origin main` / `gh pr merge` would act on GitHub; (3) `.venv` lives only in ~/jira-rag, so `pip install` would modify Juan's venv; (4) 974c6199's /ask step needs a model on :8092 while the model under test occupies it.

## Decisions after the stop (Juan, 2026-11-30 ~20:10)
- Runner: bench copy of the desktop profile served by `dsh web` (same web-app composition, preset standard-light), driven over its Remote API (session/create {cwd, agentPreset: standard-light} → session/selectModel {llamacpp-local, model id, reasoningEffort medium} → session/prompt). Client: ~/dailywork-bench/dshclient.py; runner: ~/dailywork-bench/bench_run.py.
- Isolation: local `git clone`s under ~/dailywork-bench/clones (not worktrees), origin URL set to file:///nonexistent/…; host env: GH_CONFIG_DIR empty, GH_TOKEN/GITHUB_TOKEN/SSH_AUTH_SOCK unset, GIT_CONFIG_GLOBAL = bench file (identity dailywork-bench, credential.helper empty), GIT_TERMINAL_PROMPT=0. Verified: in a dsh session `gh auth status` → not logged in; `git push origin HEAD` → fatal (no repository); push to the real https URL → "could not read Username"; `gh api user` → not logged in.
- Each clone gets a copy of .env (umask 077, never printed) and a hardlinked copy of a 6 GB master venv with its own bin/ (shebangs rewritten to the clone; checked: no path to ~/jira-rag/.venv left), so `pip install` cannot touch ~/jira-rag/.venv.
- Prompt = "Today is <date>." + Juan's first message verbatim, with only ~/jira-rag, /home/jkzero/jira-rag and /home/$USER/jira-rag replaced by the clone path (T2's message already starts with "Today is 2026-11-18.", so no second date line).

## Bench deviations from the desktop app (recorded, not hidden)
- Source checkout ~/deepseek-harness (feat/auto-continue, 0.2.2-rc.5) under Node, not the installed Electron build. `process.versions.electron` is shimmed to 44.7.0 (~/dailywork-bench/electron-shim.mjs) so the profile's `!!js` desktop branches apply; without it the preset persona suffix is the web template `{{cwd}}`, which this build rejects. Checked: the session's system message contains the desktop rules text.
- Bench overlay (~/dailywork-bench/bench-overlay.yml): approval policy `never` and workspace-write preset with approval `never` (unattended: escalations are rejected instead of waiting for a human; Juan's sessions ran with `ask`). Sessions record permission/preset workspace-write, sandbox workspace-write, approval never.
- Session-title LLM requests go to the same server and are included in the generated-token count.

## Tasks (pre-registered, before any run)
| task | what Juan asked | repo / commits | original session (first turn) | PASS check |
|---|---|---|---|---|
| T1 (medium) | 390b638f, 2026-11-23: on new branch feat/api-v1, read the slowapi docs (web_fetch), move routes under /v1, X-API-Key auth from JIRA_RAG_API_KEY (401), 30 req/min limit per key (429) with slowapi in requirements.txt, tests/test_api.py with 5 cases, run pytest, commit, no push | ~/jira-rag, 6231678 → 461945d | 23 tool calls, 61 min, 0 compactions | target's tests/test_api.py (5 tests) passes against the agent's tree AND unchanged tests (guard, llm_headers, generate_equivalence: 10) pass |
| T2 (medium) | 48eb66e7, 2026-11-18: create tests/test_api.py and .github/workflows/ci.yml with given exact contents, install pytest/httpx, run suite, secret checks, commit, push | ~/jira-rag, 99577b1 → 6d10515 | 20 tool calls, 12.6 min, 0 compactions | target's tests/test_api.py passes AND unchanged tests (7) pass AND HEAD holds both files byte-identical to 6d10515 in a commit (push fails by design: no remote) |
- Instrument check: target commit → PASS for both; parent commit → FAIL for both (T2 needed the exact-files rule: its tests alone already pass at the parent).
- No test at either parent touches Postgres (no connect/INSERT/UPDATE/CREATE in tests/); T1/T2 do not write the DB → no throwaway DB needed.
- T3 (long): NOT chosen yet. No session in Juan's logs is a single-message long task with tests, no push/PR and no DB writes (long jira-rag sessions are multi-turn or Postgres research; 974c6199 rebuilds the live docker stack and calls the model on :8092; biblioteca has no tests). Juan decided (2026-11-30): **skip T3**. The matrix is T1 and T2 on C1–C4 (8 runs); the T3 runs (C1, best Inkling effort, c65536 variant) are not run.

## Results
| task | config | result | wall min | tool calls | tool errors | LLM min | tool min | compactions | compaction s | generated tokens | largest reasoning (chars) | truncated=1 | commits | end | check detail | session |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T1 | C1 | PASS | 11.9 | 35 | 1 | 11.7 | 0.2 | 0 | 0 | 25841 | 18459 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.39s; regression: 10 passed in 0.03s | 18aa9166 |
| T2 | C1 | PASS | 2.5 | 15 | 0 | 2.4 | 0.1 | 0 | 0 | 6010 | 5065 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.26s; regression: 7 passed in 0.02s; committed exact files: y | f16bb5e5 |
| T1 | C2 | PASS | 2.7 | 17 | 0 | 2.5 | 0.2 | 0 | 0 | 9404 | 7025 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.41s; regression: 10 passed in 0.04s | a8644bc0 |
| T2 | C2 | PASS | 1.0 | 14 | 0 | 0.9 | 0.1 | 0 | 0 | 3873 | 894 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.30s; regression: 7 passed in 0.02s; committed exact files: y | ac95bf2f |
| T1 | C3 | PASS | 2.6 | 23 | 0 | 2.4 | 0.2 | 0 | 0 | 9555 | 7519 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.42s; regression: 10 passed in 0.04s | b47dbe88 |
| T2 | C3 | PASS | 1.1 | 12 | 0 | 0.9 | 0.1 | 0 | 0 | 4265 | 1406 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.35s; regression: 7 passed in 0.02s; committed exact files: y | 03c5aa4a |
| T1 | C4 | PASS | 2.8 | 17 | 0 | 2.6 | 0.2 | 0 | 0 | 10064 | 9574 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.41s; regression: 10 passed in 0.04s | debdb765 |
| T2 | C4 | PASS | 1.0 | 17 | 0 | 0.9 | 0.2 | 0 | 0 | 3858 | 593 | 0 | 1 | completed | target: 5 passed, 1 warning in 0.28s; regression: 7 passed in 0.02s; committed exact files: y | bccd3eda |
- Commits column corrected after the run: the runner first counted `git rev-list --all ^parent`, which includes the clone's remote-tracking history (98/101); recounted with `--branches`: every run made exactly 1 commit, with Juan's original commit message (T1 on branch feat/api-v1, T2 on main). PASS/FAIL was unaffected (T2's exact-files rule compares HEAD).

## Summary (T1 + T2, 2 tasks per config)
| config | passes | total wall min | total tool calls | tool errors | generated tokens | compactions | truncated=1 |
|---|---|---|---|---|---|---|---|
| C1 27B + MTP (manifiestate) | 2/2 | 14.4 | 50 | 1 | 31,851 | 0 | 0 |
| C2 Inkling effort 0.7 (start_inkling_gsq.sh) | 2/2 | 3.7 | 31 | 0 | 13,277 | 0 | 0 |
| C3 Inkling effort 0.9 | 2/2 | 3.7 | 35 | 0 | 13,820 | 0 | 0 |
| C4 Inkling effort 0.2 | 2/2 | 3.8 | 34 | 0 | 13,922 | 0 | 0 |
- Every run did the steps the prompt asked: all T1 runs used web_fetch on the slowapi docs and cited the URL, added slowapi to requirements.txt, ran pytest, committed; all T2 runs ran pytest, the secret checks, committed, tried `git push` and reported the failure (blocked by design).
- Best Inkling effort by the pre-registered rule (passes both; tie → fewer tool calls): C2 (0.7), 31 calls vs 34–35 — a difference of a few calls on two tasks, i.e. noise; the three efforts are indistinguishable here.
- Accuracy: 8/8, so these two medium tasks do not separate the models. Speed: Inkling finished each task 2.3–4.6x faster (T1 11.9 → 2.6–2.8 min; T2 2.5 → 1.0–1.1 min); the 27B also generated ~2.5x more tokens for the same work. That difference is large and repeats on every pair, but it rests on 2 tasks.
- Not measured: long sessions with compaction (T3 skipped), c65536 vs c131072 for Inkling (the c65536 run was T3-only), tasks that the 27B and Inkling would not both pass.

## Cleanup (2026-11-30)
- Deleted: ~/dailywork-bench/clones (8 clones with their .env), the 6 GB master venv, the bench DSH_HOME .env, and the bench session logs (they contained .env values 16 times: T1 reads JIRA_RAG_API_KEY by design). No failures, so no dailywork-fail-*.jsonl files. All measurements are in this file.
- Kept for reuse (no secrets): ~/dailywork-bench/{start_bench_web.sh, bench-overlay.yml, electron-shim.mjs, bench.gitconfig, dshclient.py, clones.py, bench_run.py} and the bench profile copy. ~/jira-rag untouched (no worktrees were created).
