<!-- Text extracted from FrED_Copilot_Proposal_v2.docx; the .docx is the source of truth. -->

Tiered Edge Copilot for a Four-FrED Fleet

2.sFrED Final Project Proposal  |  November 9, 2026

| Item | Detail |
|---|---|
| Group Members | Hung, Isaac, Baran, Christian |
| Categories | 3.4 multi-FrED (primary), 3.3 data-FrED and 3.1 mod-FrED |

## 1. Project summary

We will add a stack of decision layers to each FrED in a four-machine fleet. The layers increase in capability and in response time: the stock PID loop, a statistical fault detector, and a small tool-calling language model that picks one bounded action from a fixed list. A fault moves up the stack only when a lower layer cannot resolve it.

Between extrusion runs, the four Raspberry Pis jointly run one larger language model that no single Pi can hold in memory. It reads the logs from all four machines and sets parameters for the next run. Each machine also gets a status light and a small set of added sensors, and an optional voice interface gives hands-free status and bounded setting changes.

## 2. The number we will move

Primary metric: length of fiber outside the diameter tolerance band after an injected fault, per fault. Diameter comes from the FrED USB camera. Length comes from spool speed and time. The tolerance band is set from baseline runs on the stock machine before any change is made.

Secondary measures: runs needed to return to tolerance, decision time and share of faults resolved at each tier, and (if voice is built) the share of spoken commands recognized correctly.

## 3. Decision tiers

| Tier | What runs | When | Job |
|---|---|---|---|
| 0 | Stock PID loops | Continuous | Hold heater, feed and spool setpoints. Unchanged and always active. |
| 1 | Statistical fault detector on each Pi | During a run | Flag a fault from the logged signals, and separate a process fault from a sensor fault. |
| 2 | Small tool-calling model on each Pi | During a run | Map the flagged fault to one action from a fixed, bounded list, or escalate when its confidence is low. |
| 3 | One 8B-class model shared across the four Pis over gigabit Ethernet (distributed-llama) | Between runs | Read the fleet logs, decide whether a fault belongs to one machine or to all four, and set parameters for the next run. |
| Voice | Speech input and output on one Pi (optional) | On request | Answer status questions at once. Apply a setting change only after a spoken read-back and a “yes”. |

Tier 3 runs only while sensing is paused between runs, so it never competes with the camera and control loop. A laptop or phone is the screen and does no inference.

## 4. Added hardware

- Status light on every FrED: one LED stick in which each machine state lights a different position and color (in tolerance, fault flagged, tier 2 acting, tier 3 running, stopped).

- Printed parts: an operator module on the tower holding the light, a push-to-talk button and a stop button; a fan blocker clip and a preform splice jig that make the injected faults repeatable.

- Added sensing on every FrED: a second heater thermistor, an ambient thermistor, an accelerometer, and a current sensor on the fan and spool motor. Heater duty and control errors are logged too.

- Experimental, one machine: a capacitive fiber gauge. The fiber passes between two plates and a capacitance board reads the amount of material in the gap. It is bench-tested on fiber of known diameter first.

## 5. The four required elements

| Element | In this project |
|---|---|
| Sensing | Camera diameter, heater temperature and motor commands from the stock machine, plus the added thermistors, accelerometer and current sensor. |
| Data pipeline | One row per sample in CSV, with run ID, machine ID, fault ID, feedstock ID, active tiers, every action taken and its source tier, and inference start and end times. |
| Decision or control | Tiers 1 to 3 consume the logged data and produce a bounded parameter change or a written diagnosis for the operator. |
| System-level metric | Out-of-tolerance fiber length per fault, compared across tier configurations with repeated runs. |

## 6. Experiment design

- Injected faults: a fan blocked with the printed clip (hidden from the software), a heater setpoint offset, and a feedstock switch made with the splice jig from two different glue sticks.

- Conditions: tier 0 only (the before case), then tiers 0–1, 0–2 and 0–3. Each added tier is compared against the one below it.

- Repeats: at least five runs per fault and condition, in randomized order, first on one machine and then on the others. We report the mean, the spread and a confidence interval.

- Fleet test: one FrED drifting while three hold, against all four drifting together. Only a layer that sees all four logs can tell these apart.

## 7. Checks before we commit

- Confirm that each injected fault moves diameter by more than run-to-run noise. If one does not, we replace it.

- Benchmark the shared model on four Raspberry Pi 4 boards. Published results exist for similar clusters, but not for this exact setup. If the 8B model does not fit or is too slow, we use a 3B model.

- Confirm that the FrED software runs without its desktop interface. If it does not, we keep the interface and use the smaller model.

- With fewer than four members, the shared model runs as a smaller model on two Pis.

## 8. Safety

- The heater control loop stays active at all times, including while the language model is running.

- No language model sits in the real-time control loop. Models can only choose from a fixed list of actions, each with a hard minimum, maximum and step limit.

- Spoken stop commands act at once. Every other spoken change needs a read-back and a confirmation.

## 9. Schedule and budget

| Dates | Work |
|---|---|
| Nov 10–15 | Fault fixtures, fault injection and logging on one FrED. Baseline runs. Cluster benchmark. |
| Nov 16–22 | Added sensors, then tiers 1 and 2, on one FrED. First before-and-after comparison. |
| Nov 23–29 | Copy to the remaining FrEDs. Fleet logging. Status light. |
| Nov 30–Dec 4 | Tier 3 between runs. Fleet test. Voice and the capacitive gauge, only if the comparison above is complete. |
| Dec 5–9 | Analysis, four-page summary, data package and build guide. Submit Dec 9. |

Budget: $205.20 at listed prices, before shipping and tax. The appendix lists each item with a link to its listing.

## Appendix. Budget with sources

Prices are as listed by each supplier on November 9, 2026, for the quantities shown. Shipping and tax are not included. Each item name links to the listing.

| Item | Supplier | Qty | Unit price | Line total |
|---|---|---|---|---|
| TP-Link TL-SG105 5-port gigabit switch | Newegg | 1 | $14.99 | $14.99 |
| Cat6 Ethernet patch cable, 1 ft | Monoprice | 4 | $1.69 | $6.76 |
| 32 GB microSDHC cards, 2-pack | Micro Center | 2 | $19.99 | $39.98 |
| Gorilla mini hot glue sticks, 30 count | Walmart | 1 | $4.57 | $4.57 |
| Mini glitter glue sticks, variety 12-pack | Surebonder | 1 | $4.49 | $4.49 |
| NeoPixel Stick, 8 RGB LEDs | Adafruit | 4 | $5.95 | $23.80 |
| Tactile buttons, 12 mm, 10-pack | Adafruit | 1 | $2.50 | $2.50 |
| Mini External USB Stereo Speaker | Adafruit | 1 | $12.50 | $12.50 |
| LIS3DH accelerometer breakout | Adafruit | 4 | $4.95 | $19.80 |
| INA219 current sensor breakout | Adafruit | 4 | $9.95 | $39.80 |
| EVAL-CN0552-PMDZ capacitance board (AD7746) | Mouser | 1 | $36.01 | $36.01 |
| Total |  |  |  | $205.20 |

## Notes on the budget

- Already available at no cost: thermistors, resistors, microphones, and the four Raspberry Pis from the group’s FrED kits.

- Cost per machine: $20.85 for the parts each FrED carries (LED stick, accelerometer, current sensor). The switch, speaker and capacitance board are shared or one-off.

- Ethernet cables: the price is for the 1 ft length at the 2–9 quantity rate. Longer lengths on the same page cost more. We will pick the length after laying out the four machines.

- Glue sticks: both listings are mini size (0.27 in diameter). We will confirm the FrED preform diameter before ordering.

- SD cards: optional. They let the stock FrED image stay untouched while the cluster setup runs from separate cards. Without them the total is $165.22.

- Switch: the price shown is a sale price. The regular price on the same page is $17.99.

- Capacitance board: Mouser showed six in stock when checked.

