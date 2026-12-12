# Self-Improving FrEDge Factories via a Pooled rPi-4 27B-Parameter Local LLM

**Status:** Proposed design & deliverable plan (drafted 2026-12-06, aligned with `2.sFrED_Project_Description_v2` — Canvas video + AI-use disclosure due before Dec 10; class presentation, live demo, and showcase on presentation date).
- **Measured / built:** Stock FrED hardware & simulator ([`sim/fault_sim.py`](../sim/fault_sim.py)), fixed safety rules ([`sim/safety_rules.py`](../sim/safety_rules.py)), depth-8 decision tree baseline, Qwen3.5 / Olmicro FrED v2 benchmark scores, custom 27B distributed engine running across 4× rPi-4 at ~1.6 tok/s, `host-pi` fleet hub + MQTT agents ([`fleet/`](../fleet/README.md)), and KV-cache-preserving tool adapter ([`llm/adapter/tool_adapter.py`](../llm/adapter/tool_adapter.py)).
- **Proposed (not yet built):** The self-improvement software loop below (`sim/learned_rules.py`, `fleet/reflect.py`, and the `host-pi` approval card).
- **Evidence note:** All FrED v2 fault-to-action scores and simulator fault replays are simulator-and-physics reasoning, not measured on a physical FrED extrusion run. Under v2 guidelines §1, any model/simulator result must be paired with physical FrED measurements for the Experimental Evidence rubric (25 pts).

---

## 1. Executive Pitch

**Title:** *Self-Improving FrEDge Factories via a Pooled rPi-4 27B-Parameter Local LLM*

1. **Pooled rPi-4 27B-Parameter Local LLM:** No single 4 GB Raspberry Pi 4 can run a language model capable of coupled extrusion-physics reasoning (every model up to 9B scored ≤58% on our FrED v2 benchmark, within noise of the 40% "always call a human" baseline). By pooling the four rPi-4 boards already inside our four FrED extruders over a \$15 gigabit switch—using our custom handwritten V3D GPU + ARM64 assembly + multi-token speculative decoding engine—we run **Swift 1.5 Qwen3.8 27B** (3.44-bit Q3_K) completely offline at **~1.6+ tok/s**, crossing the 27B intelligence cliff (**90% FrED v2, 87% MMLU, 97% ARC** measured on 27B Q4) with **\$0 of extra compute hardware**.
2. **FrEDge (FrED + Edge) Factories:** During an extrusion run, each FrED stays fast, local, and deterministic—stock PID loops (Tier 0), hard safety cutoffs (`safety_rules.py`, <1 ms), and a kilobyte-sized decision tree (Tier 2, 92% on known numerical faults in <1 ms). Between runs, while machines sit idle during spool/stick changeovers, the fleet harvests its own idle controller RAM and compute to run the 27B model.
3. **Self-Improving (Human-Gated Slow Teacher → Fast Student):** When a novel fault, operator observation, or cross-machine drift hits the local tree's blind spot, the pooled 27B teacher diagnoses it between runs and proposes a bounded next-run recipe change or a new declarative `<1 ms` rule. An automatic verifier replays the proposal against all past healthy runs (requiring zero false alarms) and the incident log. Once an operator clicks **Approve** on `host-pi`, the upgrade pushes over MQTT to all four FrEDs—so the fleet catches that fault in `<1 ms` on every future run.

> **Shipping-build decision (2026-12-06):** Lock **Swift 1.5 Qwen3.8 27B** as the shipping cluster build. A stretch **35B-parameter** model (e.g. Qwen 4 35B) is kept strictly as a post-completion bonus if real FrED fiber runs, the self-improving loop demo, and the Dec 10 video are all finished first—27B already clears the reasoning cliff and runs on the 4-Pi cluster, while 35B pushes against the 16 GB total cluster RAM ceiling.

---

## 2. Why a Pooled 27B LLM? (What It Is *Not* For vs. What Only It Can Do)

### What an LLM on a Pi cluster is *not* good for
- **Safety cutoffs:** Even 27B (Qwen3.5 27B Q4) chose "call a person" instead of `stop` on a slipped-thermistor hidden overheat in our benchmark. Deterministic physics checks in [`sim/safety_rules.py`](../sim/safety_rules.py) (`jump`, `range`, `heat`, `stuck`, `stall`, `frozen`) run in `<1 ms`, never hallucinate, and always run first.
- **Known, tabular numerical faults:** On the 50-question FrED v2 set (45 simulator-type + 5 new types), a depth-8 decision tree scored **92% (46/50)** in `<1 ms`, tying 27B (**90%, 45/50**, exact McNemar $p = 1.00$). You do not need 27B parameters to step `spool_down` when camera diameter drifts thin.
- **Real-time control loops or impatient chat:** At ~1.6 tok/s, a 200-token response takes ~2 minutes. Any fault where fiber burns or breaks in seconds belongs to Tier 0–2.
- **Competing with cloud APIs when internet + cloud data sharing are allowed:** Cloud inference is faster and stronger. The pooled cluster wins specifically under the **air-gapped / local-only / zero-extra-GPU** factory constraint.

### The measured intelligence cliff
Benchmarking across model sizes revealed a sharp cliff rather than a smooth curve (FrED v2 50-question set; always-`hold_call` baseline = 40%):

| Tier / Model | Where it runs | Speed | FrED v2 | MMLU | ARC | Verdict |
|---|---|---|---|---|---|---|
| Safety rules + Depth-8 tree | Single rPi-4 (local) | `<1 ms` | **92%** (46/50) | — | — | Crushes known tabular faults; blind to novel physics & operator words |
| Small LLMs (0.28B–4B) | Single rPi-4 | ~3.6–8 tok/s | 22–58% | 37–69% | 39–92% | Below the cliff; on a live Pi test, 4B reasoned backwards on a loose thermistor |
| Medium LLM (Qwen3.5 9B Q4) | 4× rPi-4 (upstream `dllama` + disk embedding patch) | ~1.8–2.1 tok/s | 46% (23/50) | 66% | 84% | Still below the cliff; faster wrong answers have negative value |
| **27B class (Swift 1.5 Qwen3.8 27B on Pis; Qwen3.5 27B Q4 on bench)** | **4× rPi-4 pooled (handwritten V3D GPU + ARM64 asm + MTP)** | **~1.6+ tok/s** | **90%** (45/50)* | **87%*** | **97%*** | **First local model tier that holds coupled extrusion physics in its head** |

*\*Accuracy numbers shown are measured on Qwen3.5 27B Q4 on `jarvis`; Swift 1.5 Qwen3.8 27B (3.44-bit Q3_K) is the live 4-Pi cluster model.*

**Key takeaway:** Pooling the four FrED Pi 4s with the custom 27B engine is the *only* way the existing machine hardware crosses the reasoning cliff without buying an external GPU or sending factory logs to the cloud.

### Five things the pooled 27B cluster can *uniquely* do at ~1.6 tok/s
By matching 27B's throughput to tasks where minutes are free (between runs) or outputs are tiny:

1. **Handle novel faults + unstructured operator context** (where a fixed-feature tree is structurally blind; see [`docs/design-memos/fred-novel-faults/REVIEW.md`](design-memos/fred-novel-faults/REVIEW.md)):
   - *Operator notes & overrides:* *"I put a desk fan on the bench"* (duty rises 13% → 16%; expected, stay silent). *"I raised the block to 100 °C myself."* *"Glue is leaking onto the heater wires"* (all sensors read normal; only language triggers `stop`). *"I want 0.39 mm fiber from now on."*
   - *Unseen cross-sensor physics contradictions:* Spool encoder reads *low* (26.2 rpm), PWM is *high* (82%), and fiber is *thin* (0.27 mm). Volume balance ($d = d_0 \sqrt{v_{\text{feed}} / v_{\text{pull}}}$) proves the spool is actually spinning ~52 rpm, so the encoder is under-counting—slowing the spool will not fix a broken sensor.
   - *Weird-but-healthy recipes:* Stays silent on a valid 105 °C / 0.45 mm recipe or a cloudy glue brand instead of false-alarming outside the tree's training distribution.
2. **Between-run fleet-wide root-cause diagnosis (Tier 3):** During the 5–12 minutes spent swapping spools, loading glue sticks, and re-threading, all four Pis are idle. Pooling them lets 27B read **all four machines' logs + notes together**:
   - *Common-cause vs. single-machine drift:* All four FrEDs drifting thin after 2 PM (afternoon sun on cameras / new glue-stick batch / room draft) vs. one machine drifting (`baran-pi` loose thermistor wire).
   - *Cross-machine recipe transfer:* Machine 2 ran the new glue batch cleanly at 100 °C while Machine 3 clicked at 95 °C → bump Machine 3 to 100 °C for Run $N+1$.
3. **Offline benchside physics troubleshooter:** Answers *"Why is heater duty 19% while holding 95 °C?"* with grounded physics (*"19% duty holds a healthy block near ~118 °C, so either 12 V sagged ~30% or the thermistor slipped/drifted low—check both"*). A crisp 40-word answer takes ~30 s and streams live while the operator reads.
4. **Zero-extra-hardware compute harvesting for air-gapped factories:** Real manufacturing cells (semiconductor, defense, pharma, specialty fiber) often forbid cloud uploads and avoid \$5,000 GPU servers per bench. Harvesting idle controller RAM/compute across machines already on the floor turns a \$15 switch into an on-prem 27B reasoning cluster.
5. **Slow Teacher → Fast Student graduation:** Every time 27B diagnoses a genuinely new fault between runs, it drafts a bounded `<1 ms` rule for human approval. You only pay the 1.6 tok/s cost *once* per novel fault; every machine catches it in `<1 ms` forever after.

---

## 3. Architecture of the Self-Improving FrEDge Loop

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ FAST STUDENT LOOP (During a draw · per-Pi · <1 ms · deterministic)      │
│   Sensors ─► Stock PID (Tier 0)                                         │
│           ─► Hard Safety Guard (sim/safety_rules.py — never overridden) │
│           ─► Graduated JSON Rules (learned_rules.json, from 27B)        │
│           ─► Decision Tree (Tier 2, 92% on known tabular faults)        │
│   Outputs: bounded action in ACTIONS, or escalate/log incident          │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ Run ends / incident flagged / operator note
                                ▼ (MQTT → host-pi)
┌─────────────────────────────────────────────────────────────────────────┐
│ SLOW TEACHER LOOP (Between runs · pooled 4× rPi-4 · ~1.6 tok/s)         │
│   1. SUMMARIZE (Python on host-pi, <1 s)                                │
│      Compress 1–4 CSV logs + operator notes → ~150–400 tok brief        │
│   2. REFLECT (27B cluster, KV-cached prefix, ~2–4 min)                  │
│      Diagnose fleet/single-machine root cause & emit strict JSON patch  │
│   3. AUTO-VERIFY (Python on host-pi, <2 s)                              │
│      Replay proposed rule on ALL past healthy runs + this incident      │
│   4. HUMAN GATE (host-pi dashboard / kiosk, 1 click)                    │
│      Show diagnosis + replay scorecard → [Approve & Push] or [Reject]   │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ Approved! (MQTT push to all 4 FrED Pis)
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ RUN N+1 (All 4 FrEDs immediately upgraded)                              │
│   Updated recipe · New <1 ms rule · Retrained tree · Factory Memory     │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 4. What Actually Improves (4 Bounded Output Artifacts)

The 27B teacher **never writes arbitrary Python** and **never issues unbounded hardware commands**. Each between-run reflection emits **one strict JSON object** containing any subset of four bounded artifact types:

| # | Artifact | What it changes | Safety guard | Example |
|---|---|---|---|---|
| **1** | **Next-run recipe patch** | Starting setpoints/trims for Run $N+1$ (one FrED or all 4) | Clamped to `ACTIONS` bounds ([`sim/fault_sim.py:119-130`](../sim/fault_sim.py)) + human approval | Machine 2 ran new glue batch cleanly at 100 °C while Machine 3 clicked at 95 °C → propose `heater_set_c: 100` for Run $N+1$ |
| **2** | **Graduated `<1 ms` rule** | Appends a declarative rule to `learned_rules.json` on every Pi | Safe JSON DSL only (no `eval`/Python); auto-replayed on all stored healthy runs (**0 false alarms required**) | Half-rate spool encoder (`spool_duty > 70` AND `spool_err < -3` AND `d_ratio < 0.85` for 20 s → `hold_call`) |
| **3** | **Tree training sample** *(optional post-MVP)* | Adds a verified `(13 features → action)` row and retrains the depth-8 tree in `<1 s` | Must not regress accuracy on the saved regression set | Unusual healthy recipe (105 °C / 0.45 mm) labeled `no_change` so the tree stops false-alarming |
| **4** | **Factory learning note** | Appends one concise bullet to persistent Factory Memory (hub Learnings tab) | Capped at ~15–20 short bullets so the cached 27B prefix stays small | *"baran-pi thermistor wire intermittent; afternoon sun shifts camera +0.03 mm after 14:00"* |

---

## 5. Safe JSON Rule DSL (How 27B Upgrades the `<1 ms` Layer)

Each FrED Pi evaluates `learned_rules.json` using a ~40-line pure-Python interpreter—no code execution, no `eval`, no arbitrary imports:

```json
{
  "id": "encoder_half_rate_v1",
  "source_run": "run_014",
  "window_s": 20,
  "when_all": [
    {"metric": "spool_duty_med", "op": ">", "value": 70.0},
    {"metric": "spool_err_med",  "op": "<", "value": -3.0},
    {"metric": "d_ratio_med",    "op": "<", "value": 0.85}
  ],
  "action": "hold_call",
  "reason": "High spool PWM with low encoder RPM and thin fiber means the encoder is under-counting"
}
```

### Hard invariants
1. **Metric whitelist:** Only pre-computed window statistics from the FrED log are allowed (e.g. `d_ratio_med`, `d_spread`, `zero_frac`, `temp_err_med`, `heater_duty_med`, `duty_gap_c`, `spool_duty_med`, `spool_err_med`, `fan_pct`, `frozen_rows`, `stick_used_mm`). Unknown metrics are rejected by the schema checker.
2. **Operator whitelist:** Only `>`, `>=`, `<`, `<=`, `==`.
3. **Action whitelist:** Only keys in `ACTIONS` (`spool_up/down`, `feed_up/down`, `fan_up/down`, `heater_up/down`, `hold_call`, `stop`, `no_change`), still enforced by `_apply` step/limit/cooldown checks.
4. **Safety guard priority:** [`sim/safety_rules.py`](../sim/safety_rules.py) **always runs before** `learned_rules.json` and the decision tree. A learned rule can add new detections or escalate to `hold_call`/`stop`, never override or silence a built-in safety cutoff.
5. **Runtime cost:** ~0.05 ms per 1 s control tick on an rPi-4.

---

## 6. Automatic Verifier & Human Gate

Before any 27B proposal is presented to an operator on `host-pi`, an automatic verifier runs in `<2 seconds`:

1. **Schema & Bounds Check:** Confirms valid JSON, whitelisted metrics/operators, and `ACTIONS`-bounded recipe values.
2. **Zero-Regression Replay (Historical Healthy Runs):** Replays the proposed `learned_rules.json` across every stored healthy FrED log. **Hard gate: 0 false `stop` or `hold_call` triggers.** (If it trips on a healthy run, the proposal is flagged `FAIL` and blocked from one-click deployment.)
3. **Incident Catch Replay:** Replays the incident log that triggered reflection and verifies:
   - The new rule fires **after** fault onset with the diagnosed action.
   - Estimated detection latency (e.g., `+10 s` at `<1 ms/tick` vs. missed or escalated late).
   - Estimated reduction in out-of-tolerance fiber length (`bad_mm_true` / `bad_mm_camera`).
4. **Human Approval Card (on `host-pi` web UI / kiosk):**
   - **Diagnosis:** 2-sentence physics explanation from 27B.
   - **Proposed Upgrade:** Plain-English summary + exact JSON/recipe diff.
   - **Verification Badge:** e.g., `PASS · 0/12 false alarms on healthy logs · catches Run 14 in 10 s (est. −420 mm bad fiber)`.
   - **Actions:** `[Approve & Push to 4 FrEDs]` · `[Save Note Only]` · `[Reject]`.
   - Follows [`DESIGN.md`](../DESIGN.md) and [`PRODUCT.md`](../PRODUCT.md): inline two-press confirm for deploying changes, no pop-up modals, plain words, and no hardware ever starts without the physical GPIO23 button press.

---

## 7. Latency & Token Budget at ~1.6 tok/s

Raw 2 Hz CSV logs are never sent directly to a 1.6 tok/s model. Python on `host-pi` compresses each run into a compact physics summary, and [`llm/adapter/tool_adapter.py`](../llm/adapter/tool_adapter.py) preserves exact byte-for-byte prefix caching so the static instructions are only prefilled once.

| Stage | Where it runs | Token size | Time |
|---|---|---|---|
| **Static system prefix** (FrED physics equations, `ACTIONS`, JSON DSL schema, Factory Memory bullets) | Cached once in 27B KV cache at cluster idle startup | ~700 tok | Paid **once** (~6 min at boot; **0 s** per run) |
| **Run summarizer** (steady vs. anomaly stats, slopes, actions taken, bad mm, operator/voice notes across 1–4 FrEDs) | Python on `host-pi` | ~120 tok (1 Pi) to ~400 tok (4 Pis) | `<1 s` Python + **1–3.5 min** prefill |
| **27B Reflection JSON** (`--chat-template chatml_no_think`, terse fields) | Pooled 4× rPi-4 cluster | ~120–180 tok | **~75–115 s** decode at ~1.6 tok/s |
| **Auto-Verifier + MQTT push** | `host-pi` → 4 FrED agents | — | **`<2 s`** |

- **Single-machine incident turnaround:** ~2–3 minutes.
- **Full 4-machine fleet review turnaround:** ~4–5 minutes.
- Both fit comfortably inside normal 5–12 minute spool/stick changeover windows without ever contending with the live draw loop.

---

## 8. Minimum Viable Build

With limited time before presentation day and the Dec 10 Canvas video deadline, build only the clean vertical slice that proves the entire loop end-to-end:

1. **`sim/learned_rules.py` (~80 lines):** Safe JSON rule evaluator + replay verifier against a directory of healthy and incident CSV logs (using the same log schema as `sim/fault_sim.py` and real FrED logs).
2. **`fleet/reflect.py` (~150 lines):** Summarizes 1–4 run CSVs + operator notes into a ~150–350 token prompt, queries the pooled 27B cluster (`tool_adapter.py` / `dllama-api` with `chatml_no_think`), parses the strict JSON proposal, runs `sim/learned_rules.py` verification, and stores the pending proposal on `host-pi`.
3. **One Approval Card on `host-pi`:** Displays the latest 27B diagnosis, proposed upgrade, and replay badge (`PASS`/`FAIL`), with an **Approve & Push** button that distributes the updated `learned_rules.json` / next-run recipe / learning note to all four FrED agents via MQTT.

*(Defer automatic decision-tree retraining until after real fiber runs and the MVP loop are verified; JSON rule graduation + recipe transfer + Factory Memory already demonstrate the complete self-improving cycle cleanly and safely.)*

---

## 9. Alignment with `2.sFrED_Project_Description_v2`

**Declared categories:** `3.4 multi-FrED` (primary), `3.3 data-FrED`, `3.1 mod-FrED`.

### The 5-question Self-Test (§1)
1. **One system-level number moved:** Out-of-tolerance fiber length (`bad_mm`) per injected fault (plus secondary metrics: runs/time to return to tolerance, false-alarm rate, and detection latency `<1 ms` after graduation).
2. **How measured, with what, how well:** USB camera fiber diameter + spool encoder speed (calibrated against a known reference wire + physical hand-caliper check on wound fiber).
3. **Re-analyzable data:** Structured 2 Hz CSV logs with timestamps (monotonic + wall), run/machine/fault/feedstock IDs, sensor readings, actions taken, and source tier—archived on `host-pi` and exportable for independent re-analysis.
4. **Decision / control element:** Three explicit layers—deterministic safety rules (`safety_rules.py`), `<1 ms` learned JSON rules + decision tree, and the between-run pooled 27B reflection engine with human-gated approval.
5. **Before and after:** Paired physical FrED runs (stock Tier 0 vs. FrEDge copilot) plus novel-fault Run 1 (before rule graduation) vs. Run 2 (after 27B diagnosis, verification, and approval), backed by simulator validation against physical FrED logs.

### Rubric Mapping (100 points — §6.1)
*Winner is invited to apply for Hack-a-FrED at Tec de Monterrey (March 15–19).*

| Criterion | Weight | How FrEDge wins it |
|---|---|---|
| **Experimental evidence** | **25** | **Highest priority.** Real paired physical FrED before-and-after runs (mean, spread, confidence intervals, honest reporting of voids/camera noise) + physical validation of simulator constants (heater step fit, spool buildup) + real cluster telemetry (tok/s, RAM, thermals). Never pass simulator runs off as physical evidence. |
| **Engineering rationale** | **20** | Every tier justified by measured trade-offs: why deterministic rules own safety, why a KB-sized tree owns known tabular faults (92% in `<1 ms`), why ≤9B LLMs fail (≤58%), why pooling 4× rPi-4s to run 27B crosses the cliff (90%), and why 1.6 tok/s belongs strictly between runs. |
| **Data usefulness** | **20** | Clean, re-analyzable 2 Hz CSV schema across all 4 FrEDs (`host-pi` central logger + MQTT), event markers (warm-up, threading, stick swap, fault onset), FMEA tables ([`docs/fmea/`](fmea/README.md)), and published FrED v2 + novel-fault benchmark datasets. |
| **Manufacturability & safety (§2.3)** | **15** | Zero extra compute hardware beyond the 4 kit rPi-4s + a \$15 switch; stock hardware kept intact; reproducible deploy script ([`deploy/deploy_fleet.sh`](../deploy/deploy_fleet.sh)); safe for student use via physical GPIO23 start confirmation, one-press STOP ALL, hard `safety_rules.py` cutoffs, thermal fuse/switch, and 12 V e-stop. |
| **Originality & ambition** | **10** | Running a 27B-parameter LLM locally across four 4 GB Raspberry Pi 4s (custom V3D GPU + speculative decoding + on-disk embeddings) and turning it into a human-gated Slow-Teacher → Fast-Student self-improving factory loop. |
| **Communication** | **10** | Crisp architecture, plain-language Jarvis-style dashboard/kiosk, honest labeling of measured vs. simulated results, and reusable repo/wiring/build guides. |

---

## 10. Deliverable-by-Deliverable Plan

`2.sFrED_Project_Description_v2` replaces the old 4-page summary with four distinct deliverables: **(1) 20-minute max video + AI-use disclosure on Canvas before Dec 10**, **(2) class presentation**, **(3) live hardware demonstration**, and **(4) showcase**.

Each format plays to a different strength—especially given 27B's ~1.6 tok/s cadence.

### A. Canvas Video (≤ 20 min, due before Dec 10) + AI-Use Disclosure (§5.3)
*Requirement: "in-depth explanation of the device with details of each subsection; and AI-use disclosure."*
Aim for **16–18 minutes** (tight, zero filler, well under the 20-min hard cap).

| Segment | Time | Content |
|---|---|---|
| **1. Hook & Problem** | 0:00–1:30 | Title, 4-FrED fleet shot, the core paradox (why naive edge LLMs fail on Pis, and how pooling four idle rPi-4s solves it). State the 1 metric moved (`bad_mm`). |
| **2. Physical Hardware & Safety Subsystem** | 1:30–4:30 | Close-up walkthrough of the 4 FrEDs, `host-pi` 800×480 kiosk, \$15 gigabit switch, GPIO23 physical start button, one-press STOP ALL, thermal cutoff, and [`sim/safety_rules.py`](../sim/safety_rules.py) (`jump`, `range`, `heat`, `stuck`, `stall`, `frozen`). Explicitly note student-age safety (§2.3). |
| **3. Sensing & Fleet Data Pipeline** | 4:30–7:00 | Camera diameter, thermistor, spool encoder, MQTT broker/agent/hub architecture on `host-pi`, 2 Hz CSV schema, event markers, and why the data is directly re-analyzable. |
| **4. Fast Student Layer (Tier 0–2)** | 7:00–9:30 | PID + safety rules + depth-8 decision tree (92% in `<1 ms`). Show physical before-and-after fiber extrusion footage + measured `bad_mm` plots with error bars / repeats, plus simulator-vs-physical validation. |
| **5. Pooled 27B rPi-4 Engine (Deep Dive)** | 9:30–13:00 | The intelligence cliff chart (0.28B–9B vs. 27B). Explain *how* 27B fits and runs at ~1.6 tok/s on 4× 4 GB rPi-4s (on-disk embedding patch, custom V3D GPU kernels, MTP speculative decoding, KV-cache prefix reuse, thermal/RAM telemetry). |
| **6. Self-Improving Loop End-to-End** | 13:00–16:30 | Uncut (or clearly time-stamped sped-up) walkthrough: novel fault hits tree blind spot → 27B streams live diagnosis & JSON rule on the 4 Pis → `<2 s` auto-verifier shows `0 false alarms` → operator clicks **Approve & Push** on `host-pi` → Run $N+1$ catches it in `<1 ms`. |
| **7. Manufacturability, Limits & AI Disclosure** | 16:30–18:00 | BOM cost, reproducibility (`deploy_fleet.sh`, repo), honest limitations (what was simulated vs. physically measured, 1.6 tok/s trade-off), and explicit **AI-use disclosure** (which models/tools helped write code, run council reviews, and design benchmarks vs. what the team built and verified on hardware). |

### B. Class Presentation (§5.4.2)
*Requirement: "engineering rationale, experimental evidence, and the system-level metric moved."*
Keep slides sparse and numbers-first (roughly 8–10 slides):
1. **Title & One-Line Hook:** *Self-Improving FrEDge Factories via a Pooled rPi-4 27B-Parameter Local LLM* — 4 FrEDs, \$15 switch, \$0 extra GPUs, completely offline.
2. **The Problem & Metric:** Out-of-tolerance fiber length (`bad_mm`) per fault, plus why stock FrED fails silently (and unsafely with no cutoff).
3. **Engineering Rationale — The Intelligence Cliff:** One killer chart plotting **Accuracy (FrED v2) vs. Speed / Model Size** (Decision Tree 92% @ `<1 ms` · 0.28B–9B ≤58% · 27B 90% @ 1.6 tok/s). This single slide justifies the entire architecture.
4. **How 27B Runs on Four 4 GB rPi-4s:** 4 bullet points (on-disk embeddings, V3D GPU + MTP speculative decoding, KV prefix caching, thermal/RAM envelope).
5. **The Self-Improving Loop:** Clean Slow-Teacher → Auto-Verifier → Human Gate → Fast-Student diagram + one real JSON rule example.
6. **Physical Experimental Evidence (Before vs. After):** Real FrED extrusion plots (diameter trace + `bad_mm` bar chart with repeats/spread) + simulator validation against real FrED logs.
7. **Safety & Manufacturability:** Physical GPIO23 start confirm, STOP ALL, `safety_rules.py` priority, \$15 network add-on, reproducible deploy.
8. **Takeaways & Future Work:** What this teaches the FrED community (including Pi 4 vs. Pi 5 note + 35B stretch path).

### C. Live Hardware Demonstration (§5.4.1)
*Golden rule for ~1.6 tok/s live demos: **never ask an audience to stare at a blank terminal for 3 minutes.***
- **Before the demo starts:** Keep the 27B cluster booted with the **static FrED system prefix already warm in KV cache** so there is zero cold-prefill wait. Keep a recorded backup video queued on the laptop in case of venue power/network hiccups (per §5.4.1).
- **Live Act 1 (60 s — Fast Student & Safety):** Show `host-pi` kiosk live with all 4 Pis online, physical GPIO23 confirm / live telemetry, and trigger a known fault (or safety cutoff test) caught in **`<1 ms`**.
- **Live Act 2 (90 s — Pooled 27B Streaming Live):** Feed a compact novel-fault + operator-note summary to the 4-Pi cluster and let the audience **watch tokens stream live at ~1.6 tok/s** across the 4 Pis (show `htop`/network LEDs/switch blinking so they *see* all 4 boards working together) while you narrate the physics diagnosis for 45–60 seconds.
- **Live Act 3 (45 s — Verify → Approve → `<1 ms` Catch):** Show the auto-verifier output (`0 false alarms on healthy runs`), click **Approve & Push** on the `host-pi` touchscreen, and replay/trigger the same fault so the audience sees it caught **instantly (`<1 ms`)** on Run $N+1$.

### D. Showcase Table (§5.4.1)
*Audience: professors, judges, visitors, and classmates walking up in 2–5 minute bursts.*
- **Physical centerpiece:** All 4 FrEDs wired to the \$15 TL-SG105 gigabit switch (clearly visible Ethernet cables—makes "pooled cluster" immediately obvious!) + `host-pi` 800×480 touchscreen kiosk right up front with **STOP ALL** clearly visible.
- **Tactile props on the table:** Labeled physical fiber samples (**Before: out-of-tolerance / drifted** vs. **After: in-tolerance**, plus a hand caliper so visitors can measure diameter themselves), the printed fault-injection fixtures (fan blocker clip, splice jig), and a 1-page printed/laminated **Intelligence Cliff + Loop Architecture** card.
- **Interactive 60-second visitor loop:**
  1. Let a visitor type or speak a realistic operator note / novel fault scenario (or pick from 3 preset buttons on `host-pi`).
  2. Show a **pre-cached completed reflection** instantly on one side while the live 4-Pi cluster streams a real 27B token reply on the other (so visitors see genuine live Pi inference without waiting 3 minutes).
  3. Let them press **Approve & Push** (on a safe non-heated / simulated replay mode when no one is actively drawing hot fiber) and watch the newly learned rule flip from *missed* to *caught in `<1 ms`*.

