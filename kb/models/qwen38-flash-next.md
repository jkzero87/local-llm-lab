# Qwen3.8-Flash-Next (MoE 125B / 6B active) — dropped

- **Type:** MoE, arch `qwen4exp`, 48 layers = 36 Gated DeltaNet (linear, fixed-size state) + 12 sparse attention. Vision. Template identical to the 27B (`xhigh | medium | low`, default xhigh; `enable_thinking:false` works despite docs saying it always reasons).
- **Tested:** 2026-08-28 → 2026-10-06. **Dropped Oct 6: "the 27B works better."** Files deleted.

## llama.cpp (UD-IQ4_XS, 93.7 GB — ~88.8 GB of it mapped in host RAM)

| Config | Prefill | Gen | Notes |
|---|---|---|---|
| c32768 -ub 256 | 49 | 14.7 | prefill was the wall: 6.5 min for the 17.5k marker |
| c32768 **-b 4096 -ub 4096** --fit on | **179.5** | 12.86 | certified Aug 28; marker 6 |
| c65536 same | 154 | 11.2 | viable |
| c131072 same | 134 | **5.61** | logged value (lab README entry 7; 4.4 was recorded earlier from chat). Swap was not measured at this context. Out |
| c98304 **-b 1024 -ub 512** | 66 | **11.4** | Aug 30: freed 3340 MiB compute buffer → `--fit` put +2756 MiB of model on GPU; gen 11.44 vs 11.24 at -ub 4096 c65536 — different contexts, not a clean A/B; the earlier "+45% gen" claim is not supported by the log (lab README entry 8). Risk: dsh 300 s idle timeout on big cold prefills |

Generation floor 12.4–14.7 t/s across six configs = DDR4 bandwidth signature. KV q8_0 did not corrupt here.

## Strata engine (dedicated engine for this model)

| Quant | Prefill | Gen | Notes |
|---|---|---|---|
| UD-IQ4_XS | 335 | 19.8 | Oct 5 |
| **GSQ-RCO IQ3_S**, `--resident-experts`, swap off | **700** | **41.1** | 10.6× / 3.6× over the llama.cpp config in use (c98304 -ub 512: 66 / 11.4); 3.9× / 3.2× at the same context 32768 (llama.cpp -ub 4096: 179.5 / 12.86, lab README entry 11); marker 6 |

Strata was deleted Oct 19 (with `strata_up`/`strata_down`).

## Lessons this model taught (apply to every MoE with experts in RAM)

- **`-ub` is the prefill lever when experts live in RAM**: llama.cpp copies the weights over PCIe once per ubatch; -ub 256 = 68 trips per 17.5k prompt, -ub 4096 = 5. Then, once prefill is fixed, **the compute buffer that big -ub creates steals VRAM from expert layers** → -ub 512 was adopted for real work (83% of clock = generation), though the log shows no clear gen gain from it (lab README entry 8). The right -ub depends on which wall you are at.
- **Prompt cache is bigger than all flags**: same prefix → 17,539 of 17,543 tokens cached, 2m19s → 56 s. Keep the prompt prefix stable between turns.
- **ngram-mod is a regression on offloaded MoE**: −40% prefill in a real session, and one marker-bench run died with `CUDA error: the launch timed out` (its draft length is not in any log — lab README entry 9). Verifying N draft tokens reads the union of N different expert sets — the "free" verification becomes the most expensive part.
- **Context costs host RAM, not VRAM**, for this architecture.
- In real work it was "slower per token but faster per task" for a while (it stopped instead of inventing: checked the PDF, refused to fabricate a book edition).
- The same real dsh task took 13.2–28.9 min per session (5,108–15,754 output tokens), but no session's server effort was verified, so the spread cannot be attributed to `low` vs `medium` (lab README entry 10; an earlier "low was 2.7× slower" claim is superseded). Open.
