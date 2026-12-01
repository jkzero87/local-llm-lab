# Qwen 4B (dense) — executor / writer role

- Used as the fast executor in the two-model harness (SUACH) and later as a **writer**: the big model collects findings in `hallazgos.md`, the 4B turns them into a report, a fixed script makes the .docx (`~/bin/redactar.sh` — since deleted from `~/bin`; `~/bin/md2docx.py` remains).
- **Not on disk (2026-11-30):** `~/models` holds no 4B model.
- **Config:** `-ngl 99 -fa on -c 32768 -t 6 --parallel 1 --reasoning off --spec-type draft-mtp --spec-draft-n-max 2`, port 8094.
- **Measured:** prefill **3610 t/s** (17.5k marker in 4.8 s), generation **133–161 t/s** (MTP acceptance 0.53 on prose).
- **Bug that lasted months:** the systemd unit ran without `-ngl 99`, `-fa on`, `--reasoning off` or MTP → ~110 t/s instead of 150 and empty content on long tasks. Symptom of MTP off: no `draft_n` field in timings.
- **Limit:** it transcribes, it doesn't reason — with sparse input it invented a cause; with complete findings and "use ONLY this information" it was faithful. Hand it conclusions already formulated.
- Doesn't fit next to a big model on the card (~3.7 GB resident) — model switching is mandatory.
