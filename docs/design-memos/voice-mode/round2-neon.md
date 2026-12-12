# Round 2: Neon seat (4 Dec 2026)

## (a) Ledger IDs I now agree with
P1, P2, P4, P5, P6 (C1: `base.en`, per-request `audio_ctx`, vocab prompt), P7 (1.5s silence, 10s max), P9, P10 (C3: Needle 2 proposes only), P15, P20, P21, P23 (3s wait), P26, P27 (512KB cap), P28.

## (b) Concerns with Fable's plan and fixes
1. **Deferring Piper (P8, C2, C5):** Local browser voices are often absent on Linux; C2 proved loaded Piper runs in ~0.7s. **Fix:** Run Piper now under `/opt` on `127.0.0.1` (C5: `ProtectHome=yes`, `MemoryMax=300M`), add `media-src 'self' blob:` to CSP, fallback to browser voices.
2. **`tiny.en` and 256KB cap (P6, P7, P27, C1):** `tiny.en` mishears names and loops; 256KB clips 10s clips. **Fix:** Run `base.en` under `/opt`, pass `audio_ctx=ceil(seconds*50)+32` every call, use 512KB cap and `Semaphore(1)` (74°C Pi 4 heat, C1).
3. **Target tracks last spoken Pi (P13):** A status check silently retargets the next write. **Fix:** Track only manual Target or FrED tab picks; else ask.
4. **Voice OFF vs Send press (P16, P17):** Spoken `"yes"` must never run a Send/Cancel card while OFF. **Fix:** While OFF, the voice route only returns a card; Send posts to `/api/core/setpoints` or `/api/act` with `X-Fred: 1`.
5. **Dropping `photo` and `checks` (P11):** Both are safe diagnostics. **Fix:** Allow them by voice; keep `clear_trip`, `mode`, PID screen-only.

## (c) Final answers on open points
- **P3:** Option A: 360px right drawer / Option B: 56px upward bottom bar, I recommend **Option B** because the FrED tab fills 1440px and a bottom bar avoids squeezing it.
- **P8:** Option A: browser local voices tonight / Option B: loaded Piper on `host-pi` with browser fallback, I recommend **Option B** because C2 proved Piper runs 3× real time offline everywhere.
- **P11:** Option A: allow `clear_trip`, `mode`, `photo`, `checks` / Option B: block `clear_trip`, `mode`, PID while allowing read-only `photo` and `checks`, I recommend **Option B** because fault resets need screen presses while diagnostics move nothing.
- **P12:** Option A: custom bit/std/lot steps / Option B: FrED tab steps from C6 (`5°C`, `5%`, `0.5 RPM`, `0.01mm`), 1 step default/"a bit", 3 "a lot", I recommend **Option B** so voice matches buttons.
- **P13:** Option A: follow last spoken Pi or sole running FrED / Option B: visible Target button (manual or FrED tab), else ask with 4 buttons, I recommend **Option B** because hidden target shifts misroute writes.
- **P14:** Option A: bare "stop" stops target Pi / Option B: bare "stop" runs STOP ALL ("quiet" mutes speech), I recommend **Option B** because halting all machines is the safe emergency default.
- **P16:** Option A: OFF refuses changes / Option B: OFF returns a Send/Cancel card sent only by screen press to normal write routes, I recommend **Option B** because voice moves nothing while OFF yet operators can tap Send.
- **P17:** Option A: browser `sessionStorage` / Option B: hub memory per Tailscale login (`identify()`), default OFF, clearing after 30min idle or restart, I recommend **Option B** because browser flags enforce nothing; the hub ignores client booleans and checks its own table plus `X-Fred: 1`.
- **P18:** Option A: start inside Voice control / Option B: separate default-OFF "Start by voice" switch (needing GPIO23), I recommend **Option B** because arming an idle machine is riskier than nudging a running one.
- **P19:** Option A: "Confirm first" toggle for all edits / Option B: single-Pi edits act at once and affirm after telemetry, while big jumps (heater >20°C up, fan/spool >30%, extruder >5 RPM), all-FrED edits, and Needle guesses need read-back plus server-token confirm, I recommend **Option B** because normal edits stay fast while catching mishears and C3 errors.
- **P22:** Option A: existing `.spin` while running and `.fresh` on done (C6) / Option B: new top-edge animated bar, I recommend **Option A** because `base.css` keeps one calm look with reduced motion built in.
- **P24:** Option A: wire LLM adapter tonight / Option B: answer live state with no model and show "I didn't get that" plus 3 example buttons until the cluster returns (C4), I recommend **Option B** because the cluster is down now and skipping dead calls avoids timeouts.
- **P25:** Option A: apply "all FrEDs" edits at once / Option B: allow on cores in contact after read-back and server-token confirm, I recommend **Option B** because one mishear hits four machines.
