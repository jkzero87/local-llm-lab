#!/usr/bin/env bash
# Wait for the running A-D driver to reach STEP D, stop it and its launch, then restart it with the updated STEP D.
R=~/local-llm-lab/notes/2026-11-30-inkling-sweep.md
DPID=$(pgrep -f "^python3 -u .*inkling_abcd.py" | head -1)
echo "driver pid $DPID"
until grep -q "### STEP D" "$R" || ! kill -0 "$DPID" 2>/dev/null; do sleep 5; done
kill "$DPID" 2>/dev/null
for p in $(pgrep -f "inkling_run_multi.py"); do kill "$p"; done
pkill -f "llama-server.*--port 8093"
until [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 500 ]; do sleep 3; done
echo "restarting driver at STEP D $(date)"
cd ~ && exec python3 -u ~/local-llm-lab/notes/inkling_abcd.py >> ~/logs/inkling_abcd_driver.log 2>&1
