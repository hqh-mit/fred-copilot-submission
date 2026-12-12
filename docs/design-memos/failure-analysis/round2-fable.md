# Round 2: fable

## (a) Agreed
P1, P2, P3, P4, P5, P6, P7, P8 (10 s), P12, P19. Also from Neon: H7 near the top, and check whether the 12 V feeds the Pi before relying on a 12 V switch.

I withdraw my H2 claim. I recomputed C1: raw 1023 gives 65535 and exactly 3.3, so the stock test fires and returns 0 (O: `python3` one-liner, 2 Dec).

## (b) Concerns with Neon's plan
1. **The app patch is too large for 3 Dec.** Moving plots to a `QTimer` and fixing V11 rewrites the only app that works. Fix: patch A is safety only (stops write 0, heater-off button, `dt` cap, integral clamp, `time.monotonic()`, temperature limits, no camera assert, feed 0 on stop). For S6, keep only the last 2 min of plot data.
2. **A watchdog that "does both" misses hand launches.** People will run `python3 main.py` from a terminal, outside systemd. Fix: see P9.
3. **The 30 s flatline cutoff may trip falsely.** A steady block can repeat one ADC code for 30 s (A). Fix: drop it; out-of-range and duty-without-rise cover a dead ADC.
4. **Cutoff test must include a short.** A short flickers between 0 and about 350 C (C1). Fix: any reading under 5 C or over 130 C counts toward three-in-a-row. Cold-test with a jumper too.
5. **135 C switch with a GUI that allows 150 C.** Fix: patch A lowers the setpoint maximum to 115 C (`user_interface.py:228`).
6. **Feedstock switch has no known size.** Fix: see P11.

## (c) Final answers
**P9.** Keep both. The wrapper is three lines in `start_fred.sh`: run the app, then always drive GPIO 6 low, with a trap for signals. It ships on 3 Dec and covers crashes however the app was started. The watchdog adds what the wrapper cannot: killing a hung app.

**P10.** A 135 C normally closed bimetal switch, crimped in the heater lead and clamped to the block. It can be tested and reused; a one-shot fuse cannot. It resets when cool, so it limits but does not latch; the software cutoff at 130 C is the latch. Setpoint capped at 115 C. If only fuses can be bought locally, use 152 C or higher.

**P11.** (1) Spool sleeve: physical, known size, repeatable. (2) Feed loss as a hidden cut to the feed command, reported as software-injected. (3) Camera scale as the trap. Pilot the feedstock switch and fan clip on 4 Dec; either replaces (2) only if it moves diameter by over twice the noise, twice.

**P13.** C5 settles it: a stripe in view breaks the stock width function. Use a wire of known size held in view for 10 s at the start and end of every run, a ruler beside the stick, and calipers on three samples of wound fiber per run. No live stripe.

**P14.** Two machines, 12 scored runs: 3 faults x (no action, tier 1) x 2 repeats, plus 2 baselines, in random order fixed beforehand. 18 only if 6 Dec finishes early. The second machine is a replicate, not a factor.

**P15.** No live tier 3 and no tier 3 result in the metric. One 3 h offline test on recorded logs on 4 Dec, only if that person is not needed for cameras, patch or logger.

**P16.** Given C8: keep lights and voice exactly as they work today, with no new work on them. Voice gives status and stamps notes; it sends no heater or motor command. Drop the accelerometer.

**P17.** Yes for S5, S9, S13, Y1, R1. I was wrong on S9: the pop-up opens before the stop calls (O: `main.py:63` then `:65-67`), so the heater holds its duty until someone clicks. S10 stays No while nothing can trigger it, and becomes Yes the day a calibration script exists. N3 is parked with the second thermistor.

**P18.** (1) first-sample windup with O5, (2) S1 with S7, (3) S3, (4) S4, (5) H1 with H2, (6) H3, (7) H7, (8) V2, (9) D1, (10) V4. X1 and U1 next.

**P20.** `thermistor_open`, `spool_buildup`, `long_step` and the 3-step cap in `rules`. Rules make the camera trap worse without the cap (O: 0 to 21090 mm). `long_step` is nearly free after C2. Add `combined` only if tier 2 runs by 5 Dec.

## (d) Lead's checks
- **C1:** correct, verified above.
- **C3:** accepted for the three Pis. Boot seconds and yoon-pi remain; `gpio=6=op,dl` in config.txt closes both.
- **C7:** a likely reason it works (A, datasheet memory): the encoder read sends single bytes with chip select released between them, and the ADC needs about ten clocks after a start bit before it drives the data line. So reads are safe by accident; a longer transfer or a new device on the bus could break temperature readings.
- **C2, C4, C5, C6, C8:** no challenge.
