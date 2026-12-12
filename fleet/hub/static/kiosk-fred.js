/* Per-FrED touchscreen control sheet for host-pi's 800x480 kiosk screen.
   Every setting has large touch -/+ buttons with a 2-press Send confirm.
   Start takes two presses and switches on the heater only; each part then has its own On and Off. */
import { h, post, stepFor } from "./util.js";
import { ledStrip } from "./led-strip.js";
import { helpBtn } from "./help-tip.js";
import { createKioskLimits } from "./kiosk-limits.js";
import { readStatus, faultEvents, statusButton, statusColumn } from "./kiosk-status.js";

const SETS = [
  { key: "temp_c",         name: "Heater",   unit: "°C",  step: 5,    dec: 0, lo: 65,  hi: 150, part: "heater" },
  { key: "target_diam_mm", name: "Diameter", unit: "mm",  step: 0.01, dec: 2, lo: 0.3, hi: 0.6 },   // a target: no switch
  { key: "spool_pct",      name: "Spool",    unit: "%",   step: 5,    dec: 0, lo: 0,   hi: 100, part: "spool" },
  { key: "extruder_rpm",   name: "Extruder", unit: "RPM", step: 0.5,  dec: 1, lo: 0,   hi: 20,  part: "extruder", fine: { step: 0.1, upTo: 1 } },
  { key: "fan_pct",        name: "Fan",      unit: "%",   step: 5,    dec: 0, lo: 0,   hi: 100, part: "fan" },
];

const drafts = {};   // pi -> { key: val }
const ui = {};       // pi -> { confirm: "send"|"clear"|null, busy: string|null, sw: {part: {on, at}} }
const U = (pi) => ui[pi] || (ui[pi] = { confirm: null, busy: null });
// The setting's decimals, more only when they would hide the real value (an exact number said by voice, like 0.35).
const fmt = (v, dec) => {
  if (v == null) return "?";
  const s = Number(v).toFixed(dec);
  return Math.abs(Number(s) - v) < 1e-9 ? s : String(Number(Number(v).toFixed(4)));
};
const want = (cp) => (cp && (cp.desired || (cp.telemetry && cp.telemetry.setpoints))) || null;

const ARM_LAG_MS = 2000;

export function createKioskFred({ onClose, onSay, onRefresh }) {
  let lastSig = "";
  function resetSig() { lastSig = ""; }
  const limits = createKioskLimits({ onSay, onRefresh });
  function nudge(pi, cp, def, dir) {
    const w = want(cp);
    const base = w ? (w[def.key] ?? ((cp.telemetry || {}).setpoints || {})[def.key]) : null;
    if (base == null) return;
    const d = drafts[pi] || (drafts[pi] = {});
    const cur = def.key in d ? d[def.key] : base;
    let next = Math.round((cur + dir * stepFor(def, cur, dir)) * 1e6) / 1e6;
    next = Math.min(def.hi, Math.max(def.lo, next));
    if (Math.abs(next - base) < 1e-9) delete d[def.key]; else d[def.key] = next;
    if (!Object.keys(d).length) delete drafts[pi];
    const u = U(pi);
    if (u.confirm === "send") u.confirm = null;
    onRefresh();
  }

  async function sendSetpoints(pi) {
    const u = U(pi);
    u.busy = "send";
    onRefresh();
    const r = await post("/api/core/setpoints", { pi, changes: { ...(drafts[pi] || {}) } });
    u.busy = null;
    u.confirm = null;
    if (r && r.ok) {
      delete drafts[pi];
      onSay(`${pi}: setpoints sent.`, "good");
    } else {
      onSay(`${pi}: ${(r && r.error) || "setpoints failed"}`, "r");
    }
    onRefresh(true);
  }

  async function reqAction(pi, action) {
    const u = U(pi);
    if (action === "stop" || action === "cancel") { u.armedAt = u.startedAt = 0; u.sw = {}; }
    u.busy = action;
    u.confirm = null;
    onRefresh();
    const r = await post("/api/core/request", { pi, action });
    u.busy = null;
    if (r && r.ok) {
      if (action === "start") u.armedAt = Date.now();     // the button itself says what to do next
      else if (action === "confirm") { u.armedAt = 0; u.startedAt = Date.now(); u.sw = {}; onSay(`${pi} started: heater on.`, "good"); }
      else if (action === "stop") onSay(`${pi} stopped: heater and motors off.`, "good");
      else if (action === "cancel") onSay(`${pi}: start cancelled.`, "good");
      else if (action === "clear_trip") onSay(`${pi}: trip cleared (idle).`, "good");
      else if (action === "ack_alert") onSay(`${pi}: warning dismissed.`, "good");
    } else {
      const what = action === "confirm" ? "start" : action.startsWith("extruder_dir") ? "extruder direction" : action;
      onSay(`${pi} ${what}: ${(r && r.error) || "failed"}`, "r");
    }
    onRefresh(true);
  }

  // The extruder's name doubles as its direction button: one press turns it the other way next time it runs.
  function directionButton(pi, def, flipped, { isOn, live, busy }) {
    return h("button", {
      class: `hb kctrl-dir${flipped ? " flipped" : ""}`, type: "button",
      "aria-label": `Extruder direction ${flipped ? "flipped" : "normal"}. Press to change it.`,
      title: isOn ? "Switch the extruder off to change its direction." : `Turn ${pi}'s extruder the other way. Saved on ${pi}.`,
      disabled: isOn || !live || String(busy).startsWith("extruder_dir") || null,
      on: { click: () => reqAction(pi, `extruder_dir_${flipped ? "normal" : "flipped"}`) },
    }, h("span", null, def.name), h("small", null, `⇄ ${flipped ? "Flipped" : "Normal"}`));
  }

  // One part's On or Off. The button itself shows the result; a message only says what the button can't.
  async function switchPart(pi, def, on, level, unsent) {
    const u = U(pi);
    const r = await post("/api/core/request", { pi, action: `${def.part}_${on ? "on" : "off"}` });
    if (r && r.ok) {
      (u.sw || (u.sw = {}))[def.part] = { on, at: Date.now() };
      if (on && unsent) onSay(`${def.name} on at ${fmt(level, def.dec)} ${def.unit}. Your change isn't sent yet.`, "good");
      else if (on && level === 0) onSay(`${def.name} is on, but its level is 0. Raise it and press Send.`, "good");
    } else {
      onSay(`${pi} ${def.name.toLowerCase()} ${on ? "on" : "off"}: ${(r && r.error) || "failed"}`, "r");
    }
    onRefresh(true);
  }

  function partSwitch(pi, def, isOn, { running, live, level, unsent }) {
    const button = (on) => h("button", {
      class: `hb kctrl-swbtn${isOn === on ? (on ? " sel-on" : " sel-off") : ""}`, type: "button",
      "aria-pressed": String(isOn === on), "aria-label": `${def.name} ${on ? "on" : "off"}`,
      title: !on ? `Switch the ${def.name.toLowerCase()} off now.`
        : running ? `Run the ${def.name.toLowerCase()} at its level.` : "Press Start first.",
      disabled: (on && !(running && live)) || null,      // Off is never greyed out
      on: { click: () => switchPart(pi, def, on, level, unsent) },
    }, on ? "On" : "Off");
    return h("span", { class: "kctrl-sw" }, button(true), button(false));
  }

  // Start takes two presses. The bar in the button shows how far along: empty, half after the first, full when running.
  function startButton(pi, phase, { live, busy, left }) {
    const going = busy === "confirm";
    const label = phase === "running" ? "Running" : going ? "Starting…" : phase === "armed"
      ? `Press again to start${left != null ? ` · ${left} s` : ""}` : busy === "start" ? "One moment…" : "Start";
    const fill = phase === "running" || going ? "full" : phase === "armed" ? "half" : "none";
    // The panel is rebuilt several times a second: the phase class keeps the colour pulse running smoothly across it.
    const beat = phase === "armed" ? ` pulsing ph${Math.floor(Date.now() / 100) % 10}` : "";
    return h("button", {
      class: `hb pri kctrl-big kctrl-start is-${phase}${beat}`, type: "button",
      title: phase === "running" ? `${pi} is running. STOP ends it.`
        : `Two presses. The heater on ${pi} starts on the second one, and nothing else.`,
      disabled: phase === "running" || !live || busy === "start" || going || null,
      on: { click: () => reqAction(pi, phase === "armed" ? "confirm" : "start") },
    },
    h("span", null, label),
    h("span", { class: `kctrl-bar ${fill}`, "aria-hidden": "true" }, h("i", null), h("i", null)));
  }

  async function toggleTier2(pi, enabled) {
    const u = U(pi);
    u.busy = "tier2";
    onRefresh();
    const r = await post("/api/core/tier2", { pi, enabled });
    u.busy = null;
    if (r && r.ok) onSay(`${pi}: Tier 2 ${enabled ? "ON" : "OFF"}.`, "good");
    else onSay(`${pi}: ${(r && r.error) || "Tier 2 toggle failed"}`, "r");
    onRefresh(true);
  }

  function render(grid, pi, state, force = false) {
    const cp = (state && state.core && state.core.pis && state.core.pis[pi]) || {};
    const t = cp.telemetry || {};
    const w = want(cp);
    const u = U(pi);
    const d = drafts[pi] || {};
    const st = cp.stale ? "stale" : (t.state || "offline");
    const temp = t.temp_filtered_c != null ? t.temp_filtered_c : t.temp_c;
    const diam = t.diameter_mm;
    const ledMode = cp.led_mode || t.led_mode || "idle_ready";
    const changedKeys = SETS.filter((def) => def.key in d);
    // Telemetry lags a press by a moment: follow fred-core's own reply at once, but never past a real state change.
    const fresh = (at) => Date.now() - (at || 0) < ARM_LAG_MS;
    const running = st === "running" || ((st === "idle" || st === "armed") && fresh(u.startedAt));
    const armed = !running && (st === "armed" || (st === "idle" && fresh(u.armedAt)));
    // Which parts are on, as fred-core reports it (unknown if it doesn't say), plus a press it hasn't echoed yet.
    const reported = st === "running" ? t.parts : running ? { heater: true } : t.parts;
    const partOn = {};
    for (const def of SETS) {
      if (!def.part) continue;
      const pressed = (u.sw || {})[def.part];
      partOn[def.part] = pressed && fresh(pressed.at) ? pressed.on : reported ? Boolean(reported[def.part]) : null;
    }
    const sig = JSON.stringify([
      armed, running, pi, st, cp.stale, temp != null ? Number(temp).toFixed(1) : null,
      diam != null ? Number(diam).toFixed(3) : null, ledMode,
      w, t.setpoints, t.trip, t.mode,
      t.arm_remaining_s != null ? Math.ceil(t.arm_remaining_s) : null,
      t.spool_warning, t.spool_seen, t.extruder_flipped,
      t.spool_rpm != null ? Number(t.spool_rpm).toFixed(1) : null,
      t.spool_ma != null ? Math.round(t.spool_ma) : null,
      t.fan_pct != null ? Math.round(t.fan_pct) : null,
      cp.tier2_enabled, cp.tier2_last_action && cp.tier2_last_action.ts,
      d, u.confirm, u.busy, partOn, u.limits, limits.sig(pi), t.safety, u.status, faultEvents(cp).map((e) => e.ts),
    ]);
    if (!force && sig === lastSig && grid.querySelector(".kctrl")) return;
    lastSig = sig;
    const status = readStatus(cp, st, ledMode);
    const toggleStatus = () => { u.status = !u.status; u.limits = false; limits.reset(pi); onRefresh(); };

    const topBar = h("div", { class: "kctrl-top" },
      h("button", { class: "hb kctrl-back", type: "button",
        on: { click: () => { u.limits = u.status = false; limits.reset(pi); onClose(); } } }, "← All 4 FrEDs"),
      h("div", { class: "kctrl-id" },
        h("b", null, pi),
        h("span", { class: `kctrl-st st-${st}` }, st.toUpperCase()),
        helpBtn(u.limits ? "kiosk_limits" : "kiosk_fred_controls"),
      ),
      h("span", { class: "kctrl-led-grp" },
        h("button", { class: "kctrl-ledbtn", type: "button", "aria-label": `Read ${pi}'s status`, on: { click: toggleStatus } },
          ledStrip(ledMode, { compact: true })),
        helpBtn("led_strip")),
      h("div", { class: "kctrl-live num" },
        h("b", { class: "kctrl-temp", title: "Thermistor, smoothed by the heater loop while heating" },
          temp != null ? `${Number(temp).toFixed(1)} °C` : "— °C"),
        diam != null ? h("span", null, `${Number(diam).toFixed(3)} mm`) : null,   // nothing measured: nothing shown
      ),
    );

    const live = Boolean(cp.telemetry && !cp.stale);
    const setRows = w ? SETS.map((def) => {
      const piHas = (t.setpoints || {})[def.key];
      const base = w[def.key] ?? piHas;
      const changed = def.key in d;
      const v = changed ? d[def.key] : base;
      const idlePart = def.part && running && partOn[def.part] === false;
      return h("div", { class: "kctrl-row" + (changed ? " changed" : "") + (idlePart ? " isoff" : "") },
        def.part === "extruder" && t.extruder_flipped != null     // an older fred-core has no such setting
          ? directionButton(pi, def, t.extruder_flipped, { isOn: partOn.extruder === true, live, busy: u.busy })
          : h("span", { class: "kctrl-name" }, def.name),
        def.part
          ? partSwitch(pi, def, partOn[def.part], { running, live, level: piHas ?? base, unsent: changed })
          : h("span", null),
        h("button", {
          class: "hb kctrl-step", type: "button",
          disabled: base == null || v <= def.lo || u.busy === "send" || null,
          on: { click: () => nudge(pi, cp, def, -1) },
        }, "−"),
        h("span", { class: "kctrl-val num" }, `${fmt(v, def.dec)} ${def.unit}`),
        h("button", {
          class: "hb kctrl-step", type: "button",
          disabled: base == null || v >= def.hi || u.busy === "send" || null,
          on: { click: () => nudge(pi, cp, def, 1) },
        }, "+"),
      );
    }) : [h("div", { class: "kctrl-empty" }, `No fred-core setpoints from ${pi} yet.`)];

    let sendFoot = null;
    if (changedKeys.length && u.confirm === "send") {
      sendFoot = h("div", { class: "kctrl-sendbar" },
        h("button", {
          class: "hb warnbtn", type: "button", disabled: u.busy === "send" || null,
          on: { click: () => sendSetpoints(pi) },
        }, u.busy === "send" ? "Sending…" : `Confirm Send (${changedKeys.length})`),
        h("button", { class: "hb", type: "button", on: { click: () => { u.confirm = null; onRefresh(); } } }, "Cancel"),
      );
    } else if (changedKeys.length) {
      sendFoot = h("div", { class: "kctrl-sendbar" },
        h("button", { class: "hb pri", type: "button", on: { click: () => { u.confirm = "send"; onRefresh(); } } },
          `Send ${changedKeys.length} change${changedKeys.length > 1 ? "s" : ""}…`),
        h("button", { class: "hb", type: "button", on: { click: () => { delete drafts[pi]; onRefresh(); } } }, "Undo"),
      );
    }

    const leftCol = h("div", { class: "kctrl-col kctrl-sets" }, ...(u.status
      ? statusColumn(status, cp, { live, busy: u.busy === "ack_alert",
        onDismiss: () => reqAction(pi, "ack_alert"), onBack: toggleStatus })
      : u.limits
        ? limits.column(pi, { saved: t.safety, live, pis: Object.keys(state.core.pis),
          onBack: () => { u.limits = false; onRefresh(); } })
        : [...setRows, sendFoot]));

    const t2On = Boolean(cp.tier2_enabled);
    const t2Act = cp.tier2_last_action;
    const actBtns = [];

    if (st === "tripped") {
      actBtns.push(h("button", { class: "hb kctrl-alert r kctrl-trip", type: "button", title: "Read the status",
        on: { click: toggleStatus } }, `Tripped: ${t.trip || "latched"}`));
      if (u.confirm === "clear") {
        actBtns.push(h("div", { class: "kctrl-sendbar" },
          h("button", { class: "hb warnbtn", type: "button", disabled: u.busy === "clear_trip" || null,
            on: { click: () => reqAction(pi, "clear_trip") } }, "Confirm Clear"),
          h("button", { class: "hb", type: "button", on: { click: () => { u.confirm = null; onRefresh(); } } }, "Cancel"),
        ));
      } else {
        actBtns.push(h("button", { class: "hb", type: "button", disabled: !live || null,
          on: { click: () => { u.confirm = "clear"; onRefresh(); } } }, "Clear trip…"));
      }
    } else if (running) {
      actBtns.push(startButton(pi, "running", { live, busy: u.busy }));
      actBtns.push(statusButton(status, toggleStatus, u.status));
    } else if (armed) {
      const left = st === "armed" && t.arm_remaining_s != null ? Math.ceil(t.arm_remaining_s) : null;
      actBtns.push(startButton(pi, "armed", { live, busy: u.busy, left }));
      actBtns.push(h("button", { class: "hb", type: "button", disabled: u.busy === "cancel" || null,
        on: { click: () => reqAction(pi, "cancel") } }, "Cancel"));
    } else {
      actBtns.push(startButton(pi, "idle", { live, busy: u.busy }));
      actBtns.push(statusButton(status, toggleStatus, u.status));
    }

    actBtns.push(h("button", {
      class: "hb stop kctrl-big", type: "button",
      on: { click: () => reqAction(pi, "stop") },
    }, u.busy === "stop" ? "Stopping…" : `STOP ${pi}`));

    actBtns.push(h("div", { class: "kctrl-pair" },
      h("button", {
        class: `hb kctrl-t2${t2On ? " on" : ""}`, type: "button", disabled: u.busy === "tier2" || null,
        title: "Tier 2 Autopilot", on: { click: () => toggleTier2(pi, !t2On) },
      }, `Tier 2: ${t2On ? "ON" : "OFF"}`),
      h("button", {
        class: `hb kctrl-t2${u.limits ? " open" : ""}`, type: "button", "aria-pressed": String(Boolean(u.limits)),
        title: "This FrED's safety limits",
        on: { click: () => { u.limits = !u.limits; u.status = false; limits.reset(pi); onRefresh(); } },
      }, "Limits"),
    ));

    if (t2Act && t2Act.action) {
      actBtns.push(h("div", { class: "kctrl-note" }, `Last Tier 2: ${t2Act.action} (${t2Act.source_tier || "rule"})`));
    } else {
      actBtns.push(h("div", { class: "kctrl-note" }, `Spool ${t.spool_rpm != null ? Number(t.spool_rpm).toFixed(1) : "—"} rpm · ${t.spool_ma != null ? Math.round(t.spool_ma) : "—"} mA · Fan ${t.fan_pct != null ? Math.round(t.fan_pct) : "—"}%`));
    }

    const rightCol = h("div", { class: "kctrl-col kctrl-acts" }, ...actBtns);

    grid.replaceChildren(h("section", { class: "kctrl", "aria-label": `Controls for ${pi}` },
      topBar,
      h("div", { class: "kctrl-body" }, leftCol, rightCol),
    ));
  }

  // Talk's "show yoon pi", "show limits", "show warnings" (what: "", "limits" or "status") and "back".
  function show(pi, what) {
    const u = U(pi);
    u.limits = what === "limits";
    u.status = what === "status";
    limits.reset(pi);
    lastSig = "";
  }

  function back(pi) {
    const u = U(pi);
    if (!u.limits && !u.status) return false;
    show(pi, "");
    return true;
  }

  return { render, resetSig, show, back };
}
