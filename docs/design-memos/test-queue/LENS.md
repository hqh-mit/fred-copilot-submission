# User lens: Pi test queue and the Tests tab

Big form. Lead: Claude (TEST MANAGER thread), 4 Dec 2026. Spec: [SPEC.md](SPEC.md). Mockup: [mockup.html](mockup.html).

## Top block
- **Real case:** 4 Dec 2026 13:50 and 14:17. Hung asked "what tests are running on the pi rn" and then "what tests now?". Each answer took ssh to five Pis, systemd units and three logs. The second check found the copilot end-to-end test and the Swift 27B test both on the four LLM Pis. [O: this thread's commands; Q 4 Dec 2026]
- **Why not already (best-supported):** there is no shared list of Pi jobs, because each model session writes its own "wait until the Pis are free" check and none records what ran or for how long. [O: 13 scripts under /mnt/models/fred-llm with their own wait loops]
- **How often + source:** about 30 Pi-related jobs started from jarvis on 4 Dec 2026 (O: `journalctl --user`, fred-* units). Hung asked about it 2 times in 30 minutes that day (O: this thread).
- **Played through the mockup:** Hung opens Tests. The strip says the four LLM Pis are held by "Swift 27B per-Pi slices", 15 min in. Waiting shows "Copilot end-to-end" first, waiting for it. Finished shows the earlier slice run was stopped after 35 min. No ssh, no model needed.
- **Prediction + log:** in the 2 weeks after deploy, no two queued Pi tests overlap, and at least 4 of 5 "what's running" questions are answered from the tab (or by `fred-queue list`) without an ssh check; log exists today: no (the queue's job table and the hub audit will be the log).

## 1. Objective card
- **Job:** When I wonder what the Pis are doing, I want to see what's running, what's waiting and what finished, with times, so I can plan the next test and spot clashes. [Q 4 Dec 2026: "the fleet dashboard should have a log of tests that are running, that have been queued up, and that have finished running, and how long it took"]
- **Person and scenario:** Hung, at jarvis or a laptop, steering several model sessions that run Pi tests. [O: 9 live sessions, 4 Dec 2026]
- **Surface it joins:** the fleet team site, a new "Tests" tab beside Fleet, Control, FrED, Team. Screenshot: practice hub, `scratchpad/surface-fleet.png` (4 Dec 2026). Look: dark instrument panel, corner-bracket panels, mono labels, colour only for state (DESIGN.md).
- **Done looks like:** "what's on the Pis" answered from the tab in under 10 s, and no two queued tests on the same Pi at once.
- **Non-goals:** starting tests from the page; timed scheduling; converting the 13 old scripts; hardware.
- **Worst outcome to avoid:** "Free" while something uses the Pis.

## 2. Evidence inventory
| Source (file, log, command, chat) | Date range | What it can show | What it can't show (what it never records) |
|---|---|---|---|
| jarvis `journalctl --user`, fred-* units | 3–4 Dec 2026 | job start/stop times | which Pis; laptop jobs |
| Wait loops in `/mnt/models/fred-llm/**/*.sh` | 3–4 Dec 2026 | 13 scripts, 3 "free" rules | whether a clash got through |
| `ps`, `ss` on the 5 Pis | 4 Dec 2026 | what ran at that moment | anything between checks |
| This thread | 4 Dec 2026 | Hung's questions | other ways he checked |

- **Missing evidence:** how often clashes happened before today; laptop-launched tests by teammates.
- **Gate 1:** pass.

## 3. Case timelines (3 to 5 real past cases, dated)
1. **4 Dec 2026 13:50** · Hung asks what's running · ssh on 5 Pis, then journal and scripts on jarvis · 1 running, 2 waiting. [O]
2. **4 Dec 2026 14:10–14:17** · the 27B job saw the 9B model idle and took the four Pis; the copilot test began run `d` on the same model at about 14:08 with no check · the lead found it by hand · Hung asked to tell that session to hold off. [O: ps, ss, slice log]
3. **4 Dec 2026 03:38–13:39** · four "queue" units by different sessions; one script warns that waiting for another "would deadlock". [O: journal, pi_slices.sh]

## 4. Why it isn't happening already
- **No shared list.** For: 13 private wait loops, no durations kept [O]. Against: none found.
- **`machine queue` covers it.** Against: it shares jarvis's processors only [O: `machine --help`].
- **Too few tests to matter.** Against: about 30 in one day [O].
- **Best-supported reason:** no shared list, because every session invents its own.
- **What the design does about it:** one list on the hub, one command for every session, and a tab that also flags CPU load no queued test explains.

## 10. What it removes
- **On screen before -> after:** shell commands to answer "what's running": 10 -> 0; screens: 0 -> 1 tab with 4 kinds of button.
- **Steps before -> after:** drops the ssh sweep and per-script wait loops.
- **Added:** Pause (the rule asks for a pause switch); Stop and Cancel (Hung asked today for a test to hold off); First (Hung sets order); the timeline (durations and idle gaps at a glance).

## 12. Source of truth
| On screen | Where its value comes from | Known or guessed | How a guess is labelled |
|---|---|---|---|
| Who holds a Pi | queue job table, status running | known, if tests use the queue | "Busy, not queued" when load says otherwise |
| Busy, not queued | fleet agent `load1` ≥ 2.0, no running job | guess about the cause | says "load X", never names a test |
| Elapsed, Took | hub clock: grant time to the runner's final report | known | Lost jobs show "≥ N min" |
| Heard | last heartbeat | known | "Lost" after 3 min |
| Earlier | last 3 runs with the same name | known | "first run" if none |
| Result word | runner's exit code, Stop, or missed heartbeats | known | Lost says the runner stopped reporting, not that the test failed |

## 14. Adversarial pass
- **The three likeliest ways this person stops using it:**
  1. Sessions keep launching tests without `fred-queue`, so the tab shows "Free" and Hung stops trusting it. Signal: "Busy, not queued" seen while no job runs, counted in the hub log.
  2. A runner dies and its job hangs as Running. Signal: jobs ending Lost; Heard over 60 s on a running job.
  3. Hung asks a model instead of opening the tab. Signal: such questions in threads (the hub logs no page views).
- **Fresh-model review:** not done yet (waiting).

## 15. Measurement plan (written before building)
- **Baseline window and numbers:** 4 Dec 2026: 2 questions in 30 min, about 10 commands each; 1 clash.
- **Use events logged:** join, start, finish, stop, cancel, lost (queue job table).
- **Ease question** (sampled after a task): asked once at the check date.
- **Use rate:** queued Pi tests per week (job table); "Busy, not queued" minutes.
- **Attention:** 0 interruptions: the tab never notifies.
- **Prediction, with keep-or-kill threshold:** over 2 weeks, ≥ 80% of Pi test time is queued, 0 queued overlaps. Below 50%: fix the rule, not the tab.
- **Check date:** 18 Dec 2026 (after the project ends; may never be checked).

## 17. Build check (before calling anything built "done")
- **Every button:** 4 Dec 2026, a browser script on the practice hub pressed First, Pause, Resume, Cancel (both presses), Stop test, Keep running and Stop it; each changed the hub's queue as expected, no page errors. `click_check.py` was not used.
- **Journey:** the 4 Dec 2026 case played on the practice hub: one test holds the LLM Pis, two wait; the tab answers "what's running" at a glance. The Stop state survived a reload.
- **Awkward states:** hub without a queue shows "This hub has no test queue yet."; a lost job with a restore command shows "Not restored". Stale heartbeat and "Busy, not queued" were not seen in a browser (covered in code and unit tests only).
- **Fits its surface:** screenshot beside the Fleet tab: same panels, labels and colours. No overflow at 1280 or 400 px.
- **Counts honest:** elapsed, waited, took and result words checked against the queue's rows in the practice hub.
