# local-llm-lab

**Start here: [JOURNEY.md](JOURNEY.md) — how one 16 GB GPU in a home PC became a local agent that builds and measures its own tools.**

Measurement notes from running local models on a single RTX 5060 Ti (16 GB):
a dense 27B, a large MoE (Flash-Next) with its experts in system RAM, and a looped MoE (Inkling 2 Mini) that became the daily model — on llama.cpp and on Strata, now superseded by Qwen4-35B-A3B on Basalt — and from configuring an agent harness (dsh) on top.

**December 15.** The one-tool search toolbox from my dsh-free-search fork was merged upstream as [PR #220](https://github.com/DDDMUC/dsh-free-search/pull/220) on December 16 (2,723 → 884 plugin-scoped tokens), and reasoning effort was measured at three levels on real Basalt tasks — both in [JOURNEY §10](JOURNEY.md).

**December 16.** The desktop app's flat session list now renders 50 rows instead of all 807 (renderer CPU per New Session click 3.69 s → 0.76 s, release v0.3.0-rc.2-linux-port.2), plus desktop notifications (dsh-notify) and a measured, cheaper personal skin — in [JOURNEY §11](JOURNEY.md).

**Hardware.** RTX 5060 Ti 16 GB (compute capability 12.0, driver 595.91.07),
Ryzen 5 5600G, 61 GB RAM visible to the OS, DDR4-3200 dual channel, PCIe 3.0 x8
(fixed by the A520 board + 5600G), Ubuntu.

**Models on disk now** (`~/models`, plus the Basalt packs under `~/engines/`):

| Model | Files | Served by |
|---|---|---|
| Qwen4-35B-A3B NVFP4 (Basalt pack) | 43.01 GiB (single file) | Basalt 0.7.2 (`~/engines/basalt-0.7.2`), `:8094`, daily |
| Inkling 2 Mini NVFP4-MX8 (Basalt pack) | 18.26 GiB | Basalt 0.7.2 (`~/engines/basalt-0.7.2`), `:8093` |
| Qwen3.8-27B GSQ-RCO IQ3_S + MTP head | 11.29 GiB (+ 0.86 GiB mmproj) | llama.cpp build 10751, `:8092`, fallback |

Flash-Next and the Qwen3.5-4B are no longer on disk; their measurements stay in
the entries below and in kb/.
Also on disk but not served: Qwen3.5-9B checkpoints (base, MTP, MTP Q8_0), the base model for the Spanish-reasoning fine-tuning project in ~/es-reasoning-finetune.

**Builds.** llama.cpp build 10751 (`3466812d1`) for the 27B; llama.cpp b12868
(`3e23348af`, separate worktree `~/llama.cpp-inkling`) for Inkling 2 Mini;
build 10679 (`50f068fff`, a branch build) for the Flash-Next llama.cpp runs in
entries 6-9; Strata v0.1.39 (`6f32ec0`) for Flash-Next — removed 2026-10-19.

Each entry follows the same shape: what I believed, what I measured, what the
measurement changed. Raw log lines backing every number are in `logs/`; the
launch scripts and configs are in `configs/` (see [How the stack is launched](#how-the-stack-is-launched)).

## Knowledge base

The distilled, per-model and per-technique summary of everything measured here (including the Inkling 2 Mini work of 2026-11-30) lives in [kb/README.md](kb/README.md); every measured run is one row in `kb/data/runs.jsonl`.

---

## 1. A conclusion I had to reverse

In August I closed multi-token prediction (MTP) as unusable on this card:
it would not coexist with file reading, and the context ceiling was 8192 tokens.

That verdict was measured on an older quantization and an older build. After
replacing both, I retested rather than trusting the note:

| | August | Now |
|---|---|---|
| Context ceiling | 8192 | 32768 |
| 17.5k-token prefill | died | 861 t/s, survived |
| Generation | ~24 t/s baseline | 57-59 t/s |

The ceiling was never architectural. The newer quantization freed 1306 MiB of
weights, and that was the whole difference.

**Lesson: a measured verdict expires when its inputs change.**

## 2. A prediction that held to two decimal places

MTP raised the recurrent-state (RS) buffer from 149.62 MiB to 598.50 MiB —
exactly 4.00x. The model uses Gated DeltaNet layers whose recurrent state must be
checkpointed per draft token so rejected drafts can roll back, so I predicted the
buffer scales with `--spec-draft-n-max + 1`, not with context length.

Prediction for `n-max 1`: 299.24 MiB. Measured: **299.25 MiB**.

This is not documented anywhere I could find, and it turns speculation depth into
a directly calculable VRAM cost.

## 3. A lever closed by arithmetic

Can MTP and vision run together? Reducing draft depth and context freed 571 MiB;
the vision projector needed 885 MiB of weights plus a 248 MiB compute buffer
reserved only when the projector is loaded.

Result: **it fit with 6 MiB to spare** — which on this card means it does not fit.
Every failure here comes from memory requested at use time, not load time. I did
not send it a single request.

Closed on numbers, not preference.

## 4. The agent was not the problem; the configuration was

The local agent answered "who is the president of Colombia" correctly by searching
the web. Asked "which is the biggest rock band in Colombian history," it did not
search, answered from memory, and fabricated both the band members and four bands
that do not exist.

Root cause, found by auditing the harness config: **nothing in the system prompt
decides when to search.** The only guidance is a tool description reading
"discover current information on the web." The model self-maps: a question that
sounds temporal triggers search; one that sounds timeless does not.

Fix — two sentences in `~/.dsh/AGENTS.md` (in `configs/`):

- verify named entities with search before asserting them
- when corrected, re-audit the whole answer, not just the flagged part

Same question afterward: searched first, correct members, sourced, zero fabrications.

A second gap surfaced the same way — the harness never tells the model today's
date, so it reasoned from its training cutoff and misread correct sources as
confusing. Fixed by regenerating the date into the instructions file at launch.

## 5. Open: `launch timed out`

The server has crashed twice under long agentic workloads with
`CUDA error: the launch timed out and was terminated` — the GPU watchdog killing a
kernel, not an out-of-memory condition.

Suspect: CUDA graphs batching many kernels into one launch. But the machine
reports `Display Active: Disabled`, so the classic X11 display watchdog is not
armed — which undercuts the simplest explanation. Third-party reports on the same
GPU architecture (sm_120) describe non-deterministic llama.cpp hangs under
sustained inference where disabling CUDA graphs did not help, pointing at GSP
firmware instead. Cause remains unidentified. With
`GGML_CUDA_DISABLE_GRAPHS=1` the server survived a workload that had killed it
twice.

**This is n=1 and I am not calling it fixed.** The failure is intermittent; an
earlier instance took 7000+ tokens to appear while today's came at 747. Persisted
as a systemd drop-in so a restarted service inherits it, and left open pending
more runs.

## 6. A MoE with its experts in RAM: prefill is set by `-ub`, and the prompt cache beats every flag

*Flash-Next UD-IQ4_XS, llama.cpp build 10679, `-c 32768`, `--fit on`, the 17.5k-token
marker prompt. Log: `logs/2026-08-28_flashnext_ub_sweep_and_prompt_cache.log`.*

I expected the usual levers (threads, KV type, speculative decoding) to matter.
The one that mattered was the micro-batch size:

| `-ub` | prefill (t/s) | generation (t/s) |
|---|---|---|
| 256 | 49.23 | 14.73 |
| 2048 | 142.04 | 13.07 |
| 4096 | 179.50 | 12.86 |
| 8192 | 176.80 | 12.43 |

The experts live in system RAM and are copied to the GPU for every micro-batch,
over PCIe 3.0 x8. A bigger micro-batch amortizes each copy over more tokens,
up to 4096; past that it is flat. Generation stays near 13 t/s in every
configuration: that is the DDR4 bandwidth floor, and no flag moves it.

The bigger lever was the prompt cache. Sending the same 17,543-token prompt
twice: the first request took 139.26 s in total; the second evaluated **4**
prompt tokens and took 55.66 s, all of it generation.

**Lesson: on this machine a stable prompt prefix between turns is worth more
than any server flag.**

## 7. Context is paid in host RAM, not in VRAM

*Same model and build, `--fit on`, 17.5k marker. Logs:
`logs/2026-08-30_flashnext_context_and_ub512.log`,
`logs/2026-08-29_flashnext_32k_memory_snapshots.log`.*

I treated a larger context as a VRAM question. With `--fit` it is not: fit
holds VRAM near its target and pushes whatever does not fit to the CPU side.
At 65536 it projected 67,018 MiB of device memory against 15,585 MiB free and
moved the MoE tensors to system memory; in both logs that print it, about 87 GiB
of the model is CPU-mapped. As context grew, generation fell:

| context | `-ub` | prefill (t/s) | generation (t/s) |
|---|---|---|---|
| 32768 | 4096 | 179.50 | 12.86 |
| 65536 | 4096 | 153.66 | 11.24 |
| 98304 | 512 | 65.79 | 11.44 |
| 131072 | not logged | 133.61 | 5.61 |

At 32768, `llama-server`'s own swap use (VmSwap) was 0 kB after load and 177-780 MB after one marker run,
with 1-2 GB of the 7 GB swap in use: the host side was already under pressure
at the smallest context. I have no swap readings for the larger contexts, so
the curve above is speed only.

## 8. `-ub 512` freed compute buffer, and `--fit` spent it on resident layers

*Same log as entry 7.*

The compute buffer scales with the micro-batch. At `-ub 4096` (context 65536)
the CUDA0 compute buffer was 4,528.56 MiB and the CUDA0 model buffer
7,151.29 MiB. At `-ub 512` (context 98304) the compute buffer was 1,188.48 MiB
and `--fit` used the room for weights: CUDA0 model buffer 9,907.54 MiB, even
with the KV cache growing from 816 to 1,224 MiB.

Generation barely moved (11.24 → 11.44 t/s) and prefill fell from 153.66 to
65.79 t/s (entry 6). The two runs also differ in context, so this is not a
clean A/B. **More resident weights did not buy generation speed here;
the prefill cost was real.**

## 9. ngram speculation on a MoE with experts in RAM: a regression, and one crash

*Flash-Next UD-IQ4_XS, build 10679. Logs: `logs/2026-08-29_ngram_bench.log`,
`logs/2026-08-28_ngram_real_session.log`.*

Speculation that drafts from text already in context is free in VRAM, so I
expected it to help or do nothing. In a real dsh session it hurt. Two sessions
on 2026-08-28, both `-c 32768`, both with a ~9.2k-token prefill:

| session | ngram drafting | prefill | generation in that task |
|---|---|---|---|
| `fn_vision1024_1817` | none (no draft lines) | 9,237 tokens at 140.38 t/s | 11.50 t/s |
| `fn_prod_1830` | on (a later task logs `draft acceptance = 0.29688`, 38 / 128) | 9,198 tokens at 84.17 t/s | 10.87 t/s |

The two sessions are not identical: the first also had the vision projector
loaded, and neither log records `-ub`. The direction matches the marker bench
(-ub 4096, KV q8_0, six runs A-F): the runs that show draft lines generated at
11.77 and 11.68 t/s (acceptance 0.437 and 0.267) against 12.35-13.15 t/s for the
others. Run B died with `CUDA error: the launch timed out and was terminated`.
The per-run speculation flags were passed on the command line and are not in
any log, so I cannot tie that crash to a specific draft length.

**Closed: no ngram speculation for this model on this machine.**

## 10. Reasoning effort on a real agentic task

*Flash-Next UD-IQ4_XS, `-c 98304`, dsh. Log: `logs/2026-08-30_reasoning_effort_dsh_sessions.log`.*

I assumed lower effort means a faster session. The test was the same dsh
prompt ("audit my dsh installation and write a report") on 2026-08-30, one
clean session per server start.

On llama.cpp, dsh's own effort field does not reach the model: the pi-ai adapter
writes no `chat_template_kwargs`, so only the `llama-server` command line sets
the effort (my Aug 30 finding; that check is not in these logs). A session's
effort is therefore whatever its server was started with, and these three
server logs were written at verbosity 3. They record neither the command line
nor the rendered template ("Reasoning effort is set to ..."). **No arm's effort
is verified.** The `low` in one log's file name is a name, not a measurement,
and the `low` that dsh sent in `d3abf75a` never reached the model.

| server log | dsh session | effort | turn time | output tokens | outcome |
|---|---|---|---|---|---|
| `flashnext_preserve_1001` | `960c2dbf` | not verified | 13.2 min | 5,108 | completed |
| `flashnext_low_1043` | `fe040eb3` | not verified | aborted after 5.6 min | 0 | `stream idle timeout after 300000ms`; the server logged 3 cancelled tasks |
| `flashnext_low_1043` | `e6911e39` (retry) | not verified | 28.9 min | 15,754 | completed |
| `flashnext_c98304_0911` | `d3abf75a` | not verified (dsh sent `low`, which is not applied) | 19.3 min | 6,796 | completed |

What the logs do show: the same prompt on the same model and context took
13.2 to 28.9 minutes per completed session, with 5,108 to 15,754 output tokens.
That is a wide spread, and I cannot attribute it to effort. **Open: the
low-vs-medium comparison has to be rerun with the server's effort flag
recorded (`-lv 4`, or the argv saved next to the log) before it says anything.**

Footnote: on one small logic puzzle (Strata IQ3_S, temperature 0;
`logs/effort_proxy` data in the same log file) low used 653 completion tokens vs
806 for medium. A single short prompt does not settle effort for agentic work.

## 11. Strata: Flash-Next at three times the prefill, and one answer that changes with context

*Strata v0.1.39, Qwen3.8-Flash-Next, the same 17.5k marker (correct answer: 6).
Log: `logs/2026-10-05_strata_flashnext.log`. Every number below names its context.*

Strata keeps a cache of the hot experts on the GPU and streams the rest from RAM.

**The sm_120 garbled-prompt bug.** On RTX 50-series cards (sm_120) Strata's MMQ
prompt path made UD-IQ4_XS prompts read as garbage; the workaround is
`STRATA_PREFILL_MMQ=0` (upstream issue
[Niko1221/Strata#968](https://github.com/Niko1221/Strata/issues/968)). My
config sets it (`configs/strata/strata-iq3_s.json`), and every number below
was taken with it. I did not log a run without it.

**UD-IQ4_XS vs GSQ IQ3_S:**

| quant | context | swap | prefill (t/s) | generation (t/s) | wall (s) | answer |
|---|---|---|---|---|---|---|
| UD-IQ4_XS | 65536 | on (VmSwap 1.2 → 1.6 GB) | 286.8 | 19.0 | 95.9 | 6 |
| UD-IQ4_XS | 65536 | on (VmSwap 1.2 → 1.7 GB) | 335.1 | 19.8 | 86.7 | 6 |
| UD-IQ4_XS | 65536 | off (0 kB) | 383.2 | 18.1 | 81.2 | 6 |
| GSQ IQ3_S | 32768 | off | 699.6 | 41.1 | 38.4 | 6 |
| GSQ IQ3_S, no vision | 32768 | off | 699.8 | 39.8 | 38.8 | 6 |

Against llama.cpp on the same machine (entry 6: 179.50 / 12.86 t/s at 32768)
this is about 3.9x the prefill and 3.2x the generation, with a different quant.

**The oomd kill.** The first IQ3_S start did not survive: at 16:22:40 on
2026-10-05 `systemd-oomd` killed 17 processes in the desktop-app scope the start
had been launched from (journal lines in the log). Setup then flagged that IQ3_S "needs
62 GB RAM, you have 61", and I re-ran it in its low-RAM mode: the GPU holds
about 20% of the experts and the rest are read once from a 46.84 GiB packed copy.
Since then `strata_up` turns swap off before starting, and runs Strata and dsh
as separate `systemd-run --user` units so an OOM kill takes only one cgroup.

**Pointing dsh at it.** The dsh web profile (`configs/dsh-profile-web/cordis.patch.yml`)
moved the `flashnext-local` provider from `:8093` to `:8080`, set the context
window to 65536, dropped image input, and made Flash-Next IQ3_S at medium effort
the default model instead of the 27B.

**Open problem: the answer changes with context.** `strata-iq3_s.json` runs at
**65536** today. At 32768 IQ3_S answered 6 in both runs. At 65536 it answered
**5** in the first run and in 3 of 10 alternating medium/high runs (runs 1 and 5
medium, run 4 high), with prefill 687.7-709.3 t/s and generation 37.1-44.2 t/s.
A wrong count from the same prompt and the same weights, depending only on the
context setting, is not something I can explain yet. Until I can, a 32768 run
is the reference for this marker.

## 12. The 27B moved to GSQ IQ3_S + MTP: the ceiling went from 32768 to 73728

*Qwen3.8-27B GSQ RCO IQ3_S with MTP, llama.cpp build 10751, 17.5k marker.
Log: `logs/2026-09-25_27b_gsq_context_ladder.log`.*

Entry 1 ended with UD-IQ4_XS: ceiling 32768, 861 t/s prefill, 57-59 t/s
generation. The GSQ IQ3_S file is 11.29 GiB, and its CUDA0 model buffer is
11,159.69 MiB:

| context | survived | min VRAM free (MiB) | prefill (t/s) | generation (t/s) | drafts accepted | answer |
|---|---|---|---|---|---|---|
| 32768 | yes | 2100 | 827.9 | 59.45 | 299 / 306 | 6 |
| 49152 | yes | 1378 | 822.4 | 55.70 | 522 / 582 | 6 |
| 57344 | yes | 1016 | 820.4 | 57.32 | 438 / 465 | 6 |
| 65536 | yes | 656 | 820.4 | 57.44 | 287 / 306 | 6 |
| 73728 | yes | 294 | 820.4 | 57.27 | 425 / 453 | 6 |
| 81920 | no (out of memory) | 112 | - | - | - | - |

Prefill is about 4% lower than UD-IQ4_XS; generation is unchanged. The memory
saved buys context: production runs at 65536 (`configs/launch/manifiestate`)
with 656 MiB of VRAM to spare on this marker, and CUDA graphs disabled (entry 5).

## 13. Closing the Strata chapter: one same-test comparison

*Log: `logs/2026-10-06_27b_vs_strata_closing.log`. Rule pre-registered and pushed
before the first shot: `notes/2026-10-06-strata-vs-27b-rule.md`.*

Real dsh sessions suggested the 27B writes faster per token (per-log medians of
43.88-58.55 t/s vs 35.2 t/s for Strata; `logs/2026-10_real_session_generation_speed.log`),
but those were different tasks. So I ran one same-test comparison. The test was
the frozen 17.5k marker (correct answer 6), five shots per arm. The server was
restarted before every shot, and `cache_n` was 0 on every shot, so no shot
reused a prompt. The 27B used the production `manifiestate` parameters (65536,
MTP, CUDA graphs off, effort medium). Strata used the production
`strata-iq3_s.json` (65536, effort medium), with swap off.

The claim under test was "the 27B is the better choice on this machine". It counted
as supported only if the 27B had at least as many correct answers **and** a median
wall time no higher than Strata's.

| 27B (llama.cpp) | answer | prefill t/s | gen t/s | wall s | completion tokens |
|---|---|---|---|---|---|
| shot 1 | 6 | 827.4 | 56.4 | 31.6 | 586 |
| shot 2 | 6 | 821.5 | 56.6 | 27.8 | 367 |
| shot 3 | 6 | 818.2 | 57.4 | 31.3 | 569 |
| shot 4 | 6 | 817.1 | 59.3 | 70.5 | 2,911 |
| shot 5 | 6 | 813.9 | 56.9 | 31.6 | 572 |

| Flash-Next IQ3_S (Strata) | answer | prefill t/s | gen t/s | wall s | completion tokens |
|---|---|---|---|---|---|
| shot 1 | 6 | 688.0 | 42.7 | 36.1 | 454 |
| shot 2 | 6 | 688.0 | 42.7 | 36.1 | 454 |
| shot 3 | 6 | 687.6 | 43.5 | 36.0 | 454 |
| shot 4 | 6 | 688.1 | 43.1 | 36.0 | 454 |
| shot 5 | **5** | 687.3 | 42.8 | 34.5 | 383 |

| | correct | median wall | RAM used | VmSwap | VRAM free |
|---|---|---|---|---|---|
| 27B | 5 / 5 | 31.6 s | ~9.6 GB | 0 | 662 MiB |
| Strata | 4 / 5 | 36.0 s | ~55.6 GB | 0 | 428 MiB |

**Rule applied: 5 >= 4 correct and 31.6 s <= 36.0 s, so the claim is supported.**
Strata got Flash-Next from about 13 t/s on llama.cpp (entry 6) to about 43 t/s:
a big engineering result, and it was tested properly. On this machine it still
loses to the dense 27B on the same test. The 27B was faster to a finished answer
in four of five shots, and it was right every time. With it loaded, 52,957 MiB of
RAM stays available, vs 7,071 MiB under Strata, which also needs swap off. One more Strata
shot at 65536 answered 5 (the open problem in entry 11). That makes it wrong
in 5 of 16 runs at 65536 across the two days, and the cause is still unexplained.
**Strata is set aside, and the 27B stays the daily model.** The 27B's one slow shot
(70.5 s) came from a long reasoning run (2,911 tokens), not from the server; even
counting it, its median is the lower one.

## 14. Inkling 2 Mini: a looped MoE that fits the card replaced the 27B

Inkling 2 Mini (Thinking Machines, released 2026-11-20) is a 26.4B MoE with 3.4B active parameters that runs its middle 12 layers three times per token (48 layer visits from 24 stored layers). llama.cpp b12868. Notes: notes/2026-11-30-inkling-sweep.md, notes/2026-11-30-27b-vs-inkling.md, notes/2026-11-30-dailywork-bench.md, notes/2026-11-30-inkling-text-ctx.md.

What I believed: like Flash-Next, a MoE this size would live partly in RAM and be prefill-bound on PCIe 3.0 x8, and nothing below 4 bits was acceptable.

What I measured:

| quant | fits on 16 GB? | best gen (t/s) | marker |
|---|---|---|---|
| UD-Q4_K_XL (17.63 GB) | no, experts in RAM (N=4 at 32768) | 42.7 | correct |
| UD-IQ4_XS (15.73 GB) | no (N=2; N=4 with drafter) | 58.2 with drafter | 6/6 |
| UD-Q8_K_XL (22.87 GB) | no, 2 of 24 expert layers fit | 14.8 | correct |
| GSQ-RCO IQ3_S (11.4 GB) + DSpark drafter | yes, all on GPU | 88-100 | 6/6 |

The GSQ quant with its drafter on the GPU runs at 131072 context with vision, or 163840 text-only, on one card. A hidden fp32 attention position-bias table sized context x micro-batch forces -ub 64 at long context (prefill ~620 t/s; ~770 at 65536 with -ub 128).

Then the test that decides: two real tasks from my own dsh history (jira-rag commits 461945d and 6d10515), replayed in fresh clones with the original prompt and verified by the repo's tests.

| config | passes | total wall | tool calls |
|---|---|---|---|
| Qwen3.8-27B GSQ + MTP | 2/2 | 14.4 min | 50 |
| Inkling, effort 0.7 | 2/2 | 3.7 min | 31 |
| Inkling, effort 0.9 | 2/2 | 3.7 min | 35 |
| Inkling, effort 0.2 | 2/2 | 3.8 min | 34 |

What it changed: Inkling is the daily model and the 27B is the fallback. The gap is mostly steps and tokens, not speed: on the first task the 27B wrote 25,841 tokens in 35 tool calls; Inkling wrote 9,404 in 17. Caveats measured the same day: its minimum reasoning effort does not turn reasoning off (the jira-rag parser went from 1.40 s/question on the 27B to 5.32 s on Inkling after the fix), generation falls with used context (~90 t/s near empty, ~53 t/s at ~90K), and the vendor reports weaker recall of facts than the 27B, so facts go through search.

---

## How the stack is launched

One 16 GB GPU, one model server at a time: `:8094` for the Basalt daily model,
`:8092` for the llama.cpp launchers below. Every launcher refuses to start while
a model port is taken, and `chao` stops whatever runs (model server, imgproxy on
`:8091`, and dsh web on `:3080` if left running), waits for each process to
really exit, and prints GPU memory in use.

**Daily model: Qwen4-35B-A3B NVFP4 on Basalt 0.7.2** — `~/bin/manifiestate_qwen4`
(`:8094`; `--max-context 131072 --kv int8`; `--reasoning-effort medium
--reasoning-budget-tokens 16384`; `--drafter dflash2`; `--vision dynamic
--max-running 1`). Engine in `~/engines/basalt-0.7.2`, pack in
`~/engines/basalt-qwen4/models/`.

**Previous daily model (2026-11-30 to 2026-12): Inkling 2 Mini GSQ-RCO IQ3_S + DSpark drafter**
- Now launched on Basalt: `~/bin/manifiestate_inkling` (engine `~/engines/basalt-0.7.2`,
  pack `~/engines/basalt/models/Inkling-2-Mini-NVFP4-MX8.basalt`, `:8093`). It refuses to
  start if `:8092` or `:8093` is already listening.
- The llama.cpp launchers (`manifiestate_moe` / `manifiestate_moe_v`, `~/bin/start_inkling_gsq*.sh`)
  served the GSQ-RCO IQ3_S GGUF on `:8092`; that model is no longer on disk. Its numbers stay in
  [kb/models/inkling-2-mini.md](kb/models/inkling-2-mini.md).

**Fallback: Qwen3.8-27B GSQ-RCO IQ3_S + MTP** — `manifiestate` (c65536, `:8092`)
and `manifiestate_v` (vision, c49152). See [kb/models/qwen38-27b.md](kb/models/qwen38-27b.md).

**The agent runs in the DeepSeek Harness desktop app** — the launchers no longer
start dsh web on `:3080` since 2026-10-19.

**Retired: the Strata / Flash-Next stack** (`strata_up` / `strata_down` and
`flashnext.sh`, deleted 2026-10-19) — results kept in
[kb/models/qwen38-flash-next.md](kb/models/qwen38-flash-next.md).

---

## Method

- Loading a config certifies nothing. This card has loaded cleanly with 468 and
  526 MiB free and died on the first real request. Certification means a real
  workload.
- Near-perfect speculative acceptance can mean the model is copying text already
  in context rather than drafting. Vary the prompt.
- What an agent reports about the disk is not true until a command confirms it.
- Register what will be measured before measuring, not the threshold for accepting it.
