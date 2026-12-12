# Swift 1.5 (Qwen3.8-27B) at ~3.5 bits on 4 Pis with distributed-llama: research and plan

Status (4 Dec 2026, 11:10): **built; guessing added to the API server (section 11); Swift 27B converted and tested on jarvis as 4 nodes; MTP guess-and-check built and tested on the 4B.** Swift 27B tested on the 4 Pis 4 Dec 07:53–08:21 (section 10).
Code: `~/.cache/fred-llm/dl/q3k` (local git, outside this repo). Results: section 8.

## 1. The model (checked against the real files)

- `ukisai/Swift-1.5-Qwen3.8-27b`, a fine-tune of `Qwen/Qwen3.8-27B`. Its `config.json` and tensor names are identical
  to the base model; only the weight values differ. It is 27.8 B parameters in BF16, 55.6 GB in 18 files of 2–4 GB.
- Shape: 64 layers (48 Gated DeltaNet + 16 gated attention, every 4th), hidden size 5120, feed-forward 17408,
  attention 24 query heads / **4 KV heads** / head size 256, DeltaNet 16 key heads / 48 value heads / size 128, vocabulary 248 320,
  separate output layer (not tied). It also contains a vision part and 1 extra "MTP" layer; we skip both.
- Licence: "Swift Open License v1.0" on top of Apache-2.0. Free under US$1M revenue, attribution required. Fine for a class project.

## 2. Does distributed-llama already handle it?

Mostly yes. Its Qwen 3.5 code (`src/graphs/qwen35-graph.cpp`, `converter/convert-model-qwen35.py`) reads this
config, strips the vision part, and splits 4 ways: 4 KV heads → 1 per Pi, 16/48 DeltaNet heads → 4/12 per Pi, and the
DeltaNet code handles 3 value heads per key head. **4 Pis is the maximum** for this model. Nobody has run a 27B on it
yet, so the first end-to-end test is still the proof.

What it lacks: a format below 4.5 bits, more than one weight format per model, and a converter that works shard by shard.
No upstream branch or any of the 266 forks has low-bit work.

## 3. Memory (per Pi; budget ≈ 3.0 GB)

| Weights | Total | Per Pi |
|---|---|---|
| Q40 everywhere (today's only option, 4.5 bits) | 14.4 GB | 3.60 GB, **doesn't fit** |
| Q40 attention + 3-bit feed-forward | 12.2 GB | 3.04 GB, **doesn't fit** |
| **Q3_K most layers, Q5_K for K/V, Q4_K output (3.50 bits)** | 11.2 GB | **2.81 GB** |

Add about 0.13 GB for the attention memory at 4096-token context (half that at 2048) and about 0.1 GB of working buffers, giving
**≈ 3.05 GB per Pi**. That fits with the Pis headless (3.6 GB free), and is tight with the desktop running (3.36 GB free). The word table
(the vocabulary's lookup table) stays on hung-pi's SD card thanks to our word-table patch; stored at 8 bits it is 1.35 GB on disk instead of 5.1 GB.
The whole model file is about 12.6 GB. Each Pi has 20 GB free.

## 4. Ways to get to 3.5 bits

| Option | Work | Quality | Speed on Pi 4 |
|---|---|---|---|
| **A. Port llama.cpp's Q3_K/Q4_K/Q5_K formats; we quantize the BF16 weights ourselves using the published Swift importance file** | ~3 days | Good (see below) | Good: no special CPU features needed |
| B. Load a ready-made Swift GGUF (e.g. IQ3_XXS 12.3 GB, measured KLD 0.074) | ~4–5 days | Measured, good | IQ3 runs at ~½ the speed of Q3_K on Arm |
| C. Our own simple 3-bit format (32-weight blocks) | ~2 days | Worst: like Q3_K without an importance file | Good |
| D. llama.cpp's own multi-machine mode with a ready GGUF | ~½ day, no code | Measured | Pis work one after another: est. 3–4× slower |

Why not B: the ready Swift GGUFs mix 6 to 11 number formats each, and llama.cpp stores the DeltaNet value heads in a
different order, which breaks the 4-way split for one weight group unless the loader re-sorts it. More kernels, more
risk, slower.

Terms: an **importance file** (llama.cpp "imatrix") records which weights matter most on real text, so rounding
protects them. The Swift publisher released theirs (`imatrix-swift15-v1mix.gguf`, 10 MB). **KLD** measures how far the
compressed model's next-word probabilities drift from the original (0 = identical).

Licences: llama.cpp/ggml and distributed-llama are both MIT, so copying the kernels with the ggml copyright notice is fine.

## 5. Recommended plan (option A)

1. **Kernels** (~1 day). Copy ggml's Q3_K, Q4_K and Q5_K block formats and their dot-product code (plain NEON for the
   Pi 4, AVX2 for jarvis, plain C reference). The layer inputs are converted to ggml's 8-bit Q8_K format just
   before each multiply, so the copied code needs almost no change. What travels between Pis stays Q80.
   Unit tests compare each kernel against the plain-C reference on random data.
2. **Model file and graph** (~½ day). Allow a different format per weight group (feed-forward, attention, K/V,
   output); store the word table at 8 bits on disk.
3. **Streaming converter** (~½ day: 2–4 h to write and test, then ~1–2 h of unattended download and rounding for the 27B). Download one BF16 file (2–4 GB), quantize its tensors with ggml's own
   importance-aware rounding (called from Python), append to the output, delete the file, next. Never holds the full model.
4. **Quality tool** (~½ day). Add a perplexity/KLD mode to distributed-llama (score a fixed text, compare word
   probabilities against a reference run).
5. **Tests on jarvis** (~½ day). Qwen3.5-4B: it is the only small sibling with 4 KV heads and more value than key
   heads, so it tests the same 4-way split on localhost. Run BF16, Q40 and our 3.5-bit mix on the same text. Then
   convert the 27B.

With 3 builder agents working in parallel (kernels / converter / graph + quality tool) this is about 1 day elapsed.

**How we measure quality.** On Qwen3.5-4B: perplexity and KLD against the BF16 model on ~100k tokens of
WikiText, for Q40 and for our mix. Pass if our mix is within about 1.5× of Q40's KLD. Also check that our numbers
match llama.cpp's on an equivalent Q3_K mix, which proves the kernels are right.
**Expected quality** (estimate): between llama.cpp's Q3_K_S and Q3_K_M. On the Swift model the publisher measured Q3_K_M
at KLD 0.057 and IQ3_XXS at 0.074; Q4_K_M is 0.014. On Llama-3-8B the gap from Q3_K_S to Q3_K_M is large
(0.20 vs 0.084), and it shrinks for bigger models. If our first mix is poor, we move bits to the feed-forward
down layer (what Q3_K_M does), paid for by a shorter context.

## 6. Speed estimate (**estimate, not measured**)

Measured anchor: distributed-llama ran Llama 2 13B Q40 on 4 × Pi 4 at 848 ms per word piece (1.8 GB of weights per Pi).
Ours reads 2.8 GB per Pi (×1.55), Q3_K costs more work to unpack per byte, and each word piece needs 128 small
syncs over the switch instead of 80 (each about 5 KB; a fraction of a millisecond on gigabit).

**Estimate: about 0.5 word pieces per second (range 0.4–0.8), so 1.3–2.5 s each.** A 300-word answer takes about
8–15 minutes, and Swift still "thinks" before answering. Reading a long prompt will also be slow; we'll measure it.
For comparison, Qwen3 14B at Q40 (2 GB per Pi, no new code) should be roughly 2× faster.

## 7. Blockers and decisions for Hung

1. **Disk on jarvis.** It has 9.4 GB free; the 27B output file is about 12.6 GB. Options: free about 15 GB on jarvis,
   use a USB drive, or have the converter write straight to hung-pi's SD card (changes a Pi, needs your OK).
   Peak disk need is the output plus one 2–4 GB download piece (the piece can sit in RAM instead), never the whole 55 GB.
   The 4B tests fit on jarvis as is.
2. **Deadline.** Due 9 Dec; this is 1–2 days of build plus a long conversion run. The rubric weights evidence over tooling.
3. **Pis.** Nothing installed on any Pi until you and each owner say yes. Running it also needs the Pis free of the FrED app.

## Sources

- Swift model, config, GGUF tensor mixes and KLD table: huggingface.co/ukisai/Swift-1.5-Qwen3.8-27b, `-GGUF`,
  `-GSQ-RCO-GGUF` (headers read with range requests; no weights downloaded).
- llama.cpp V-head reordering: `conversion/qwen.py`, class `_LinearAttentionVReorderBase`.
- Q3_K layout and no-dotprod NEON path: llama.cpp `ggml-common.h`, `ggml-cpu/arch/arm/quants.c`, `ggml-cpu-impl.h`.
- Quality on Llama-3-8B: llama.cpp `tools/perplexity/README.md`. IQ3 vs Q3_K speed on Arm: llama.cpp PR #5676.
- Pi 4 cluster speeds: distributed-llama README @aec85b9, discussions #104 and #124.
- Notes and header dumps: `~/.cache/fred-llm/research/`.

## 8. Results so far (jarvis, measured)

**Build.** 4 builders in parallel, 33 min. Tests: kernels 117/117 (byte-identical to llama.cpp's ggml, on jarvis and on an
emulated Pi 4 Cortex-A72 and Cortex-A76), converter 14/14, graph 88/88.

**Quality on Qwen3.5-4B** (WikiText-2, 10 windows of 512 tokens, 2550 scored tokens; reference = the same model at full 32-bit precision, perplexity 11.08):

| Version | Size of matrices | Perplexity | Drift (KLD) | Top word same as reference |
|---|---|---|---|---|
| Full precision (reference) | 4 bytes/weight | 11.08 | 0 | 100% |
| Q40, 4 nodes (4.5 bits) | | 11.68 (+5.4%) | 0.050 | 86.0% |
| **Our 3.5-bit mix, 1 node** | 1.92 GB | 12.03 (+8.6%) | 0.105 | 82.2% |
| Our 3.5-bit mix, 4 nodes, 32-bit sync | | 12.04 | 0.105 | 81.7% |
| Our 3.5-bit mix, 4 nodes, 8-bit sync | | 12.01 | 0.105 | 82.2% |

What this says:
- **Splitting over 4 nodes costs nothing measurable**, with either 32-bit or 8-bit traffic between nodes. Use 8-bit on the Pis.
- **3.5 bits drifts about 2× as much as Q40 on a 4B model.** That misses the 1.5× target set in section 5. It is in line with llama.cpp's
  own numbers (Llama-3-8B: Q4_0 0.072, Q3_K_S 0.200, Q3_K_M 0.084). Big models lose less: on Swift 27B the publisher measured
  Q3_K_M at 0.057 and Q4_K_M at 0.014. Our 27B mix should land near Q3_K_M (estimate, not measured).
- There is no memory left to give more bits (all of the feed-forward down layer at 4 bits would add 0.19 GB per Pi).
  The only way to better quality at the same size is the IQ3 formats the publisher used (KLD 0.051 at 11.8 GB), which need
  extra kernels and run about half as fast on Arm.

Speed on jarvis (not the Pis): 4B 3.5-bit 8.6 tokens/s on 1 node; full precision 10.8.

**Swift 1.5 27B, 3.5-bit mix** (`/mnt/models/fred-llm/out/dllama_model_swift15_27b_q3k35.m`, 12.67 GB; converted in 9 min):
- Runs as 4 nodes on jarvis (root + 3 workers, 8-bit sync) and writes coherent text.
- Memory per worker, measured: 2,870–2,925 MB while running, peak 3,020 MB while loading. The root's own memory is about the same;
  it also streams the 12.7 GB file through the disk cache at startup (reclaimable). A Pi has 3,365 MB free with the desktop, ~3,600 headless.
- Perplexity on the first 4 WikiText windows: 6.28 ± 0.50 (the 4B at full precision scores 11.08 on 10 windows). No full-precision 27B
  reference fits on jarvis, so the 27B's drift is not measured.
- Network: the root sends ~2.1 MB and receives ~2.8 MB per word piece (128 syncs).
- Speed on jarvis 1.1 word pieces/s generating, 1.5/s reading text. All 4 nodes share one machine here, so this says nothing about the Pis.

## 9. MTP guess-and-check (speculative decoding)

Built 4 Dec (4 builders, 29 min). The MTP layer guesses k word pieces ahead; the main model checks them all in one step.
**Check: at temperature 0 the text is identical to plain decoding** for k = 1, 2, 3, 4 (Qwen3.5-4B, 128 word pieces).

Qwen3.5-4B on jarvis, 1 node (jarvis was also running a scored test, so speeds are rough):

| Guesses k | Word pieces per main step | First guess right | Main step time | Speed |
|---|---|---|---|---|
| 0 | 1.00 | | 114 ms | 8.8/s |
| 1 | 1.64 | 64% | 164 ms | 8.9/s |
| 2 | 1.98 | 63% | 233 ms | 7.0/s |
| 3 | 2.26 | 62% | 288 ms | 6.4/s |
| 4 | 2.31 | 59% | 337 ms | 5.5/s |

jarvis does not get faster because checking 5 word pieces costs 3x one (it is limited by arithmetic). The gain on a Pi depends on
how much a 2–5 row step costs there compared with 1 row; that must be measured on a Pi (benchmark binary ready:
`~/.cache/fred-llm/build/a/out/kq-batch-bench-a72`). Speed on a Pi = (word pieces per step) / (step time ratio).

**Swift 1.5 27B with MTP** (`/mnt/models/fred-llm/out/dllama_model_swift15_27b_q3k35_mtp.m`, 12.9 GB; MTP layer at Q4_K,
60 MB per node). 4 nodes on jarvis, 8-bit sync, 64 word pieces at temperature 0, one prompt (small sample):

| Guesses k | Text vs k = 0 | Word pieces per main step | Guess 1 right | Speed on jarvis |
|---|---|---|---|---|
| 0 | | 1.00 | | 0.80/s |
| 1 | identical | 1.88 | 92% | 1.35/s |
| 2 | identical | 2.77 | 100% (17/17) | 1.48/s |
| 3 | identical | 3.13 | 87% | 1.29/s |

Swift's guesses are right far more often than the 4B's (about 90% vs 62% for the first guess). Even on jarvis, where checking
extra word pieces is expensive, 2 guesses gave 1.85x. Memory per worker, measured: 2,947 MB with MTP loaded (k = 0),
2,987 MB with guessing on (k = 1–3), peak 3,083 MB while loading; the root's own memory is about 3,020 MB. A Pi has
3,365 MB free with the desktop. Files moved to /mnt/models/fred-llm/work/ (links left in ~/.cache/fred-llm/) per the storage rule.

## 10. Swift 27B on the 4 FrED Pis (measured, 4 Dec 2026)

Setup: isaac-pi is the root (holds the 12.9 GB file on its SD card), hung-pi, baran-pi and yoon-pi are workers, wired
gigabit switch, 4 threads per Pi, normal 1.8 GHz cap, desktop running, 8-bit sync, 64 word pieces at temperature 0, the same
prompt as on jarvis. The Qwen3.5-9B service was paused for the test (owner's OK) and answered again at 08:20.
Program: our fork, cross-compiled for the Cortex-A72 (`/mnt/models/fred-llm/work/build/lead/arm/dllama`).
Raw data: `/mnt/models/fred-llm/work/build/lead/pi27b/out/`.

| Guesses k | Writing speed | vs k = 0 | Word pieces per main step | Main step time | Text vs k = 0 |
|---|---|---|---|---|---|
| 0 | 0.81/s (1.24 s each) | | 1.00 | 1.24 s | |
| **2** | **1.13/s** | **1.40x** | 2.77 | 2.24 s | identical |
| 3 | 0.94/s | 1.16x | 3.07 | 2.96 s | identical |

Reading the prompt (17 word pieces): 1.15/s. Loading the model takes about 5 minutes (12.9 GB from the SD card, shared out over the switch).

- **Best setting on the Pis: 2 guesses, 1.4x faster.** The guesses are right as often as on jarvis (first guess 87–100%),
  but checking more word pieces costs more on the Pi 4 than on a graphics card. Kernel benchmark on hung-pi (Q3_K, one node's
  feed-forward slice, 4 threads): 1 row 2.5 ms (about 3.8 GB/s, i.e. limited by memory), 2 rows 3.5 ms, 4 rows 7.4 ms,
  5 rows 9.7 ms. Beyond 2 rows the Pi is limited by arithmetic.
- **Memory fits, tightest on baran-pi.** Peak per worker 3,082 MB; least memory left free during the runs: hung-pi 396 MB,
  baran-pi 227 MB, yoon-pi 349 MB. The root (isaac-pi) peaked at 3,373 MB including the word-table pages read from the
  SD card, with at least 476 MB left free.
- **Temperature: 71–79 °C, no throttling seen in any sample** (10 s sampling). The Pis have no heatsinks; the
  clock-step test found that long runs at 1.8 GHz do throttle, so long sessions may be a little slower.
- My earlier estimate (0.5/s without guessing) was too low; the measured 0.81/s is about 1.6x better.

## 11. Guessing in the API server (`dllama-api --spec-draft K`, built and tested on jarvis, 4 Dec 2026)

What changed (fork tree `/mnt/models/fred-llm/work/dl/q3k`): `src/dllama-api.cpp` uses the same guess-and-check loop as
`dllama` (`SpecDecoder`). `src/spec-decoder.{hpp,cpp}` gained `rewind()` so a new conversation can start from position 0.
The server now also remembers which position the model's running memory has reached. If a follow-up request would
continue from a different position (for example after an earlier request stopped half way), it starts the conversation
over instead of continuing from the wrong memory. Qwen3.5's DeltaNet layers keep one running memory, not a per-position
cache, so this matters with and without guessing. Each answer logs one line: word pieces per pass and how often the first
guess was right.

Test (`/mnt/models/fred-llm/work/build/lead/api/api_test.sh`, results in `out/`): 4 nodes on localhost, Qwen3.5-4B
3.5-bit + MTP, 6 chat requests. The requests cover a new chat, a follow-up turn (streamed), a new conversation after a long
one, an answer cut at 5 word pieces, and a follow-up after the cut answer.

| Run | Answers identical to guessing off |
|---|---|
| 2 guesses, temperature 0 | 6 of 6 |
| 3 guesses, temperature 0 | 6 of 6 |
| 2 guesses, temperature 0.7, fixed seed | 6 of 6 (and different from the temperature-0 answers, so sampling was on) |

Speed on jarvis with 2 guesses, while the machine was quiet: 1.5–1.6x faster per answer, 2.5 word pieces per pass, first guess
right 79–93%. Later runs overlapped other sessions' builds and aren't speed data. The Arm build
(`/mnt/models/fred-llm/work/build/lead/arm/dllama-api`) passes the kernel and decoder tests under the Arm emulator.
**Not yet run on the Pis.**

Use: add `--spec-draft 2` to the `dllama-api` command line. It needs a model file converted with the MTP layer, and
`--max-batch-size` at least K + 1 (the default is 32).

**Request settings (added 4 Dec 11:10).** The server now uses each request's `temperature` and `top_p`. Before, it
ignored them and always used its own `--temperature` / `--topp`. A request that doesn't send them still gets the server's
values. Tested: a request with temperature 0 sent to a server started at 0.7 gives the same answer as the greedy run.

## 12. Each Pi loads its own file (built and tested on jarvis, 4 Dec 2026; Pi test queued)

Before: isaac-pi reads the whole 12.9 GB model from its SD card and sends each worker its quarter over the switch
(about 5 minutes). Now `dllama split` writes one file per node with exactly the weights that node needs. It is the same
data the root would have sent, in the same order.

    dllama split --model M.m --nodes 4 --output P              # P.node0.dls .. P.node3.dls (--node i: only that one)
    root:    dllama inference|chat / dllama-api --model P.node0.dls ...   (holds the model header and the word table)
    workers: dllama worker --slice-file P.nodeN.dls ...          (N = position in --workers, starting at 1)

A worker started without its file, with another node's file, or with a file from a different model or split stops with a
clear message. The root and the files share a fingerprint, checked when the root connects. Code:
`src/nn/nn-slices.{hpp,cpp}` (new), plus small changes in `nn-network.*`, `graphs/graph.cpp`, `app.*` and `dllama.cpp`.

Sizes for Swift 27B: root file about 4.1 GB (its quarter plus the 1.3 GB word table), each worker file about 2.8 GB.

Tests on jarvis (`/mnt/models/fred-llm/work/build/lead/slices/slice_test.sh`, Qwen3.5-4B + MTP, 4 nodes on localhost):

| Check | Result |
|---|---|
| Text, files vs normal loading, no guessing and 2 guesses | identical |
| Perplexity on WikiText (every position's word scores) | 14.9854 both ways |
| Writing one node's file alone vs all at once | byte-identical |
| Worker without its file / files in the wrong order | stops with a clear message |
| Workers with files but root sending weights as before | works (the root's weights win), identical text |
| API server from files | works |
| Pi CPU (emulated Cortex-A72 root and worker) reading files written on jarvis | same text |

Pi test: jarvis unit `fred-llm-27b-slices` (`pi_slices.sh`). It waits for the other sessions' Pi tests, then writes and
copies one file at a time (at most 4.1 GB on jarvis at once), cold-starts with empty disk caches, measures the load
time and checks the text against the 7:53 run. **hung-pi has only 2.9 GB free and needs about 4.1 GB (file plus 1 GB
kept free), so the job stops at its disk check unless space is freed there.**

## 13. Faster DeltaNet update (ported from the CPU-memory session, built and tested on jarvis, 4 Dec 2026)

The CPU-memory session found that the DeltaNet state update walked each 128 x 128 state column by column, in four
passes. Done row by row in two passes, it took 36 → 4.3 ms per word piece on the 9B on the Pis. Our fork uses the same
row-by-row order, in `gatedDeltaNetUpdate` (`src/nn/nn-cpu-ops.cpp`). The update also writes the head's output in
the same pass. The rollback replay runs the very same function (it writes the output into scratch), so guessing and
plain decoding still execute the same instructions on the state.

Results on jarvis (`/mnt/models/fred-llm/work/build/lead/deltav2/`):
- **Guessing still gives exactly the plain-decoding text:** 1 node and 4 nodes, 2 guesses, and 3 guesses with
  deliberately wrong guesses forced in (`spec_check.sh`, 200 word pieces each).
- **Not bit-identical to the old version in our build** (unlike in the CPU session's build). A debug binary that runs
  both on every real call shows last-digit rounding differences. Across a whole model these add up to a drift (KLD) of
  0.0027 between old and new and the same top word 96.8% of the time. Perplexity on WikiText: 10.93 (old) vs 10.92 (new).
  Neither is more correct; for scale, our 3.5-bit rounding itself gives a drift of 0.105.
- The same check on random inputs (`testdelta_ours.cpp`, Swift's per-Pi shape) was byte-identical on jarvis and in the
  Pi build, so the differences come from how the compiler treats the code inside the full program.
- Speed on jarvis, 4 nodes, 2 guesses: 4.21 → 4.73 word pieces/s. The Pi number comes from the queued Pi job, which runs
  the faster kernel with and without guessing (`dllama-dv2`). It also runs the old kernel (`dllama`) once, for the
  text check against the 7:53 run.

Pi binaries: `arm/dllama` (faster kernel), `arm/dllama-oldgdn` (old kernel, same as the 7:53 run plus per-Pi files).

### Pi results for sections 12 and 13 (measured 4 Dec 2026, 14:57–15:05; data in `/mnt/models/fred-llm/work/build/lead/slices/pi27b/`)

Same setup and prompt as section 10 (root isaac-pi, 4 threads, 64 word pieces, temperature 0). The per-Pi files were made
on isaac-pi from its full model (8–10 min each) and sent over the wired switch (about 3 min 20 s each, ~14 MB/s). Every
checksum matched the same file made on jarvis. The 9B service was paused 14:57–15:05 and answered again at 15:07.

| Run | Writing speed | Text vs the 7:53 run |
|---|---|---|
| Per-Pi files, old DeltaNet update, 2 guesses, cold start | 1.18/s (7:53: 1.13) | identical |
| Faster DeltaNet update, no guessing | 0.93/s (7:53: 0.81, +15%) | identical |
| Faster DeltaNet update, 2 guesses | 1.19/s | identical |

- **Loading: about 80 s from a cold start** (disk caches emptied), against about 5 minutes before. That's the whole run
  (135 s) minus reading the prompt (14 s) and writing (40 s). The log's own timestamps can't split it further: the
  static Pi program buffers its output.
- **The faster DeltaNet update helps plain writing (+15%) but barely helps with 2 guesses** (1.18 → 1.19/s). With it,
  2 guesses give 1.28x over plain, down from 1.40x, because plain writing got faster.
- Free disk after: isaac-pi 3.6 GB (it holds the full 12.9 GB model and its 4 GB file), hung-pi 4.4, baran-pi 13, yoon-pi 4.7.

## 14. Guessing on the 9B and 4B Q40 files (jarvis, 5 Dec 2026; Pi run not done yet)

Hung asked for guessing (MTP) on the Qwen3.5 models the Pis already run, the 9B first, then the 4B.

- **Model files.** `converter/add_mtp_q40.py` copies a tested Q40 file and appends the guessing layer. The main weights
  stay byte for byte the same (checksum checked). The layer's matrices are Q40, except "fc", which stays at full
  precision because it reads unrounded inputs. Files: `/mnt/models/fred-llm/out/dllama_model_qwen35_4b_q40_mtp.m`
  (+113 MB) and `dllama_model_qwen35_9b_q40_mtp.m` (+252 MB, about 63 MB per Pi). The 9B's guessing layer was fetched
  by byte range (487 MB, `lead/fetch_mtp.py`); its Q40 file was streamed through the tool from the publisher.
- **Two patches from the CPU-memory session are in our tree.** `fredbatch.patch`: a batched Q40 kernel whose result per
  row is the same at every batch size, so checking guesses equals plain decoding. `fredpeer.patch`: workers announce
  their number when they connect to each other, which fixes a start-up race that made separate Pi runs differ by rounding
  (about 3 in 10 start-ups landed in a second state).
- **Kernel test in our Pi build** (their `testbatch.cpp` linked against our Arm objects, under the Arm emulator): all 768
  cases exact.
- **4B Q40 + guessing on jarvis** (`lead/q40mtp/spec_check.sh`, 200 word pieces): 2 guesses and 3 guesses with forced
  wrong guesses give exactly the plain text, on 1 node and on 4 nodes. First guess right 93–100% on this prompt.
  jarvis speed says nothing here: on x86 the batch falls back to one row at a time.
- **9B Q40 + guessing on jarvis: passed** (`lead/q40mtp/run9b.sh`, result in `lead/q40mtp/spec_9b.txt`; 4 nodes on
  one machine, 72 word pieces). 2 guesses and 3 guesses with forced wrong guesses both give exactly the plain text.
  First guess right 16 of 17 checked (94%) on this prompt. The speeds in that file are jarvis speeds and say nothing
  about the Pis.
- **Next:** Pi run for 1–4 guesses at 3 threads (9B, then 4B), when the Pi queue is free. The port into the service build is section 15.

## 15. Guessing moved into the 9B service's build (patch built and tested on jarvis, 5 Dec 2026; not on the Pis)

The 9B service runs its own copy of distributed-llama (owned by the "Pi Cluster LLM Split and RAM Budget" session), so
the guessing code was moved into that copy and handed over as a patch. Nothing was installed anywhere.

- **Patch:** `/mnt/models/fred-llm/work/build/lead/svcport/mtp-on-cfcb734.patch` (20 files, +1387/−59, against their
  commit cfcb734). Notes for the owner: `PATCH_NOTES.md` in the same folder. Sent to the owner session on 5 Dec.
- **Off by default.** `DLLAMA_MTP=1` loads the MTP layer; `--spec-draft N` turns guessing on. With both off the program
  behaves as today.
- **All four Pis need the same build** when it is installed: the message between the Pis grew (8 → 24 bytes).
- **Tests on jarvis (x86, 4B Q40, measured):**
  - Scores byte for byte the same and words the same: their build vs the patch switched off vs guessing on (2 guesses,
    and 3 forced right-and-wrong guesses), on 1 node and 4 nodes, at temperature 0 and at 0.8 with a fixed seed.
  - Their own saved-prompt test (`tests/prefix-tree-test.sh`): 24 of 24 checks pass on their build, on the patch
    switched off and with guessing on; 9 of 9 answers identical each time.
  - Service settings (temperature 0.8, top-p 0.9), 24 two-turn answers: 24 of 24 identical with guessing on.
  - Guess quality on the 4B: first guess right 74–85%; 903 words in 423 main passes (2.13 words per pass) with 2 guesses.
- **Not done:** Arm build, any Pi run, speed. A trap found on the way: two graph segments with the same op name get
  only one set of weights from the loader, so the scores op must be one segment.
- **Next:** the owner reviews and merges; then the Pi run from section 14 (1–4 guesses at 3 threads, 9B then 4B) when the
  Pi queue is free.

## 16. One position table for all attention layers (27B, built and tested on jarvis, 5 Dec 2026; not on the Pis)

Each of the 17 full-attention layers kept its own copy of the same position table ("rope cache") and its own scratch
buffer. Now one of each per node serves all layers. On by default; `DLLAMA_SHARE_ATT_BUFFERS=0` on the root gives the
old layout (workers follow the root). Change: `src/graphs/qwen35-graph.cpp` in the 27B tree (`work/dl/q3k`).

- **Same output (measured, jarvis, 4B in the 27B's 3.5-bit format):** text identical with and without sharing on 1 and
  4 nodes, with guessing off and with 2 guesses; raw scores byte for byte the same on 4 nodes (20 words).
- **Memory each worker reports, real 27B, 4 nodes on jarvis (measured):**

| Context (words) | Old layout | Shared | Saved |
|---|---|---|---|
| 2048 | 3009 MB | 2953 MB | 56 MB |
| 4096 | 3137 MB | 3025 MB | 112 MB |
| 8192 | 3392 MB | 3168 MB | 224 MB |

- 4096 words with sharing costs about what 2048 words cost before. Speed is unchanged by design (not measured).
- **Open:** the old layout at 8192 words stalled twice on jarvis during loading (no output from the root, stopped by the
  guard); the shared layout at 8192 ran. Cause not found.
- Scripts and logs: `/mnt/models/fred-llm/work/build/lead/share/` (`share_check.sh`, `mem27b.sh`).

### Pi result for section 16 (measured 5 Dec 2026, 18:32–18:46; data in `/mnt/models/fred-llm/work/build/lead/share/pi/`)

Real 27B on the 4 Pis, same program and files for all three runs, 2 guesses, 4 threads, one run each.

| Run | Text | Reading (17 words) | Writing (47 words) | Main Pi reports | Hottest Pi at end |
|---|---|---|---|---|---|
| Old layout, 2048 | reference | 1.37 words/s | 1.33 words/s | 4298 MB | 71.5 °C |
| Shared, 2048 | identical | 1.38 words/s | 1.29 words/s | 4242 MB | 73.0 °C |
| Shared, 4096 | identical | 1.38 words/s | 1.30 words/s | 4313 MB | 73.0 °C |

- Text is identical in all three. Reading speed is unchanged. Writing is 2–3% lower with sharing in this single
  comparison; one run each cannot tell that apart from run-to-run spread, so it is not shown to be slower or equal.
- The workers' own memory lines were not captured on the Pis (the jarvis figures above stand for them).
- The 9B service was stopped for the test and answered again at 18:46.
- **Next:** repeat old vs shared a few times each if the 2–3% matters.

### 16.1 Network time per step on the Pis (5 Dec, 21:23 to 21:32, one run each)

Test `share/pi_sync.sh` through fred-queue (job a1f756d7), 27B, shared table, 2048 context, 4 threads. "Sync" is the
time the main Pi spends in the exchange steps of one main pass; it includes waiting for slower Pis.

| Run | Main pass | Sync (mean / median) | Sent | Received |
|---|---|---|---|---|
| 2 guesses (17 passes) | 2288 ms | 415 / 385 ms (18%) | 6.6 MB | 10.9 MB |
| no drafting (47 words) | 1288 ms | 281 / 286 ms (22%) | 2.1 MB | 2.8 MB |

- Drafting moves 3 to 4 times the bytes but Sync grows by only about 100 to 130 ms. So most of Sync is the 128 round
  trips and waiting, not bytes.
- The exchanged vectors are already 1 byte per number (Q80) and all are used (CPU session, code reading). The only
  payload left to cut is the final scores (F32, every vocabulary word, each row): about 4.7 MB of the 10.9 MB.
  Expected gain from that: a few percent at most (estimate, not tested).
- This run was about 20% slower than the 18:32 run (main pass 2288 ms against about 1900 ms; Sync without drafting
  281 ms against 125 ms at 15:02). The workers showed 58 to 395 MB in swap. Cause not found; the percentages need
  a repeat before they are quoted.

### 16.2 Letting the drafting layer skip most of the prompt (jarvis, 9B Q40, 5 Dec)

Test `prewin/prewin.sh`: 3 FrED-style prompts (about 360 tokens each), 2 guesses, test switch
`DLLAMA_MTP_PREFILL_WINDOW=N` (the drafting layer reads only the last N prompt positions). Text was the same in all 15 runs.

| Drafting layer reads | First guess right | Second guess right | Words per main pass |
|---|---|---|---|
| whole prompt (today) | 88% | 74% | 2.62 |
| last 64 | 78% | 55% | 2.33 |
| last 32 | 79% | 55% | 2.34 |
| last 8 | 80% | 53% | 2.33 |
| last 1 | 81% | 51% | 2.32 |

- Skipping costs about 11% of the words per main pass, whatever the window. Reading saved on the Pis: about 3% (9B,
  calculated). So skipping only pays when reading takes more than about 4 times as long as writing.
- Skipped positions were left as zeros, not masked out; a masked version might lose less. Not tried.
- The 4B part did not run (the job hit its time limit). Not restarted.

### 16.3 Compute and exchange time on each Pi (6 Dec, 01:12 to 01:20, one run each)

Test switch `DLLAMA_NODE_TIMING=1` on the workers (27B tree only) prints each Pi's own compute and exchange time per
pass. 27B, 2048 context, 4 threads. Median per pass, ms:

| | isaac-pi (root) | hung-pi | baran-pi | yoon-pi |
|---|---|---|---|---|
| no drafting: compute | 994 | 998 | 987 | 994 |
| no drafting: exchange | 311 | 353 | 329 | 325 |
| 2 guesses: compute | 1677 | 1599 | 1563 | 1587 |
| 2 guesses: exchange | 525 | 408 | 386 | 439 |

Speed in this run: 0.77 words/s without drafting, 1.10 with 2 guesses.

- The four Pis compute at the same speed (within 1%), so giving them unequal shares gains nothing.
- Every Pi spends about the same time in exchanges: about 2.5 ms for each of the 128 exchanges per pass. No single Pi
  holds the others up on average.
- Drafting adds 60 to 200 ms of exchange time per pass. Sending its three rows in one round could win back at most
  that, about 3 to 8% of a drafting pass.
- Not measured: how much of the 2.5 ms is the wire and how much is waiting for whichever Pi finishes a step last.
- Files: `/mnt/models/fred-llm/work/build/lead/share/pi_timing/`.

### 16.4 Same test at 3 threads per Pi (6 Dec, 02:55 to 03:07, one run each)

| Median per pass, ms | 4 threads | 3 threads |
|---|---|---|
| no drafting: compute (per Pi) | 987 to 998 | 1118 to 1135 |
| no drafting: exchange (per Pi) | 311 to 353 | 91 to 100 |
| no drafting: words/s | 0.77 | 0.81 |
| 2 guesses: compute | 1563 to 1677 | 1962 to 2120 |
| 2 guesses: exchange | 386 to 525 | 122 to 376 |
| 2 guesses: words/s | 1.10 | 1.10 |

- With a core left free, an exchange costs about 0.75 ms instead of 2.5 ms. So about 70% of the exchange time at
  4 threads is the Pis' own busy cores delaying the network handling, not the wire.
- Compute gets 13% slower with 3 threads (25 to 30% with drafting), which eats most of the gain.
- Untried: 4 threads for the maths, but threads that are only waiting during an exchange give up their core.
  Upper bound without drafting: 994 + 97 = 1091 ms per word, 0.92 words/s (calculated), 19% over today's 0.77.
- Files: `/mnt/models/fred-llm/work/build/lead/share/pi_timing3/`.

### 16.5 Waiting threads give up their core during exchanges: no gain (6 Dec, 04:02 to 04:53, one run each)

Test switch `DLLAMA_SYNC_YIELD` (27B tree only, off by default), 4 threads, root isaac-pi. Median per pass on the root:

| Run | compute, ms | exchange, ms | words/s |
|---|---|---|---|
| no drafting, switch off | 1047 | 322 | 0.73 |
| waiting thread yields (1) | 1011 | 292 | 0.76 |
| waiting thread sleeps 20 µs (2) | 1035 | 337 | 0.73 |
| sleeps, and readers yield when nothing arrived (6) | 1029 | 349 | 0.72 |
| sleeps, with `--net-turbo 0` | 1048 | 387 | 0.69 |
| 2 guesses, switch off | 1611 | 704 | 1.06 |
| 2 guesses, (2) | 1656 | 623 | 1.06 |
| 2 guesses, (6) | 1764 | 677 | 1.00 |

- The written text was identical in all eight runs.
- No variant brings the exchange time near the 97 ms seen at 3 threads. Differences are within run-to-run spread
  (switch off gave 0.77 at 01:12 and 0.73 here).
- So the spinning fourth thread during exchanges is not the cause. What is left (not measured directly): with all
  four cores doing maths, anything else the Pi has to do delays one thread, that Pi finishes its step late, and the
  other three wait for it. That wait is counted as exchange time. A free core (3 threads) absorbs it.
- Files: `/mnt/models/fred-llm/work/build/lead/share/pi_yield/`.
