# Handoff: how to finish without Hung

Written 8 Dec 2026 for Isaac, Baran and Christian. Read this first, then [AGENTS.md](../AGENTS.md) and [CONTRIBUTING.md](../CONTRIBUTING.md). Items marked "not checked" were not verified when this was written.

**Deadlines:** Canvas deliverables (4-page summary, data, AI-use disclosure) are due before **9 Dec**. Showcase and live demo: **9 Dec, 7–9 PM, Room 7-404**. The project's final date is 9 Dec 2026.

## 1. What is where

| Material | Where it lives | Who can get it |
|---|---|---|
| Code, docs, tests, learning-log notes | GitHub, `hqh-mit/fred-copilot`. Rules: [CONTRIBUTING.md](../CONTRIBUTING.md) | The team, via clone and pull requests |
| Open work | Pull requests on GitHub. Start with the snapshot draft PR named "WIP snapshot" | The team |
| Decisions since the proposal | [docs/DECISIONS.md](DECISIONS.md) | The team |
| Wiring and bring-up | [docs/WIRING.md](WIRING.md) | The team |
| Fleet hub and agent | [fleet/README.md](../fleet/README.md) (includes "Where things live on the Pis") | The team |
| Fault simulator | [sim/README.md](../sim/README.md) | The team |
| Model files (about 161 GB) | `/mnt/models/fred-llm` on jarvis (Hung's machine). **Not in git.** | Only if jarvis is reachable. See section 3. |
| Hung's private notes (Claude memory) | On jarvis only. The rules teammates need are copied into section 4 below. | No one else |
| Shared knowledge base of past problems | `hqh-mit/jarvis` on GitHub, folder `knowledge/` | Only if the repo is shared with you (not checked) |
| Live hub database and logs | host-pi (the hub, touchscreen) | Through host-pi only. Whether it is backed up: **not checked.** |
| Passwords and keys | Not in the repo, ever. Held by Hung. | Ask Hung. Put them in a shared password manager, not in chat. |

## 2. Where the open work stands

Check the live list on GitHub: `gh pr list --state open`. Each pull request has a link to its branch and its test result. A **draft** PR is not ready: its body says what fails or what is missing.

If a branch you need is not on GitHub, it is not yet safe. Ask in the team thread before you start.

## 3. Things that can break if Hung is not around

- **Disk is nearly full.** On 8 Dec the root disk had 15 GB free of 233 GB, and `/mnt/models` had 2.1 GB free of 469 GB. Hung's storage note says to keep 30 GB free on `/mnt/models`. Do not download new model files until space is freed, and free space only with Hung's OK.
- **Model files exist in one place only** (`/mnt/models/fred-llm`). Backup was not checked. Do not delete anything there. Record the source of each model (repository name and version) before moving it.
- **Pi changes need the owner's OK.** Each Pi belongs to one person (see AGENTS.md). Hung's notes from 3 Dec say the owners agreed to all Pi work, but AGENTS.md says to ask the owner first. Until Hung confirms which applies, ask the Pi's owner before any change.
- **Hardware is never started unless someone is at the machine.** This is the hard rule in AGENTS.md. Heater and motors start only from host-pi, with a person present.

## 4. Rules from Hung's private notes

These were agreed in Hung's own notes. They are copied here so the team does not depend on those notes. Hung should confirm each one (see the open-decisions list in section 5).

- **No buttons on the FrEDs.** Everything is started and stopped from host-pi. Stop is one press from anywhere. (Hung, 7 Dec)
- **The 9B model is out of the choices for now.** The 4B model is only for looking up information. The 27B model is used for unknown faults. (Hung, 7 Dec)
- **Do not switch models by hand.** Use the hub switch. (Hung's notes)
- **Every test that loads the Pis goes through the test queue** (`fred-queue`), so tests do not fight each other. See [fleet/README.md](../fleet/README.md#test-queue).
- **Voice tests happen only with Hung present.** Remind Hung and wait for him before testing the low or faster voice on host-pi. (Hung's notes)
- **Do not run a layer-split or llama.cpp RPC comparison.** Stay with distributed-llama. (Hung, 3 Dec)
- **Keep the keepalive drop-ins** on the model services when they are redeployed. Keep `statedisk.conf`. A rollback script exists for the saved opening.
- **No time estimates for work or tests.** They have been wrong before. (Hung, 4 Dec)
- **Harness tests on jarvis are off** until Hung says otherwise. (Hung, 5 Dec)

## 5. Waiting for Hung

These need his decision. Do not do them without him.

- Merging the pull requests (Hung merges; a teammate reviews first, per CONTRIBUTING.md).
- Deploying the newer code to the Pis.
- Replacing the GPIO23 arm step (Hung's note of 7 Dec says it must be replaced, and that needs his yes).
- The stepper on GPIO18 (a run on 7 Dec had no clear cause; GPIO18 stays idle until Hung says).
- Extruder direction (DIR is low on all four FrEDs; rocking on two of them is probably wiring or the driver, not yet checked).
- Which owners agree to which Pi changes.

## 6. Who to ask

- Hung: decisions above, passwords, jarvis, and anything that touches a Pi other than yours.
- Each teammate: their own Pi (isaac-pi, baran-pi, yoon-pi). The Team tab on the fleet site is supposed to show who owns what, but Hung still has to fill it in ([docs/TEAM.md](TEAM.md)).

## 7. First hour for a new person

1. Read this file, [AGENTS.md](../AGENTS.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).
2. Run the tests in your clone: `python3 -m unittest discover sim` and `python3 -m unittest discover -s fleet/tests -t .` (needs `paho-mqtt` and `markdown`).
3. Ask Hung for the list of pull requests he wants you to take. Do not merge anything yourself.
