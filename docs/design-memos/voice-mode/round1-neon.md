# Voice Mode Design Memo — Round 1 (Neon)

Tags: **O** observed (file named), **Q** Hung (`BRIEF.md §1`), **A** assumption.

## 1. Verdict on ideas (BRIEF §1)
1. **Unify voice + text chat (Q):** **Good.** One box and parser enforce identical limits, switches, and audit logs (A).
2. **STT in, TTS out, visible UI + buttons (Q):** **Good.** Hands stay on fiber while heard words and results stay visible (O `DESIGN.md`).
3. **Command FrEDs via small model like Needle, no LLM (Q):** **Good with changes.** Run deterministic rules *first* (instant, exact); add Needle as optional Phase-2 fallback after Pi 4 benchmarks; never bypass GPIO23 start (O `fleet/core/api.py`, `PRODUCT.md`).
4. **Headless command backend if needed (Q):** **Good with changes.** `Hub.act` (`fleet/hub/hub.py`) and `CoreBridge` (`fleet/hub/core_bridge.py`) already drive hardware; add a thin hub dispatcher (`voice_exec.py`) (O).
5. **Affirm after execution + processing UI (Q):** **Good.** Show Jarvis Dash `.spin` (`base.css`) while running; affirm only after telemetry or MQTT confirmation (O `core_bridge.py`).
6. **Safety features default off with switch (Q):** **Good with changes.** Ship **Voice changes** and **Confirm first** switches **off by default**, keep **Stop by voice always on**, and keep hardware invariants (GPIO23, 160°C cutoff, roles) unswitchable (O `PRODUCT.md`, `api.py`).

## 2. Where it lives, layouts & buttons
**Laptop (≥1100 px):** **360 px docked right drawer** on *every* tab (`Fleet`, `Control`, `FrED`, `Team`), not a separate tab—operators need live charts (`today-fred.png`) or fleet cards (`today-fleet.png`) visible while speaking (A). Collapsed, a `44×44 px` **`Talk`** button and **`Copilot`** toggle sit at `#tabs`'s right edge (`index.html`).
**Phone (<700 px):** `56 px` bottom bar (`Talk`, text box, `Expand`) opening upward to half-screen; no modals, top `STOP ALL` always uncovered (O `DESIGN.md`).
**Kiosk (800×480, `kiosk.html`):** Keep the 2×2 grid and `STOP ALL` intact (`today-kiosk.png`). Add one `44×44 px` **`Talk`** button beside `STOP ALL` in `.kbar`, showing heard/status/result in `.kbar .msg` (2-line clamped, `aria-live="polite"`, O `kiosk.js:25`). No keyboard or drawer on kiosk (A).

**Controls (≥44 px touch targets, O `base.css:131`):**
- *Drawer header:* **`Voice changes: OFF/ON`** (admin/operator), **`Confirm first: OFF/ON`**, **`Speak: ON/OFF`**, **`Target`** (`Auto` tracks `fred-tab.js` `sel`, or one Pi), **`Close`**.
- *Composer:* **`Talk`** (`.hb`, `44×44 px`), text input (`Command or question…`), **`Send`** (`44 px`).
- *Contextual:* **`Stop audio`** (while speaking), **`Repeat`** (last reply), **`Undo`** (10 s after a setpoint change).

```text
LAPTOP (1440px): FrED tab + 360px drawer
+----------------------------------------+-------------------+
|[FC] FrED Copilot · 5/5 online [STOPALL]|COPILOT     [Close]|
|Fleet|Control|[FrED]|Team   [Talk][Hide]|Voice:OFF Confirm:0|
+----------------------------------------+Speak:ON Tgt:[Auto]|
|Mode:[Normal][Shared][Own]              |-------------------|
|[hung][isaac][baran][yoon]              |You(voice):        |
|+--------+ +--------+ +---------------+ |"isaac fan to 40%" |
||TEMP95°C| |CAMERA  | |SAFETY GUARD   | |[* Running]        |
||DIAM.35 | |SETPOINT| |[Start]        | |isaac-pi fan->40%  |
||MOTORS  | |Temp/Fan| |[STOP hung-pi] | |[Done][Undo][Rpt]  |
|+--------+ +--------+ +---------------+ |[Talk][Type...][>] |
+----------------------------------------+-------------------+

KIOSK (800x480): 2x2 grid + Talk in .kbar
+------------------------------------------------------------+
|[FC] 5/5 online · isaac-pi running                     03:15|
+-----------------------------+------------------------------+
|* hung-pi   24.2°C      Idle |o isaac-pi [RUNNING]    [Stop]|
|* baran-pi  11.1°C      Idle |* yoon-pi  19.7°C         Idle|
+-----------------------------+------------------------------+
|Heard "stop isaac-pi" -> isaac-pi stopped. [Talk] [STOP ALL]|
+------------------------------------------------------------+
```

## 3. Speech in (STT)
Browser records 16 kHz mono PCM WAV via Web Audio API (~60 lines JS, no libraries) and `POST`s to `/api/voice/transcribe`, forwarding to persistent local **`whisper-server`** (`127.0.0.1:8178`).
- **No browser `SpeechRecognition`:** Chrome/Edge send audio to cloud servers, breaking the no-cloud, tailnet-only rule (O `BRIEF.md §3`, `DESIGN.md`).
- **Hub USB mic (card 4, O `LENS.md`):** Serves kiosk Chromium (`127.0.0.1:8081`, secure context, O `BRIEF.md §2`). Laptops use their own mic over HTTPS Tailscale (O `PRODUCT.md`).
- **Model:** Preload **`ggml-tiny.en.bin`** (`-t 4`, ~75 MB of 2.9 GB free, O `LENS.md`), dropping load cost from the 10.2 s cold time so 2–3 s commands run in ~1–2 s (A; verify on `host-pi`). Pass `--prompt` with fleet terms (`hung-pi, isaac-pi, baran-pi, yoon-pi, FrED, spool, winding, extruder, heater, fan, diameter, RPM, percent, degrees, stop all`). Env var allows `base.en`.
- **Trigger & end:** `Talk` supports **both** tap-start/tap-stop and press-and-hold (release sends if held >400 ms; laptop `Space` hold outside inputs). Auto-stops after **1.5 s silence** post-speech or **12 s max** (A).

## 4. Speech out (TTS)
**Primary:** **Piper on `host-pi`** (`POST /api/voice/speak`, `/home/host-user/piper-env`, `en_US-lessac-medium`, O `BRIEF.md §2`) returning `audio/wav` played via `blob:` URL (add `media-src 'self' blob:` to `CSP`, `hub.py:264`). Keep replies ≤12 words (~1.5 s audio, ~1.8 s render on Pi 4, A scaled from `LENS.md`).
**Fallback:** Local browser `speechSynthesis` (`voice.localService === true` only) if Piper fails or takes >4 s.
**When it speaks:** Only when `Speak` is `ON`—default `ON` for laptop voice turns, `OFF` for typed turns, and `OFF` on kiosk (no speaker on `host-pi`, O `LENS.md`). Pressing `Talk` stops active playback immediately.

## 5. Command understanding & catalogue
**Pipeline:** **Deterministic rule parser first** (`fleet/hub/voice_parse.py`, <1 ms), **Needle 2** (`cactus-needle`) as *optional Phase-2 fallback* on `no_match`. Rules never hallucinate numbers/machines and need zero ARM64 installs tonight (A). If Needle joins later, expose ≤5 tools (`set_param`, `adjust_param`, `machine_action`, `set_mode`, `query_status`) to stay under its 5-tool cap (O `BRIEF.md §2`).

**No machine named:** (1) `Target` picker if not `Auto`; (2) `context_pi` (`sel` on FrED tab, O `fred-tab.js:52`) if online; (3) the sole `running` FrED; (4) else **refuse to guess** and ask `"Which FrED: hung, isaac, baran, or yoon?"`. `"stop all"`/`"emergency stop"` runs `stop_all` at once.

**Relative words & `"all FrEDs"`:** Standard steps match `fred-tab.js:38-42` (10% fan/spool); `"a bit"`=small, `"a lot"`=big, `"by N"` overrides. `"all FrEDs"` works for `stop_all`, `query_status`, `set_mode`, and setpoints on cores in contact (never inventing settings for silent cores, O `core_bridge.py:264`).

|Function|Args|Limits (O `api.py`)|Steps (bit/std/lot)|Examples|
|---|---|---|---|---|
|`set`/`adjust_setpoint`|`pi,temp_c,v`|`65–150 °C`|`2/5/10 °C`|`"hung heater 110"`, `"lower heater temp"`|
|`set`/`adjust_setpoint`|`pi,fan_pct,v`|`0–100 %`|`5/10/20 %`|`"isaac fans at 40%"`, `"fan off"`|
|`set`/`adjust_setpoint`|`pi,spool_pct,v`|`0–100 %`|`5/10/20 %`|`"slow down winding"`, `"spool 35%"`|
|`set`/`adjust_setpoint`|`pi,extruder_rpm,v`|`0–20 RPM`|`0.5/1/2 RPM`|`"extruder 4 rpm"`, `"slower extrusion"`|
|`set`/`adjust_setpoint`|`pi,target_diam_mm,v`|`0.30–0.60 mm`|`0.01/0.02/0.05`|`"diameter 0.40 mm"`, `"thinner fiber"`|
|`machine_action`|`pi,stop`|all roles|—|`"stop isaac-pi"`, `"shut down hung"`|
|`stop_all`|none|all roles|—|`"stop all"`, `"emergency stop"`|
|`machine_action`|`pi,start\|cancel\|clear_trip`|ops; start=GPIO23|—|`"arm hung"`, `"clear trip baran"`|
|`machine_action`|`pi,snapshot\|checks`|snap:all; chk:ops|—|`"photo hung-pi"`, `"run checks yoon"`|
|`set_mode`|`normal\|shared\|own`|ops; all 4|—|`"switch to normal mode"`|
|`query_status`|`pi\|all,metric`|all roles, no LLM|—|`"what's running"`, `"isaac temp"`|

## 6. Safety & confirmation
- **Off by default (Q):** Two **per-person** switches (`sessionStorage`), `admin`/`operator` only:
  1. **`Voice changes: OFF`** — blocks setpoints, mode, start/arm, clear_trip via voice/chat until `ON`; auto-offs after 30 min idle or tab close.
  2. **`Confirm first: OFF`** — when `ON`, reads back changes and waits for `"yes"` or `Confirm`. When `OFF`, changes act at once and affirm after execution (O `LENS.md` A2).
- **Stop by voice: always ON** for every role, ignoring switches (O `PRODUCT.md`).
- **Mishears:** Card prints heard text + parsed values; `validate_setpoints` (`core_bridge.py:241`) rejects out-of-range numbers; jumps >15°C or >35% show an amber warning + **10 s `Undo`** button (or `"undo"` by voice).
- **Kiosk & viewer:** Server-enforced by `identify()` (`hub.py:58`). Status, photo, and `Stop`/`STOP ALL` work; writes return `Refused` (O `common.py:66-67`).

## 7. Feedback states & "success"
Each turn renders one Jarvis Dash card (no motion under `prefers-reduced-motion`, O `base.css:126`):
**Listening** (`--now` border + level bar) → **Transcribing** (`.spin`) → **Understood** (transcript + chip) → **Running** (`.spin`) → **Done** (`.fresh` pulse, summary, `Undo`, TTS) / **Failed** (amber `--amb`) / **Refused** (role, limit, or switch off).

**What "Done" means:**
- *Setpoints:* Publish `core/setpoints`, wait ≤`2.0 s` for `fred-core` telemetry (`0.5 s` rate, O `api.py:20`) with `seq >= sent_seq`. If `idle`: `"Saved 40% on isaac-pi (idle; applies on Start)"` (O `BRIEF.md §2`). Unconfirmed after 2 s shows amber `"Sent, awaiting confirmation"`.
- *Requests (`stop`/`start`/`cancel`/`clear_trip`) & agent actions:* Wait for MQTT `reply` (`core_bridge.py:292`, `hub.py:216`). For `start`: `"Armed hung-pi: press green button within 30 s"`.
- *`stop_all`:* Call `Hub.stop_all` + `core.request(stop)`; confirm all 4 or name unconfirmed Pis + `"use the 12 V switch"`.

## 8. Non-command chat
1. **Live data Q&A (zero LLM):** Status, temps, diameters, setpoints, trips, offline/stale Pis, recent actions answer from `hub.view()` + `hub.core.view()` in <10 ms, naming each source (O `PRODUCT.md`).
2. **General chat:** Forward to `copilot-adapter` (`http://127.0.0.1:9991/v1/chat/completions`, O `tool_adapter.py:10`) with a read-only fleet summary and **no write tools** (`20 s` timeout).
3. **LLM down/busy:** Return `{kind:"chat_unavailable"}` and show a grey card: `"Chat model offline. Live status and FrED commands still work."`

## 9. Build plan, risks, security & builder split
**Ships tonight (`host-pi`):** `whisper-server` (`tiny.en`), Piper wrapper, rule parser + executor, live Q&A + adapter fallback, desktop/phone drawer, kiosk `Talk`, `[voice]`/`[text]` audit tags, fake-hub tests.
**Phase 2:** `cactus-needle` Pi 4 fallback trial; USB speaker on `host-pi`; `fred-core` deploy on real Pis (human + 12 V unplugged, O `BRIEF.md §2`).

**Endpoints (POSTs need `X-Fred: 1`, O `hub.py:332`):**
- `GET /api/voice/health` → `{whisper,piper,llm}`.
- `POST /api/voice/transcribe` → `audio/wav` (**2 MB** cap ≈60 s; JSON stays 64 KB, O `hub.py:336`) → `{ok,text,ms}`.
- `POST /api/voice/command` → `{text,via,context_pi,allow_changes,confirm_first,confirmed}` → `{ok,status,parsed,reply,speak,undo}`.
- `POST /api/voice/speak` → `{text}` (≤240 chars) → `audio/wav`.

**Risks & security:** `Semaphore(1)` around Whisper and Piper prevents Pi 4 OOM; Whisper down disables only `Talk`; denied mic shows inline hint; absent `fred-core` tonight returns `"No contact with fred-core on <pi>"` while status and `Stop` work live (O `BRIEF.md §2`). Roles stay server-enforced (`hub.py:58`).

**Parallel builder split (disjoint files, <950 lines each):**
- **B1 (Parser/Exec):** `fleet/hub/voice_parse.py`, `fleet/hub/voice_exec.py`, `fleet/tests/test_voice_parse.py`.
- **B2 (Speech/Hub):** `fleet/hub/voice_speech.py`, `fleet/hub/hub.py` (4 routes + `media-src 'self' blob:`), `deploy/whisper-server.service`, `fleet/tests/test_voice_api.py`.
- **B3 (Web UI):** `fleet/hub/static/voice.js`, `fleet/hub/static/voice.css`, `fleet/hub/static/index.html`, `fleet/hub/static/app.js`.
- **B4 (Kiosk UI):** `fleet/hub/static/kiosk.js`, `fleet/hub/static/kiosk.html`, `fleet/hub/static/kiosk.css`.
