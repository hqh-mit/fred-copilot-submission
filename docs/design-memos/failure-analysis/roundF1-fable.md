# Round F1: fable

Tags: **O** observed, **Q** quoted, **A** assumed. Section 1 rows are **hypotheses** unless tagged O. None matched a search of `failure_modes.csv` (O).

## 1. More failure modes
| # | Part | Cause | How it shows | Cheapest test |
|---|---|---|---|---|
| 1 | Stick at the feed gear | Heat climbs the stick while feed is paused. Not H11 (char) | After a pause the gear chews soft glue and slips | Hold 95 C, feed 0, 15 min, attended. Press a nail into the stick at the gear |
| 2 | Wound fiber | Wound warm, layers bond; soft glue flattens under winding tension | Cannot unwind; calipers read oval on inner layers | Wind 5 min, wait 1 h, unwind by hand, caliper two axes |
| 3 | Winding with no traverse | Fiber piles in one place, then the pile slides | Sawtooth in diameter: slow thinning, sudden thick step. P5 covers the smooth rise only | Phone video of the spool for 10 min against the diameter log |
| 4 | Camera frame buffer | Loop reads slower than the camera delivers, so each read returns an old frame (A). No buffer setting in the code (O) | Diameter is late by a time that grows as the loop slows. V10 covers travel only | Wave a card in view; time until the reading moves |
| 5 | Camera auto exposure or focus | A healthy camera retunes itself; the threshold is fixed at 100 (O: fiber_camera.py:83) | Width drifts with nothing touched. V7 covers room light only | Fixed wire in view for 10 min cold; log width |
| 6 | Reference wire (agreed check) | Held nearer or farther than the fiber. 5 mm off at 50 mm is 10% (A) | The check "proves" a scale error that is not there | Measure the wire at two distances. Fix: a slot in the fiber plane |
| 7 | Calipers as truth | Jaws squeeze soft glue | Calipers read thin; X5 then blames the camera | Two people, five readings on one piece. Compare with mass per metre |
| 8 | Heater switching | 1 Hz, about 3 A steps on the shared 12 V (A) | Thermistor noise and spool speed pulse at 1 Hz. May explain the 17 C spikes (N8) | Free: in existing logs, do spikes vanish when duty is 0 or 100? |
| 9 | App restart mid-run | All settings return to defaults: fan 30, spool 30, feed 0, gains (O: user_interface.py:214,239,277,320). Time restarts at 0, integral clears | Recipe silently changes; two time axes in one run | Cold: restart, compare settings with the run file |
| 10 | Cutoff latch (new patch) | Restarting the app clears it | Operator restarts instead of finding the cause | Decide now: latch kept on disk, cleared by hand |
| 11 | Hidden feed-cut fault | Logger records the cut value, not the nominal | The answer leaks through a signal, not a label (D7 covers labels) | Read one faulted log as the tier sees it |
| 12 | Rule 1 with four machines | One person cannot reach four hot blocks; sticks loaded together run out together | Rethreading A while B is hot and unwatched | Set a limit of hot machines per person. Stagger loads |

## 2. Production problems that are not failures
| Problem | How it shows | Number | Columns | Rule on a Pi |
|---|---|---|---|---|
| Start-up loss | Warm-up, purge and threading before good fiber | Minutes and metres from heater-on to first 60 s in band | t, events (heater_on, threaded), diameter, spool turns | First time the 10 s median stays in band for 60 s |
| Stick change loss | Every 27 to 54 min (Q: brief, A) a splice transient | Out-of-band metres and minutes per change | feed turns since load, stick_loaded event, diameter | Predict run-out from feed turns; warn at 90%; mask and count the transient |
| Buildup drift | Diameter thins as the spool fills | Percent per 10 m wound | spool turns, diameter | Slope of 30 s means against wound length; step rpm down, or call "swap spool" at a set length |
| Yield | Material fed that does not become good fiber | Good metres / pulled metres; volume out / volume in | feed rpm, spool rpm, diameter | Running ratio. Volume ratio falling = slip or scale |
| Machine difference | Same recipe, different mean and spread | Mean offset between machines against within-run sigma | machine ID, recipe hash, diameter, duty | Tier 3 only. Anchor on mass per metre, or camera scale poses as a machine |

Cost: seven event marks (heater_on, threaded, run_start, stick_loaded, spool_swapped, touch, run_end) and two counters (feed turns, spool turns) in the logger. Energy per good metre and touches per hour come free. Speed against quality and maintenance timing need more runs or weeks. Log wall time beside `time.monotonic()`, or tier 3 cannot line machines up.

## 3. Diagnosis
Decide in this order:
1. **Impossible or limit value** = failure. Fixed rules, no statistics.
2. **Inside a marked window** (start-up, stick change, spool swap) = production loss. Count it; do not correct it.
3. **Chart signal outside any window** = special cause. Diagnose.
4. **Otherwise** = normal variation. Hands off: correcting noise adds variation.

| Tool | Use | Data needed | Where it misleads us |
|---|---|---|---|
| Individuals chart on 30 s means | Normal band | About 25 means = 12.5 min healthy per machine | Raw 5 Hz samples are linked in time, so limits from them are far too tight. One baseline run misses stick-to-stick spread |
| EWMA or CUSUM | Drift inside the band | Sigma from baseline, then live | Fires on buildup every run unless buildup is modelled first |
| Loss accounting (time and metres by cause) | Production loss | Event log from any run | One day is not a rate |
| Capability (Cpk) | Spec fit | 100 or more independent points, stable process | **Do not report.** Tolerance is a placeholder and our points are not independent |
| Machine comparison | Fleet | Three or more runs per machine | Two machines, few runs: machine, stick and camera scale are tangled |

Tier 1 runs the four steps. Tier 2 acts only at step 3. Tier 3 does loss tables and machine comparison after runs.

## 4. Simulation
**Single machine (do it):** `spool_buildup`, already agreed. Question: how many metres per spool before buildup leaves the band, with and without an rpm correction? Measure: winding width and outer diameter after a known number of turns. Validate: predicted against measured diameter slope on one real run. This meets the rubric's validation condition (Q).

**Fleet (optional, about 100 lines):** four machines, one operator, sticks, rethreads. Question: how many hot machines can one person serve, and does staggering loads help? Stopwatch inputs: warm-up to in-band, stick change, rethread, spool swap, breaks per hour. Validate against the downtime share of one timed two-machine session.

## 5. Verdict
**Good with changes.** Nearly free if it rides on the logger and the 18 planned runs; it fits rubric 3.3 and 3.4 (Q). Bad if it adds hot hours or delays gate 1.

**The two to show with real data:** (1) buildup drift within spec: certain on every run, and it validates the simulator; (2) start-up and stick-change loss, from event marks on runs we already do.

**Do not start:** Cpk claims, a speed sweep, predictive maintenance, a fleet simulator beyond 100 lines, a dashboard for these numbers, new sensors, or any of this before the safety patch and logger exist. Run both arms with the same hands-off rule, or operator attention becomes the result. From section 1, act now on 6, 7, 9, 10, 11 and 12 only: they change work already agreed.
