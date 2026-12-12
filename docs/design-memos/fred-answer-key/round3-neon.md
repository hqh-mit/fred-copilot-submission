# Round 3 Votes — Neon Seat (4 Dec 2026)

Reviewed `LEDGER.md` ("Ledger after round 2"), `round2-fable.md`, `sim/fault_sim.py:170-215`, and `fred-device/extruder.py:183-216`. Tags: `SIM` (`fault_sim.py`), `REAL` (`fred-device/`, melt-spinning physics), `O` (observed in file), `A` (assumption).

## N1b — Fable's amendment (1-thermistor overheat): **accept**

- **Physics (SIM+REAL, O, A):** Under stock PID gains (`kp=1`, `ki=0.001`, `kd=0.05`, `O`: `fault_sim.py:200-210`), a 33 C error (95→62 C) immediately adds ~33% duty atop ~13% baseline to ~46%, fixing my round-1 error (where a 1 C error only adds ~1% duty). Sustaining ≥46% duty for 3 min in a 23 C room drives block temperature well past 135 C toward >200 C equilibrium (`O`: `fault_sim.py:31-33,203`), explaining the low-viscosity runny melt and draw-resonance swings (`A`, `O`: `fault_sim.py:215`); with no stock over-temp cutoff (`O`: `extruder.py:183-216`) and `heater_down` (95→90 C) still leaving ~41% duty, only `stop` is safe.
- **Against:** Under SIM gains, integral windup over 3 min at +33 C error lifts duty from ~46% toward ~52% rather than holding flat, and actual GUI gains on real FrED are unverified (`O`: `extruder.py:189-191`, Hung #7); without the visual runny-melt cue, 62 C at 46% duty also mimics a failing heater.

## P12 — One thermistor everywhere else: **amend**

Exact replacement wording:

> In every question and example except 031–035, replace every two-thermistor phrase—including "Thermistors [read] X and Y C", "thermistors [read] X and Y C", "both thermistors read X C", and "otherwise both read X C" (in 049)—with the matching singular form using the first value ("Thermistor [reads] X C", "thermistor [reads] X C", "otherwise it reads X C"), verified so zero plural thermistor references remain outside 031–035, with no other text or key change. 031–035 wait for Hung's P10 answer.

- **Physics (REAL+SIM, O):** Real FrED reads one thermistor on ADC channel 0 (`O`: `extruder.py:101`) with a second sensor parked (`O`: `SYNTHESIS.md:35`), and outside 031–035 both simulated readings already agree, so collapsing to one reading preserves every thermal balance and key while matching real hardware across all shots and items (catching approved phrasing in `019`, `020`, `037`, `049`, and `shot-001` that a two-pattern script would miss).
- **Against:** If Hung picks P10 Option A and keeps `031–035` with two thermistors while every other item and worked example has one, the mere presence of two thermistors becomes a surface cue leaking the `thermistor_bias` fault class (`O`: `BRIEF.md:52`), and single-sensor wording removes independent confirmation that 95 C is true in non-heater questions omitting duty.
