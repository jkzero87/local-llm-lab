# manos run timing — 2026-12-10
Runs measured: 120 (folders under manos/runs with meta.json + transcript.jsonl)

## Timestamp caveat

No event kind in transcript.jsonl carries a timestamp (session, status, thinking,
text, tool_call, tool_result, final, error — checked across every run). Seconds
inside tool calls vs outside (model thinking/writing), and orientation seconds,
cannot be computed from the transcripts; they are reported as n/a below. Only the
meta.json totals (start_ts -> end_ts) are used. Nothing is guessed.

## Summary

| metric | value |
|---|---|
| runs | 120 |
| total seconds, median | 87.2 |
| total seconds, p75 | 181.8 |
| tool calls, median | 12.0 |
| % time in model (median) | n/a — no event timestamps |
| % time in tools (median) | n/a — no event timestamps |
| orientation calls, median | 0.0 |
| orientation seconds, median | n/a — no event timestamps |

Orientation = leading calls before the first non-orientation call
(tools: mcp__biblioteca__*, recall, recall_index, todo_write, read).

## By effort (where known)

1 of 120 runs record an effort in meta.json; the rest are "high/xhigh unknown".

| effort | runs | median total s | median tool calls | median orientation calls |
|---|---|---|---|---|
| high/xhigh unknown | 119 | 88.2 | 12.0 | 0.0 |
| low | 1 | 15.3 | 3.0 | 0.0 |

## 5 slowest runs

| task_id | status | total s | tool calls | orientation calls | first prompt line |
|---|---|---|---|---|---|
| 20261204-193103-c3ae1a | done | 1163.1 | 112 | 0 | Task: fix the recency bug in biblioteca search. Work on main. Minimal change. |
| 20261209-202141-613ad3 | done | 1075.9 | 181 | 0 | Task: translation review of data/belebele175.json, rows 1-175. You are a careful human annotator. Do NOT solve the quest… |
| 20261204-190117-4dbfa8 | done | 750.8 | 85 | 0 | Task: two small fixes in the biblioteca repo. Work on main. Keep the change minimal. |
| 20261202-221155-bbbcf4 | done | 697.2 | 68 | 0 | Question: why did the familiarity cue for the word "arbol" point only to card session-5c175366-911b-49ed-9a5e-85ab695d68… |
| 20261202-214909-8cdcd4 | done | 660.0 | 37 | 0 | Sessions: ~/.local/share/deepseek-harness/sessions, logs are zstd (read with zstd -dc, streamed). data/inspection/inspec… |
