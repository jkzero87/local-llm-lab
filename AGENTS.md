# local-llm-lab: notes for agents

## Environment
- Python: /home/jkzero/local-llm-lab/manos/.venv/bin/python3 (has pytest, mcp, ripgrep). The system python3 lacks mcp.
- `rg` is not on PATH inside agent tasks: use `grep -rn`.
- Tests: `manos/.venv/bin/python3 -m pytest -q manos/tests tablero/tests`. Inside the task sandbox two tests always fail
  because bwrap cannot nest: test_tasks.py::test_wrapper_gives_the_task_a_private_tmp and
  test_tasks.py::test_stop_kills_the_wrapped_tree. Any other failure is real.
- Untracked `*.bak*`, `*.pre_*` and `scratch/` files belong to Juan: leave them alone.
