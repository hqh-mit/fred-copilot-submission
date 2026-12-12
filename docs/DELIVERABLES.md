# Class deliverables: where we stand

Checked 8 Dec 2026. Due dates are from the newer brief and the course emails.

## What changed from the brief

The newer brief is [2.sFrED_Project_Description_v2.docx](dfm2-class/files/2.sFrED_Project_Description_v2.docx) (not committed).
- The 4-page summary and the separate data package are no longer listed. Data is still scored (rubric, and required element b).
- A video of at most 20 minutes explaining each subsection, plus the AI-use disclosure, goes on Canvas before 10 Dec.
- A course email (7 Dec) says the presentation (10 minutes with Q&A, at most) is uploaded before the 3 PM class on 9 Dec, and
  that the video assignment opens after the showcase. Check its due time when it opens.
- Showcase and live demo: 9 Dec, 7–9 PM, Room 7-404. If the demo cannot run live, show a recording and say why.

Checked in the course copy downloaded 8 Dec, course email and the team Drive. Live Canvas was not opened.

## Deliverables

| Item | Due | Have | Missing | Needs a person |
|---|---|---|---|---|
| Presentation | before 3 PM, 9 Dec | Outline in [SELF_IMPROVING_FREDGE.md](SELF_IMPROVING_FREDGE.md) (6 Dec, partly out of date) | No slides found in the repo or Drive | A presenter |
| Live demo and showcase | 7–9 PM, 9 Dec | Hub, touchscreen, voice, FrED controls deployed | Rehearsed script; recorded backup | Someone at the FrEDs |
| Video, 20 minutes at most | before 10 Dec | Same outline | Script and footage | Footage of the machines |
| AI-use disclosure | with the video | One line in the outline | The text | Each teammate's AI use |

## Rubric

| Item (points) | Have | Missing |
|---|---|---|
| Rationale (20) | [DECISIONS.md](DECISIONS.md), [proposal](proposal/FrED_Copilot_Proposal_v2.md), [FMEA](fmea/README.md) (154 failure modes) | One short story from problem to design |
| Experimental evidence (25) | [Model benchmark](experiments/fred-llm-benchmark.md) (jarvis, questions from the simulator); Pi speed measurements; a few real-FrED findings in the learning log | **A before-and-after on a physical FrED.** The proposal's metric (fiber out of tolerance after a fault) was not measured |
| Manufacturability (15) | [BOM](proposal/FrED_Copilot_BOM.xlsx), [WIRING.md](WIRING.md), [fleet/README.md](../fleet/README.md), deploy scripts | Updated BOM and cost per FrED, rebuild steps, safety limits on one page. `handout/` is empty |
| Data (20) | About 50 recordings from 7–8 Dec on host-pi (`/var/lib/fred-hub/runs/`, 2 readings a second) | A copy with a description of each column and run, and a script that redraws the plots |
| Originality (10) | 27B model pooled across four Pi 4s; voice control; approve-then-learn loop (built, has no learned rules yet) | Showing the loop work once |
| Communication (10) | Dashboard screens | Slides and video |

## What the real recordings show

- Camera diameter readings are almost all from isaac-pi (8 Dec): median about 0.13 mm against a 0.35 mm target. Not yet
  confirmed to be fiber.
- The spool encoder reads 0 rpm in every recording on every FrED, so spool speed and fiber length cannot be measured.
- hung-pi has single temperature readings up to 237 °C. Not checked; it has a known noisy sensor.
- baran-pi and yoon-pi recordings hold no diameter readings.

## The before-and-after test (proposed by the main thread, not run)

Desk fan on isaac-pi's nozzle: 3 normal runs; 1 run with the draft (nothing flags it); the 27B writes a rule from those
runs and a person approves it; then 3 new draft and 3 new normal runs, mixed. Result: drafts caught, time to catch, false
alarms. It measures fault detection, not fiber quality, and must be reported that way. If the model writes no usable rule,
report that.

## Order of work

1. Decide who presents, who runs the demo and who stands at the FrEDs.
2. Run the test above while someone is at isaac-pi.
3. Slides, with a space left for the test result.
4. Data folder with column descriptions and plot script.
5. Video script, manufacturability page, AI-use disclosure.
