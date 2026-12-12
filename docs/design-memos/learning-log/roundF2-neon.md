# Follow-up round F2: Neon

Tags: **O** observed (`LEDGER.md`), **Q** Hung's words, **A** assumed. Six columns settled (Q, 4 Dec ~13:00). Design only.

## Votes on G1–G12

**G1 Names — Accept.** All six fit one line (O, C16: widest 127/192 px at 1440 px), keep heat visible, and drop `&`.
- *Against:* "Pis and method" is vaguer than "Pis and setup", and "Processors, heat" breaks the "and" pattern.

**G2 Card order — Accept.** Line 1 (lamp, bold number and unit, right `where`) aligns every answer on one scan edge across six columns despite title wrap (A).
- *Against:* Bare numbers ("1.5 h", "0 °C") need lines 2–3 for context; long values beside "Simulated" crowd 200 px (A).

**G3 No number — Accept.** Fixed kind words (`Decided`, `Trap`, `Dead end`, `Open`) remove an inconsistent verdict field and keep takeaways in the 40-character title (O, H2).
- *Against:* Generic labels like "Decided" tell less at a glance than a short verdict like "Default off".

**G4 Which cards — Accept.** Six 79 px cards fit above the voice bar at 1440 × 900 (O, C15: y ~759 vs 850); pins steady columns, one open card shows uncertainty, and dropping flagged cards clears bad lines.
- *Against:* On 768 px laptops, six cards plus headers push card six and "N more" off screen (A).

**G5 Widths — Accept.** Six columns from 1320 px hold ≥ ~200 px (~28 characters); 3 × 2 from 900 px and one column with group buttons below match `fred.css` (O, F11).
- *Against:* A 1280 px laptop or narrow 1440 px window drops out of six columns (Q, 4 Dec ~13:00) into 3 × 2.

**G6 Big monitor — Accept.** Widening `#page` for one tab shifts the header, STOP ALL, and tabs on switch (O, C17); `92rem` avoids shell jumps before 9 Dec and gives 261 px columns at 2560 px.
- *Against:* At 2560 px, `92rem` leaves >1000 px empty margin while columns stay 261 px (A).

**G7 Marks — Amend.** Replace with: *Lamps: hollow grey = model-written, unchecked; hollow violet = report pick waiting for Keep, or any kept finding edited since Keep (checksum changed, F5); filled = kept (current checksum); amber = flagged. Only hollow violet asks for Hung's press. Replaces A7.* Stops edited kept cards looking verified (O, F5).
- *Against:* Two meanings on one violet dot add legend load and can flag edited non-report kept cards.

**G8 Capture tool — Accept.** One `~/fred-learnings/tools/learnings/log.py` (`find`, `new`, `add-version`) works across all 13 checkouts (O, C14), prevents ID clashes via exclusive create (O, F10), and lints every write.
- *Against:* Housing the tool in `hung/learnings` delays lint fixes from other branches until merged there (A).

**G9 The rule — Amend.** Replace with the 6-line rule below: keeps the 2-finding cap and mandatory last line (comma-separated if two), adding H2/A15 limits upfront (no repeated number, plain units, honest `where`, never commit or push) to avoid lint retries (A).
- *Against:* Printing `Learning log: nothing new` on every reply adds Q&A noise and can clash with fixed-format subagent replies.

**G10 Reaching every model — Accept.** Adding the rule to `main` `AGENTS.md`, merging as branches sync, putting it in lead briefs meanwhile, and keeping Claude's memory note covers sessions without touching dirty checkouts (O, C14).
- *Against:* Direct Gemini or Codex sessions on older worktrees without a brief miss it until merging `main` (A).

**G11 Lint failures — Accept.** Write-time refusal in `log.py` stops agent errors at source; sync skips bad files with `"N findings held back"` so valid entries ship while privacy stays fail-closed (O, A10).
- *Against:* Holding bad files back lets manually broken entries linger behind a quiet header count (A).

**G12 Before 9 Dec — Amend.** Replace with: *Phase 1a first and alone is the minimum. The thin tab (six-column cards, expanded view, Keep, Flag, and Pin, Report and Flagged filters, manual sync, one-line view log for F8; no charts, no timer) follows before 9 Dec only if Hung says it takes nothing from the experiments.* Adds Flag for the Flagged filter (O, F7, G4).
- *Against:* Phase 1a alone leaves no tab before hand-in to test F8's tab-open and Keep/Flag predictions (O, F8).

## Final `AGENTS.md` rule (6 lines)

```markdown
## Learning log (every model)
- If this turn measured, decided, corrected, or ruled out something about FrED, run `python3 ~/fred-learnings/tools/learnings/log.py` before replying: `find "<words>"` first; if matched, `add-version L-<nnn>` (never edit old numbers in place); else `new`.
- At most 2 findings per turn. Status lines, plans, run logs, and to-dos are not findings.
- Plain words: `title` ≤ 40 characters (what was asked or measured, never repeating the number); `value` = number + plain unit, or empty; `claim` ≤ 90; honest `where`.
- `log.py` runs lint; fix refusals without weakening lint. Never call Keep, Flag, or Pin; never commit or push unless Hung asks.
- End every reply with `Learning log: L-<nnn> added`, `L-<nnn> updated` (comma-separated if two), or `Learning log: nothing new`.
```
