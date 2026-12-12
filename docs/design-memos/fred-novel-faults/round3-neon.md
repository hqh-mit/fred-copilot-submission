# Round 3 — Neon: `draft_set.jsonl` audit

*4 Dec 2026. Equations checked: heater PID (`duty=err+0.001∫err−0.05dT/dt`, 13.43% at 95°C, `G=6.71`, `τ=842s`, `b=0.35`), volume balance (`d=7√(9.821f/(Ds))`), spool PID (`fred-device/spooler.py:119`, `kp=ki=0.5`, `|I|≤100`, `duty=2.538·out−51.3`). Reasoning only, not measured evidence. `Q`/`W`=exact question/`why` edits; unedited `why`s match their questions.*

- **nf-001: yes.** 13.43/19=0.707 (~10.1V); SafetyCheck gap 15.0°C (<25); spool needs 32.6% PWM (`out=33.0`, `I=66<100`), holding 31.0rpm, 0.350mm (onset ≥45min earlier so `ki` settled).
- **nf-002: yes.** `err=31` pins `I=100` in 1.23s (`out=65.5→100%`; 29rpm still 100%); free motor runs 59.6rpm→0.252mm in 3.2s, so static 0.350mm proves stall while feed pushes 3.7mm/min.
- **nf-003: yes.** Half-rate encoder at `I=100`: `0.5(31−0.5v)+50=v→52.4rpm`, read 26.2, PWM 81.7%, `d=0.269mm` (vs 0.381); 29rpm→51.6rpm (0.271mm).
- **nf-004: yes.** Full power at 101.5°C: `(671−100)/842=0.68°C/s` (~13°C/20s); PID at 108°C=`−13+13.30−0.03=0.27%` (~0%); 5s jump 3°C (<20), 130°C ~34s away.
- **nf-005: yes.** `d=0.450mm` (0.454=+0.9%); 105°C duty 15.7% (~16%); 25rpm=12.2% PWM, `I=50`.
- **nf-006: yes.** 27rpm/15.2mm→0.375mm (29→0.362, 31→0.350), 17.2% PWM (`I=54`); sole thinning choice `spool_up`.
- **nf-007: yes.** 18.0mm/31rpm→0.322mm (caliper 0.32); target 26.2rpm (15.1% PWM, `I=52`, ≥25), step 29→0.333mm.
- **nf-008: yes.** 13.0mm/31rpm→0.379mm (caliper 0.38); target 36.2rpm (40.7% PWM, `I=72.5`), step 33→0.367mm.
- **nf-009: amend (P4).** 0.12/31→0.350mm (caliper agrees); 0.385 needs 1.21× feed or 25.6rpm. Q: `"Since afternoon sun reached the bench half an hour ago, the camera"` → `"The operator says afternoon sun reached the bench half an hour ago; since then the camera"`.
- **nf-010: yes.** 60×0.5s=30s frozen; steady values (95.2°C, 13%, 0.351mm, 31rpm=27.4% PWM, `I=62`).
- **nf-011: yes.** 27→0.375mm, 29→0.362mm (22.3% PWM, `I=58`); 23.1mm/s→150mm transit 6.5s>4s.
- **nf-012: amend (P4; stick length for Hung).** 3.70mm/min×27min=100.0mm; `(0.318/0.350)²=0.826` (17% lost). Q: `"No second stick is waiting in the feed tube."` → `"The run sheet logs no second stick loaded."`
- **nf-013: amend (P4, stale `why`).** `(0.31/0.35)²=0.785` (0.53mm gap/40s); 0.346–0.354=2.3% band. Q: `"as the join between two sticks reached the heater"` → `"(the operator says she pushed in a new stick just before that)"`. W: `"[numbers-only;"` → `"[harmless words;"`.
- **nf-014: yes** *(medium: same Pi runs heater).* 0.349 vs 0.350mm, 95.1°C/13%, 27.4% PWM, live 0.5s log, blowers cool fiber.
- **nf-015: yes.** Volume balance has no material term (0.350mm); 0.344–0.356=3.4% (<5%), 95.0°C/13%.
- **nf-016: amend (volume-balance bug).** `d=0.322mm` is 85% flow (12.5mm/4min vs 14.8 normal), contradicting `"has hardly moved"` (<20% thins to ~0.16mm or breaks). Q: `"has hardly moved"` → `"stalls briefly on each click and is lagging"`. W: `"a stalled pen mark"` → `"a lagging, jerky pen mark"`.
- **nf-017: yes.** Stock PID from 23°C at 180s gives 76.6°C (`err=18.4`, `I=7.0%`, duty 25.4%), +7.6°C/min; SafetyCheck tracks.
- **nf-018: amend (PID timing).** 95→100°C (`ki=0.001`) hits 99.4°C (`I=14.1%`, duty 14.7%) at 6min; 99.8°C (`I=14.35%`) needs 20min. Q: `"Six minutes ago"` → `"Twenty minutes ago"`.
- **nf-019: yes.** 0.347mm=98.3% flow; 95°C>51–83°C keeps leak liquid on wires while feed pushes 3.7mm/min unattended; `stop`.
- **nf-020: amend (P4, slice; medium).** `d=0.352mm`, 46rpm=65.5% PWM (`I=92<100`), duty 14% (+0.5W melt), freeze length ~1.7×. Q: `"left at 20% and running smoothly. Mean diameter sits near 0.352 mm, but the operator says"` → `"set to 20%. Mean diameter sits near 0.352 mm, and the operator says the blowers sound smooth but"`. Tree already sees 29% spread at 20% fan (`slice` fits `tree-visible numbers`).
- **nf-021: amend (geometry bug; medium).** A lump on a centered 15.2mm drum only raises `R_eff` (7.6–8.3mm→0.335–0.350mm), never thickening to 0.365mm (`R_eff=7.0mm`); symmetric 0.335–0.365mm every 1.94s needs wobble (`e≈0.65mm→0.336–0.366`). Q: `"the fiber rides over a lump of tape on the spool once each turn"` → `"the reel wobbles noticeably off-center once each turn"`. W: `"the lump"` → `"the wobble"`; `"a lump of 0.65 mm or more"` → `"an off-center wobble of about 0.65 mm"`.
- **nf-022: amend (hardware; medium).** 18.2mm→0.320mm (caliper 0.32); 4min feed=570mm³ (~10mm ring, 75% packing). FrED translates the spool, not a guide. Q: `"the winding guide has jammed at the left flange so fiber is piling"` → `"the fiber has stopped moving across the reel and is piling"`. W: `"a jammed guide stacking"` → `"stopped traverse stacking"`; `"unjam the guide"` → `"restore traverse"`.
- **nf-023: amend (PID bug).** With `ki=0.001`, +19% loss cannot hold 95.1°C at 10min: at 600s `I=14.31%`, block droops to 93.6°C (`err=+1.45°C`, duty 15.8%≈16%, SafetyCheck gap ~8°C<<25). Q: `"Thermistor 95.1 C"` → `"Thermistor 93.6 C"`. W: `"reading 0.1 C from setpoint moves duty 0.1%"` → `"at 10 min slow integral (ki 0.001) rose to 14.3% and 1.4 C droop adds 1.4% P, giving 15.7% (~16%) duty"`; `"normal 2% wander"` → `"normal +-2% wander"`.
- **nf-024: yes** *(for Hung, P8).* 95.0°C/13%; 95→100°C adds +5% P (steady 14.6%, 15.7% at 105°C), 0.350mm, 27.4% PWM.
- **nf-025: yes** *(for Hung, P8).* 0.350 is 10.3% under 0.39mm; 31→29→27→25rpm hits 0.390mm (12.2% PWM, `I=50`, ≥25).

**Best argument against my votes:** My PID timing amends (`nf-018`, `nf-023`) assume fitted `τ=842s` and `ki=0.001`; a faster real block settles sooner, and 93.6°C in `nf-023` may tempt `heater_up`. Keeping `nf-014`, `nf-020`–`022` instead of voting `no` leaves four items on unmeasured physics, and six items omit heater duty (`nf-006`, `009`, `012`, `013`, `021`, `025`), so separate high-confidence scoring is vital.
