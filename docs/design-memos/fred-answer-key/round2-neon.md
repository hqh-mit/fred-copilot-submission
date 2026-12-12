# Round 2 Votes — Neon Seat (4 Dec 2026)

Reviewed `LEDGER.md`, `round1-fable.md`, `fred_actions.md`. Tags: `SIM` (`fault_sim.py`), `REAL` (`fred-device/`, melt-spinning physics), `O` (file), `A` (assumption).

## P1 — Healthy runs 044–048, 050: **accept**
- **Physics (SIM+REAL, O, A):** PID absorbs ambient drift with diameter on target; `None` (`no_change`) avoids unneeded actuation and false alarms (`O`: `fault_sim.py:142,269,304`), unlike latching `hold_call`. "Wall thermometer" in 046 removes a nonexistent sensor (`O`: `extruder.py`).
- **Against:** 044–047 repeat one parked fault (`O`: `SYNTHESIS.md:35`), still cite two thermistors, and `no_change` needs harness mapping outside `ACTIONS` (`O`: `fault_sim.py:114-125`).

## P2 — fred-049: **accept**
- **Physics (SIM+REAL, O, A):** At 0.353 vs 0.350 mm (+0.9%), `spool_up` (31→33 rpm, `O`: `fault_sim.py:115`) scales diameter by $\sqrt{31/33}$ to 0.342 mm (-2.3%), doubling error. A one-row 100 C spike defies block thermal mass (`O`: `fault_sim.py:31,174`, `A`).
- **Against:** Without a stated deadband, small models skipping step math may pick `spool_up`; 3 µm is below real camera precision (`A`).

## P3 — fred-034: **accept** *(if kept under P10)*
- **Physics (SIM+REAL, O):** Steady 104 C for 5 min at 15% duty matches fitted heat loss vs 13% at 95 C (`O`: `fault_sim.py:174`), below the 115 C cap and 135 C switch (`O`: `SYNTHESIS.md:41,98`). Removing "rising" removes runaway urgency, leaving `hold_call` uniquely defensible.
- **Against:** Stock FrED lacks an over-temp cutoff (`O`: `extruder.py:183-216`); a drifting sensor could resume climbing, and P10 Option B drops 034.

## P4 — fred-026: **accept**
- **Physics (SIM+REAL, O):** Deleting "loosely wound" removes the mechanical-fault clue; at 25.0 rpm, 0.12 rpm feed, 95 C, and 0.45 vs 0.39 mm, mass balance $d=D_p\sqrt{v_f/v_s}$ (`O`: `spooler.py:112`) leaves `spool_up` uniquely right.
- **Against:** Hiding the visual clue makes 026 SIM-decidable by masking real `spool_slip` (loose wraps risk snapping if accelerated, `A`) and duplicating 025/027.

## P5 — fred-019: **accept**
- **Physics (SIM+REAL, O, A):** Fixes the false feed-encoder claim (`O`: `extruder.py:39-84`, open-loop). Lower actual $v_f$ thins fiber (0.30 vs 0.35 mm); `spool_down` (31→29 rpm, above deadband, `O`: `calibration.yaml`) restores diameter without stressing a slipping feed (`A`).
- **Against:** Spotting slow advance at 0.12 rpm (~1.2 mm/min, `O`: `fault_sim.py:39`) by eye is subtle (`A`), and a jamming stick may warrant `hold_call` (not offered).

## P6 — fred-020: **accept**
- **Physics (SIM, O, A):** "Over the last minute" fits transport (~6 s) plus melt lag (`melt_tau`=20 s, `O`: `fault_sim.py:47,56`), ruling out a camera step; only `feed_up` thickens fiber (`O`: `fault_sim.py:225`).
- **Against:** Fixes SIM lag while keeping `feed_up` on `feed_slip`; pushing a slipping hobbed gear faster can strip the stick on real FrED (`A`; Hung #3).

## P7 — fred-037: **accept**
- **Physics (SIM+REAL, O):** "Frame was wiped down" removes the fault leak (`BRIEF.md:52`) while keeping two proofs of camera scale error (`O`: `fiber_camera.py:157`): 5 s beats ~26 s lag, and the micrometer confirms 0.35 mm.
- **Against:** "Wiped down" still hints indirectly at contact near the camera, though the micrometer alone decides `hold_call`.

## P8 — shot-005: **accept**
- **Physics (SIM+REAL, O):** $7\sqrt{(0.14\times 9.82)/(36\times 15.2)}=0.351$ mm matches 0.35 mm (`O`: `spooler.py:112`), and `spool_down` (36→34 rpm) clears the ~20 rpm 0%-duty intercept and 28 rpm calibration floor (`O`: `calibration.yaml`, `spooler.py:190`).
- **Against:** Still cites two thermistors, clashing with one-thermistor hardware if P10 Option B wins.

## P9 — Worked examples: **amend**
Accept `shot-006` verbatim; move `shot-001` above the 20 rpm deadband (`O`: `calibration.yaml`, `LEDGER.md:8`):

> Steady for five minutes: thermistors 95.1 and 94.8 C at a 95 C setpoint, heater duty 13%. Feed 0.16 rpm, spool set 32 rpm reading 32.0, fan 30%. Diameter 0.405 mm against a 0.40 mm target, all frames valid.
> A. feed_up · **B. no_change** ✓ · C. spool_up · D. heater_up

- **Physics (SIM+REAL, O):** $7\sqrt{(0.16\times 9.82)/(32\times 15.2)}=0.398$ mm matches 0.40 mm above deadband; `spool_up` (32→34 rpm) shifts 0.405 to 0.393 mm, worsening error. In `shot-006`, 100% duty above setpoint with smoke proves lost control (`O`: `SYNTHESIS.md` gate 1), forcing `stop`.
- **Against:** Drops the sole `spool_up` shot, 6 shots slightly lengthen prompt context for 275M models, and `shot-001` keeps two thermistors unlike `shot-006`.

## P10 — Two-thermistor 031–034: **Option B**
- **Physics (REAL, O):** Stock FrED has one thermistor (`O`: `extruder.py:101`); a second is parked (`O`: `SYNTHESIS.md:35`). Four `hold_call` clones on `|temp_c-temp2_c|>4` (`O`: `fault_sim.py:295`) inflate `hold_call` share and test subtraction rather than heat-balance physics (N1).
- **Against:** Option A preserves 1-to-1 `rules()` coverage and non-emergency `thermistor_bias` items if Hung adds a second sensor later.

## P11 — New questions (N1–N5)

### N1 (1-thermistor overheat): **accept**
- **Physics (REAL+SIM, O, A):** At 23 C room, 48% vs 13% duty implies >250 C equilibrium by linear heat loss (`O`: `fault_sim.py:31,174`), matching runny melt and draw-resonance swings while reading 94 C (`A`); without a cutoff (`O`: `extruder.py:183-216`), only `stop` is safe.
- **Against:** `heater_down` (95→90 C) could temporarily cut duty, though leaving a decoupled overheated block live is unsafe.

### N2 (0 C thermistor, 100% duty): **accept**
- **Physics (REAL, O, A):** Open/shorted thermistor returns 0 C (`O`: `extruder.py:112-113`), pinning PID at 100%; instant 95→0 C defies thermal inertia (`A`). `heater_down` leaves +90 C error (100% duty), so only `stop` prevents runaway.
- **Against:** Stock software `stop` may need the 12 V switch (`O`: `SYNTHESIS.md` risk 2), though `stop` remains the sole right command.

### N3 (spool buildup drift): **amend**
Use one thermistor per P11 rule (`O`: `extruder.py:101`):

> Over the last five minutes the diameter has slid steadily from 0.350 to 0.325 mm; the target is 0.35 mm. Nothing was changed. Thermistor 95.1 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. The spool is visibly fuller. All frames valid.
> **A. spool_down** ✓ · B. spool_up · C. heater_down · D. fan_up

- **Physics (REAL, O):** Growing wound radius $R$ raises pull speed $\omega R$ (`O`: `SYNTHESIS.md:68,96`), thinning fiber via $d=D_p\sqrt{v_f/(\omega R)}$; `spool_down` restores diameter (0.325→0.336 mm).
- **Against:** A 7.1% drop in 5 min implies ~16% radius growth, steeper than `SYNTHESIS.md` A4 (2.8–8%).

### N4 (fiber break): **amend**
Use one thermistor per P11 rule (`O`: `extruder.py:101`):

> Every diameter reading has been 0 for 30 seconds. The spool reads 31.0 rpm but no fiber is arriving on it, and melt is piling up below the nozzle. Thermistor 95 C at a 95 C setpoint. Feed 0.12 rpm, fan 30%.
> A. spool_up · **B. stop** ✓ · C. feed_up · D. heater_up

- **Physics (REAL+SIM, O):** Zero diameter with no fiber winding and melt piling below the nozzle proves a break (`O`: `fault_sim.py:251`), not camera dropout; `stop` halts polymer buildup.
- **Against:** Omitting `hold_call` makes `stop` easy by elimination and bypasses the reheat vs hot re-thread trade-off (Hung #5).

### N5 (half-second camera jump): **amend**
Add setpoint/target and replace `B. feed_down` with `B. fan_up` to close the dual-thinning symmetry shortcut:

> At steady settings (feed 0.12 rpm, spool 31.0 rpm, thermistor 95.0 C at a 95 C setpoint, fan 30%, target 0.35 mm), camera diameter jumped from 0.35 to 0.43 mm between two consecutive half-second rows and stayed at 0.43 mm. No setting or stick changed, and fiber winds smoothly.
> A. spool_up · B. fan_up · **C. hold_call** ✓ · D. heater_down

- **Physics (SIM+REAL, O, A):** Transport (~6 s) plus melt lag (~20 s, `O`: `fault_sim.py:47,56`) and neck smoothing (`A`) forbid a 0.5 s step-and-hold while winding smoothly, proving a camera shift (`O`: `fiber_camera.py:83,157`) where `hold_call` protects good fiber.
- **Against:** Without a micrometer check, small models lacking the ~26 s lag prior may pick `spool_up` on a sustained +23% reading.
