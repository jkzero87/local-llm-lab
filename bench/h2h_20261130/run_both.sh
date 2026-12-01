#!/usr/bin/env bash
# One model at a time on :8092: 27B (manifiestate's exact model command/env), then Inkling (start_inkling_gsq.sh).
set -u
D=~/local-llm-lab/bench/h2h_20261130
vram_free() { until [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" -lt 500 ]; do sleep 3; done; }
wait_health() { local i; for ((i = 0; i < 300; i++)); do curl -sf localhost:8092/health >/dev/null && return 0; sleep 2; done; echo "server never healthy" >&2; return 1; }
done9() { [ "$(grep -c "^| $1 |" ~/local-llm-lab/notes/2026-11-30-27b-vs-inkling.md)" -ge 9 ]; }

if ! done9 27b; then
  ~/bin/chao; vram_free
  LOG=~/logs/27b_gsq_h2h_$(date +%Y%m%d_%H%M).log
  ( export GGML_CUDA_DISABLE_GRAPHS=1
    setsid nohup /home/jkzero/llama.cpp/build/bin/llama-server \
      -m /home/jkzero/models/Qwen3.8-27B-GSQ/Qwen3.8-27B-GSQ-RCO-IQ3_S-mtp.gguf \
      --spec-type draft-mtp --spec-draft-n-max 3 \
      -ngl 99 -fa on -c 65536 -ub 256 \
      -ctk q8_0 -ctv q8_0 -ctkd q8_0 -ctvd q8_0 \
      -t 6 --parallel 1 --reasoning-effort medium \
      --port 8092 --host 0.0.0.0 --api-key-file ~/.config/llama/api_key > "$LOG" 2>&1 < /dev/null & )
  echo "27B log $LOG"; wait_health || exit 1
  python3 -u $D/h2h.py 27b
  ~/bin/chao; vram_free
fi
if ! done9 inkling; then
  ~/bin/chao; vram_free
  ~/bin/start_inkling_gsq.sh || exit 1
  wait_health || exit 1
  python3 -u $D/h2h.py inkling
  ~/bin/chao; vram_free
fi
pgrep -a llama-server || echo "no llama-server"; nvidia-smi --query-gpu=memory.used --format=csv,noheader
echo DONE
