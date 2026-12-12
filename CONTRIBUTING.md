# Working in this repo

## Everyday flow
1. Update first: `git switch main && git pull`.
2. Make a branch: `git switch -c <yourname>/<short-topic>`, for example `isaac/logger-csv`.
3. Commit small and often. Push: `git push -u origin HEAD`.
4. Open a pull request into `main` (`gh pr create` or the GitHub website). Say what you changed and how you tested it.
5. Tests run automatically. Claude reviews the PR. A teammate approves, then merge.
6. The Pis deploy only from `main`.

## Rules
- **Hardware code needs a human approval.** That covers `fred-device/`, `fleet/agent/`, `scripts/` and anything that drives GPIO, the heater, the fan or the motors. Claude's review does not replace that approval.
- **Nothing starts the heater or motors unless someone is at that machine.** The FrED app starts the fan and spool as soon as it launches.
- **No passwords, keys, tokens or Wi-Fi credentials in the repo.** Machine-local config such as `roles.toml` is ignored on purpose.
- **Simulated data is not evidence.** Label any plot from `sim/` as simulated.
- Write down decisions that change the proposal in [docs/DECISIONS.md](docs/DECISIONS.md).

## Claude reviews
In the private working repo every pull request gets one automatic review from Claude. This public copy does not run those workflows. A teammate still approves anything that touches hardware.
