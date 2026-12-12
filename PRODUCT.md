# FrED Copilot team site: product context

**What it is.** One website, reachable only on the tailnet and hosted on host-pi. It has three tabs: Fleet (live state of the five Pis), Control (stop, start, checks, logs) and Team (who does what, checklist, links). host-pi's 800×480 touchscreen shows a kiosk view of the fleet with STOP ALL.

**Who uses it.**
- Hung, Isaac, Baran and Christian: 2.sFrED students running fiber-extrusion experiments on four FrEDs. They use laptops in the lab or at home. (Q, Hung, 2026-12-03)
- Anyone standing at the machines, using host-pi's touchscreen. On demo day (Dec 9, Room 7-404) that includes visitors watching.

**Jobs, most important first.**
1. Stop a machine, or all of them, at once, from anywhere.
2. See at a glance which Pi is online, whether the FrED app is running, and whether its thermistor reading is sane.
3. Start the FrED app on a machine. This needs someone physically present to press the button on GPIO23.
4. Run bring-up checks, get run logs, open VNC or SSH without looking up addresses.
5. Know what's left to do and who is doing it.

**Mode.** Operate. Being able to scan it, trust it and act fast matters more than expression.

**Voice.** Plain words. Name the machine and the action. Say what a number is and where it comes from. Never claim more than the data shows: "App running, temperature is in the app", not a guess.

**Safety rules the interface must keep.**
- Nothing starts hardware without a physical button press.
- Stop is always one press, and is available to every role.
- The 12 V switch is the real e-stop.
- The site is tailnet-only, with no public page.

**Visual authority.** The look of Hung's Jarvis Dash (dark instrument panel). See DESIGN.md.

Assumption (A): the team mostly opens it on laptops. The kiosk is the only touch surface.
