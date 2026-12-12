# Round A3: fable

**A4. ACCEPT.**
- Reason: I recomputed C21 for 10 mm at 78%: trim takes 31 to 22.8 RPM, and three 2 RPM steps on the setting give 25 x 0.735 = 18.4 (O, same). My A2 vote missed that trim and corrections stack.
- Against: raising feed and spool together winds more fiber, so needs more trim; at 10 mm a 20% raise ends near 21.9 RPM after 3 steps (O: my calculation). Fixing the traverse is the real cure.

**A8. AMEND, one sentence.** Replace "the RPM column the copilot reads is scaled so it shows the set speed, as a real sleeve would" with:

"the RPM column the copilot reads is scaled so it shows the set speed, as a real sleeve would, and the spool-duty column is withheld from the copilot in every scored run, in both arms"

- Reason: a real sleeve leaves spool RPM and spool duty normal. A software offset really changes motor speed, so duty moves: 2.5 points per RPM (O: `calibration.yaml`), about 19 points for a 25% offset at 30 RPM. `spool_duty` is a column policies receive (O: `sim/fault_sim.py:128-129`), so the answer stays readable there. This is K15 again.
- Against: `rules` does not read duty (O: `fault_sim.py:295-303`); it matters only for tier 2, and withholding removes a signal a real copilot would have.

The rest of A8 I accept: order, 11 to 15% size (C22: calls in 8 of 8 from 15.5%), and calling only when still outside the band.

## Sign-off
I agree with A1 to A15 as they now stand, **except A8**, which needs the one sentence above. With it, I sign.

**Better than my plan:** mine had two repeats, which cannot beat p = 0.25, no answer to spool buildup, and a warm-up fix that stalls; this fixes all three with numbers I could recompute.

**Weakest part:** every fault-run figure comes from a model whose melt, cooling and camera values are guesses, and no fiber has been drawn, so the 4 Dec pilots may overturn the fault choice, sizes and 8 min design in a day.
