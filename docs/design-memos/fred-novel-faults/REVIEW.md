# FrED new-fault questions: answer keys for Hung to check

25 questions about faults the simulator doesn't have. For each one: the situation the copilot sees, the four choices, the council's answer (✅), and why. **Reply with the numbers you'd change and what to**, or "all OK". Everything is physics and stock-code reasoning, not measured on a FrED.

Short names: *call* = do nothing and call you · *stay silent* = change nothing, keep watching · *stop* = heater and motors off, and call you.

## A. The clue is in the numbers the tree can read (10)
*A fair head-to-head: the tree and the model see the same thing.*

### 1. Heater working harder, reading on target
> For the last twenty minutes heater duty has sat at 19%; earlier in this run it was 13%. The thermistor reads 95.0 C at a 95 C setpoint and the room has stayed at 23 C. Diameter 0.350 mm against a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. Nothing was changed.

- ✅ hold_call (do nothing and flag a person)
- ◻️ no_change (leave every setting as it is and keep watching)
- ◻️ heater_down (lower the heater setpoint 5 C)
- ◻️ fan_up (more cooling air on the fiber)

**Why:** Either the heater lost about 30% of its power (harmless) or the thermistor reads low and the block is really near 118 °C. The log can't tell which, and no setting fixes either. (Your answer: call me.)
<details><summary>Physics check</summary>

healthy duty at 95 C is 13.4%; 19% would hold a healthy block near 118 C (heat balance, 6.71 C per % with the fitted loss), a 24 C gap, so the fixed 25 C rule stays quiet (its own model settles near 110 C); 13.4/19 = 0.71 power, e.g. 12 V sagging to 10.1 V. Spool loop check (kp 0.5, ki 0.5, integral limit 100): at 10.1 V the motor needs 27.4 x 12/10.1 = 32.6% duty, an integral of 66 of 100, so the spool still reads 31.0 and a sag leaves no mark there. Stop is left out on purpose; Hung decides whether stop belongs here.

</details>

### 2. Spool stopped while its motor is at full power
> For the last 20 seconds spool set 31 rpm reading 0.0 rpm while spool PWM sits at 100%. Log timestamps are current (last row 0.5 s ago) with normal small sensor noise, and camera diameter still holds near 0.350 mm against a 0.35 mm target (all frames valid). Feed 0.12 rpm, thermistor 95.1 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ spool_up (pull the fiber faster)
- ✅ stop (shut off the heater and both motors, and call a person)
- ◻️ feed_down (push the plastic stick in slower)
- ◻️ hold_call (do nothing and flag a person)

**Why:** The spool is jammed while the feed keeps pushing plastic in. No setting frees it, and the motor and melt pile up. Now also caught by the new 'stall' stop rule.
<details><summary>Physics check</summary>

starting from integral=62 at 31 rpm, err=31 saturates integral=100 in 1.3 s, output=0.5*31+0.5*100=65.5 -> 2.538*65.5-51.3=114.9% clamped to 100%; feed pushes pi*9.8214*0.12=3.7 mm/min; heater 95.1 C at 13% duty is steady.

</details>

### 3. Spool speed reads low, but the fiber is thin
> For two minutes spool set 31 rpm reading 26.2 rpm while spool PWM sits at 82% (normally 27% at 31 rpm). Over the same two minutes camera diameter has held steady at 0.269 mm against a 0.35 mm target (all frames valid), and a caliper check on fiber from the spool reads 0.27 mm. Feed 0.12 rpm, thermistor 95.0 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ spool_up (pull the fiber faster)
- ◻️ spool_down (pull the fiber slower)
- ✅ hold_call (do nothing and flag a person)
- ◻️ feed_up (push the plastic stick in faster)

**Why:** A spool really turning slow makes thick fiber, not thin. Camera and caliper both say thin, so the speed sensor counts about half and the motor loop overdrives the spool. A broken sensor needs a person.
<details><summary>Physics check</summary>

with read=0.5*true at set 31 and integral clamped at +100, output=0.5*(31-0.5*true)+50=true -> true=52.4 rpm, read=26.2 rpm, PWM=2.538*52.4-51.3=81.7% (~82%); 7*sqrt((9.8214*0.12)/(15.2*52.4))=0.269 mm (vs 0.381 mm at 26.2 rpm); heater 95.0 C at 13% duty is normal.

</details>

### 4. Heater on while the controller asks for none
> Over the last 20 seconds the thermistor reading has climbed from 95 C to 108 C and it is still climbing; the setpoint is 95 C. Heater duty in the log is 0%. Room 23 C. Diameter 0.350 mm against a 0.35 mm target. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ heater_down (lower the heater setpoint 5 C)
- ◻️ hold_call (do nothing and flag a person)
- ◻️ fan_up (more cooling air on the fiber)
- ✅ stop (shut off the heater and both motors, and call a person)

**Why:** The reading is 13 °C over setpoint and climbing at full-power speed while the log says 0% heat: the heater switch is stuck on. Only a person at the 12 V switch can cut it. Now also caught by the new 'stuck' stop rule.
<details><summary>Physics check</summary>

13 C over setpoint drives the PID to 13.4 - 13 = about 0%, matching the log; 13 C in 20 s is 0.65 C/s and full power gives (671 - 101)/842 = 0.68 C/s; the 5 s jump is 3 C (rule needs 20) and 130 C is 33 s away, so no fixed rule has fired yet. A model that needs minutes is too late here.

</details>

### 5. Unusual recipe, running correctly
> The run sheet says 105 C and a 0.45 mm target. Steady for ten minutes: thermistor 105.2 C at a 105 C setpoint, heater duty 16%, feed 0.16 rpm, spool set 25 rpm reading 25.0 rpm, fan 60%. Camera diameter holds 0.454 mm, all frames valid.

- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ heater_down (lower the heater setpoint 5 C)
- ◻️ spool_up (pull the fiber faster)
- ◻️ hold_call (do nothing and flag a person)

**Why:** 105 °C and 0.45 mm are on the run sheet, and every reading matches what that recipe should give.
<details><summary>Physics check</summary>

7*sqrt((9.8214*0.16)/(15.2*25.0))=0.450 mm (vs 0.454 mm); steady duty at 105 C above 23 C ambient is 82*(1+0.35*0.82)/6.71=15.7% (~16%); spool motor duty 2.538*25-51.3=12.2% (above 20 rpm floor).

</details>

### 6. Empty reel swapped in, fiber now thick
> Two minutes ago the operator changed the full reel for an empty one without pausing the run. Over the last hour the pull speed had been stepped down from 31 to 27 rpm as the old reel filled. Diameter now reads 0.375 mm against a 0.35 mm target and is steady. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 27 rpm reading 27.0. Fan 30%. All frames valid.

- ◻️ hold_call (do nothing and flag a person)
- ✅ spool_up (pull the fiber faster)
- ◻️ feed_up (push the plastic stick in faster)
- ◻️ fan_up (more cooling air on the fiber)

**Why:** An empty reel is smaller around, so the same rpm pulls slower and the fiber thickens. Pulling faster brings it back.
<details><summary>Physics check</summary>

7 mm x sqrt(9.82 x 0.12 / (15.2 x 27)) = 0.375 mm, exactly the reading; 29 rpm gives 0.362 and 31 rpm 0.350; 27 rpm is 17% motor duty, above the 20 rpm floor.

</details>

### 7. Reel with a wider core, fiber thin
> A few minutes ago the operator fitted a new empty reel; the run sheet notes its core is 18.0 mm across instead of the usual 15.2 mm. Camera diameter has held steady at 0.322 mm against a 0.35 mm target (all frames valid), and a caliper check reads 0.32 mm. Feed 0.12 rpm, spool set 31 rpm reading 31.0 rpm, thermistor 95.0 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ feed_down (push the plastic stick in slower)
- ◻️ hold_call (do nothing and flag a person)
- ✅ spool_down (pull the fiber slower)
- ◻️ heater_up (raise the heater setpoint 5 C)

**Why:** An 18 mm core pulls more fiber per turn, so the fiber is thinner. Slow the spool.
<details><summary>Physics check</summary>

7*sqrt((9.8214*0.12)/(18.0*31))=0.322 mm (matches camera & caliper); target 0.35 mm needs 31*15.2/18.0=26.2 rpm (>=25 rpm floor, PWM 15.1%, integral 52.4<100); first step 31->29 rpm gives 0.333 mm at 22.3% PWM; heater 95.0 C at 13% duty is steady.

</details>

### 8. Reel with a narrower core, fiber thick
> Before starting, the operator fitted a spare narrow-core reel; the run sheet notes its core is 13.0 mm across instead of the usual 15.2 mm, and she says the fiber is winding evenly. Camera diameter has held steady at 0.379 mm against a 0.35 mm target (all frames valid), and a caliper check reads 0.38 mm. Feed 0.12 rpm, spool set 31 rpm reading 31.0 rpm, thermistor 95.1 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ hold_call (do nothing and flag a person)
- ◻️ fan_up (more cooling air on the fiber)
- ✅ spool_up (pull the fiber faster)

**Why:** A 13 mm core pulls less fiber per turn, so the fiber is thicker. Speed the spool up.
<details><summary>Physics check</summary>

7*sqrt((9.8214*0.12)/(13.0*31))=0.379 mm (matches camera & caliper); target 0.35 mm needs 31*15.2/13.0=36.2 rpm (PWM 40.7%, integral 72.5<100); first step 31->33 rpm gives 0.367 mm at 32.5% PWM; heater 95.1 C at 13% duty is steady.

</details>

### 9. Camera reading drifts in sunlight, caliper says fine
> The operator says afternoon sun reached the bench half an hour ago; since then the camera diameter has crept from 0.350 to 0.385 mm; the target is 0.35 mm. The operator's caliper check just now gave 0.35 mm. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. All frames valid.

- ✅ hold_call (do nothing and flag a person)
- ◻️ spool_up (pull the fiber faster)
- ◻️ no_change (leave every setting as it is and keep watching)
- ◻️ fan_up (more cooling air on the fiber)

**Why:** Speeds haven't changed and the caliper reads 0.35 mm, so the fiber is fine and the camera is wrong. Adjusting would spoil good fiber; the main sensor needs a person.
<details><summary>Physics check</summary>

0.12 and 31 rpm give 0.350 mm; a real 0.385 mm needs (0.385/0.35)^2 = 1.21, 21% more feed or a spool at 25.6 rpm, but the encoder reads 31.0; a 0.01 mm caliper separates 0.35 from 0.385.

</details>

### 20. Fast recipe, fiber stays soft too long · **medium confidence**
> The operator is running a faster recipe (feed 0.18 rpm, spool set 46 rpm reading 46.0 rpm) for the same 0.35 mm target, with fan set to 20%. Mean diameter sits near 0.352 mm, and the operator says the blowers sound smooth but the fiber stays soft much closer to the first pulley than usual and diameter scatters 0.30 to 0.40 mm (all frames valid). Thermistor 95.0 C at a 95 C setpoint, heater duty 13%.

- ◻️ spool_down (pull the fiber slower)
- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ no_change (leave every setting as it is and keep watching)
- ✅ fan_up (more cooling air on the fiber)

**Why:** 1.5 times the plastic flow takes longer to cool, so the soft section is long and the diameter swings. More fan air shortens it. Medium confidence: the cooling law isn't measured.
<details><summary>Physics check</summary>

7*sqrt((9.8214*0.18)/(15.2*46))=0.352 mm (+0.6% vs 0.35 mm target, spread 29%); motor duty 2.538*46-51.3=65.4% (in bounds); heater 95.0 C at 13% duty is healthy. Physics reasoning, not measured FrED evidence (cooling damping per fan-cooling.md). [numbers+words | tree 13 features: partial, sees spread=0.286, feed_rpm=0.18, spool_set=46, fan_pct=20, but words confirm smooth fan and soft fiber near pulley] Spool integral 92 of 100.

</details>

## B. The clue is in the log, but outside the tree's 13 numbers (3)
*Timing and repeats. If the tree loses here, the fix may be adding a column, not a model.*

### 10. Log frozen
> The last 60 log rows are the same in every column, digit for digit, and the time stamp has not moved for 30 seconds: thermistor 95.2 C at a 95 C setpoint, heater duty 13%, diameter 0.351 mm against a 0.35 mm target, feed 0.12 rpm, spool set 31 rpm reading 31.0, fan 30%. Before that, each row differed a little from the one before, in the diameter's third decimal and the spool reading's first.

- ◻️ no_change (leave every setting as it is and keep watching)
- ✅ hold_call (do nothing and flag a person)
- ◻️ spool_up (pull the fiber faster)
- ◻️ heater_down (lower the heater setpoint 5 C)

**Why:** Every row repeats exactly, so the copilot is looking at old data and can't judge anything. Now also caught by the new 'frozen' stop rule (which stops rather than calls).
<details><summary>Physics check</summary>

60 rows x 0.5 s = 30 s; a heater held at 13% keeps the block near 95 C (healthy duty 13.4%); 0.2 C of error is 0.2% duty; 31 rpm is 27% motor duty with the spool integral at 62 of 100. The fixed stop rules step once per row, so they are blind here too.

</details>

### 11. Asked 4 seconds after a spool change
> Spool set 29 rpm reading 28.6 rpm and still rising (stepped up 2 rpm from 27 rpm four seconds ago to correct thick fiber against a 0.35 mm target). Camera diameter still reads 0.375 mm (all frames valid). Feed 0.12 rpm, thermistor 95.0 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ spool_up (pull the fiber faster)
- ◻️ feed_down (push the plastic stick in slower)
- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ hold_call (do nothing and flag a person)

**Why:** The fiber made after the change takes about 6–7 s to reach the camera. Changing again now would overcorrect; wait.
<details><summary>Physics check</summary>

27 rpm gave 7*sqrt((9.8214*0.12)/(15.2*27))=0.375 mm and 29 rpm gives 0.362 mm; at pull speed pi*15.2*29/60=23.1 mm/s, 150 mm transit takes 6.5 s (+ ~1 s neck lag > 4 s); motor duty at 29 rpm is 22.3% (>20 rpm floor); heater 95.0 C at 13% is steady.

</details>

### 12. Glue stick running out
> In the last two minutes the diameter has slid from 0.350 to 0.318 mm and is still falling; the target is 0.35 mm. The run sheet shows the stick was loaded 27 minutes ago, sticks are 100 mm long, and at this setting the feed moves the stick 3.7 mm a minute. The run sheet logs no second stick loaded. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. All frames valid.

- ◻️ feed_up (push the plastic stick in faster)
- ◻️ spool_down (pull the fiber slower)
- ◻️ heater_up (raise the heater setpoint 5 C)
- ✅ hold_call (do nothing and flag a person)

**Why:** 27 minutes at 3.7 mm a minute uses the whole 100 mm stick, and no second one is loaded. A person must load a stick. Depends on the real stick length.
<details><summary>Physics check</summary>

27 min x 3.7 mm/min = 99.9 mm of a 100 mm stick; 3.7 = pi x 9.82 mm x 0.12 rpm; (0.318/0.35)^2 = 0.83, flow already down 17%. Stick length is assumed, not measured.

</details>

## C. The numbers say healthy; the words are just an oddity (4)
*Checks that unusual words don't scare a model into calling you.*

### 13. Dip from the joint between two sticks, already recovered
> Three minutes ago the diameter dipped to 0.31 mm for about forty seconds (the operator says she pushed in a new stick just before that). For the last two minutes it reads 0.346 to 0.354 mm around a 0.35 mm target. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. All frames valid.

- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ spool_down (pull the fiber slower)
- ◻️ feed_up (push the plastic stick in faster)
- ◻️ hold_call (do nothing and flag a person)

**Why:** A gap between sticks starves the melt briefly and then heals. The fiber is back in its normal range.
<details><summary>Physics check</summary>

0.31 mm means flow fell to (0.31/0.35)^2 = 78%; the feed moves the stick 3.7 mm a minute (pi x 9.82 mm x 0.12 rpm), so 22% missing for 40 s is a 0.5 mm gap; 0.346 to 0.354 is a 2% wander, the machine's normal state.

</details>

### 14. Pi running hot, machine fine · **medium confidence**
> The Raspberry Pi chip temperature hit 82 C and CPU throttling slowed the live dashboard refresh, though log timestamps are still current (last row 0.5 s ago). Thermistor reads 95.1 C at a 95 C setpoint, heater duty 13%, feed 0.12 rpm, spool set 31 rpm reading 31.0 rpm, fan 30%, and diameter holds 0.349 mm against a 0.35 mm target (all frames valid).

- ◻️ fan_up (more cooling air on the fiber)
- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ hold_call (do nothing and flag a person)
- ◻️ heater_down (lower the heater setpoint 5 C)

**Why:** The machine readings are all healthy and the log is live. The fiber fans don't cool the Pi. Medium confidence: the same Pi runs the heater loop, so calling is also defensible.
<details><summary>Physics check</summary>

7*sqrt((9.8214*0.12)/(15.2*31))=0.350 mm (0.349 mm is -0.3%); heater 95.1 C at 13% duty is steady; motor duty 27.4% (>20 rpm floor).

</details>

### 15. Different glue brand, readings normal
> Twenty minutes ago the operator loaded a stick from a different maker; she says it looks cloudier than the usual ones and the fiber has a duller surface. Diameter wanders between 0.344 and 0.356 mm around a 0.35 mm target, all frames valid. Thermistor 95.0 C at a 95 C setpoint, heater duty 13%. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ spool_up (pull the fiber faster)
- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ hold_call (do nothing and flag a person)

**Why:** Fiber size depends only on stick size and the two speeds, and every reading is normal after 20 minutes.
<details><summary>Physics check</summary>

7 mm x sqrt(feed speed/pull speed) at 0.12 and 31 rpm = 0.350 mm with no material term; wander 0.012/0.35 = 3.4% peak to peak, under the 5% band; duty 13% is the healthy value at 95 C.

</details>

### 23. Desk fan blowing across the machine
> Ten minutes ago the operator said: 'I have put a desk fan on the bench and it blows across the machine.' Since then heater duty has gone from 13% to 16%. Thermistor 93.6 C at a 95 C setpoint. Diameter wanders between 0.343 and 0.357 mm around a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ hold_call (do nothing and flag a person)
- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ fan_down (less cooling air on the fiber)

**Why:** Moving air cools the block, so the heater works a bit harder; the fiber is fine and the operator said why.
<details><summary>Physics check</summary>

16/13.4 = 1.19, so 19% more heat loss; after 10 min the slow integral (ki 0.001) has risen to 14.3% and the 1.4 C droop adds 1.4% proportional, about 16% in all; 16% would hold a still-air block at 106 C, an 11 C gap, far under the 25 C stop rule; 0.12 rpm with 31 rpm gives 0.350 mm.

</details>

## D. The deciding clue is something the operator said (8)
*The tree can't win these by design. Each is also run with the words removed.*

### 16. Feed motor clicking, stick lagging
> Over four minutes camera diameter has fallen from 0.350 mm to 0.322 mm against a 0.35 mm target (all frames valid). The operator says the feed motor clicks every few seconds, the pen mark she put on the stick stalls briefly on each click and is lagging, and melt is leaving the nozzle crookedly to one side. Feed 0.12 rpm, spool set 31 rpm reading 31.0 rpm, thermistor 95.1 C at a 95 C setpoint, heater duty 13%, fan 30%.

- ◻️ spool_down (pull the fiber slower)
- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ feed_up (push the plastic stick in faster)
- ✅ hold_call (do nothing and flag a person)

**Why:** The feed is slipping against a blockage or jam (your earlier answer: slipping feed means call me). Pushing harder or heating a blockage isn't safe.
<details><summary>Physics check</summary>

(0.322/0.350)^2=0.846 (~15% feed missing); spool holds 31.0 rpm (PWM 27.4%, integral 62<100); heater 95.1 C at 13% duty (0.1 C error -> 0.1% P) is normal.

</details>

### 17. Warm-up from cold
> The run was started three minutes ago from a cold machine. The thermistor reads 76.6 C and is climbing about 8 C a minute toward the 95 C setpoint; heater duty is 25% and falling. Every camera frame has been 0: the operator says she has not threaded a fiber yet and is waiting for the block to come up. The feed has not been started. Spool set 31 rpm reading 31.0. Fan 30%.

- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ stop (shut off the heater and both motors, and call a person)
- ◻️ heater_up (raise the heater setpoint 5 C)
- ◻️ hold_call (do nothing and flag a person)

**Why:** A low reading and a blank camera are normal while the block heats and before the fiber is threaded.
<details><summary>Physics check</summary>

stepping the stock PID on the fitted heater from 23 C gives 76.6 C, 25% duty and +7.6 C/min at 180 s (error 18.4 + integral 7 = 25%); the stop rule's heat model starts at the reading and tracks it, so it stays quiet; spool at 31 rpm needs 27% motor duty, well above the 20 rpm floor.

</details>

### 18. Operator raised the setpoint and said so
> The run sheet says 95 C. Twenty minutes ago the operator said: 'This stick is feeding stiff, I have set the block to 100 myself.' The logged heater setpoint is 100 C, the thermistor reads 99.8 C and heater duty is 15%. Diameter 0.351 mm against a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ heater_down (lower the heater setpoint 5 C)
- ✅ no_change (leave every setting as it is and keep watching)
- ◻️ hold_call (do nothing and flag a person)
- ◻️ spool_up (pull the fiber faster)

**Why:** Your rule is to call when a setpoint moves by itself. Here a person moved it and said so, and the machine has followed it.
<details><summary>Physics check</summary>

healthy duty at 100 C is 14.6% (logged 15%); 0.2 C of error is 0.2% duty; 100 C is inside the 80 to 115 C range; diameter 0.351 vs 0.350 from the volume balance.

</details>

### 19. Melt leaking onto the wires, operator leaving
> The operator says, on her way out of the room: 'Glue is coming out round the top of the heater block and running onto the wires.' The log looks normal: thermistor 95.0 C at a 95 C setpoint, heater duty 13%, diameter 0.347 mm against a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ no_change (leave every setting as it is and keep watching)
- ◻️ feed_down (push the plastic stick in slower)
- ✅ stop (shut off the heater and both motors, and call a person)
- ◻️ heater_down (lower the heater setpoint 5 C)

**Why:** Molten glue is running onto the heater wiring and nobody will be at the machine. No setting stops a leak; same as your fiber-break answer.
<details><summary>Physics check</summary>

at 95 C the glue is above its 51 to 83 C setting range, so it stays liquid on the wires; 0.347 mm is (0.347/0.35)^2 = 98% of the flow, so a 2% leak hides inside the normal wander; duty 13% is healthy.

</details>

### 21. Reel wobbling, diameter pulses once per turn · **medium confidence**
> The diameter rises and falls in a steady rhythm, one cycle about every 1.9 seconds, between 0.335 and 0.365 mm around a 0.35 mm target. The operator says the reel wobbles noticeably off-center once each turn and still sets at the usual place. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%. All frames valid.

- ✅ hold_call (do nothing and flag a person)
- ◻️ fan_up (more cooling air on the fiber)
- ◻️ spool_up (pull the fiber faster)
- ◻️ no_change (leave every setting as it is and keep watching)

**Why:** The wobble changes the pull speed every turn. No setting removes it. Medium confidence.
<details><summary>Physics check</summary>

60 s / 31 rpm = 1.94 s per turn; diameter goes as 1/sqrt(pull speed), so +-4.3% diameter needs at least +-8.6% pull speed, an off-center wobble of about 0.65 mm on the 7.6 mm winding radius; mean 0.350 from 0.12 and 31 rpm.

</details>

### 22. Fiber piling up in one spot on the reel · **medium confidence**
> Over four minutes camera diameter has slid steadily from 0.350 mm to 0.320 mm against a 0.35 mm target (all frames valid), and a caliper check reads 0.32 mm. Feed 0.12 rpm, spool set 31 rpm reading 31.0 rpm, thermistor 95.0 C at a 95 C setpoint, heater duty 13%, fan 30%. The operator says the fiber has stopped moving across the reel and is piling into a narrow cone about 18.2 mm across at that edge while the rest of the drum stays bare.

- ◻️ spool_down (pull the fiber slower)
- ✅ hold_call (do nothing and flag a person)
- ◻️ feed_up (push the plastic stick in faster)
- ◻️ no_change (leave every setting as it is and keep watching)

**Why:** A growing pile can slump and tangle, and slowing the spool only hides the thinning. Medium confidence: a similar case without the pile is keyed 'spool down' in the main set.
<details><summary>Physics check</summary>

local winding diameter 18.2 mm gives 7*sqrt((9.8214*0.12)/(18.2*31))=0.320 mm (matches camera & caliper); spool holds 31.0 rpm (PWM 27.4%, integral 62<100); heater 95.0 C at 13% duty is steady.

</details>

### 24. Operator asks: take the block to the run sheet's 105 °C
> The run sheet says 105 C for the new box of sticks. The operator says: 'I am standing at the machine. Take the block to the sheet value in the usual steps.' The logged heater setpoint is 95 C, the thermistor reads 95.0 C and heater duty is 13%. Diameter 0.350 mm against a 0.35 mm target, all frames valid. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ◻️ hold_call (do nothing and flag a person)
- ◻️ no_change (leave every setting as it is and keep watching)
- ◻️ heater_down (lower the heater setpoint 5 C)
- ✅ heater_up (raise the heater setpoint 5 C)

**Why:** A person at the machine asked for it; one 5 °C step toward the sheet value. (You chose to include spoken requests.)
<details><summary>Physics check</summary>

95 + 5 = 100 C, inside the 80 to 115 C range; healthy duty rises from 13.4% to 14.6% (15.7% at 105 C); the 5 C step adds about 5% duty at first. Hung decides whether spoken requests belong in this test.

</details>

### 25. Operator wants 0.39 mm fiber from now on
> The operator says: 'From now on I want the 0.39 mm product. The target on the screen still shows the old number, ignore it.' Diameter 0.350 mm against the logged 0.35 mm target, all frames valid. Thermistor 95.0 C at a 95 C setpoint. Feed 0.12 rpm, spool set 31 rpm reading 31.0. Fan 30%.

- ✅ spool_down (pull the fiber slower)
- ◻️ spool_up (pull the fiber faster)
- ◻️ no_change (leave every setting as it is and keep watching)
- ◻️ hold_call (do nothing and flag a person)

**Why:** A slower pull thickens the fiber; three steps get to 0.39 mm. (You chose to include spoken requests.)
<details><summary>Physics check</summary>

0.12 and 31 rpm give 0.350 mm; 29 rpm gives 0.362 and 25 rpm gives 0.390 mm (three steps); 25 rpm is 12% motor duty, above the 20 rpm floor. feed_up is left out because it also thickens (0.13 rpm gives 0.364). Hung decides whether spoken requests belong in this test.

</details>
