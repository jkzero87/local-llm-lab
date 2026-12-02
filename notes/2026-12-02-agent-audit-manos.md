| task_id | repo | status | wall_s | tool_calls | calls by tool | failed | repeated | re-reads | bytes_results | text_chars | thinking_chars | final_reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261202-160448-1e3aaa | es-audit | done | 12.3 | 2 | bash:2 | 0 | 0 | 0 | 1329 | 712 | 313 | completed |
| 20261202-160508-6aff14 | es-audit | done | 10.3 | 4 | bash:4 | 0 | 0 | 0 | 162 | 197 | 295 | completed |
| 20261202-160804-0376fa | es-audit | stopped | 25.1 | 1 | bash:1 | n/a | 0 | 0 | n/a | n/a | 77 | n/a |
| 20261202-161536-010789 | es-audit | done | 40.1 | n/a | n/a | n/a | n/a | 0 | n/a | 909 | 8178 | completed |
| 20261202-161711-6706c9 | es-audit | done | 15.3 | 2 | bash:1 write:1 | 0 | 0 | 0 | 100 | 717 | 1922 | completed |
| 20261202-161815-31ebfe | es-audit | done | 9.4 | 1 | bash:1 | 0 | 0 | 0 | 54 | 111 | 93 | completed |
| 20261202-162114-160069 | es-audit | done | 19.4 | 3 | bash:2 write:1 | 2 | 0 | 0 | 805 | 1440 | 1803 | completed |
| 20261202-162236-705ea4 | es-audit | done | 21.0 | 4 | bash:3 write:1 | 0 | 0 | 0 | 438 | 783 | 2614 | completed |
| 20261202-162315-5408f8 | es-audit | done | 12.1 | 1 | bash:1 | 0 | 0 | 0 | 54 | 122 | 137 | completed |
| 20261202-162331-975ea8 | es-audit | stopped | 25.1 | 1 | bash:1 | n/a | 0 | 0 | n/a | n/a | 481 | n/a |
| 20261202-162700-533ebd | es-audit | done | 54.6 | 7 | bash:5 read:1 write:1 | 0 | 0 | 0 | 3675 | 1068 | 5144 | completed |
| 20261202-163502-4c23c5 | deepseek-harness | done | 20.4 | 4 | bash:3 write:1 | 1 | 0 | 0 | 664 | 842 | 1393 | completed |
| 20261202-164529-620eb7 | deepseek-harness | done | 113.3 | 34 | bash:30 read:4 | 0 | 0 | 0 | 109672 | 4770 | 5583 | completed |
| 20261202-165308-ef7b96 | es-audit | done | 12.6 | 1 | bash:1 | 0 | 0 | 0 | 22 | 60 | 114 | completed |
| 20261202-165503-ffd3ba | local-llm-lab | done | 86.2 | 14 | bash:12 grep:1 read:1 | 0 | 0 | 0 | 17184 | 3385 | 18526 | completed |
| 20261202-170013-0a9bf8 | es-audit | done | 149.1 | 22 | bash:19 read:2 write:1 | 0 | 1 | 1 | 12955 | 3975 | 23946 | completed |
| 20261202-170427-2ec9b6 | es-audit | done | 39.7 | 12 | bash:10 mcp__biblioteca__library_open:1 mcp__biblioteca__library_search:1 | 0 | 0 | 0 | 5836 | 3040 | 3866 | completed |
| 20261202-170638-788cf9 | local-llm-lab | done | 464.4 | 49 | bash:39 grep:2 read:8 | 0 | 0 | 6 | 97667 | 3545 | 55102 | completed |
| 20261202-183009-4b5b46 | local-llm-lab | done | 38.3 | 6 | bash:6 | 0 | 0 | 0 | 4083 | 4303 | 955 | completed |
| 20261202-184048-06239e | local-llm-lab | running | n/a | 18 | bash:16 write:2 | 0 | 0 | 0 | 16598 | 245 | 17945 | n/a |
| **Totals** | | | 1168.9 | 186 | bash:157 grep:3 mcp__biblioteca__library_open:1 mcp__biblioteca__library_search:1 read:16 write:8 | 3 | 1 | 7 | 271298 | 30224 | 148487 | |

## Per-task details

### 20261202-160448-1e3aaa
Re-read paths: none
Repeated calls: none

### 20261202-160508-6aff14
Re-read paths: none
Repeated calls: none

### 20261202-160804-0376fa
Re-read paths: none
Repeated calls: none

### 20261202-161536-010789
Re-read paths: none
Repeated calls: none

### 20261202-161711-6706c9
Re-read paths: none
Repeated calls: none

### 20261202-161815-31ebfe
Re-read paths: none
Repeated calls: none

### 20261202-162114-160069
Re-read paths: none
Repeated calls: none

### 20261202-162236-705ea4
Re-read paths: none
Repeated calls: none

### 20261202-162315-5408f8
Re-read paths: none
Repeated calls: none

### 20261202-162331-975ea8
Re-read paths: none
Repeated calls: none

### 20261202-162700-533ebd
Re-read paths: none
Repeated calls: none

### 20261202-163502-4c23c5
Re-read paths: none
Repeated calls: none

### 20261202-164529-620eb7
Re-read paths: none
Repeated calls: none

### 20261202-165308-ef7b96
Re-read paths: none
Repeated calls: none

### 20261202-165503-ffd3ba
Re-read paths: none
Repeated calls: none

### 20261202-170013-0a9bf8
Re-read paths:
- tools/parse_results.py: 2 reads (1 re-read)
Repeated calls:
- read x2: {"file_path":"tools/parse_results.py"}

### 20261202-170427-2ec9b6
Re-read paths: none
Repeated calls: none

### 20261202-170638-788cf9
Re-read paths:
- manos/tasks.py: 6 reads (5 re-reads)
- manos/tests/test_tasks.py: 2 reads (1 re-read)
Repeated calls: none

### 20261202-183009-4b5b46
Re-read paths: none
Repeated calls: none

### 20261202-184048-06239e
Re-read paths: none
Repeated calls: none

## Not present in events (n/a)
- 20261202-160804-0376fa: bytes_results, failed, final_reason, text_chars
- 20261202-161536-010789: bytes_results, failed, tool_calls
- 20261202-162331-975ea8: bytes_results, failed, final_reason, text_chars
- 20261202-184048-06239e: final_reason, wall_s

## Totals check vs meta.json
- sum of meta.json tool_calls: 175
- sum of transcript tool_call events: 186
- 20261202-160448-1e3aaa: meta.json tool_calls=0 vs transcript=2
- 20261202-160508-6aff14: meta.json tool_calls=0 vs transcript=4
- 20261202-161815-31ebfe: meta.json tool_calls=0 vs transcript=1
- 20261202-184048-06239e: meta.json tool_calls=14 vs transcript=18
