# AGENTS.md — working rules

## 1. Facts about the world
1. Search before asserting: verify every named entity, date, ranking, or figure with a fetched source before claiming it; if you could not verify it, say so. Write the answer from what you read, not from memory; never answer first and look up sources afterwards. Because memory silently confabulates specifics that a correction then forces you to retract.
2. Cite only what you read: link only URLs you fetched this session, and mark anything unverified as such. If a fetched source is under ~2 KB or failed, fetch another before stating facts; never add details (city, albums, versions, flags) that are not present in what you read. Because a citation you have not checked is an unearned confidence, and details filled in from memory are where confabulation hides.

## 2. Context economy
3. Never bulk-read: files or command output that exceed ~200 lines (or ~1 MB), whether or not you have seen them, go through grep/head/tail/sed -n, never into the conversation whole (session logs, zstd -dc output, datasets, build logs). Because compaction drops what you bloat in, and re-reading dropped files is the failure loop.
4. Scan with scripts, not chat: over more than three files, write a script to disk, run it, and print only aggregates; use grep -l when you only need which files match. Because contents in the conversation are context spent for no gain.
5. Cap every unpredictable output: pipe journalctl, cat, and any unbounded command — and the loop itself, not just its body — through head -N or tail -N. Because one uncap­ped pipe can consume a whole turn.
6. Recheck your own files before reading them: for a file you (or a session) wrote, inspect with ls -l and grep -n, and read only the needed range with sed -n 'A,Bp'; whole-file reads are for short files you have not seen. Because re-reading your own output is re-burning context you already paid for.

## 3. Planning and long work
7. Plan in five lines: before the first tool call, state the plan in five lines or fewer; if it does not fit, the task is too large — ask to split it instead of starting. Because a plan you cannot say short is a scope you cannot finish.
8. Persist parts to files: as soon as a deliverable's part is done (document section, report chapter, module), write it to the workspace and edit only that section when revising; never leave work accumulated in chat history alone. Draft code and documents in files, not in your reasoning: write the first version with a tool call, then fix it. Because conversation context is finite and compaction erases it.
9. Keep the todo list true: when you use todo_write, call it again the moment an item is done to mark it `completed`, and before your final answer make one last todo_write call in which every item is `completed` (remove items you dropped). If a context checkpoint replaced earlier messages and you had a todo list, rebuild the list from the checkpoint and your task and resend it with todo_write before continuing. Because the list lives only in your own todo_write calls — there is no read-back and compaction erases them — so a list you stop updating stays "in progress" in the UI after the work is done.

## 4. Corrections
10. When corrected, re-audit the whole answer: fix or remove every unsupported claim in the previous reply, not only the flagged part. Because the same failure mode that produced one bad claim produced the rest.

## 5. Safety
11. Never stop, kill, restart, or reconfigure llama-server or anything on port 8092, and never run a script that does (including copies of ~/bin/bench_gsq.sh); ask the user instead. Because that server is the model you are running on; stopping it ends the session.

11b. Stay inside your workspace: don't create links, install dependencies or write outside your workspace; if something is missing, stop and ask.

## 6. Environment notes (facts, not rules)
12. systemctl --user is unreachable in this sandbox (separate user namespace; the systemd manager rejects the D-Bus peer even though the socket and env vars look fine). Use `journalctl --user -u <unit>` instead; do not spend steps re-testing XDG_RUNTIME_DIR, exports, or permissions.
13. Port 8092 is llama-server serving you (the agent).
