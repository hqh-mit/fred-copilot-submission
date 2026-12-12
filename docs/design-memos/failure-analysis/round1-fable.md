# Round 1: fable

Tags: **O** observed (file:line in `fred-device` at 94f8520, or a command I ran), **Q** quoted, **A** assumed.

## 1. Verdict: good with changes
The stock-code rows are mostly right: 22 of the 24 I checked hold (section 3). But 154 rows under one score is the wrong tool for 6 days. 60 rows are "Judgment" and 47 cover things not built (O: CSV counts). One score lets U4 (forgotten note, 64) outrank H1 (open thermistor, full heat, 40). Split into **before heat** (about 12 rows), **experiment validity** (about 10) and **parked** (the rest, unscored).

## 2. Missing modes
| Part | Cause | How it shows | Fix |
|---|---|---|---|
| Heater PID, first sample | `previous_time` starts at 0 (O: extruder.py:165), so the first `dt` is the app's uptime (:193) and the unlimited integral takes `error x uptime` in one step (O: controller.py:38) | Start closed loop 20 min after launch on a cold block: integral term about 90%, duty pinned high past setpoint with a healthy sensor. Rough peak 105 C after 5 min uptime, 160 C after 20 (A: linear 6.71 C/% fit) | Set `previous_time` on start, cap `dt` at 1 s, clamp the integral. H10 has the mechanism, not this trigger |
| Clock, forward jump | `time.time()` (O: main.py:28,31). No clock battery; NTP steps forward when Wi-Fi arrives (A) | Same windup, `error x jump`. O5 covers only the backward case | `time.monotonic()` |
| GPIO 6 with no owner | At boot, after a watchdog reboot or a crash, nothing drives the pin. GPIO 0 to 8 default to pull-up (A) | Heater on with no app, if the board has no gate pull-down | Meter the heater terminals with the Pi booted, no app, block cold. Add `gpio=6=op,dl` to config.txt |
| Camera at launch | `VideoCapture(0)` fails silently; the first timer tick asserts (O: fiber_camera.py:27,42; user_interface.py:520) | App dies before control starts. With no camera on any Pi (Q: V2), nobody can run the stock app today | Skip the frame instead of asserting |
| Diameter log | Only `camera_feedback` logs diameter (O: fiber_camera.py:53-56 commented out; main.py:54) | Run done, diameter table empty: "Start Camera Feed" was not pressed | Logger always records it |
| Outputs after a loop error | Handler stops all PWM, loop carries on (O: main.py:61-67) | Log shows duty, heater dead (A: RPi.GPIO does not restart a stopped PWM). Looks like H6 | Latch stopped and exit |
| Feed after "stop" | Stepper is updated only inside the heater branches (O: main.py:45-51) | Feed keeps its last speed into a cooling block | Stop sets feed to 0 too |

## 3. Row check
**Confirmed as written:** S1 (user_interface.py:412, main.py:45, no duty write), S3 (main.py:29,74,85), S5 (main.py:55, fiber_camera.py:164), S6 (full redraw per sample, user_interface.py:505-515), S7 (:472, :227), S8 (spooler.py:271; database.py:26-33), S11 (user_interface.py:444), S12 (database.py:178-180), S13 (extruder.py:172,188-191), V1 (fiber_camera.py:99-100), V5 (:146-149, :157), V6 (zero is never None, so the guard is useless: :147-157), V11 (:41 and :164 share one capture), P3.

**Confirmed with a correction:**
- S2: the call is there (user_interface.py:487, main.py:63), but Qt does not define a dialog opened off the GUI thread. It may block or crash (A).
- S4: no cleanup path exists. Pin level after death is A.
- S9: extruder.py:219-220. The TypeError reaches main.py:61, which stops heater, spool and fan. It is the one path that turns the heater off.
- S10: 94 s (spooler.py:190-199), but nothing sets `start_motor_calibration` True (user_interface.py:29 only). Unreachable.
- V2: assert at fiber_camera.py:42. Likelihood 4 fits "missing at launch" (no heat risk); severity 5 fits "pulled mid-run" (rarer). The score multiplies the two.
- H1: extruder.py:112-113. Duty climbs to 100% within a minute, not "stays at 95".
- O5: backward case right (extruder.py:185, fan.py:35, spooler.py:121); forward case missing and worse.
- P11: spooler.py:134-135. But calibration gives 100% duty at 59.6 rpm (O: calibration.yaml) and the setpoint tops at 60 (user_interface.py:319), so it needs a glitch.

**Wrong:** H2 (A). The ADC library tops out at 1023/1024 of 3.3 V, so the `>= 3.3` test never fires. A short reads about 350 C and the heater goes off: fail-safe.

**Unclear:** O4. It depends on the unowned-pin row.

## 4. Scores
Rule: a safety row with severity 5 and no barrier today ranks above every non-safety row. "Hard to detect" is uneven: H1 scores 4, yet a reading of exactly 0 is trivial to detect.

Top ten: (1) first-sample windup; (2) S1 with S7; (3) S3; (4) H1, likelihood 3: baran read 11 C then 20 C (Q), a contact fault on a real machine; (5) S4 with V2 mid-run; (6) O5 both ways; (7) U1; (8) S2; (9) H3; (10) unowned GPIO 6 until metered.

Raise P5: buildup happens on every run (A: size unknown). Lower H2, S10, P11.

## 5. The ten fixes
1. Good.
2. Good with changes. Split into (a) limits inside the app, (b) pin low on any exit, (c) heartbeat. 3 s is too tight against measured gaps over 1 s (Q: S6); use 10 s. Three raw samples in a row (N8). Latch off.
3. Good if the part is in hand by 4 Dec. Crimp, do not solder.
4. Good. Add the first-sample fix, `dt` cap, integral clamp, a heater-off button, the camera assert. One patch file in the repo, hash logged per run.
5. Good.
6. Good with changes. A camera thread is too big; do skip-on-fail, 0 as "no reading", calibration fix.
7. Good. Move it up.
8. Good.
9. Good. Today.
10. Drop unless tier 3 survives.

**Before any heat, in order:** 12 V switch in reach and rule 1; meter the unowned pin; patch (4 plus 2a); exit wrapper (2b); thermistor room-temperature and wiggle check; first heat at 65 C on one machine, attended.

## 6. Heater cutoff
A second process cannot cleanly take the pin. `setup_install.sh:44` pins RPi.GPIO 0.7.1, which writes registers with no ownership (A). Another process can write low, but the app's PWM thread writes high again within a second. So a watchdog must **kill the app first, then hold the pin low**.

Mix, smallest first:
- **In-app limits** where heater duty is written: H1, H4, windup.
- **Exit wrapper:** `start_fred.sh` runs the app, then always drives GPIO 6 low. Catches crashes (S4, V2, V6).
- **Heartbeat watchdog** for hangs (S2, S3).
- The 60 s hardware watchdog covers a freeze if the pin is safe at boot.

None of that is independent of the Pi, and neither is a relay the Pi drives. The smallest truly independent thing is a **normally closed thermal switch or fuse in series with the heater lead, clamped to the block**, plus a hand switch on the 12 V.

## 7. Lookalikes
Cheapest separators, no new sensors:
- **Camera:** a wire of known size in view for 10 s at the start and end of every run.
- **Feed:** ruler beside the stick; millimetres advanced in 5 min against the command.
- **Spool:** what remains. Weighing the fiber separates feed slip (less mass) from spool slip (normal mass, less length).
- **Break or dropout:** count dark pixels in the binary frame already computed (fiber_camera.py:83). Fiber pixels but no line = camera; none = no fiber.

Wrong in `symptoms.csv`:
- "About 100 kohm is good" holds only cold; at 95 C it is about 8 kohm (A: beta 3977). H2 does not belong in that row.
- "Above setpoint, duty near 0: wait 60 s" is unsafe. Cut the 12 V first.
- "Spool current drops = break" is unproven: the pull of a 0.4 mm strand may sit inside motor noise (A), and the INA219 is unverified (Q: N5).
- "P1 and V4 identical in the log" is overstated: scale error is there from the first frame, slip has an onset.

## 8. Simulator and experiment
I ran `compare --seeds 4` (O): heater_offset 0 mm, ambient_shift 0, fan_blocked 83 with no gain from rules, feed_slip 16391 to 100, spool_slip 12865 to 681, camera_scale 0 to 21090 (rules make it worse).

Add only `thermistor_open`, `long_step` and `spool_buildup`.

Real runs: (1) feed loss, as a hidden cut to the feed command, labelled software-injected; (2) pull-speed error, by a sleeve on the spool; (3) camera scale as the trap, where the right answer is "stop after 3, call a person". Drop heater offset and ambient. Keep fan block only if the pilot shows an effect.

## 9. Phasing 3 to 8 Dec
3 Dec: scripts into the repo, find working cameras, safety patch, pin check. 4 Dec: first attended heat on one machine, logger, reference wire. 5 Dec: pilot three faults, freeze. 6 to 7 Dec: runs on one or two machines with tier 1 and the gate; tier 2 only if it already works. 8 Dec: submit.

**Drop:** tier 3 shared model, voice commands to machines, wired addresses, second thermistor (CH1 to CH7 read 0 V), accelerometer, status LEDs, four-machine claims.

**Risks:** no camera works; hand-patched Pis drift apart; the thermal part does not arrive, so every hot minute needs a person.
