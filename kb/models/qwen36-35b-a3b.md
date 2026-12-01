# Qwen3.6-35B-A3B (MoE 35B / 3B active) — dropped

- File was `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` (22.85 GB). Old notes call it "Qwen3.5-35B" by mistake.
- Arch: hybrid SSM + attention (tiny KV cache), separate expert tensors (ffn_gate/up/down_exps ~190 MiB each), `attn_qkv` already fused.
- **Deleted 2026-08-28.**

## Certified configs

| Config | Prefill | Gen | Notes |
|---|---|---|---|
| c8192, n-cpu-moe 14 + MTP n-max 2, headless | — | **82** | record |
| c8192, n-cpu-moe 17 + MTP, desktop on dGPU | — | 74.5 | 881 MiB free |
| c32768 -ub 256 KV q8_0, n-cpu-moe 14, no MTP | 254 | 55.6 | |
| **c32768, n-cpu-moe 15 + MTP n-max 2, KV and draft KV q8_0** | **240** | **73.1** | certified Aug 22, ceiling by arithmetic (602 MiB free) |

- Each n-cpu-moe layer ≈ 573 MiB; worth ~1.7–2.1 t/s gen at c8192 but ~5.2 (no MTP) to ~10.6 (MTP) t/s of **prefill** at c32768.
- MTP at c32768: +31% gen, acceptance 0.86–0.93 on the long prompt.
- KV quantization freed only 44 MiB (KV already tiny). `--no-mmap` −5.7%.
- `--parallel 1` was required (default 4 slots broke fitting).

## Behaviour

- Counted the marker right (6) but **invented line numbers** (two runs, disjoint, none correct).
- Thinks a lot: 12,385 / 7,988 chars of reasoning on the marker vs 4,245 for Ornith. Empty content when max_tokens is small and thinking is on.
- Template **ignores `reasoning_effort`** entirely (verified with `/apply-template`: identical prompts, invalid value accepted). Only `enable_thinking` on/off works.
- Died with `CUDA error: the launch timed out` on very long single outputs (n_gen 7110) — not VRAM; also without MTP.
