# Failure Analysis — Round 2 (neon)

Tags: **O** observed (`file:line`), **Q** quoted, **A** assumed.

## (a) Agreed points
**P1, P2, P3, P4, P5, P6, P7, P8, P12, P19.** C2 settles P3 (first-sample windup + forward clock jump). P8's 10 s timeout fits >1 s gaps (~7 °C rise).

## (b) Concerns with Fable's plan and concrete fixes
1. **No single camera owner leaves V11/S5 live.** Skipping bad frames still lets GUI (`user_interface.py:520`) and heater (`main.py:55`) call `capture.read()` unlocked (**O**: `fiber_camera.py:41,164`). **Fix:** Drop `capture.read()` from `hardware_thread`; let one reader thread or the GUI timer own `VideoCapture` behind a lock.
2. **`start_fred.sh` skips cleanup on crash.** Stock `set -e` (**O**) exits before trailing lines after a failing `python3 main.py`. **Fix:** Set `trap 'pinctrl set 6 op dl' EXIT` first, under the watchdog.
3. **Before-heat order omits 12 V/Pi split, cold cutoff tests, and logging.** Cutting 12 V corrupts the SD card if the PCB back-powers the Pi (**Q**: `WIRING.md:24`). **Fix:** Verify separate 5 V Pi power, meter-test cutoffs cold, and log CSV from first 65 °C heat.
4. **Hidden software feed cut weakens the 25-point evidence claim** (**Q**: rubric). **Fix:** Use physical faults first; use a disclosed software cut only if physical faults fail Dec 4 piloting.
5. **Blanket drops discard working code early.** LEDs and voice work (**Q**: C8). **Fix:** Freeze them; time-box Tier 3 to 2–3 h Dec 4.

## (c) Final answers on open points
- **P9:** Keep both: `trap 'pinctrl set 6 op dl' EXIT` in `start_fred.sh` for crash cleanup, plus a `systemd` heartbeat watchdog (10 s, `OOMScoreAdjust=-1000`) that `SIGKILL`s `main.py` and pulls GPIO 6 low on hangs or shell death.
- **P10:** Prefer a crimped **152 °C one-shot fuse** on the block—latches off on H7 (~37 °C margin above 115 °C). If only a **135 °C NC bimetal switch** arrives by Dec 4, crimp it on, cap GUI setpoint at 115 °C (`sim/fault_sim.py:121`), and stay present. Never solder.
- **P11:** Pilot three physical faults Dec 4: (1) snap-on spool sleeve, (2) spliced feedstock switch (swap to fan blocker only if pilot moves diameter >2× noise), (3) camera scale shift (spacer/defocus) as the "stop after 3 steps, call a person" trap.
- **P13:** Per C5, keep stripes outside the uncropped ROI. Hold a known wire in view 10 s before/after each run, caliper-check fiber, mark 5 min stick travel on a ruler, and weigh samples. Count dark pixels in `binary_frame` (`fiber_camera.py:83`) to split breaks from dropouts; add a cropped live stripe only after logging works.
- **P14:** Run **12–18 randomized, caliper-checked runs on 2 machines** (≥3 repeats/fault, baseline vs. copilot, locked order); log machines 3–4 if ready Dec 6.
- **P15:** Run one **2–3 h cold test Dec 4** for `distributed-llama` (3B/8B, 2–4 wired Pis). Keep it strictly between draws if it passes (locked out during heat/feed, L4); else use a hub summary script.
- **P16:** Keep and freeze working LEDs and voice (copy scripts Dec 3). Limit voice to read-only status and timestamped notes (U4), or require machine-ID read-back and local gate limits; voice is never a safety stop (Q3) and dark LEDs never mean safe (E6). Drop LIS3DH (N6) and any extra thermistor if CH1–CH7 are unrouted.
- **P17:** Mark **all seven (S5, S9, S10, S13, N3, Y1, R1) `Safety=Yes`**. S5 stalls heat control; **S9 fails to cut heat safely** because `main.py:63` calls blocking/off-thread `gui.show_message()` *before* `extruder.stop()` at `:67` (**O**); S10 is unwired (`user_interface.py:29`) yet invited by `WIRING.md:70`—lock calibration to heater-off; S13 overwrites heater cuts from GUI widgets; N3 inverts a safety sensor; Y1 permits remote heat/motion; R1 melts PLA near the block.
- **P18:** Gate 1 safety (7): (1) first-sample/pause windup (C2), (2) S1+S7, (3) S3, (4) H1+H2+H3 (C1), (5) S4+S2, (6) H7 (+U1), (7) O5. Gate 2 evidence (3): (8) D1, (9) V2, (10) V4/X1.
- **P20:** Add `thermistor_open`, `long_step`, `spool_buildup`, and the 3-step same-direction cap in `rules` (`sim/fault_sim.py:290-305`); add `combined` only if Tier 2 is built.

## (d) Challenges to Lead's checks (C1–C8)
Accept **C1, C2, C4, C5, C7, C8** (note on C2: `extruder.py:193,233` also winds up after an open-to-closed pause). Challenge two:
- **C6 misses a guaranteed bug:** Closed loop negates `delta_position` (**O**: `spooler.py:133`); `calibrate()` (`:205`) and open loop (`:242`) do not. **No wiring makes both right**: either closed loop runs 100% positive feedback, or `calibrate()` writes a negative slope (breaking `+2.538` in `calibration.yaml`) and open loop clamps RPM to 0 (`:249`). Hand-turn, then unify all three signs.
- **C3 does not clear GPIO 6:** `pinctrl` reading LOW against ~50 kΩ pull-up only shows `V(GPIO6) < ~0.8 V` on three idle Pis—not `0 V` at heater terminals under 12 V, not `yoon-pi` or boot transients, and **not** post-crash S4 after `extruder.py:21` sets GPIO 6 `GPIO.OUT` HIGH. Meter heater terminals cold under 12 V before heat.
