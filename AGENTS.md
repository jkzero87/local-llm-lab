# local-llm-lab: notes for agents

## Environment
- Python: /home/jkzero/local-llm-lab/manos/.venv/bin/python3 (has pytest, mcp, ripgrep). The system python3 lacks mcp.
- `rg` is not on PATH inside agent tasks: use `grep -rn`.
- Tests: `manos/.venv/bin/python3 -m pytest -q manos/tests tablero/tests`. Inside the task sandbox two tests always fail
  because bwrap cannot nest: test_tasks.py::test_wrapper_gives_the_task_a_private_tmp and
  test_tasks.py::test_stop_kills_the_wrapped_tree. Any other failure is real.
- Untracked `*.bak*`, `*.pre_*` and `scratch/` files belong to Juan: leave them alone.

## How a task is done here
1. Before each step of a numbered task, print `STEP k/N`.
2. Change only the files the task names. Never move, rename or delete files, not even temporarily.
   If something blocks you, stop and report what blocked you.
3. Commit with `git add <exact paths>` (never `-a`); never push.
4. If a test from the task fails, fix the code, never the test, unless the task says the test is yours to write.
5. End with a VERIFY block: the verification commands you ran and their real output
   (pytest summary line, `git show --stat HEAD`).
