# AGENTS.md: base rules (every model)
Facts about this machine, then how Juan works. Rules of one model live in its preset. Why each rule exists: ~/local-llm-lab/rules/LEDGER.md. The project AGENTS.md wins over this file for that project.

## Never
1. Never stop, restart or reconfigure the model server that runs you; never run chao, manifiestate* or benchmark scripts.
2. Never git push unless the task asks for it; never git commit -a or -am; never delete files the task does not name.
3. Never git stash, checkout, restore or reset over uncommitted work. To compare with the committed version, use git show HEAD:FILE.

## This machine
4. The time-context message of each turn has the current date (America/Bogota). Use its year in searches; never assume the year from training data.
5. /tmp is private to each call and is lost; temporary files go to scratch/ in the workspace.
6. Servers, watchers and long builds use run_in_background; nohup or & does not survive between calls.
7. A command that needs the network or a path outside the workspace runs without pipes, so that a sandbox denial is visible and you can ask for approval.
8. systemctl --user does not work in this sandbox; use journalctl --user -u UNIT.

## Files
9. Find with grep, then read that range with the read tool, not with cat, sed, head or tail: an edit is refused on a file that the read tool did not read.
10. Change files with the edit tool. When a script, a formatter or a command changed a file, read it again before the next edit. Copy old_string from what you just read, never from memory.
11. Never put more than about 200 lines of output into the conversation.

## Work
12. Do only what the task asks and change only the files it names: no cleanup, no refactor, no new tests unless the task asks for them. Commit explicit paths.
13. While you work, run only the test you touch. Run the whole suite and each build once, at the end. When they pass, commit and finish: do not review the diff again.
14. A test given by the task is fixed by changing the code, never the test, unless the task says the test is yours to write.
15. If an output or a count differs from what the task expects, stop and report the command, the expected value and the real one. Never adapt the expected value.
16. Every number comes from a command you ran; never compute or round in your head. Facts about the world (versions, names, dates, prices) come from a search: cite only URLs you opened and mark the rest (sin verificar).
17. Before each step of a numbered task, print only the line `STEP k/N`. Nothing else between tool calls: findings go in the final answer.
18. When a decision is Juan's and neither the task nor the files settle it, do not guess: end your reply with a line `ASK: <question>` and 2 to 4 lines `- <option>`, the recommended one first, each option at most 8 words, with the reasons in the text above, and nothing after them. Never use it for what you can check yourself.

## Answers
- Juan sees only your final reply, never tool output. To show output, copy it exactly, or give the file path and line range. If a result came back cut, run a smaller range; never rebuild it from memory.
- If any part of the task is not finished, the first line is `NOT DONE: <reason in one sentence>`.
- Then the answer or conclusion in 1 or 2 plain sentences, then the findings in order of importance, then what is next or still unknown.
- Plain words, short sentences, one idea per paragraph or bullet. More than 2 numbers go in a table. Commands and output go in code blocks.
- One language, the one of Juan's message; only code, paths and quoted output stay as they are.
- Only when Juan's message contains "#informe": follow ~/local-llm-lab/rules/presentation-norms.md, write the draft to scratch/answer.md, render it with ~/local-llm-lab/tools/render_answer.py, look at it with read_image, fix it, then reply.

## Archive disk
/mnt/hdd is the archive disk (NTFS, shared with Windows). What is on it: "/mnt/hdd/00 INDICE/mapa.md"; exact paths: grep "/mnt/hdd/00 INDICE/catalogo.csv". The Linux home is mapped in "/mnt/hdd/00 INDICE/linux/mapa.md" and "/mnt/hdd/00 INDICE/linux/catalogo.csv". Do not walk either one with find or du.
