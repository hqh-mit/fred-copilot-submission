# Round 3, Fable seat: votes on P9b, N5b, P12 (4 Dec 2026)

Read: "Ledger after round 2" in LEDGER.md, round2-neon.md, `fred_actions.md`. Nothing was run.

**P9b (shot-001 numbers): accept.**
Reason (O): 7 x sqrt(0.16 x 9.82 / (32 x 15.2)) = 0.398 mm, so the 0.40 mm target holds, and 32 rpm is above the
point where the motor line gives 0% duty (calibration.yaml, about 20 rpm). At +1% the camera noise (0.006 mm, GUESS,
fault_sim.py:57) is larger than the error, so no_change is the only answer (SIM, REAL).
Against: 0.16 rpm feed is used by only one test question (030); the example now sits at an unusual operating point,
and the set still has no "thick, so pull faster" example.

**N5b (half-second camera jump): accept.**
Reason (SIM, REAL): fan_up in place of feed_down removes the second "thin it" choice, so a model that believes the
camera has one action to pick and a model that doubts it has one. A step-and-hold between two rows is faster than
the neck can change (about 1 s lag, fault_sim.py:237, GUESS) and far faster than any feed-side change.
Against: unchanged from round 2. A spool coupling that lets go suddenly would give a near-step in about 2 s; with
no hand measurement in the question, this stays the least certain of the new questions.

**P12 (one thermistor everywhere except 031–035): amend.**
I accept the rule, with two changes.

1. *Timing.* Apply it only after Hung answers P10. If he picks B (drop 031–034), apply it everywhere. If he picks A
   (keep them), leave the pairs in every question. Reason (A): with single readings everywhere else, the mere
   mention of a second thermistor would mark 031–035 as the sensor questions, and a model could score on them
   without comparing any numbers. Today the model has to notice that 95 and 84 disagree while 95.2 and 94.8 do not.

2. *A script on one pattern will miss or break these.* Exact words for the irregular ones (O, `fred_actions.md`):
   - shot-004: "both thermistors read about 85 C" becomes "the thermistor reads about 85 C".
   - 007: "both thermistors have settled near 80 C (80.4 and 79.7)" becomes "the thermistor has settled near 80 C (80.4)".
   - 009: "with both thermistors at 88 C" becomes "with the thermistor at 88 C".
   - 010: "both thermistors have climbed to 109 and 110 C" becomes "the thermistor has climbed to 110 C".
     (Here use the second value: 110 matches the 110 C setpoint.)
   - 011: "Both thermistors read 136 C and are still rising" becomes "The thermistor reads 136 C and is still rising".
   - 044: "both thermistors still read 95 C" becomes "the thermistor still reads 95 C".
   - 049 (as amended in P2): "One thermistor sample spiked to 100 C for a single row and went back to 95 C;
     otherwise both read 95 C." becomes "One thermistor sample spiked to 100 C for a single row and went back to
     95 C; otherwise it reads 95 C."
   - Agreed new examples and questions already written with a pair (shot-001 as in P9b, shot-005 as in P8) get the
     same treatment: "Thermistor 95.1 C" and "Thermistor 95.2 C".

   After the script, the lead should search the file for "thermistors" and "both" and read every hit that remains.

Reason for the rule itself (O, REAL): the stock code reads one channel (extruder.py:101). In every question outside
031–035 the two values agree within 0.6 C, so dropping one removes no information and changes no key.
Against: the simulator log does have two columns (`temp_c`, `temp2_c`, fault_sim.py:128), so a copilot tested later
on simulator logs will see a pair the questions never showed it. And holding P12 until Hung answers P10 leaves the
file inconsistent with the agreed one-thermistor new questions (N1–N5) for a while.
