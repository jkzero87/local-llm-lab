# From one GPU to a local agent that builds its own tools

This is how a single RTX 5060 Ti (16 GB) in a home PC became a local AI agent that I use every day to build and measure software, including the tools around the agent itself. Nothing runs in the cloud: the models, the engine, the agent runtime and the tools all run on this machine.

Every number below comes from a file in my repositories, and the link next to it is the source. Where something was tried and failed, it is written down too: the dead ends are part of how the result was reached.

## At a glance

| When (2026) | Milestone | Where |
|---|---|---|
| July | First agent: a web-search loop against a local model | [data-engineer-prep](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/agent_v1.py) |
| July–August | Two agent designs run as one experiment: two coordinated models vs one model with tools | [suach](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/suach/PROJECT_TRUTH.md), [chimi](https://github.com/jkzero87/chimi) |
| August–September | llama.cpp built from source; the 27B's context went 8,192 → 32,768 → 73,728 | [local-llm-lab](README.md) |
| September–October | Adopted DeepSeek Harness as the agent runtime and wrote plugins for it | [dsh-compaction-select](https://github.com/jkzero87/dsh-compaction-select), [dsh-cite-sources](https://github.com/jkzero87/dsh-cite-sources) |
| October | Linux build of the DeepSeek Harness desktop app, released through CI — latest release v0.3.0-rc.2-linux-port.2 (December 16) | [dsh-desktop-linux](https://github.com/jkzero87/dsh-desktop-linux) |
| November | Memory for the agent; Inkling 2 Mini replaced the 27B as the daily model — a role that moved to Qwen4 on Basalt in December | [biblioteca](https://github.com/jkzero87/biblioteca), [notes](notes/2026-11-30-27b-vs-inkling.md) |
| December | Qwen4-35B-A3B on Basalt; contributions upstream — a Basalt bug report with a tested fix, and the dsh-free-search toolbox (PR #220, merged); an agent that does not get cut off and remembers more; manos and tablero; a desktop sidebar fix (3.69 s → 0.76 s renderer CPU per New Session click) and desktop notifications | [notes](notes/2026-12-05-basalt-main.md), [dsh-free-search#220](https://github.com/DDDMUC/dsh-free-search/pull/220), [dsh-desktop-linux](https://github.com/jkzero87/dsh-desktop-linux), [biblioteca](https://github.com/jkzero87/biblioteca), [manos](manos/README.md), [tablero](tablero/README.md) |

## 1. The machine and the first agent

The hardware is ordinary: an ASUS Dual RTX 5060 Ti with 16 GB (Blackwell, 448 GB/s) on a Gigabyte A520M DS3H board with one real x16 slot ([machine](kb/machine.md)). The project started with 32 GB of RAM ([PROYECTO.md](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/PROYECTO.md)); today it has 2×32 GB DDR4-3200, 61 GB visible to the OS ([machine](kb/machine.md)).

The first agent, on July 10, was a small search loop against a local Qwen3.6 35B-A3B served by Ollama ([agent_v1.py](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/agent_v1.py)). By July 20 a two-model search assistant had its first version that answered from web evidence ([PROJECT_TRUTH.md](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/suach/PROJECT_TRUTH.md)).

## 2. Measuring instead of assuming

I moved from Ollama to llama.cpp built from source, so every flag could be tested. Three results set the tone for everything after:

- **A conclusion I had to reverse.** Multi-token prediction (MTP) on the 27B had been judged unusable. After a re-quantization and a rebuild, generation went from ~24 to 57–59 tokens/s, the context ceiling went from 8,192 to 32,768, and a 17.5k-token prompt that used to crash ran at 861 tokens/s of prefill ([README §1](README.md)).
- **A prediction that held.** From how the MTP buffer scales, I predicted 299.24 MiB for one setting; the measurement was 299.25 MiB ([README §2](README.md)).
- **A lever closed by arithmetic.** MTP plus vision "fit with 6 MiB to spare", which on this card means it does not fit ([README §3](README.md)).

On mixture-of-experts models, keeping some experts in system RAM (`--n-cpu-moe`) costs a little generation speed per layer and a lot of prefill speed ([n-cpu-moe](kb/levers/n-cpu-moe.md)); on Qwen3.6-35B each layer moved is worth ~573 MiB of VRAM ([qwen36-35b-a3b](kb/models/qwen36-35b-a3b.md)).

## 3. Two agent designs, run as one experiment

The question was whether it is better to coordinate two models with automatic routing, or to run the single best model the hardware can hold ([PROYECTO.md](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/PROYECTO.md)).

- **suach** — two models: a 4B as the hands and a 35B as the brain, escalating to the big one when the small one fails ([PROJECT_TRUTH.md](https://github.com/jkzero87/data-engineer-prep/blob/main/llm/suach/PROJECT_TRUTH.md)).
- **chimi** — one model in a plan-act-observe loop over files, with write tools that default to a dry run so nothing changes without approval, and its own eval suite: the 8k-context profile scored 15/15 at ~72 s per run, the 32k profile 14/15 at ~133 s ([chimi](https://github.com/jkzero87/chimi)).

What carried forward was not either codebase but the method: fixed decision rules, small tools that return fragments instead of whole files, and mechanical checks over the model's own claims.

## 4. Adopting a runtime instead of reinventing one

Instead of growing my own runtime, I adopted DeepSeek Harness (dsh): Node.js, a plugin kernel (Cordis), MIT-licensed, pointed at my local model server ([harness-dsh](kb/levers/harness-dsh.md)).

The first real problem was not the model but the configuration: the agent answered from memory and invented band members and four bands that do not exist. The fix was two sentences in the agent's rules, including "verify named entities with search before asserting them" ([README §4](README.md)).

Then I wrote plugins where the runtime fell short:

- [dsh-compaction-select](https://github.com/jkzero87/dsh-compaction-select) — context compaction that selects before it summarizes; 19/19 clean compactions after the fix ([harness-dsh](kb/levers/harness-dsh.md)).
- [dsh-cite-sources](https://github.com/jkzero87/dsh-cite-sources) — stops the model from re-typing URLs, so citations point at the exact page that was read.
- Six more in this repo: image pricing, a tuned preset, recall, a root terminal, the tablero producer and vision context ([plugins](plugins/)).

## 5. Shipping the desktop app on Linux

DeepSeek Harness ships a desktop app without a Linux build, so I built one: [dsh-desktop-linux](https://github.com/jkzero87/dsh-desktop-linux), based on a community Linux patch set, with CI that builds the AppImage on every version tag and releases up to v0.3.0-rc.2-linux-port.2 (December 16, 2026), which also carries a sidebar performance fix of my own ([PR #29](https://github.com/jkzero87/dsh-desktop-linux/pull/29)).

Measured in the port: telemetry is off by default (0 connections to the telemetry collector in 2 minutes of use), and admitting a pasted 4K photo (5.6 MB) went from 1,110 ms to 602–693 ms.

## 6. Models and engines: from a dense 27B to Qwen4 on Basalt

The daily model changed several times, always on measurements:

- **Qwen3.8-27B (dense).** With a GSQ IQ3_S quantization plus MTP, its context ceiling went from 32,768 to 73,728 tokens; at 65,536 it ran ~820 tokens/s of prefill and ~57.4 of generation ([README §12](README.md), [qwen38-27b](kb/models/qwen38-27b.md)).
- **Qwen3.8-Flash-Next on Strata.** Keeping the experts resident gave 700 tokens/s of prefill and 41.1 of generation, 10.6× and 3.6× over the llama.cpp setup in use ([qwen38-flash-next](kb/models/qwen38-flash-next.md)).
- **Ornith-1.5-35B.** Dropped: with MTP it loaded but died after 81 seconds of real work ([ornith](kb/models/ornith-1.5-35b.md)).
- **Inkling 2 Mini.** A looped MoE (26.4B total, ~3.4B active) that replaced the 27B: both solved 9/9 in a head-to-head (183.3 s vs 194.6 s), with a 163,840-token context certified on the card ([inkling](kb/models/inkling-2-mini.md), [head-to-head](notes/2026-11-30-27b-vs-inkling.md), [decisions](kb/decisions.md)).
- **Qwen4-35B-A3B on Basalt.** The current model. Real agent turns logged 140–167 tokens/s, about 4.1–4.7× the 27B's prefill and ~3× its generation ([qwen4 speed](notes/2026-12-04-qwen4-speed.md)).

**Contributing upstream.** I reported a KV-cache ceiling in Basalt (issue #1359) with measurements from this card; it was fixed by PR #1406, merged on December 5, and the merged engine decodes at 170.7 tokens/s (mean of 3 runs) here ([basalt main](notes/2026-12-05-basalt-main.md)).

## 7. Tools I built around the agent

- [biblioteca](https://github.com/jkzero87/biblioteca) — memory across sessions: two MCP tools (`library_search`, `library_open`) the agent calls when it needs to remember what it did before; a search returns at most 8 cards.
- [manos](manos/README.md) — an MCP server that lets Claude, in the Claude desktop app, hand one task at a time to the local agent.
- [dsh-root-terminal](plugins/dsh-root-terminal/README.md) — thirteen tools for privileged commands, under a kernel Landlock sandbox.
- [tablero](tablero/README.md) — a task monitor for all my agent work: progress, ETA and overrun alerts. Its ETA comes from per-step budgets in each task, calibrated against how long past tasks really took.

## 8. How I work: design here, execute locally, measure everything

The division of labor is fixed: Claude does research and design in chat; the local agent executes clear, bounded tasks and reports; I pass each task and read each report. On December 7 alone the local agent completed 24 tasks this way, each taking 0.3 to 6.6 minutes (logged by tablero).

The rules that keep it honest:

- Every number comes from a command shown next to it, and every numbered task prints `STEP k/N` as it goes ([AGENTS.md](AGENTS.md)).
- A configuration is certified only if it survives a real ~17.5k-token prompt twice, in two separate launches ([method](kb/method.md)); what matters is time to a correct answer, not tokens per second.
- A rule enters a model's profile only after a failure seen in a real session, with its session id and date ([LEDGER](rules/LEDGER.md)).
- What did not work is kept in a cemetery so it is not tried again — for example, moving the KV cache to system RAM on the 27B: 12.1 tokens/s vs 64.2 ([cemetery](kb/levers/cemetery.md)).

## 9. What I build with it

- [jira-rag](https://github.com/jkzero87/jira-rag) — retrieval-augmented generation over 61,909 Apache Spark JIRA issues in PostgreSQL + pgvector, answered by a local model on the same 16 GB card. Its issue router decides on its own for 28.2% of issues with 92.6% of those correct, and picks the right component 74.6% of the time overall.
- [es-eval](https://github.com/jkzero87/es-eval) — a pre-registered measurement of whether Spanish speakers pay more: the 27B reasons about 50% longer in Spanish than in English (ratio 1.50 on MGSM). The prompt-level fix cut the gap by 28% but missed its pre-registered targets, so it was closed as a fail.
- [es-reasoning-finetune](https://github.com/jkzero87/es-reasoning-finetune) and [es-audit](https://github.com/jkzero87/es-audit) — the follow-up: LoRA fine-tuning on this card against the measured Spanish reading overhead (1.5401×), with a human audit of the benchmark translations first.
- [esp32cam](https://github.com/jkzero87/esp32cam) — a ~$10 camera that recognizes people at the door and talks with them through the local model; face detection takes ~2 ms per frame and nothing goes to the cloud.

## 10. December: an agent that does not get cut off and remembers more

The model change is in §6. The agent's own tools changed too this month:

- **It does not get cut off anymore.** When a reply hits the token cap, dsh ends the turn mid-work. The dsh-auto-continue plugin ([0.2.0](https://github.com/jkzero87/dsh-desktop-linux/pull/27), in [dsh-desktop-linux](https://github.com/jkzero87/dsh-desktop-linux)) watches for a `turn/end` whose reason is `max-tokens` and continues the turn in a new one through a follow-up message, up to three times by default. It came from a session on 2026-11-24 where the agent hit the cap mid-task.
- **It remembers more.** [biblioteca](https://github.com/jkzero87/biblioteca) no longer indexes only its own sessions: Claude Code session logs are extracted as cards (2026-12-14), and `library_open` reads Claude Code `.jsonl` sessions directly (2026-12-15). The library holds 826 cards.
- **The agent reads its own sessions.** [rust-lab](https://github.com/jkzero87/rust-lab) grew a set of `ses` subcommands beside the image proxy: an in-process parallel reader for dsh session logs (stats, grep), a turn-by-turn census, per-turn labels of rediscovered paths and errors, a live place map (`mapa-now`) and an automatic profile (`perfil`), plus an offline Qwen4 token counter verified against Basalt's `/tokenize`.
- **The audit gained machine reviewers.** The audit of the Spanish benchmark translations ([es-audit](https://github.com/jkzero87/es-audit)) added three AI reviewers on the full sets — Qwen4-35B-A3B and Inkling 2 Mini as dsh agents at xhigh effort, and Claude in chat — applying the same criterion as the human review ([note](https://github.com/jkzero87/es-audit/blob/main/notes/2026-12-09-ai-review-and-effort.md)).

Two more results, both from December 15:

- **The toolbox was merged upstream.** The dsh-free-search toolbox I built — one `extra_search` tool with a `mode` argument replacing 10 long-tail tool schemas, default off — was ported from my 0.9.100 fork onto upstream and opened as [PR #220](https://github.com/DDDMUC/dsh-free-search/pull/220): one commit, 14 files, +370/−18. Measured with the Basalt tokenizer, plugin-scoped (prompt section + all plugin tool schemas): 2,723 tokens with the toolbox off vs 884 with it on — the `extra_search` schema is 220 tokens vs 1,938 for the 10 boxed schemas. The initial port (4 phases: compatibility check, re-implementation + tests, token measurement, packaging + fork) was done by the local agent (Qwen4-35B-A3B on Basalt, dsh 0.3.0-rc.2) in one turn: about 18 minutes of agent work, 163 steps, context peaked near 108K with 2 automatic compactions, and a wiring test caught a real bug in its own code, which it fixed. Upstream moved twice while the PR was being prepared (1.2.2 → 1.2.5 → 1.3.0); the agent rebased it both times, including one conflict git did not flag (a new upstream tool that only registers in one mode broke a toolbox test) and one where upstream rewrote the README. Full suite on the final branch: 163 scripts, 2,326 checks, all passed (baseline 162 / 2,316). The maintainer merged it on December 16, 2026 (merge commit 7a441a7) with no changes requested; it ships in upstream 1.3.2, which my local install now runs. One feature stays in my fork: a configurable DuckDuckGo bot-wall cooldown (30 min in my profile vs upstream's 60 s).
- **Reasoning effort reaches the model on Basalt.** Measured on real tasks today, same model and setup:

  | level | task | steps | median reasoning per step | longest step |
  |---|---|---|---|---|
  | xhigh | full port, 4 phases | 163 | ~900 chars | 9,733 chars |
  | high | rebase with conflicts | 76 | ~886 chars | 7,723 chars |
  | low | rewrite PR description | 13 | ~506 chars | 8,371 chars |

  The level does reach the model — low thinks about half as much per step — and low was enough for a mechanical task (it made one malformed patch and fixed it itself); high and xhigh looked the same on these tasks. Small sample, different tasks, so this is a working rule (low = mechanical, high = normal agent work, xhigh only when high falls short), not a benchmark; a public reference agrees fixed effort levels are not cost-effective ([arXiv 2610.34491](https://arxiv.org/pdf/2610.34491)). Basalt caps reasoning at 16,384 tokens per response and no step came close: the largest single step output ~3,955 tokens.

## 11. December 16: desktop app performance, notifications, theme

- **Sidebar fix in the DSH desktop app.** In the flat session list every New Session click took seconds: the list rendered and animated all 807 sessions, with no cap and no virtualization. The fix caps the flat list at 50 rows plus "Show more", reusing the grouped view's own helpers. Renderer CPU per New Session click: **3.69 s → 0.76 s**. One file, +33/−4; 596/596 package tests pass. [PR #29](https://github.com/jkzero87/dsh-desktop-linux/pull/29), [release v0.3.0-rc.2-linux-port.2](https://github.com/jkzero87/dsh-desktop-linux/releases/tag/v0.3.0-rc.2-linux-port.2), reported upstream in [Discussion #14487](https://github.com/deepseek-ai/deepseek-harness/discussions/14487) (upstream does not take external PRs).
- **[plugins/dsh-notify](plugins/dsh-notify)** — one desktop notification when the agent asks for an approval, or finishes a turn of 30 s or more. Observes only; never answers or blocks a request. 7 tests.
- **[themes/neon-nocturno](themes/neon-nocturno)** — personal skin for the desktop app. Measured per process: a live `backdrop-filter` and a full-window overlay made the renderer use about 2.5× more CPU while a session ran, so v0.4 bakes the blur into an image and moves the scanlines into the background.
- **Biblioteca no longer starts twice per boot.** Every registered preset is mounted at startup, and the MCP server was declared in two presets; it now lives only in the default one (one `[biblioteca] starting` line, checked with the profile smoke test).

## 12. December 16-25: Rustia, my own agent in Rust

I stopped only adding plugins to someone else's agent and started building my own. [Rustia (dsh-rs)](https://github.com/jkzero87/dsh-rs) has its own desktop window, agent engine and model server, and runs a 35B model on the same 16 GB card. It began as a rewrite of parts of DeepSeek Harness, under one rule: a Rust piece stays only if it gives the same results and is equal or better when measured. The GPU work is still Basalt's.

![Rustia working](https://raw.githubusercontent.com/jkzero87/dsh-rs/main/docs/img/rustia-working.png)

- **Less waiting around the model.** On the same real task, 3 runs each side, the time per step outside the model went from 705.5 ms to 315.6 ms (median).
- **Faster commands in the desktop app.** With only the command runner changed, a bash call went from 251 ms to 77 ms (median). It ships in my Linux build.
- **Same tokens, less time.** The Rust tokenizer gave identical ids on 2,628,560 tokens from real prompts, 7.7x faster on a cold start.
- **What did not win.** The approval judge stayed in JavaScript inside the plugin, because the Rust version started slower. My own draft model tied with the published one, so the published one stayed. Forgetting old text by use helps short sessions; long ones do not improve yet.

Every number is in the [results table](https://github.com/jkzero87/dsh-rs#results), with the method in [RESULTS.md](https://github.com/jkzero87/dsh-rs/blob/main/RESULTS.md).

## Map of the repositories

- **The agent I use every day:** [Rustia (dsh-rs)](https://github.com/jkzero87/dsh-rs)
- **The story and the lab:** [local-llm-lab](README.md) — this repo: measurements, knowledge base ([kb/](kb/)), notes, plugins, manos and tablero.
- **The agent platform:** [dsh-desktop-linux](https://github.com/jkzero87/dsh-desktop-linux) · [biblioteca](https://github.com/jkzero87/biblioteca) · [dsh-compaction-select](https://github.com/jkzero87/dsh-compaction-select) · [dsh-cite-sources](https://github.com/jkzero87/dsh-cite-sources) · [rust-lab](https://github.com/jkzero87/rust-lab) (a Rust rewrite of the image proxy in front of the model server, plus the `ses` tools for reading dsh session logs)
- **Earlier agent designs:** [chimi](https://github.com/jkzero87/chimi) · [data-engineer-prep](https://github.com/jkzero87/data-engineer-prep) (where the first agent and suach live)
- **Built with the platform:** [jira-rag](https://github.com/jkzero87/jira-rag) · [es-eval](https://github.com/jkzero87/es-eval) · [es-reasoning-finetune](https://github.com/jkzero87/es-reasoning-finetune) · [es-audit](https://github.com/jkzero87/es-audit) · [esp32cam](https://github.com/jkzero87/esp32cam)
