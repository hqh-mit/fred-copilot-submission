<img src="assets/icon.svg" width="64" height="64" alt="">

# FrED Copilot

A tiered edge copilot for a fleet of four FrED fiber extruders. This is the 2.sFrED final project (MIT, Fall 2026), and the deliverables are due December 9, 2026.

Each FrED runs a stack of decision layers. Each layer is more capable and slower than the one below it:

| Tier | What runs | When |
|---|---|---|
| 0 | Stock PID loops | Always |
| 1 | Statistical fault detector, on each Pi | During a run |
| 2 | Small tool-calling model, on each Pi. It picks one bounded action, or escalates. | During a run |
| 3 | One 8B-class model sharded across the four Pi 4s over gigabit Ethernet (distributed-llama) | Between runs |
| Voice | Push-to-talk. Read commands act at once. Changes need a read-back and a "yes". | On request |

**Metric:** out-of-tolerance fiber length per injected fault, comparing stock FrED against each added tier.

## What's in this repo
| Folder | What it is |
|---|---|
| [fred-device/](fred-device/UPSTREAM.md) | The stock FrED app (mit-fredfactory, commit 94f8520) plus our patches |
| [sim/](sim/README.md) | Fault simulator: labelled FrED logs with injected faults, for testing detectors and policies |
| [scripts/](scripts/) | Pi setup: add or rename logins, coloured prompt, hub first boot (`client_pi_setup.sh`, from before the hub was renamed host-pi) |
| [docs/](docs/README.md) | Proposal, BOM, course brief and manual, wiring guide, decisions, FMEA, design memos, to-do list |

How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md).

Created in [T3 Code](https://t3.codes).
