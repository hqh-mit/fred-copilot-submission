# Can the fiber fans cool the Pi instead?

Proposed experiment, 4 Dec 2026. Nothing here has been run on a machine yet. The numbers in "What the math says"
are a hand calculation ([sim/fiber_cooling.py](../../sim/fiber_cooling.py)), not a measurement.

## The question

Each FrED has a cooling module with two 5015 blower fans (50 × 15 mm, 12 V) aimed at the fiber
(course slides, "Fiber Cooling Sub-Assembly"). Our Pis have no heatsinks and hit the 80–85 °C throttle limit while
running the language model. Two questions:

1. **Pi:** do those blowers, aimed at the Pi, stop the throttling, and how many tokens/s does that buy back?
2. **Fiber:** does the fiber need the fans at all? If it freezes well before the first pulley in still air, and the
   diameter stays as steady without the fans, the fans are free for the Pi.

## What the math says (glue stick, 0.35 mm fiber, 31 rpm spool, 95 °C nozzle, pulley at 185 mm)

Run `python3 sim/fiber_cooling.py` for the full table. "Freeze" is where the glue stops deforming under a load.
For EVA glue that lies somewhere between 51 °C and 83 °C, so the table uses three values.

| Air across the fiber | Freeze at 51 °C | Freeze at 66 °C | Freeze at 83 °C |
|---|---|---|---|
| Still air (fans off) | 67 mm (149 mm with latent heat) | 36 mm | 12 mm |
| 0.5 m/s | 30 mm | 16 mm | 6 mm |
| 2 m/s | 17 mm | 9 mm | 3 mm |

- **In this model, the fiber freezes before the 185 mm pulley even with the fans off,** including the worst case
  (51 °C, with every joule of the heat of fusion counted). The fans move the freeze point up but don't decide whether
  it freezes in time.
- **Radius sets the freeze *time*, throughput sets the freeze *distance*.** At the same plastic flow, a thicker fiber
  takes much longer to cool but also moves more slowly, and the two almost cancel. Freeze distance ≈
  ρ·c·Q·ln(ΔT₀/ΔT_f) / (π·Nu·k_air). Q is plastic volume per second, Nu is the air-cooling number.
- **The inside of the fiber is not the bottleneck.** Biot number (inside resistance ÷ outside resistance) is 0.03
  in still air and 0.13 at 2 m/s. The air film outside limits cooling, so blowing air is the right knob, and adding
  fans gives smaller and smaller returns.
- **What the math can't answer:** whether the fans keep the diameter steady. Soft fiber under pull can start to
  oscillate in diameter ("draw resonance"), and cooling damps it. Only the fiber test below can show that.

### Inputs and where they come from

| Input | Value | Source |
|---|---|---|
| Glue density, heat capacity, conductivity | 950 kg/m³, 2.3 kJ/kg·K, 0.35 W/m·K | Generic EVA (NETZSCH polymer database). A tackified stick likely conducts less, which lowers Biot further. |
| Heat of fusion | 75 J/g, peaks near 51 °C and 87 °C | Generic EVA (NETZSCH) |
| Freeze temperature | 51–83 °C | GUESS between EVA melting peaks and one stick's softening point (83 °C). Use the datasheet of our sticks if it exists. |
| Nozzle temperature | 95 °C | Our heater logs |
| Fiber 0.35 mm at 24.7 mm/s | spool 31 rpm, 15.2 mm across | Our recipe and stock `fred-device` |
| Nozzle to first pulley | 185 mm | Measured by the team |
| Air speed at the fiber | 0–4 m/s | GUESS. Not measured. The simulator assumes 1.5 m/s at 100%. |
| Air temperature | 23 °C | GUESS. The air just under the heater block is warmer, which lengthens every number. |

## Power: is the 12 V, 10 A (120 W) supply enough?

Estimate per FrED, worst case at the same moment. Wattages marked GUESS are typical parts, not ours.

| Load | Worst case | Source |
|---|---|---|
| Heater cartridge | ~40 W (only during warm-up; ~13% duty when holding 95 °C) | GUESS: typical 12 V cartridge. Measure its resistance with the power off: watts = 144 ÷ ohms. |
| Stepper (DRV8825) | ≤ 10 W | GUESS |
| Spool DC motor | ≤ 3 W | GUESS |
| 2 × 5015 blowers at 100% | ~2–4 W | GUESS: 0.08–0.15 A each at 12 V; read the fan label |
| Pi 4 at full LLM load + camera, through the 12 V → 5 V converter | ~9 W | Pi ~6–7 W under load (our Pi 4 note of 4 Dec, not yet in the repo) |
| **Total** | **~65 W; ~70 W with 4 blowers** | About half the brick |

The brick has headroom. The parts more likely to limit are:
- **The PCB's 12 V → 5 V step-down,** if it powers the Pi. A Pi 4 wants 5.1 V at up to 3 A. Its rating isn't in the
  manual. Read the part number on the board.
- **The PCB's fan driver.** It was sized for two blowers. Four in parallel would roughly double its current. Read the
  part number before splitting the wires.
- **What we already know:** across ~19,600 Pi health samples logged during full-load LLM runs (3–4 Dec), the Pi never
  reported under-voltage. It reported temperature throttling throughout. We don't know whether those Pis were powered
  from the FrED board or a USB-C supply, and the heater was off, so this doesn't yet cover "everything at max".

## Four fans: two catches

- **One fan port.** The PCB has one "fan" terminal on GPIO13. Two more blowers can share it (both wires into the same
  screw terminal, or a splitter). There is no second fan port.
- **Fans on GPIO13 only run while the FrED app runs.** The LLM runs without the app, so Pi fans wired there would sit
  still. Pi fans need their own switch. The only free control pin on the PCB's 16-pin header is GPIO15
  (GPIO14 is ruled out). Drive 12 V fans through a small MOSFET, or use 5 V fans on that header's 5 V pin.

## Test 1: Pi, fans off vs on (no heater, no motors)

Safety: the blowers run from the FrED board and the 12 V supply. Someone stays at the machine, and the FrED app stays
closed, so the heater, stepper and spool stay off. Power the blowers by a direct 12 V lead or the separate switch
above, not through the app.

1. Same LLM job on the same Pi, 20 min fans off, 20 min both blowers aimed at the Pi's chip, then off again
   (off–on–off catches room drift).
2. Log every 5 s with the existing logger (`/mnt/models/fred-llm/q9b/fred-llm-monitor.sh`): chip temperature,
   `get_throttled`, ARM clock, tokens/s.
3. Report: % of time throttled, average clock, tokens/s, steady temperature. Heat resistance = (chip − room) ÷ watts.
   Our Pi 4s are at about 9.5 °C/W now and need about 8.8 °C/W to stay below 80 °C.

## Test 2: fiber, fans 0% vs 50%

Safety: heater and motors run, so someone is at the machine for the whole run. The 12 V switch is the e-stop.

1. One recipe (95 °C, 0.12 rpm feed, 31 rpm spool), warm and settled.
2. Alternate fans 50% → 0% → 50% → 0%, 5 min each. Mark each change in the log.
3. Report per block: mean diameter, spread (standard deviation and the 5–95% range), camera dropout share. Note
   whether the fiber flattens or sticks on the pulleys, and where it looks frozen (touch test with a tool, not a
   finger, at 50 mm steps).
4. **Decision:** if the 0% blocks' spread is within about 20% of the 50% blocks' (pick the number before the run),
   and the fiber is firm at the pulley, the fans can go to the Pi.

## Open items before running

- Read the glue stick datasheet (brand, softening point) if we have one.
- Read the part numbers of the 5 V step-down and the fan driver on the PCB, and the fan label (amps).
- Find out how each Pi is powered: FrED board header or its own USB-C supply.
- A cheap anemometer would replace the air-speed guess. Not in the BOM.
