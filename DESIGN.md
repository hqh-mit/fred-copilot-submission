# Design: FrED Copilot team site

The visual world is taken from Hung's **Jarvis Dash** (`~/projects/Jarvis/components/jarvis-dash/web/`): a dark, calm instrument panel. The tokens and components are copied, not reinterpreted.

## Rules carried over from Jarvis
- Colour and movement always carry state. A calm page is still.
- Machine numbers light up only past a limit.
- Plain words. Everything you can click is a button. Reasons go in hover text.
- Notices float and never push rows. No modal dialogs: risky actions use an inline two-press confirm.
- A clear "can't tell" state: stale data greys only its own panel, with a dashed "Stale" chip and "last heard N s ago".
- No internet resources: system fonts, no libraries, CSP `default-src 'self'`, no inline styles.
- 44 px touch targets on touch screens. Nothing under 12 px on a phone. Motion stops with reduced motion.

## Tokens (from `dash-base.css`)
Background `#04090b`. Text `#e4eef0` / muted `#9db2b6` / dim `#6f878c`. Labels `#82b3ba`. Lines `rgba(120,200,210,.13/.30)`. Red `#ff5b6e`, amber `#ffb547`, grey `#a3adb0`, violet `#a7acff`. Sans and mono are system stacks. Panels are flat, with corner brackets. Buttons have cut corners (`clip-path`).

## One deliberate exception
**STOP and STOP ALL are solid red buttons.** Jarvis keeps red for state only. An emergency stop is red by industrial convention, though, and has to be findable in under a second, so this is the only red control on the page.

## Status vocabulary (lamp + one word)
| State | Lamp | Word |
|---|---|---|
| Online, idle | small teal dot | (none) |
| FrED app running | amber ring | Running |
| Stale (no telemetry for over 10 s) | dashed grey ring | Stale |
| Offline (last-will message received) | red ring | Offline |
| Waiting for button press | violet ring | Armed |
