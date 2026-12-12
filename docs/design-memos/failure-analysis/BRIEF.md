# Council brief: FrED Copilot failure analysis (2 Dec 2026)

## 1. The person's ideas, condensed
1. "Build a failure analysis of every possible mode of the system and how it could manifest, across all domains of hardware and software etc." (2 Dec)
2. "Run council on this failure analysis as well." (2 Dec)
3. Earlier the same day: they want a physics-informed fault injection engine so we can test whether the model can work around faults.

They turned down "build the logger next" in favour of this analysis. They have not answered "build the heater cutoff and fix the stop buttons first?".

## 2. What exists today
Repo: `/home/hqh/.t3/projects/fred-copilot`
- **The analysis under review:** `docs/fmea/failure_modes.csv` (154 rows), `symptoms.csv` (20), `chains.csv` (12). A shared Sheet holds the same rows plus this list of first fixes:
  1. Never leave a hot FrED alone; the 12 V plug is the only stop that always works (today)
  2. Heater cutoff outside the app: 0 or impossible readings, high duty with no rise, over 130 C, no heartbeat for 3 s
  3. Thermal fuse on the heater block
  4. Fix the stock app: stop buttons set duty 0, closing turns outputs off, no pop-ups from the control thread, time.monotonic()
  5. Continuous logger
  6. Camera: own thread, 0 = no reading, calibrate every machine, caliper check
  7. Pilot each planned fault once
  8. One action gate on each FrED Pi; stop after 3 corrections in one direction
  9. Copy every script on the Pis into the repo
  10. Wired addresses on isaac-pi, baran-pi, yoon-pi
- **Simulator:** `sim/fault_sim.py`, `sim/README.md` (what is fitted, what is a guess)
- **Project documents:** `docs/DECISIONS.md`, `docs/WIRING.md`, `docs/proposal/FrED_Copilot_Proposal_v2.md`, `docs/course/2.sFrED_Project_Description_v1.md` (rubric), `docs/course/FrED_2025_User_Manual_rev20261011.txt`
- **Stock FrED code** at commit 94f8520, the version on the Pis: `~/.cache/fred-copilot-build/fred-device/` (main.py, extruder.py, spooler.py, fiber_camera.py, user_interface.py, database.py, controller.py, fan.py)
- **Measured facts:** Four FrED Pis and client-pi are Raspberry Pi 4 with 4 GB. The Pi image has a 1 min hardware watchdog on. Thermistor channel reads about 20 C on hung, isaac and baran Pis today; baran read about 11 C on 1 Dec. ADC CH1 to CH7 read about 0 V. A real 9 h stock log shows the loop slowing from 0.18 s to 0.70 s. Heater fit on real logs: 6.71 C per % duty with nonlinear loss, tau 842 s.
- **Time:** submit by 8 Dec, showcase 9 Dec. Four students. No continuous logger, no tier 1 to 3 code, no real fiber runs yet.

## 3. Rules the plan must keep
- No language model in the real-time loop. Models pick only from a fixed action list with hard limits.
- Anything that powers a heater or motor needs a person at the machine.
- Simulated results are never presented as real.
- Plain words. Say whether a claim is **O** (observed: name the file and line, or the log), **Q** (quoted from the person or a document) or **A** (assumed).
- User-lens is not run here: this reviews an engineering analysis and changes no screen or habit.

## 4. Settle, with reasons
1. **Verdict:** is the analysis good, bad, or good with changes? Is a 154-row list the right tool, or should it be cut or reorganised for a 6-day project?
2. **Missing modes.** What real failure, interaction or domain is not there? Give it in the same form (part, cause, how it shows up, fix). Only ones that matter.
3. **Wrong or overstated rows.** Open the stock code and check every row in S1 to S13, V1, V2, V5, V6, V11, H1, H2, O4, O5, P3, P11. Say confirmed, wrong or unclear, with file and line.
4. **Scores and safety flags.** Which are badly off? Which 10 rows should really be on top?
5. **The first fixes.** For each of the ten: good, bad, or good with changes. What must be done before any heat, and in what order?
6. **Heater cutoff design.** Can a second process safely take over GPIO 6 from RPi.GPIO software PWM? Software, relay on the 12 V, thermal fuse, or a mix? What is the smallest thing that is truly independent of the Pi?
7. **Lookalikes.** What is the cheapest extra signal or procedure that separates camera error from spool slip and feed slip? Check `symptoms.csv` for wrong separations.
8. **Simulator and experiment.** Which missing fault types are worth adding? Which two or three faults should the real runs use, given that the simulator says a heater offset barely moves diameter?
9. **Phasing, cost and risks** for 3 to 8 Dec. What do we drop?

## 5. Rounds
- Round 1: independent, at most 1500 words. Do not read the other memos. File: `round1-<name>.md`.
- Later rounds: read the others' latest memos and `LEDGER.md`. Write (a) ledger points you agree with, by ID; (b) concerns with a concrete fix; (c) a shorter revised plan; (d) open points as options with a recommendation.
- No new topics after round 3. The last round is at most 800 words.

## 6. Limits for the designers
Read-only except your own memo. Do not connect to any Pi, SSH, GPIO, network device or web service account. Do not run the stock app. Running `sim/` is fine if output goes to a temporary folder. Do not commit. Do not start other agents.

## 7. More ideas from the person (2 Dec, after the synthesis)
Their words: "Not yet [to the patch], can we hypothesis even more failure modes with the council? And what about diagnosing or detecting or simulating production problems and challenges, not just failures?"

**Facts gathered by the lead**
- From the stock constants at 0.12 RPM feed and 31 RPM spool (0.350 mm target): feed 0.062 mm/s, pull 24.7 mm/s, 89 m/h, about 8 g/h. GUI limit (60 RPM) is 172 m/h. A 100 mm stick lasts 27 min and makes 40 m. A 200 mm stick lasts 54 min (A: real stick lengths not measured).
- Spool buildup: core 15.2 mm (O: spooler.py). If the winding is 10 mm wide and 78% packed (A), 100 m brings it to about 42 mm across, so the same RPM pulls about 2.8 times faster. The real winding width is not known.
- Warm-up: heater tau 842 s in our fit, and the stock loop settles slowly (H9). No changeover, purge, rethreading or calibration time has been measured.
- Rubric (Q): a modelling or simulation entry is in scope "provided the model is validated against measurements taken from a physical FrED". Category 3.3 names statistical process control and predictive maintenance; 3.4 names line-level behavior and machine-to-machine variation. Data usefulness is 20 points, evidence 25.
- Our metric: out-of-tolerance fiber length per injected fault. The simulator runs one machine for 15 min and has no shifts, sticks, changeovers or operators.

**Settle (F-points), with reasons**
1. **More failure modes.** New ones only: not in `docs/fmea/failure_modes.csv`, the 12 in SYNTHESIS/round 1, or a rewording. Look at what people skip: interactions between two healthy parts, slow ageing, startup and shutdown, restarts mid-run, handover between people, the spool takeoff, storage of finished fiber, the copilot's effect on operators, four machines competing for one person. Mark each **hypothesis** with the cheapest test that would confirm or kill it.
2. **Production problems that are not failures.** Nothing is broken, yet output, quality, cost or time suffers. For example throughput against quality, changeover and warm-up loss, yield, machine-to-machine differences, drift within the spec, operator attention, material use, scheduling, maintenance timing. For each: how it shows, the **number** that reveals it, the data columns it needs, and a detection rule that a Pi can run.
3. **Diagnosis.** How should tiers 1 to 3 tell "failure", "production loss" and "normal variation" apart? Name the statistical tools (for example control charts, capability, loss accounting) and how much data each needs. Say where one would mislead with our few runs.
4. **Simulation.** What is the smallest extension of `sim/fault_sim.py` (single machine, physics) or a separate fleet-level simulator (four machines, sticks, one operator, changeovers) that answers a real question before 8 Dec? Name the question, inputs we must measure, and how to validate it on a FrED.
5. **Verdict and scope.** Good, bad, or good with changes for this project with 6 days left? If only **two** production problems can be shown with real data, which two? Say what must not be started.

Rounds: F1 at most 1200 words, independent (`roundF1-<name>.md`). F2 at most 800 words. Limits in section 6 still hold.

### Round F2 (last)
At most 800 words, `roundF2-<name>.md`. Read the follow-up ledger and the other's roundF1 memo.
(a) **Attack the merged mode list:** for each of the other's hypotheses say keep, merge or kill, with the reason. Then add up to 5 new ones that appear only when you combine both lists, or that follow from C9 to C13.
(b) Final answer in your own words on Q3, Q5, Q6, Q7.
(c) C10: how should the safety patch avoid doubling warm-up without bringing back the overshoot? C13: how should the fault runs avoid being confounded?
(d) Challenge any of C9 to C13 you think is wrong, with evidence.
