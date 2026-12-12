/* Contextual (?) circle buttons with a single floating viewport-clamped popover.
   Works identically on desktop click, keyboard, mobile touch, and host-pi's 800x480 kiosk. */
import { h } from "./util.js";

export const HELP = {
  header_overview: {
    tag: "ARCHITECTURE · 3-TIER SELF-IMPROVING LOOP",
    title: "FrED Copilot — Fleet Control & Local 27B AI",
    body: [
      "Controls four MIT FrED filament extruders (fred-1..fred-4) coordinated by host-pi, with zero cloud dependency.",
    ],
    items: [
      ["Tier 1 (<1 ms)", "Hardwired safety guard on each Pi — thermal cutoff, two-press start on the host-pi screen, instant STOP."],
      ["Tier 2 (<1 ms)", "Deterministic fast rules & learned guards running locally on every FrED Pi."],
      ["Tier 3 (27B)", "Pooled 4-Pi local LLM (Swift 1.5 Qwen 3.8 27B) that diagnoses novel faults and drafts new Tier 2 rules."],
    ],
    note: "Click any (?) circle across the UI to inspect what a panel or control does.",
    noteKind: "info",
  },
  ai_line: {
    tag: "MODEL · WHAT THE AI IS DOING",
    title: "AI line",
    body: [
      "Shows what the model on the Pis is doing right now: reading your question, gathering facts, checking a fix, or writing its answer.",
      "Press it to open the Advisor and see each step.",
    ],
    items: [
      ["reading · 2:10", "The model is taking in the question (it sends nothing yet). The clock is how long this question has run."],
      ["busy: <test>", "A queued test is using the Pis, so the model is not answering a check. The test name is shown."],
      ["not answering", "The model is off, loading, or can't be reached."],
    ],
    note: "The strip is lit only by what the hub knows: it checks the model every 30 s.",
  },
  fleet_card: {
    tag: "FLEET · ONE MACHINE",
    title: "Machine card",
    body: [
      "One FrED's health in one place: its state word, temperature and the Pi's own load.",
      "Open → goes to that machine's full page. Details shows the wired link, Wi-Fi, Tailscale, camera, uptime and agent.",
    ],
    items: [
      ["Temperature", "From the thermistor on the heater block, with the voltage the Pi read. The line under it is the recent history."],
      ["CPU / Memory / Disk", "The Pi's own load, not the extruder's. The bar goes amber or red when it is too hot, too full or slowed."],
      ["Power", "Which parts are on (heater, fan, spool, extruder), or a Pi power warning such as low voltage or heat slowing."],
      ["Last stop", "When this machine last stopped, or none since the agent started."],
    ],
  },
  kiosk_tile: {
    tag: "HOST-PI SCREEN · ONE MACHINE",
    title: "Machine tile",
    body: [
      "The big number is the nozzle temperature. The word at the bottom right is the machine's state. Tap the tile for its controls.",
      "A Stop button shows on every machine that is not known to be idle, including when the link is lost.",
    ],
    items: [
      ["Running / Armed", "Running: something is switched on. Armed: first Start press made, waiting for the second."],
      ["Tripped", "A safety stop fired. Look before restarting."],
      ["Stale / No data / Offline", "The screen is not getting fresh readings, so it can't say the machine is off. Stop stays available."],
      ["CPU", "The Pi's own temperature. Amber past 80 °C."],
    ],
  },
  kiosk_bar: {
    tag: "HOST-PI SCREEN · BOTTOM BAR",
    title: "Bottom bar",
    body: [
      "The message on the left is what was just done or said, or a warning that no tile shows (for example Pis slowed by heat).",
      "Vol sets the speaker, Talk turns voice on, and STOP ALL stops every machine with one press.",
    ],
    note: "STOP ALL needs no confirmation and is never covered by this help layer.",
  },
  tabs_nav: {
    tag: "NAVIGATION",
    title: "Sections",
    body: [
      "Fleet: every machine at a glance. FrED: one machine's controls and limits. Advisor: ask the 27B model. Learnings: what the project has found.",
      "Tools holds Control, Tests, Storage, Doctor and Team.",
    ],
  },
  kiosk_menu: {
    tag: "HOST-PI SCREEN · SECTIONS",
    title: "Section menu",
    body: [
      "Home is the four machine tiles. The menu opens the other sections: Fleet, FrED, Advisor, Learnings, Control, Storage, Team, Tests. Highlights (the learned report) opens only when every machine is idle.",
      "STOP ALL stays on screen in every section.",
    ],
  },
  party_mode: {
    tag: "SHOWCASE · LIGHTS ONLY",
    title: "Party Mode",
    body: [
      "A show for demos: falling confetti, a short tune, and the screens changing colour in step with the light sticks on the FrEDs. Nothing else on a FrED moves or heats.",
      "Press Party on the touchscreen, or the globe button on a laptop.",
    ],
    note: "Safety invariant: Party Mode never touches heaters, fans, or motors, and any fault or trip immediately overrides the LEDs with bright flashing RED.",
  },
  stop_all: {
    tag: "TIER 1 · EMERGENCY STOP",
    title: "STOP ALL",
    body: [
      "Immediately stops the FrED app and fred-core outputs on every machine, driving heater, fan, spool, and extruder pins LOW with one click (no confirmation prompt).",
    ],
    note: "Software stop is fast, but the physical 12 V power switch on each machine remains the hard hardware e-stop.",
  },
  led_strip: {
    tag: "HARDWARE · 8-LED NEOPIXEL (GPIO18)",
    title: "Production Status LED Indicator",
    body: [
      "Mirrors the physical 8-LED Adafruit 1426 NeoPixel stick on each FrED Pi. Higher-priority alerts always override lower states:",
    ],
    items: [
      ["Red Strobe", "Fault, safety trip, or stale hub link — overrides everything (including Party Mode)."],
      ["Amber Pulse", "Tier 2 fast rule just intervened automatically (<1 ms)."],
      ["Violet Scan", "Tier 3 pooled 27B cluster is actively diagnosing or streaming."],
      ["Blue Pulse", "Armed — waiting for the second Start press on the host-pi screen."],
      ["Orange Sweep", "Heating up toward target extrusion temperature."],
      ["Amber Drift", "Running, but filament diameter is drifting outside target tolerance."],
      ["Green Flow", "Running steady and in-spec (healthy extrusion)."],
      ["Dim Cyan", "Idle & ready heartbeat (center LEDs gently pulse so you know the Pi is alive)."],
    ],
  },
  host_pi: {
    tag: "COORDINATOR · HOST-PI",
    title: "host-pi Hub & Touchscreen",
    body: [
      "Runs the web hub, 800×480 public lab touchscreen, voice/chat router, room camera, and coordinates the 4 FrED Pis over the lab switch and Tailscale.",
      "It does not extrude filament itself — its telemetry tracks hub CPU, disk, memory, and power health.",
    ],
  },
  fred_mode: {
    tag: "FLEET MODEL MODE",
    title: "Normal vs. Shared Model vs. Own Model",
    body: [
      "Controls how camera frames and hub link watchdogs behave across the four FrED Pis:",
    ],
    items: [
      ["Normal", "Each FrED measures diameter from its own camera locally; losing the hub keeps last settings."],
      ["Shared model", "One 27B model pooled across the 4 FrED Pis; camera frames go to host-pi; 2 s hub-loss watchdog turns outputs off."],
      ["Own model", "Each FrED Pi runs its own small local model; camera frames go to host-pi; 2 s hub-loss watchdog active."],
    ],
    note: "Switching mode requires operator/admin confirmation; running machines keep running cleanly.",
  },
  fred_compare: {
    tag: "LIVE COMPARISON",
    title: "4-FrED Fleet Strip",
    body: [
      "Shows live temperature, filament diameter, state, and the 8-LED status mirror for all four FrEDs side by side.",
      "Click any tile to focus full controls, charts, and setpoints for that specific machine.",
    ],
  },
  fred_temp: {
    tag: "THERMAL LOOP · 2 HZ",
    title: "Nozzle Temperature & Heater",
    body: [
      "Displays filtered thermistor temperature (°C) against your target setpoint over the last 10 minutes, plus live heater PWM duty cycle.",
    ],
    note: "Tier 1 safety guard trips and latches at this FrED's maximum temperature (200 °C unless changed on the host-pi touchscreen) or on a thermistor open/short. A trip clears only 20 °C below the maximum.",
  },
  fred_diam: {
    tag: "OPTICAL SENSING · 2 HZ",
    title: "Filament Diameter",
    body: [
      "Tracks live optical camera measurement of extruded filament diameter (mm) against the target setpoint (typical spec: 0.35–0.45 mm).",
      "Sustained drift triggers amber LEDs, Tier 2 fast corrections, or a Tier 3 root-cause diagnosis.",
    ],
  },
  fred_motors: {
    tag: "ACTUATION",
    title: "Motors & Cooling Fan",
    body: [
      "Live readback of spool wind-up RPM / power %, extruder feed RPM, cooling fan %, and fred-core's control loop period.",
      "Spool speed pulls the molten filament thinner or thicker; fan speed locks diameter as filament cools.",
    ],
  },
  fred_camera: {
    tag: "VISION",
    title: "Live Optical Diameter Camera",
    body: [
      "Latest frame captured by this FrED Pi's camera, used by fred-core to measure filament width in real time.",
    ],
  },
  fred_setpoints: {
    tag: "DIRECT CONTROL",
    title: "Per-FrED Setpoints",
    body: [
      "Tune all five machine parameters with −/+ nudge buttons or by typing an exact number directly into any field:",
    ],
    items: [
      ["Temperature", "65–150 °C nozzle PID target."],
      ["Target diam", "0.30–0.60 mm closed-loop filament goal."],
      ["Spool power", "0–100% take-up motor drive."],
      ["Extruder", "0–20 RPM feed stepper speed; − and + move 0.1 up to 1 RPM, then 0.5. Direction button: turns it the other way; only while it is off."],
      ["Fan", "0–100% filament cooling fan."],
    ],
    note: "Amber highlights unsent edits. Sending uses a 2-press confirm (Send… → Send) so accidental clicks never change a live machine.",
  },
  fred_guard: {
    tag: "TIER 1 · ON-PI SAFETY",
    title: "Safety Guard & Physical Start",
    body: [
      "Runs directly inside fred-core on the FrED Pi itself — so safety trips still fire even if Wi-Fi drops or the hub crashes.",
    ],
    items: [
      ["Start", "Two presses within 10 s: the heater starts on the second, nothing else. Only on the host-pi touchscreen."],
      ["On / Off", "Each part has its own. On works after Start, from the host-pi screen. Off is one press."],
      ["STOP", "Single-press, no confirm — immediately kills heater and motors on this FrED."],
      ["Clear trip", "Resets a latched safety trip back to idle once the physical fault is fixed."],
    ],
  },
  fred_tier2: {
    tag: "TIER 2 · <1 MS FAST RULES",
    title: "On-Pi Tier 2 Fast Rules",
    body: [
      "Runs deterministic learned rules locally on this Pi in under 1 millisecond — no LLM wait needed once a fault pattern has been learned.",
      "When Tier 3 (27B) diagnoses a novel fault and you approve its verified rule proposal, it graduates here automatically.",
    ],
    note: "Demo tip: Toggle Tier 2 OFF to show an uncorrected fault, then toggle it ON (or approve a graduated rule) to show instant <1 ms self-correction.",
    noteKind: "info",
  },
  fred_events: {
    tag: "AUDIT TRAIL",
    title: "Recent fred-core Events",
    body: [
      "Chronological stream of arm/start requests, setpoint updates, Tier 2 interventions, and safety trips stamped with the Pi's own clock.",
    ],
  },
  tier3_overview: {
    tag: "TIER 3 · LLM ON THE 4 PIS",
    title: "FrEDge Advisor (Slow Teacher)",
    body: [
      "Runs a local model on the 4 Raspberry Pi 4s, with no cloud APIs. The Model buttons choose it: 27B (Swift 1.5 Qwen 3.8 27B) or 4B ×1, each shared by all four Pis, or 4B ×4, four separate copies (the Advisor then asks isaac-pi's copy). Every model does the same jobs (Advisor, tasks, proposals); the 4B is weaker, so check its diagnoses. Approving a proposal always needs an operator.",
      "Ask about a strange fault, paste an operator observation ('plastic leaking near nozzle'), or click a preset chip to run the full self-improving diagnostic loop.",
    ],
  },
  tier3_tools: {
    tag: "AGENT TRACE",
    title: "Steps",
    body: [
      "Shows every automated step the Advisor executes in order: reading live fleet telemetry, loading 2 Hz extrusion logs, streaming the model's answer, validating proposals against safety bounds, and replay-testing candidate rules.",
    ],
  },
  tier3_stream: {
    tag: "LIVE REASONING",
    title: "Live Thought Stream",
    body: [
      "Streams tokens live from the 4-Pi cluster as they are generated, separating internal reasoning (<think>) from the final structured JSON response so you can verify the cluster is actively thinking.",
    ],
  },
  tier3_diagnosis: {
    tag: "ROOT CAUSE",
    title: "Diagnosis",
    body: [
      "Structured root-cause summary produced by the model, including severity, affected machine(s), and total local inference time.",
    ],
  },
  tier3_proposals: {
    tag: "HUMAN-IN-THE-LOOP",
    title: "Proposed changes",
    body: [
      "The model never mutates a live machine or adds a rule on its own. Every setpoint change or new Tier 2 rule appears here first for explicit operator approval.",
      "Candidate Tier 2 rules are automatically replay-checked against stored healthy runs — any rule that causes false alarms is blocked before you can approve it.",
    ],
    note: "Approving a verified rule immediately pushes it to Tier 2 across the fleet (<1 ms response next time).",
    noteKind: "info",
  },
  tier3_rules: {
    tag: "GRADUATED MEMORY",
    title: "Active Tier 2 Fast Rules",
    body: [
      "Rules that passed replay verification and were approved by an operator. They execute in <1 ms on the Pis without waking the model.",
      "Use Remove (2-press confirm) to retire a rule during testing or reset before a demo.",
    ],
  },
  tier3_runs: {
    tag: "MODEL CONTEXT",
    title: "Recent 2 Hz Runs (Model Input)",
    body: [
      "Compact telemetry summaries from recent extrusion runs automatically attached to every 27B Advisor prompt so the model reasons over real sensor history.",
    ],
  },
  learnings_overview: {
    tag: "FLEET KNOWLEDGE",
    title: "Learnings & Versioned Findings",
    body: [
      "Stores engineering findings, benchmark results, charts, and operator notes with full version history so the team tracks what improved and why.",
    ],
  },
  control_machines: {
    tag: "OPERATIONS",
    title: "Machine Services & Remote Access",
    body: [
      "Stop a FrED, run health checks, view logs, and copy SSH or VNC addresses over Tailscale. Starting is on the host-pi screen.",
    ],
  },
  control_actions: {
    tag: "AUDIT LOG",
    title: "Recent Fleet Actions",
    body: [
      "Tracks who ran each stop, restart, or check across the fleet and whether every Pi confirmed the action.",
    ],
  },
  doctor_room: {
    tag: "ROOM VIEW · HOST-PI",
    title: "Doctor — Room Camera & Audio",
    body: [
      "Streams host-pi's wide room camera and microphone so remote teammates can see and hear the lab bench while debugging hardware.",
    ],
  },
  doctor_captures: {
    tag: "REPLAY",
    title: "Saved Room Captures",
    body: [
      "Short recorded clips from host-pi stored for post-run inspection and demo verification.",
    ],
  },
  storage_disk: {
    tag: "CAPACITY",
    title: "Pi Free Disk Space",
    body: [
      "Tracks SD card headroom on each Pi. Amber below 5 GB free because each Pi's 27B model shard needs ~4.4 GB plus ~1 GB scratch space.",
    ],
  },
  storage_labels: {
    tag: "HYGIENE",
    title: "What Is On Each Pi",
    body: [
      "Inventories large folders on every Pi using .label files so model weights, datasets, and logs stay organized and duplicate files are easy to spot.",
    ],
  },
  tests_queue: {
    tag: "SCHEDULER",
    title: "Serialized Pi Test Queue",
    body: [
      "Prevents benchmarks and distributed 27B LLM tests from colliding on the same Pis. If a test crashes and leaves a Pi dirty, the queue pauses until restored.",
    ],
  },
  team_todos: {
    tag: "COORDINATION",
    title: "Team Todo Manager",
    body: [
      "Shared task list synced with the lab hub, tagging items that require someone physically at a Pi vs. remote software work.",
    ],
  },
  voice_dock: {
    tag: "COPILOT DOCK",
    title: "Voice & Text Fleet Commands",
    body: [
      "Hold or tap Talk (or type a message) to query any FrED, adjust setpoints, toggle Tier 2, clear a trip, trigger the 27B Advisor, or issue stops — e.g. 'heater on hung-pi to 110', 'enable Tier 2 on isaac-pi', or 'ask 27B advisor why hung-pi drifted'.",
      "Changes require Send confirmation while Voice control is OFF (and risky actions always ask confirmation), with a 10 s Undo button after sending.",
    ],
  },
  kiosk_overview: {
    tag: "HOST-PI TOUCHSCREEN",
    title: "Public Lab Screen Guide",
    body: [
      "Live status and direct touchscreen control for all four FrED machines right at the lab bench:",
    ],
    items: [
      ["Tap any tile", "Opens full touch controls (−/+ for all 5 settings, On/Off for each part, Start, Stop, Clear trip, Tier 2 ON/OFF)."],
      ["Talk button", "Press once and just talk; press again to stop. A command is just said; only 'question' and 'task' need their word first. Small changes run at once, big ones and Start wait until you say confirm. Say louder or quieter for the speaker."],
      ["When it isn't sure", "It asks instead of acting: 'What number?', 'Which one?', 'Which FrED?', or 'Not sure I got that', then waits for your confirm. Stop and Off never wait. For spool speed, 'winding' is heard best."],
      ["Questions", "Start with 'question', then ask, in one breath or with a pause. If you forget, 'why …' or 'what did we …' still works when a record matches, and the screen reminds you. Records from the team's learning log come up; no model writes an answer. Tap one to open it. Commands still work."],
      ["Tasks", "Say 'task' and then what you want worked out, or press Send to 27B under a question (or say 'send it'). The 27B works for a long while, then its answer comes up and is read aloud. Approving anything it proposes needs a laptop."],
      ["Trips", "The speaker says which FrED tripped and why."],
      ["Vol − / Vol +", "Speaker volume."],
      ["8-LED bar", "Mirrors each FrED's physical NeoPixel strip (Red = fault, Amber = Tier 2/drift, Green = in-spec)."],
      ["Start", "Press Start twice on this screen, or with Talk on say 'start hung pi' and then 'confirm'."],
      ["Parts", "Heater, fan, spool, stepper (the extruder). '<part> on' or 'off', '<part> at <number>', then a FrED or 'all pis': 'fan on hung pi', 'heater at 100 C on all pis', 'stepper at 50 percent' (50 percent is 10 RPM). Fan, spool and stepper need the FrED started first; spool and stepper also need a level above 0."],
      ["Say more at once", "'start all', 'start all except isaac', 'start hung pi with fan and extruder', 'heater and fan off on all', 'turn off everything'. One confirm for the whole sentence."],
      ["See things by voice", "'show storage' (any tab), 'show hung pi', 'show limits', 'show the warnings on yoon pi', 'show help', 'show learned', 'go down', 'go up', 'back', 'close', 'show machines'."],
      ["Do the rest by voice", "'clear trip', 'dismiss the warning', 'cancel the start', 'take a photo of all', 'enable tier two on yoon pi', 'raise the fan and spool on yoon pi', 'go to sleep' (Talk off)."],
      ["Safety limits by voice", "'set the max temperature to 180 on hung pi' or 'what is the hub timeout on yoon pi'. A new limit is saved only when you say 'save it'."],
      ["STOP ALL", "Always pinned at the bottom right — one tap cuts heater and motors on all 4 FrEDs."],
    ],
  },
  kiosk_fred_controls: {
    tag: "TOUCH CONTROL SHEET",
    title: "Controlling This FrED",
    body: [
      "Use the large − / + buttons to adjust Temperature, Diameter, Spool, Extruder, and Fan, then tap Send twice to push your edits to fred-core.",
      "Press Start twice: only the heater switches on. Then use On and Off beside Spool, Extruder, Fan and Heater.",
      "Toggle Tier 2 ON/OFF anytime, or hit the red STOP button for an immediate single-tap halt of everything.",
      "Limits opens this FrED's safety limits.",
      "The Extruder button (⇄) turns the extruder the other way. It works while the extruder is off, and the FrED remembers it.",
      "The coloured status button matches the lights. Tap it (or the lights) to read what is wrong and recent faults.",
    ],
  },
  kiosk_limits: {
    tag: "SAFETY LIMITS",
    title: "When This FrED Shuts Itself Off",
    body: [
      "Max temp: everything goes off when the average of the last 2 seconds of readings reaches it. One spike is ignored.",
      "Sensor fault: unreadable temperature this many times in a row. No-rise: heater working hard but not warming.",
      "Hub timeout: Shared and own modes only. Save to this FrED, or give all four the values shown. Two presses.",
    ],
    note: "The 12 V switch is the real emergency stop.",
  },
};

let popEl = null;
let anchorEl = null;
let boundGlobal = false;

function closePop() {
  if (popEl) { popEl.remove(); popEl = null; }
  if (anchorEl) {
    anchorEl.setAttribute("aria-expanded", "false");
    anchorEl = null;
  }
}

function positionPop() {
  if (!popEl || !anchorEl || !anchorEl.isConnected) { closePop(); return; }
  const r = anchorEl.getBoundingClientRect();
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 10;
  const pr = popEl.getBoundingClientRect();
  const pw = pr.width || 320;
  const ph = pr.height || 180;

  let top = r.bottom + 8;
  if (top + ph > vh - pad && r.top - 8 - ph >= pad) {
    top = r.top - 8 - ph;
  } else if (top + ph > vh - pad) {
    top = Math.max(pad, vh - pad - ph);
  }
  let left = r.left + r.width / 2 - pw / 2;
  left = Math.max(pad, Math.min(vw - pad - pw, left));

  popEl.style.top = `${Math.round(top)}px`;
  popEl.style.left = `${Math.round(left)}px`;
}

function bindGlobals() {
  if (boundGlobal) return;
  boundGlobal = true;
  document.addEventListener("pointerdown", (e) => {
    if (!popEl) return;
    if (popEl.contains(e.target) || (anchorEl && anchorEl.contains(e.target))) return;
    closePop();
  }, true);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && popEl) {
      const prev = anchorEl;
      closePop();
      if (prev && prev.isConnected) prev.focus();
    }
  });
  window.addEventListener("resize", () => { if (popEl) positionPop(); });
  window.addEventListener("scroll", () => { if (popEl) positionPop(); }, true);
}

// The words of one help entry (the floating box here and the card in help-layer.js show the same text).
export function helpBody(entry) {
  const paragraphs = Array.isArray(entry.body) ? entry.body : (entry.body ? [entry.body] : []);
  const list = Array.isArray(entry.items) && entry.items.length
    ? h("ul", { class: "htip-list" }, ...entry.items.map(([k, v]) => h("li", null, h("b", null, k), h("span", null, v))))
    : null;
  const note = entry.note
    ? h("div", { class: "htip-note" + (entry.noteKind === "info" ? " info" : "") }, entry.note)
    : null;
  return [...paragraphs.map((t) => h("p", null, t)), list, note];
}

function openPop(btn, entry) {
  bindGlobals();
  const same = anchorEl === btn && popEl;
  closePop();
  if (same) return;

  const closeBtn = h("button", {
    class: "htip-close", type: "button", "aria-label": "Close help",
    on: { click: (e) => { e.stopPropagation(); closePop(); } },
  }, "×");

  popEl = h("div", { class: "htip-pop", role: "dialog", "aria-label": entry.title || "Help" },
    h("div", { class: "htip-head" },
      h("div", { class: "htip-titlewrap" },
        entry.tag ? h("div", { class: "htip-tag" }, entry.tag) : null,
        h("h3", { class: "htip-title" }, entry.title || "About this feature")),
      closeBtn),
    h("div", { class: "htip-body" }, ...helpBody(entry)));

  anchorEl = btn;
  btn.setAttribute("aria-expanded", "true");
  document.body.append(popEl);
  positionPop();
}

// Talk's "close": true if a help box was open.
let layerCloser = null;       // help-layer.js: closing help also switches the layer off
export function onCloseHelp(fn) { layerCloser = fn; }
export function closeHelp() {
  const open = Boolean(popEl) || Boolean(layerCloser && layerCloser());
  closePop();
  return open;
}

export function helpBtn(key, opts) {
  const entry = typeof key === "string" ? HELP[key] : key;
  if (!entry) return null;
  const extraCls = opts && opts.cls ? " " + opts.cls : "";
  const btn = h("button", {
    class: "htip-btn" + extraCls,
    type: "button",
    "aria-label": `Help: ${entry.title || key}`,
    "aria-expanded": "false",
    title: `What is ${entry.title || "this"}? Click for details`,
    on: {
      click: (e) => {
        e.preventDefault();
        e.stopPropagation();
        openPop(btn, entry);
      },
    },
  }, "?");
  btn._helpEntry = entry;      // the help layer reads it
  return btn;
}

export function wireHelpAttrs(root = document) {
  for (const el of root.querySelectorAll("[data-help]")) {
    const key = el.getAttribute("data-help");
    if (!key || !HELP[key] || el._htipWired) continue;
    el._htipWired = true;
    el.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      openPop(el, HELP[key]);
    });
  }
}
