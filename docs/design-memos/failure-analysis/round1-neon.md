# Failure Analysis Review — Round 1 (neon)

Tags: **O** observed (`file:line`/run), **Q** quoted (brief/docs), **A** assumed. Stock root: `~/.cache/fred-copilot-build/fred-device/`.

## 1. Verdict
**Good with changes.** The FMEA catches real stock-code hazards (S1–S13, V1–V6, O5, P3) and experiment traps (X1–X7, A3) (**O**: `failure_modes.csv:2-155`).

**A 154-row flat list fails a 4-student, 6-day build.** Every row is `Open` and unowned (**O**). One RPN sort puts feed slip (60) above thermistor runaway (40) and shorted MOSFET (20), while 20+ rows cover voice, security, and Tier 3 before cameras or logging work (**Q**: `BRIEF.md:27`).

**Reorganise:** Freeze the CSV as an appendix (Rationale 20%, Communication 10%, **Q**: `2.sFrED_Project_Description_v1.md:77-82`). Use a **20-item owned Action Board** in 3 gates: Safety (6), Sensing/logging (8), Experiment/AI (6).

## 2. Missing Modes
*Part — cause; shows up; fix.*
- **GUI plots (O):** `hardware_thread` calls `update_plot()`/`draw()` (`extruder.py:205,242`, `spooler.py:165,265`, `fiber_camera.py:179`, `user_interface.py:515`); Qt/X11 aborts freeze GPIO 6 (S4); queue samples, redraw via `QTimer`.
- **GPIO 6 pull-up (O/A):** Pi 4 defaults GPIO 0–8 to ~50 kΩ pull-up on reset/cleanup; heater=GPIO 6 (`extruder.py:140`), spool=GPIO 5 (`spooler.py:14`); reboot (O4)/`GPIO.cleanup()` may power heat if PCB pulldown is weak (no schematic, **Q**: `WIRING.md:90`); measure GPIO 6 at boot/cleanup, add 10 kΩ pulldown if weak.
- **SPI0/CE0 collision (O/A):** `spooler.py:50` opens `/dev/spidev0.0` (CE0=GPIO 8) while `extruder.py:96-100` drives `board.D8` via `busio.SPI`; a second SPI0 process corrupts ADC/encoder; one process owns SPI0 under lock.
- **Dead sliders & uncropped calibration (O):** `user_interface.py:165-179` sets unused `canny_*`/`hough_*` + unwired `Binary` box (`fiber_camera.py:48,88-90,144,173` hardcode `100,250,30`); `calibrate()` skips crop (`142-145` vs `46,170`); brackets skew scale; crop in `calibrate()`, wire/cut dead UI.
- **Spooler sign mismatch (O/A):** closed loop negates `delta_position` (`spooler.py:133`), `calibrate()` (`205`)/open loop (`242`) do not; `calibrate()` writes negative slope; unify sign, handle 32-bit wrap.
- **Hough span (O):** `get_fiber_diameter` (`fiber_camera.py:93-107`) spans all lines; card/shadow edges give giant width, two segments on one edge give 0; filter vertical lines near fiber center.
- **12 V back-powering Pi (Q):** `WIRING.md:24` leaves PCB back-power unchecked; pulling 12 V hard-kills Pi (O1/D1); verify first, power Pi via separate 5 V 3 A USB-C.
- **Stepper left on (O):** `main.py:45-47` skips `stepper_control_loop` on heater open-loop stop without zeroing RPM; stepper keeps feeding; zero on stop.

## 3. Stock Code Audit (24 rows, **O** unless tagged)
- **S1 Confirmed** (`user_interface.py:412-418`, `main.py:45-47`, `extruder.py:240`): flag flips False; heater/stepper PWM stay on.
- **S2 Confirmed, worse** (`main.py:63-67`, `user_interface.py:487-488`, `extruder.py:181,219,256`, `spooler.py:126,179,223,275`, `fan.py:50`): worker `QMessageBox` often aborts PyQt5 (S4) (**A**); `main.py:29` loops after `stop()`.
- **S3 Confirmed** (`main.py:29,74,85`): non-daemon `while True` never exits; `join()` hangs; `FiberCamera.closeEvent` (`fiber_camera.py:190`) never fires.
- **S4 Confirmed** (`main.py:14-87`, `extruder.py:21-23`): no cleanup; dead 1 Hz `RPi.GPIO` thread leaves GPIO 6 HIGH (100%) or LOW (**A**).
- **S5 Confirmed** (`main.py:49-55`, `fiber_camera.py:161-185`): unthrottled blocking `capture.read()`+OpenCV+redraw in heater loop.
- **S6 Confirmed** (`user_interface.py:505-515`, `database.py:6-37`): unbounded lists redrawn each tick (0.18->0.70 s: **Q**, `BRIEF.md:26`).
- **S7 Confirmed** (`user_interface.py:227,368-370,463-472`): `device_started` latches True; min 65 °C.
- **S8 Confirmed** (`spooler.py:262,271-276`, `database.py:26-33`): missing `Database.spooler_rpm` raises `AttributeError` after setting PWM; `WIRING.md:67` prescribes it.
- **S9 Confirmed** (`extruder.py:219-220`, `user_interface.py:487`): 3 args to 2-arg `show_message` -> `TypeError`.
- **S10 Confirmed** (`main.py:34-36`, `spooler.py:190-200`, `user_interface.py:29,362-399`): blocks 94.5 s; no GUI button despite `WIRING.md:70`.
- **S11 Confirmed** (`user_interface.py:444-452`, `main.py:39-42`, `spooler.py:162`): stop leaves spool duty on (open loop too).
- **S12 Confirmed** (`database.py:174-180`): `"w"` truncates `calibration.yaml` before `float(value)`/`yaml.dump`.
- **S13 Confirmed** (`extruder.py:172,188,230`, `spooler.py:142,235`, `fan.py:38`): loops read GUI widgets each tick, overwriting external commands.
- **V1 Confirmed** (`fiber_camera.py:99-100,176-183`): returns/logs `0` for ≤1 line.
- **V2 Confirmed** (`fiber_camera.py:27,41-42`, `user_interface.py:518-520`): unhandled `assert success` in 200 ms `QTimer` aborts app.
- **V5 Confirmed, worse** (`fiber_camera.py:115-116,142-157`): `0 is not None` averages zeros, hardcodes 0.94 mm, skips crop.
- **V6 Confirmed** (`fiber_camera.py:147-157`, `user_interface.py:474-477`): 50 zeros -> `0.94/0.0` `ZeroDivisionError` aborts app.
- **V11 Confirmed** (`user_interface.py:518-520`, `main.py:54-55,76`, `fiber_camera.py:41,58,164,185`): two threads call `capture.read()`/edit `previous_time` unlocked (`main.py:76` discards `threading.Lock()`).
- **H1 Confirmed** (`extruder.py:112-117,196-202`, `controller.py:32-59`): open NTC->0 V->`0` (~-77 °C on 1 LSB noise, **A**); duty hits 95%, integral pegs 100% <1 min.
- **H2 Wrong/Unclear** (`extruder.py:112-117`): 10-bit MCP3008 max (1023/1024) gives ~3.297 V<3.3 V (**A**), so `voltage>=3.3` likely never fires; returns ~347 °C->0% duty (fails safe, not 0 °C runaway). Keep `>130 °C` cutoff.
- **O4 Unclear/Incomplete**: watchdog is **Q** (`BRIEF.md:26`), not in code. 60 s HIGH adds ~40 °C (**A**); reboot safe only if PCB beats GPIO 6 pull-up.
- **O5 Confirmed, incomplete** (`main.py:28,31`, `extruder.py:185,193,225`, `controller.py:38`, `spooler.py:121,231`, `fan.py:35`): backward jump freezes loops; forward jump causes huge `dt` windup.
- **P3 Confirmed** (`spooler.py:130-162`, `user_interface.py:331,340`, `calibration.yaml:2-3`): `rpm=0` saturates integral->`output=65`->100% duty.
- **P11 Confirmed** (`spooler.py:133-135`): `abs(rpm)>65` zeros reading, pushing duty up (also on 32-bit wrap, **A**).

## 4. Scores & Safety Flags
- **Wrong `Safety=No`:** S5, S9, S10, S13, N3, Y1, R1 -> `Safety=Yes`.
- **Badly off scores:** **V2** (60->75, L=5: 0/4 cameras Dec 2, **Q**); **H3** (50->75: `baran-pi` read 11 °C, **Q**); **O4** (10->25–30: 60 s rise+pull-up); **Z1** (40->L=5, #1 risk); **S6** (60 inflated for 15-min runs). RPN misuses `Hard to detect` on H12/P10/U1.
- **Top 10:** *Safety (6):* **S1, S3, S4, H1, H3, H7**. *Evidence blockers (4):* **V2, D1, V4, X1** (**Z1** governs schedule).

## 5. First Ten Fixes
1. **Attended+12 V plug — Good w/ changes:** switched 12 V strip in reach; check 12 V/Pi split first.
2. **External cutoff — Bad as written:** second process cannot share SPI0/GPIO 6 (§6).
3. **Thermal fuse — Good:** crimp (never solder) 130–140 °C NC bimetal switch (KSD9700) or 152–172 °C fuse on heater lead, clamped to block; source locally today.
4. **Fix stock app — Good w/ changes:** add closed-loop heater OFF (S7), move plots off worker thread, fix S8/S9/V2/V5/V6/V11/S12, zero stepper on stop, add in-loop cutoffs.
5. **Continuous logger — Good:** flushed flat CSV, monotonic clock, run metadata, no overwrite.
6. **Camera fixes — Good w/ changes:** fix 0/4 cameras first; fix `calibrate()` crop+`>0`; add $0 reference stripe.
7. **Pilot faults — Good:** Dec 4 before full runs.
8. **Action gate+3-step cap — Good:** share state with loop (S13).
9. **Copy Pi scripts — Good:** Dec 3 (30 min).
10. **Wired IPs — Good w/ changes:** defer behind safety, cameras, logger.

**Before ANY heat (order):** (1) Cold checks: 12 V/Pi split, GPIO 6 boot voltage, thermistor Ω on 4 Pis (fix `baran-pi`), switched strip, crimp thermal switch/fuse. (2) Deploy patched app+watchdog+logger; cold-test cutoffs (unplug thermistor/camera->GPIO 6 LOW). (3) Attended heat: 65 °C then 95 °C.

## 6. Heater Cutoff Design
**Can a second process safely take over GPIO 6 from `RPi.GPIO` PWM? No.** `RPi.GPIO 0.7.1` drives 1 Hz PWM from a C pthread via `/dev/gpiomem` (**A**); while `main.py` lives, it flips GPIO 6 HIGH next cycle. Two processes on SPI0 also corrupt ADC/encoder reads (**O**: `extruder.py:98`, `spooler.py:50`).

**Minimal mix:** (1) **Single owner (`main.py`)** owns SPI0+GPIO 6; cuts heat on `<5 °C`, `>130 °C`, 30 s flatline, `duty>50%` 60 s with `<2 °C` rise, 15 min idle-feed; touches `/run/fred_hb`. (2) **Tiny `systemd` watchdog (`OOMScoreAdjust=-1000`, no SPI0):** if `/run/fred_hb` >5 s stale or `main.py` exits, `SIGKILL` `main.py`, then drive GPIO 6 LOW. (3) **Smallest Pi-independent layer:** crimped 135 °C NC bimetal switch/fuse on block + switched 12 V strip (stops H7, S4, O4, H1–H4, pull-ups; skip 555 relays).

## 7. Lookalikes & `symptoms.csv`
**V4 vs P1 vs F3:** P1 (thick) and F3 (thin) have opposite signs. For **V4 vs P1/F3 ($0, live)**, tape a **known-width reference stripe/wire on the card inside the ROI**—scale/focus/light drift shifts reference width equally; slip leaves it fixed. Verify with calipers (X5).

**Wrong/weak rows in `symptoms.csv` (O):** *Row 2:* H2 likely reads ~347 °C; plugged-in Ω reads ~50 kΩ (parallel 100 kΩ)—unplug first. *Row 3:* M1 is an effect; misses C3. *Row 4:* S1/S4 stop logging duty—only H7/H10 show live `duty≈0`. *Rows 6–7:* Row 7 misses P5/M1; V4 is separable via reference stripe. *Row 9:* 98:1 gearbox (`spooler.py:16`) friction likely masks 0.35 mm break on INA219 (**A**)—bench-test first.

## 8. Simulator & Experiment
Verified `sim/fault_sim.py compare --seeds 10` (**O**): `heater_offset` (-15 °C)=**0 mm**; `fan_blocked`=944 mm; `feedstock`=897 mm; `feed_slip`=16,413 mm; `spool_slip`=12,844 mm; `camera_scale`+`rules`=**21,198 mm**.

- **Add 3 sim faults (~2 h):** `thermistor_open`/`heater_stuck_on`, `combined` (Tier 2 vs rules, T8), `spool_buildup`; add 3-step cap to `rules`.
- **3 real faults (pilot Dec 4, drop `heater_offset`):** (1) **Feedstock switch** (spliced stick, M4), (2) **Snap-on spool sleeve** (guaranteed mass-balance shift) or **fan blocker** *if* pilot moves diameter >2× noise, (3) **Camera scale shift** (spacer/defocus, V4) proving "do no harm/escalate."

## 9. Phasing, Cost & Risks (Dec 3–8)
- **Drop now:** Voice (Q1–Q7), LIS3DH (N6), 2nd thermistor if CH1–CH7 unrouted and no local ADS1115, live 8B `distributed-llama` if a 3 h Dec 4 test fails (fallback: 3B on 2 Pis/hub script). Descope to **12–18 randomized, caliper-checked runs on 2 machines** (+3rd/4th fleet log if ready).
- **Plan:** **Dec 3:** cold checks, fuse+strip, fix 2+ cameras, patch `fred-device`+logger+watchdog, backup scripts. **Dec 4:** cold tests->heat->baseline+band->pilot 3 faults->3 h Tier 3 test. **Dec 5:** Tier 1 (ref-stripe+3-step cap)+Tier 2 gate; **midnight freeze**. **Dec 6:** randomized runs+calipers+backup. **Dec 7:** fleet test, analysis, error bars. **Dec 8:** 4-page summary, data package, video (Z3), Room 7-404 check (Z4), submit.
- **Cost/risk:** ~$25–$35 extra (strip+thermal switches/crimps). Top risk: 0/4 cameras Dec 2 eating Dec 3–4; put 2 students on cameras+thermistors Dec 3 morning.
