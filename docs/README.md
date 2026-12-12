# Project documents

**Changes since the proposal are recorded in [DECISIONS.md](DECISIONS.md).** For example, the capacitive gauge is dropped.

**To wire and bring up a FrED, follow [WIRING.md](WIRING.md).**

The original files (.docx, .xlsx, .pdf) are the source of truth. The .md and .txt files beside them are text extracts, so they can be searched and read without Word.

## proposal/: what we submitted and what we are buying
| File | What it is |
|---|---|
| [FrED_Copilot_Proposal_v2.docx](proposal/FrED_Copilot_Proposal_v2.docx) · [.pdf](proposal/FrED_Copilot_Proposal_v2.pdf) · [.md](proposal/FrED_Copilot_Proposal_v2.md) | The submitted proposal (Nov 9, 2026), "Tiered Edge Copilot for a Four-FrED Fleet". Group: Hung, Isaac, Baran, Christian. Categories 3.4 (primary), 3.3 and 3.1. |
| [FrED_Copilot_BOM.xlsx](proposal/FrED_Copilot_BOM.xlsx) · [.md](proposal/FrED_Copilot_BOM.md) | Purchasing BOM (Nov 18), Amazon and Digi-Key. Total $213.50. Adds a Pi touchscreen. Amazon rows are estimates to confirm. |

## course/: the brief and the reference material
Not in this public copy. The course brief, the Sensors and Instrumentation lecture and the FrED user manual belong to the course, so they were left out. Get them from the course site.

## context/: background Q&A
| File | What it is |
|---|---|
| [gemini_pi_cluster_qa.md](context/gemini_pi_cluster_qa.md) | Gemini Q&A on Pi 4 clustering (model sizes, Wi-Fi vs. wired, 8-Pi switches). Its numbers are unverified. |
| [pi4_vs_pi5.md](context/pi4_vs_pi5.md) | Note for the course staff: buy Pi 5 (4 GB) for future kits. Pi 4 vs Pi 5 against our measured LLM bottlenecks, with prices. |

The design itself is summarised in the [README](../README.md), the [proposal](proposal/FrED_Copilot_Proposal_v2.md) and [DECISIONS.md](DECISIONS.md).

## Not copied here
- Drive folder "2.FrED Hack", which holds the live copies of the proposal and the BOM.
- `~/projects/2.sFRED/2sfred_computervision/`, the FrED camera fiber-diameter code from the CV lab. It is the starting point for the diameter signal.
