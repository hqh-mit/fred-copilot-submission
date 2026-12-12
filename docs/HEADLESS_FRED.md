# Headless FrED: running the LLM on the FrED Pis while they still make fibre

Status: **approved by Hung (4 Dec 2026); steps 1–4 built and tested on fake hardware; not yet installed or run on a
FrED.** Mockup of the dashboard panel: [docs/mockups/fred-panel.html](mockups/fred-panel.html).

## Build status (4 Dec 2026)

| Step | Where | State |
|---|---|---|
| 1. `fred-core` + safety guard | PR #7 | Built; fake hardware only. Watchdog (systemd `WatchdogSec=2`), stock-app check, latched over-temperature cutoff (200 °C since 7 Dec, adjustable), no-reading trip, no-temperature-rise trip (50 % duty for 120 s with under 5 °C rise; guesses to tune), 2 s lost-link cutoff, mode locked while armed or running, spool-encoder warning. |
| 2. Dashboard FrED tab | PR #8 | Built; tested against a practice hub with real `fred-core` on fake hardware. Mode change refused unless every FrED is idle or tripped; after a hub restart nothing is sent to a Pi until its telemetry arrives. |
| 3. Model kept off core 0 | PR #8, `deploy/fred-model.slice` | Built: the model runs on cores 1–3 only. **Memory caps are ignored on Raspberry Pi OS** (it boots with `cgroup_disable=memory`; checked on hung-pi) until `cgroup_enable=memory` is added and the Pi rebooted. |
| 4. Diameter on host-pi | PR #8, `fleet/hub/host_vision.py` | Built; tested with made-up frames. Not installed on host-pi. |

Still to do, in order: bench run on one FrED with the 12 V supply unplugged; load test (model on cores 1–3 of all
four Pis while `fred-core` runs: core-0 loop period, memory, Pi temperatures); Pi cooling; first heated run.

From the review of this proposal, still open: mode 1 keeps its last settings if the hub drops out (30 Nov decision,
unchanged); any client allowed to publish on `fred/<pi>/core/setpoints` can change settings, though not start the
heater (only the hub may send Start, and only for host-pi's touchscreen), so the broker logins and the tailnet are the protection; the "controls on
host-pi" option below is not built.

## Why

The smartest model we can run needs the CPU and memory of all four FrED Pis. Today the stock FrED app runs on the same
Pis as a desktop program: plots, camera views and the control loops share one window. Under a model that fills all
four cores, the heater loop slows down; real logs already show it going from 0.18 s to 0.70 s per cycle. The Pis
also run hot: in the 3 Dec 9B test, hung-pi touched the 85 °C hard limit and isaac-pi and baran-pi reached
83–84 °C.

The fix is to split the FrED app in two:
- a small **headless core** on each FrED Pi, which drives the hardware and keeps it safe;
- the **screen** (plots, setpoints, camera view), which moves into the fleet dashboard on host-pi.

Then the model can have almost the whole Pi.

## Three modes

| | 1. Normal | 2. Shared big model | 3. One model per machine |
|---|---|---|---|
| Model | none, or calls the cluster | one model split over the 4 FrED Pis (Qwen3.5 9B today; Swift 27B at 3.5 bits later) | each FrED Pi runs its own small model (Qwen3.5 4B) |
| Intelligence (GPQA, no thinking; estimated after compression) | — | 9B: 73–76; 27B: ~74–79 | 4B: ~64–69 |
| Speed | — | 9B **measured**: ~2 tokens/s writing, ~2.4 tokens/s reading | 4B on one Pi, **estimate**: ~1 token/s |
| Answers at once | — | 1 | 4, one per machine |
| If the switch fails | — | no model | each machine keeps its own copilot |
| Vision runs on | each FrED Pi | host-pi | host-pi |
| FrED Pi runs | full FrED app with its window | headless core (core 0) + model (cores 1–3) | headless core (core 0) + model (cores 1–3) |

In every mode host-pi never serves or computes the model (Hung, 4 Dec): it keeps the hub, broker, kiosk and voice.
Mode 3 memory, estimate: the 4B uses about 2.3 GB on one Pi with the word table left on disk (patch in
`llm/dllama-patches/`), leaving about 1 GB for the core and the OS.

## What runs where

**On each FrED Pi: `fred-core`.** Headless; one process, pinned to CPU core 0 at high priority, so the model cannot
starve it. It does:
- reads the thermistor (MCP3008) and the encoder;
- drives the heater, fan, spool motor and extruder outputs;
- runs the temperature control loop (PID) locally. It costs almost nothing, so this is the default; see the option
  below for running it on host-pi while a model runs;
- publishes telemetry to the hub at 2 Hz;
- captures camera frames. In mode 1 it also measures the diameter; in modes 2–3 it sends 2 frames/s (JPEG, about
  60 KB/s) to host-pi, which measures the diameter;
- runs the **safety guard**, which is always local and holds in every mode:
  - **Over-temperature cutoff.** Heater off at a hard limit (200 °C since 7 Dec; the setpoint goes up to 150 °C), judged on the
    average of the last 2 s of readings because the sensor spikes. It stays latched until a human clears it, 20 °C
    below the limit. The stock code has no cutoff at all.
  - **Adjustable limits.** On host-pi's touchscreen, tap a FrED, then **Limits**: the cutoff (100–200 °C), how many
    unreadable sensor readings trip, the no-temperature-rise trip, the hub timeout, and the spool jam current and time.
    Two presses save them to one FrED or all four. Each FrED keeps its own across restarts, and refuses values outside the ranges.
  - **Spool jam (8 Dec).** If the spool motor's current (INA219) stays at or above the **Jam current** for the
    **Jam time** (1 s unless changed, 0.5 to 10 s; one dip below starts the count again), everything goes off and stays latched until cleared. The first 2 s after the spool starts or is turned up 5 % or
    more are ignored. **Off (0) until set**, and untested on a real motor. Set it per FrED: run the spool, read its
    current, and pick a value well above it (and above a paper-drag reading, if doing the paper test). To check it
    fires without jamming anything, set the limit just below the running current. If the sensor stops answering the
    spool keeps running and an error event says the jam stop is blind. A motor draws less at low power, so a limit
    set at one power may miss a jam at a much lower one.
  - **Lost link.** In modes 2–3, if no setpoint heartbeat has arrived from host-pi for 2 s, the heater and motors
    turn off. *This overrides the 30 Nov decision that a FrED holds its last settings when the hub drops out.*
  - **Start** only after two presses on host-pi's touchscreen, within 10 s (7 Dec decision; no button on the FrED).
    Start switches on the heater only. Fan, spool and extruder each wait for their own **On** (host-pi's
    touchscreen); each part's **Off** is one press from the touchscreen or dashboard, and keeps its level.
  - **Stop** (fleet Stop, STOP ALL, or the 12 V switch) always works and needs no model.

**On host-pi, in the fleet dashboard:** the FrED panel (plots, setpoints, camera view, Start/Stop), vision in modes
2–3, logging, and the mode switch. The existing `fleet/agent/fred_agent.py` stays as it is (telemetry, Stop,
its own start still waits for a GPIO23 button, so the stock app can't be started remotely). `fred-core` sits next to it and uses the same broker and topic layout.

### Option: controls on host-pi while a model runs (Hung, 4 Dec)

Hung asked that this stay possible: in modes 2–3, host-pi may also run the control loops (temperature PID, spool
and extruder speed), and the FrED Pi keeps only the safety guard. This overrides the 30 Nov decision for those
modes only. In mode 1 the controls stay on the FrED Pi.

- **On the FrED Pi, always local and cheap:** the over-temperature cutoff (latched), the open/short thermistor
  check, a cap on heater duty, the setpoint limits below, the 2 s lost-link cutoff, two-press Start and
  Stop. The guard reads the thermistor itself; it never trusts host-pi for the temperature it acts on.
- **On host-pi:** the PID and speed loops at 10 Hz, sending outputs (heater duty, motor speeds) in place of
  setpoints. Each message carries a sequence number; the FrED Pi applies only fresh ones and clamps them.
- **What it costs:** one wired hop each way (under 1 ms on the switch) and one more thing that can stall. The
  heater's thermal response takes tens of seconds, so a 0.1 s loop over the network is not the limit.
- **What it saves:** very little. The PID itself costs about as much as the guard; the heavy parts (screen, plots,
  vision) already move to host-pi in modes 2–3. Use it only if a measurement shows core 0 can't keep its loop period
  while the model runs.

## Measured: host-pi load for vision (4 Dec, 03:15)

The stock diameter steps from `fiber_camera.camera_feedback` (decode JPEG, crop, erode/dilate ×2, blur, threshold,
Canny, HoughLinesP) on host-pi, with **made-up** 640×480 frames (62 KB JPEG), not real camera pictures. The kiosk,
hub and broker were running.

| Load | host-pi busy (all 4 cores, everything) | Time per frame (median) |
|---|---|---|
| One frame | — | 8 ms of one core |
| 4 cameras × 2 frames/s (this plan) | 9 % | 31 ms |
| 4 cameras × 10 frames/s | 16 % | 13 ms |

About 48 MB of memory per camera process. Voice (speech-to-text) takes about 3 cores for about 10 s per sentence,
so diameter readings may lag while someone talks; Hung judged that acceptable. Note: with OpenCV 5, `HoughLinesP`
returns an (N, 4) array, so the stock `x0, _, x1, _ = line[0]` crashes (FMEA S14). `fleet/core/vision.py` in
PR #7 already reshapes to (N, 4).

## Messages (MQTT, under `fred/<pi>/`)

| Topic | From → to | Contents |
|---|---|---|
| `core/telemetry` | Pi → hub | temperature, heater duty, fan %, spool RPM, extruder RPM, diameter, guard state, core-0 load, loop period |
| `core/setpoints` | hub → Pi | target temperature, fan %, spool RPM or target diameter, extruder RPM, PID gains, a sequence number and timestamp. Re-sent every 0.5 s; this doubles as the heartbeat |
| `core/frame` | Pi → hub | JPEG frame, modes 2–3 only |
| `core/diameter` | hub → Pi | the diameter that host-pi measured, modes 2–3 |
| `core/event` | Pi → hub | cutoff tripped, link lost, camera lost, mode changed |

`fred-core` checks every incoming setpoint against fixed limits (the same ranges as the stock app: temperature
65–150 °C, fan 0–100 %, extruder 0–20 RPM, target diameter 0.30–0.60 mm) and rejects anything outside them.

## Failure handling

| What fails | What happens |
|---|---|
| host-pi or the switch drops (modes 2–3) | After 2 s with no setpoints: heater and motors off, event logged. Restart needs two new presses on the touchscreen. |
| host-pi or the switch drops (mode 1) | As today: the FrED keeps its last settings (30 Nov decision). |
| Temperature at the cutoff (200 °C unless changed) | Heater off and latched until a human clears it. |
| Thermistor reads open or short (ADC at 0 V or near 3.3 V) | Treated as over-temperature: heater off. |
| `fred-core` crashes | systemd restarts it with all outputs off. The fleet agent's Stop still works on its own (it drives the pins low itself). |
| The model takes all the CPU | It can't: the model is confined to cores 1–3 (systemd `CPUAffinity`), and `fred-core` runs on core 0 at higher priority. The loop period is published, so a slowdown shows on the dashboard. |
| Pi overheats (85 °C) | The firmware throttles. The model gets slower, but `fred-core` stays within its loop budget. Fix: heatsinks or fans on hung-pi, isaac-pi and baran-pi. |
| Camera lost | The diameter shows "Stale". Temperature control is unaffected, because it doesn't use the camera. |

## Build plan (smallest useful version first; due 9 Dec)

1. **`fred-core`** with the safety guard and MQTT. It reuses the stock `extruder.py`, `spooler.py`, `fan.py` and
   `controller.py` logic; the screen widgets they read today become a settings object. Test it with the fake
   hardware in `fleet/tests/`. Then do the first real run **with someone at the machine and the 12 V supply
   unplugged**.
2. **The dashboard FrED panel** (mockup linked above): plots, setpoints with two-press confirm, two-press Start on
   host-pi's screen, Stop always visible.
3. **The mode switch** on the dashboard, and `CPUAffinity` on the model services.
4. **Vision on host-pi** for modes 2–3. Load measured with made-up frames (above); check again with real cameras.

This is hardware code, so every step needs a human approval (CONTRIBUTING.md).

## Open questions

- **Mode 3 speed and quality:** measure one Pi running the 4B alone before choosing it over mode 2.
- **Noisy thermistor:** on hung-pi (7 Dec) single readings jump by up to about 115 °C while the true temperature is
  steady. The average stops that tripping the guard; the wiring still needs a look, and the heater loop sees the noise.
- **Encoder-based safety:** should `fred-core` also stop the spool if the encoder shows a jam?
- **The stock app:** does it stay available for mode 1 as-is, or does mode 1 also use `fred-core` with the panel?
