// FrED tab: run each FrED through fred-core (fleet/core/, contract in fleet/core/api.py). Pick one machine, watch its
// temperature, diameter, motors and camera, change its setpoints, and start, stop or clear it.
// Data: the "core" object of /api/state (2 s poll), plus /api/core/history and /api/core/frame for the picked Pi only.
// fred-core enforces every safety rule itself (the GPIO23 press, the cutoff, the link watchdog). This page only asks.
import { h, svg, ago, getJSON, post, toast, throttleWords, stepFor, CPU_HOT_C } from "./util.js";
import { ledStrip } from "./led-strip.js";
import { helpBtn } from "./help-tip.js";
import { kv } from "./fleet-tab.js";

// Copies of fleet/core/api.py and fleet/common.py constants. Keep them in step with those files.
// fred-core reports its safety limits (`safety` in its telemetry). Heater off and latched at or above cutoff_c.
const cutoffOf = (t) => ((t && t.safety) || {}).cutoff_c ?? null;
const CLEAR_MARGIN_C = 20;       // api.CLEAR_MARGIN_C: a trip clears only this far below the cutoff
const LINK_TIMEOUT_S = 2;        // api.LINK_TIMEOUT_S: shared/own modes, no setpoints this long -> outputs off
const CONTROL_PERIOD_S = 0.1;    // api.CONTROL_PERIOD_S: the temperature loop's target period
const HIST_MIN = 10;             // minutes of history in the charts
const HIST_EVERY_MS = 4000;      // fetch history at most this often
const OPS = ["admin", "operator"];

const MODES = [
  { id: "normal", label: "Normal",
    hint: "No model on the FrED Pis. Each FrED measures the diameter from its own camera. "
      + "If the hub goes quiet, each FrED keeps its last settings.",
    ask: "fred-core measures the diameter on each Pi and stops sending camera frames. "
      + "Losing the hub no longer turns the machines off." },
  { id: "shared", label: "Shared model",
    hint: "One model split over the four FrED Pis. Their camera frames go to host-pi, which measures the diameter. "
      + `If the hub goes quiet for ${LINK_TIMEOUT_S} s, heater and motors turn off.`,
    ask: `Camera frames go to host-pi, and a FrED turns its heater and motors off if the hub is quiet for ${LINK_TIMEOUT_S} s.` },
  { id: "own", label: "Own model",
    hint: "Each FrED Pi runs its own small model. Their camera frames go to host-pi, which measures the diameter. "
      + `If the hub goes quiet for ${LINK_TIMEOUT_S} s, heater and motors turn off.`,
    ask: `Camera frames go to host-pi, and a FrED turns its heater and motors off if the hub is quiet for ${LINK_TIMEOUT_S} s.` },
];
const MODE_NOTE = "This switches fred-core only. The model services are started separately.";
const modeLabel = (m) => (MODES.find((x) => x.id === m) || {}).label || m || "unknown";

// Setpoints the stock app exposes, in its order. lo/hi copy api.LIMITS.
const SETS = [
  { key: "temp_c", name: "Temperature", word: "temperature", unit: "°C", step: 5, dec: 0, lo: 65, hi: 150, part: "heater" },
  { key: "target_diam_mm", name: "Target diameter", word: "target diameter", unit: "mm", step: 0.01, dec: 2, lo: 0.3, hi: 0.6 },
  { key: "spool_pct", name: "Spool power", word: "spool", unit: "%", step: 5, dec: 0, lo: 0, hi: 100, note: "open loop", part: "spool" },
  { key: "extruder_rpm", name: "Extruder", word: "extruder", unit: "RPM", step: 0.5, dec: 1, lo: 0, hi: 20, part: "extruder", fine: { step: 0.1, upTo: 1 } },
  { key: "fan_pct", name: "Fan", word: "fan", unit: "%", step: 5, dec: 0, lo: 0, hi: 100, part: "fan" },
];

const EVENT_WORDS = {
  started: ["Started", ""], stopped: ["Stopped", ""], armed: ["Armed", "v"], arm_expired: ["Start timed out", "a"],
  trip: ["Tripped", "r"], trip_cleared: ["Trip cleared", ""], link_lost: ["Hub link lost", "r"],
  link_back: ["Hub link back", ""], rejected: ["Refused", "a"], mode: ["Mode changed", ""],
  camera_lost: ["Camera lost", "a"], camera_back: ["Camera back", ""], error: ["Error", "r"],
};

let sel = null;          // the picked machine
let last = null;         // { root, ctx } of the last draw
let modePend = null;     // mode waiting for its second press
let modeBusy = false;
const drafts = {};       // pi -> { key: value } changed here, not sent yet
const ui = {};           // pi -> { confirm: "send" | "clear" | null, busy: action | null, deadline, sendErr }
const hist = {};         // pi -> { at, data, loading, err }
const frames = {};       // pi -> { ts, el }: one <img> per frame, so a redraw never refetches it
let countEl = null;      // the armed countdown number

function U(pi) { return ui[pi] || (ui[pi] = { confirm: null, busy: null, deadline: 0, sendErr: null }); }
function redraw() { if (last) render(last.root, last.ctx); }
const isOps = (ctx) => OPS.includes(ctx.me.role);
const num = (v, dec) => (v == null ? null : Number(v).toFixed(dec));
const enc = encodeURIComponent;

// A value with the decimals its setting uses, but never hiding a finer value set elsewhere.
function fmt(v, dec) {
  if (v == null) return "?";
  const s = Number(v).toFixed(dec);
  return Math.abs(Number(s) - v) < 1e-9 ? s : String(Number(Number(v).toFixed(4)));
}
function hms(ts) {
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

const secondsLeft = (d) => (d ? String(Math.max(0, Math.ceil((d - Date.now()) / 1000))) : "…");
setInterval(() => {
  if (countEl && countEl.isConnected && sel) countEl.textContent = secondsLeft(U(sel).deadline);
}, 250);

try { sel = localStorage.getItem("fred-tab-pi"); } catch { sel = null; }
function pick(pi) {
  sel = pi;
  try { localStorage.setItem("fred-tab-pi", pi); } catch { /* private window: forget it */ }
  // The voice bar's Target follows this pick (voice.js listens; SYNTHESIS P13).
  window.dispatchEvent(new CustomEvent("fred:pick", { detail: { pi } }));
  redraw();
}
// The machine picked on this tab (null before the first pick). Read by the voice bar.
export function picked() { return sel; }

// ------------------------------------------------------------------ what fred-core says about a machine
function coreState(cp) {
  if (!cp || !cp.telemetry) return { cls: "fp-nocore", word: "No core", tone: "dim",
    hint: "No telemetry from fred-core on this Pi since the hub started." };
  if (cp.stale) return { cls: "st-stale", word: "Stale", tone: "grey", hint: `fred-core last heard ${ago(cp.age_s)}` };
  const st = cp.telemetry.state;
  if (st === "tripped") return { cls: "fp-tripped", word: "Tripped", tone: "red", hint: cp.telemetry.trip || "Tripped" };
  if (st === "armed") return { cls: "st-armed", word: "Armed", tone: "vio", hint: "Waiting for the second press on the host-pi screen" };
  if (st === "running") return { cls: "st-running", word: "Running", tone: "amb", hint: "Each switched-on part follows its setpoint" };
  return { cls: "st-ok", word: "", tone: "", hint: "fred-core idle: every output off" };
}

const FRED_HELP = {
  "Temperature": "fred_temp",
  "Diameter": "fred_diam",
  "Motors and fan": "fred_motors",
  "Camera": "fred_camera",
  "Setpoints": "fred_setpoints",
  "Safety guard": "fred_guard",
  "Tier 2 Fast Rules (<1 ms)": "fred_tier2",
};
function panel(title, ctr, cp, body, extraCls, helpKey) {
  const dim = !cp || !cp.telemetry || cp.stale;
  const hk = helpKey || FRED_HELP[title];
  return h("section", { class: "pnl" + (dim ? " stale" : "") + (extraCls ? " " + extraCls : "") },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, title), hk ? helpBtn(hk) : null, h("span", { class: "rule" }), ctr),
    h("div", { class: "body" }, body));
}
const ctrText = (text, hint) => (text ? h("span", { class: "ctr", title: hint || null }, text) : null);
const none = (text) => h("div", { class: "fp-none" }, text);

// ------------------------------------------------------------------ history and charts
function loadHistory(pi) {
  const rec = hist[pi] || (hist[pi] = { at: 0, data: null, loading: false, err: null });
  if (rec.loading || Date.now() - rec.at < HIST_EVERY_MS) return;
  rec.loading = true;
  getJSON(`/api/core/history?pi=${enc(pi)}&minutes=${HIST_MIN}`)
    .then((d) => { rec.data = d; rec.err = null; })
    .catch((e) => { rec.err = e.message; })
    .finally(() => { rec.at = Date.now(); rec.loading = false; redraw(); });
}

// One line through (ts, ys), broken where a value is missing or the gap is over 5 s.
function linePath(ts, ys, t0, t1, lo, hi, W, H, P) {
  let d = "", gap = true, prev = null;
  for (let i = 0; i < ts.length; i++) {
    const y = ys[i];
    if (y == null || ts[i] < t0) { gap = true; continue; }
    if (prev != null && ts[i] - prev > 5) gap = true;
    const x = ((ts[i] - t0) / (t1 - t0)) * W;
    const yy = H - P - ((y - lo) / (hi - lo)) * (H - 2 * P);
    d += `${gap ? "M" : "L"}${x.toFixed(1)} ${yy.toFixed(1)} `;
    gap = false;
    prev = ts[i];
  }
  return d;
}

// spec: { ts, ys, ref (array or number), minSpan, dec, unit, what, hint }
function chart(spec, now) {
  const W = 400, H = 120, P = 6, t1 = now, t0 = now - HIST_MIN * 60;
  const ts = spec.ts || [];
  const refs = Array.isArray(spec.ref) ? spec.ref : ts.map(() => spec.ref);
  const vals = [];
  ts.forEach((t, i) => {
    if (t < t0) return;
    if (spec.ys[i] != null) vals.push(spec.ys[i]);
    if (refs[i] != null) vals.push(refs[i]);
  });
  if (!spec.ys.some((y, i) => y != null && ts[i] >= t0)) return none(spec.empty);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < spec.minSpan) { const m = (hi + lo) / 2; lo = m - spec.minSpan / 2; hi = m + spec.minSpan / 2; }
  const pad = (hi - lo) * 0.08;
  lo -= pad; hi += pad;
  const grid = [P, H / 2, H - P].map((y) => svg("line", { class: "grid-l", x1: 0, y1: y, x2: W, y2: y }));
  const shown = spec.ys.filter((y, i) => y != null && ts[i] >= t0);
  const range = `${num(Math.min(...shown), spec.dec)} to ${num(Math.max(...shown), spec.dec)} ${spec.unit}`;
  return h("div", { class: "fp-chart" },
    h("div", { class: "fp-axis", "aria-hidden": "true" }, h("span", null, num(hi, spec.dec)), h("span", null, num(lo, spec.dec))),
    svg("svg", { class: "fp-plot", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
      "aria-label": `${spec.what}, last ${HIST_MIN} min: ${range}` },
      svg("title", null, `${spec.what}, last ${HIST_MIN} min: ${range}. ${spec.hint}`),
      grid,
      svg("path", { class: "sp", d: linePath(ts, refs, t0, t1, lo, hi, W, H, P) }),
      svg("path", { class: "ln", d: linePath(ts, spec.ys, t0, t1, lo, hi, W, H, P) })));
}

function histNote(pi) {
  const rec = hist[pi];
  if (rec && rec.err) return h("div", { class: "note" }, `History not available: ${rec.err}`);
  return null;
}

// ------------------------------------------------------------------ mode bar
function modeBar(core, ctx) {
  const ops = isOps(ctx);
  const seg = h("div", { class: "fp-seg", role: "group", "aria-label": "Model mode" },
    MODES.map((m) => h("button", {
      type: "button", class: m.id === core.mode ? "on" : m.id === modePend ? "pend" : null,
      "aria-pressed": m.id === core.mode ? "true" : "false",
      disabled: !ops || modeBusy || null,
      title: m.hint + (ops ? "" : ` Your role (${ctx.me.role}) may not change the mode.`),
      on: { click: () => { if (m.id !== core.mode) { modePend = modePend === m.id ? null : m.id; redraw(); } } },
    }, m.label)));
  const lag = Object.entries(core.pis || {})
    .filter(([, cp]) => cp.telemetry && !cp.stale && cp.telemetry.mode !== core.mode)
    .map(([pi, cp]) => `${pi} still in ${modeLabel(cp.telemetry.mode)}`);
  const m = MODES.find((x) => x.id === modePend);
  return h("div", { class: "fp-modebar" },
    h("p", { class: "lbl", title: MODE_NOTE }, "Model mode"), helpBtn("fred_mode"), seg,
    lag.length ? h("span", { class: "fp-lag", title: "From each Pi's own telemetry: the change reaches it with the next setpoints." },
      lag.join(" · ")) : null,
    m && ops ? h("div", { class: "confirm", role: "group", "aria-label": "Confirm mode switch" },
      h("span", { class: "q" }, "Switch all four FrEDs to ", h("b", null, m.label), `? ${m.ask} Running machines keep running.`),
      h("button", { class: "hb warnbtn", type: "button", disabled: modeBusy || null, on: { click: () => setMode(m, ctx) } },
        modeBusy ? [h("span", { class: "spin" }), "Switching…"] : "Switch"),
      h("button", { class: "hb", type: "button", on: { click: () => { modePend = null; redraw(); } } }, "Cancel")) : null);
}

async function setMode(m, ctx) {
  modeBusy = true; redraw();
  const r = await post("/api/core/mode", { mode: m.id });
  modeBusy = false; modePend = null;
  if (r && r.ok) toast(`All four FrEDs set to ${m.label}.`, true);
  else toast(`Mode not changed: ${(r && r.error) || "no answer from the hub."}`);
  ctx.refresh();
}

// ------------------------------------------------------------------ 4-FrED live comparison strip
function picker(pis, core) {
  return pis.map((pi) => {
    const cp = core.pis[pi] || { telemetry: null, stale: true };
    const cs = coreState(cp);
    const t = cp.telemetry || {};
    const temp = t.temp_filtered_c != null ? t.temp_filtered_c : t.temp_c;
    const diam = t.diameter_mm;
    const target = (t.setpoints && t.setpoints.target_diam_mm) || (cp.desired && cp.desired.target_diam_mm) || 0.35;
    const diamBad = diam != null && Math.abs(diam - target) > 0.03;
    const t2On = Boolean(cp.tier2_enabled);
    const t2Act = cp.tier2_last_action;
    return {
      key: pi,
      sig: JSON.stringify([cs, pi === sel, temp != null ? Math.round(temp) : null,
        diam != null ? Math.round(diam * 1000) : null, diamBad, t.mode, t2On, t2Act && t2Act.ts, cp.led_mode || t.led_mode]),
      build: () => h("button", {
        class: `fp-strip-card ${cs.cls}${pi === sel ? " on" : ""}`, type: "button",
        title: `${pi}: ${cs.hint}`, "aria-pressed": pi === sel ? "true" : "false",
        on: { click: () => pick(pi) },
      },
      h("div", { class: "fp-sc-top" },
        h("span", { class: "lamp" }),
        h("span", { class: "fp-sc-name" }, pi),
        cs.word ? h("span", { class: `word ${cs.tone}` }, cs.word) : null),
      h("div", { class: "fp-sc-vals num" },
        h("span", { class: temp != null && cutoffOf(t) != null && temp >= cutoffOf(t) ? "r" : "" },
          temp != null ? `${num(temp, 1)}°C` : "— °C"),
        h("span", { class: diamBad ? "a" : "" },
          diam != null ? `Ø ${fmt(diam, 3)} mm` : "Ø —")),
      ledStrip(cp.led_mode || t.led_mode || "idle_ready", { compact: true }),
      h("div", { class: "fp-sc-meta" },
        h("span", null, t.mode ? modeLabel(t.mode) : "offline"),
        h("span", { class: "fp-t2-pill" + (t2On ? " on" : "") }, t2On ? "T2 ON" : "T2 off")))
    };
  });
}

async function toggleTier2(pi, enabled, ctx) {
  const u = U(pi);
  u.confirm = null;
  u.busy = "tier2";
  redraw();
  const r = await post("/api/core/tier2", { pi, enabled });
  u.busy = null;
  toast(r.ok ? `${pi}: Tier 2 auto-rules ${enabled ? "enabled" : "disabled"}.`
    : (r.error || "Could not toggle Tier 2."), !!r.ok);
  ctx.refresh();
}

function tier2Panel(pi, cp, core, ctx) {
  const u = U(pi);
  const ops = isOps(ctx);
  const on = Boolean(cp.tier2_enabled);
  const rulesCount = core.learned_rules_count || (core.learned_rules ? core.learned_rules.length : 0);
  const lastAct = cp.tier2_last_action;
  const armed = u.confirm === "tier2";
  const want = !on;
  const btn = ops ? h("button", {
    class: "hb sm" + (armed ? " warnbtn" : (on ? "" : " pri")), type: "button",
    disabled: u.busy === "tier2",
    on: { click: () => {
      if (armed) toggleTier2(pi, want, ctx);
      else { u.confirm = "tier2"; redraw(); setTimeout(() => { if (u.confirm === "tier2") { u.confirm = null; redraw(); } }, 5000); }
    } },
  }, u.busy === "tier2" ? "Saving…" : (armed ? `Press again to ${want ? "enable" : "disable"}` : (on ? "Disable Tier 2" : "Enable Tier 2"))) : null;

  return panel("Tier 2 Fast Rules (<1 ms)", h("span", { class: "word" + (on ? "" : " grey") }, on ? "Enabled" : "Off"), cp,
    h("div", { class: "fp-t2-box" },
      h("div", { class: "gl" },
        h("span", { class: "lamp" + (on ? "" : " fp-lamp-off") }),
        h("span", { class: "k" }, "Learned rules active"),
        h("a", { class: "v", href: "#tier3", title: "Manage rules in 27B Advisor" }, `${rulesCount} rule${rulesCount === 1 ? "" : "s"}`)),
      cp.tier2_held ? h("div", { class: "note a" }, "Held: 3-correction cap reached on this run. Operator check needed.") : null,
      lastAct ? h("div", { class: "fp-t2-last" },
        "Last action: ", h("b", null, lastAct.action || "?"),
        lastAct.rule_id ? ` (${lastAct.rule_id})` : "",
        lastAct.ts ? ` · ${ago(Math.max(0, ctx.state.now - lastAct.ts))}` : "") : h("div", { class: "fp-t2-last dim" }, "No Tier 2 interventions yet on this run."),
      h("div", { class: "fp-actions" }, btn,
        h("a", { class: "hb sm", href: "#tier3" }, "View rules"))));
}

// ------------------------------------------------------------------ column 1: what the machine is doing
function tempPanel(pi, cp, now) {
  const t = cp.telemetry || {};
  const sp = (t.setpoints || {}).temp_c;
  // fred-core only filters while its heater loop runs; an idle FrED still has the raw thermistor reading.
  const filtered = t.temp_filtered_c != null;
  const v = filtered ? t.temp_filtered_c : t.temp_c;
  const tone = v == null ? "" : cutoffOf(t) != null && v >= cutoffOf(t) ? " hot" : v > SETS[0].hi ? " odd" : "";
  const d = (hist[pi] && hist[pi].data) || {};
  const raw = d.temp_c || [];
  const ys = (d.temp_filtered_c || raw).map((y, i) => (y == null ? raw[i] : y));   // idle points: raw reading
  const head = v == null
    ? h("div", { class: "reading none" }, h("span", { class: "v" }, cp.telemetry ? "No reading: thermistor open or shorted" : "No data from fred-core"))
    : h("div", { class: "reading" + tone,
      title: filtered
        ? `Thermistor on MCP3008 channel 0, read and filtered by fred-core on ${pi}. Raw reading ${fmt(t.temp_c, 1)} °C.`
        : `Thermistor on MCP3008 channel 0, raw reading from fred-core on ${pi}. It is filtered only while the heater loop runs.` },
    h("span", { class: "v" }, num(v, 1)), h("span", { class: "u" }, "°C"),
    h("span", { class: "src", title: "Set: the temperature setpoint fred-core has in force. Heater: the duty it drives now." },
      `set ${fmt(sp, 0)} °C`, h("br"), `heater ${num(t.heater_pct, 0) ?? "?"} %`));
  return panel("Temperature", ctrText(`last ${HIST_MIN} min`), cp, [head,
    chart({ ts: d.ts, ys: ys.length ? ys : raw, ref: d.setpoint_c || [], minSpan: 4, dec: 0, unit: "°C",
      what: "Temperature", empty: "No temperature history yet.",
      hint: "Thermistor reading from fred-core (filtered while the heater loop runs, raw otherwise), kept by the hub at 2 per second. Dashed: the setpoint in force." }, now),
    histNote(pi)]);
}

function diamPanel(pi, cp, now) {
  const t = cp.telemetry || {};
  const target = (t.setpoints || {}).target_diam_mm;
  const src = t.diameter_src === "host"
    ? `Measured on host-pi from ${pi}'s camera frames (shared or own model mode).`
    : t.diameter_src === "local" ? `Measured on ${pi} from its own camera (Normal mode).` : "No measurement in the last few seconds.";
  const d = (hist[pi] && hist[pi].data) || {};
  const head = t.diameter_mm == null
    ? h("div", { class: "reading none", title: src }, h("span", { class: "v" }, "No diameter"),
      target == null ? null : h("span", { class: "src" }, `target ${fmt(target, 2)} mm`))
    : h("div", { class: "reading", title: src },
      h("span", { class: "v" }, num(t.diameter_mm, 3)), h("span", { class: "u" }, "mm"),
      h("span", { class: "src" }, `target ${fmt(target, 2)} mm`, h("br"),
        t.diameter_src === "host" ? "measured on host-pi" : `measured on ${pi}`));
  return panel("Diameter", ctrText(`last ${HIST_MIN} min`), cp, [head,
    chart({ ts: d.ts, ys: d.diameter_mm || [], ref: target, minSpan: 0.04, dec: 2, unit: "mm", what: "Diameter",
      empty: "No diameter history yet.",
      hint: "From fred-core's telemetry, kept by the hub at 2 per second. Dashed: today's target (the history has no past targets)." }, now)]);
}

function motorsPanel(pi, cp, now) {
  const t = cp.telemetry || {};
  const s = t.setpoints || {};
  const lp = t.loop_period_s;
  const m = (x) => h("span", { class: "m" }, x);
  if (!cp.telemetry) return panel("Motors and fan", null, cp, none(`No data from fred-core on ${pi}.`));
  const d = (hist[pi] && hist[pi].data) || {};
  const maHint = "INA219 sensor read by fred-core. mA assumes its usual 0.1 ohm resistor. Not yet confirmed to be wired into the spool motor.";
  return panel("Motors and fan", null, cp, [kv([
    ["Spool", [`${num(t.spool_rpm, 1) ?? "?"} RPM`, m(` · power ${num(t.spool_pct, 0) ?? "?"} %, set ${fmt(s.spool_pct, 0)} %`)],
      "Speed: the encoder on the spool motor, read by fred-core. Power: the PWM duty it drives (open loop)."],
    ["Current", t.spool_ma == null ? m("no reading")
      : [`${num(t.spool_ma, 0)} mA`, m(` · ${num(t.spool_bus_v, 1) ?? "?"} V`)], maHint],
    ["Extruder", `${num(t.extruder_rpm, 1) ?? "?"} RPM`, "Commanded stepper speed (open loop, no encoder)."],
    ["Fan", `${num(t.fan_pct, 0) ?? "?"} %`, "PWM duty fred-core sends to the fan."],
    ["Loop period", lp == null ? m("not known yet")
      : h("span", { class: lp > 2 * CONTROL_PERIOD_S ? "a" : null }, `${num(lp, 2)} s`, m(` · target ${CONTROL_PERIOD_S} s`)),
    "fred-core's temperature loop period, averaged over the last minute. Amber when it takes over twice the target."],
  ]), chart({ ts: d.ts, ys: d.spool_ma || [], minSpan: 40, dec: 0, unit: "mA", what: "Spool current",
    empty: "No current history yet.", hint: maHint }, now)]);
}

// ------------------------------------------------------------------ column 2: setpoints and camera
function cameraPanel(pi, cp, now) {
  const t = cp.telemetry || {};
  let body;
  if (!cp.telemetry) body = none("No data from fred-core yet.");
  else if (t.mode === "normal") body = none(`Normal mode: the camera is measured on ${pi} itself, so no frame is sent.`);
  else if (cp.frame_ts) {
    let f = frames[pi];
    if (!f || f.ts !== cp.frame_ts) {
      f = frames[pi] = { ts: cp.frame_ts, el: h("img", { class: "fp-cam", alt: `Camera frame from ${pi}`,
        src: `/api/core/frame?pi=${enc(pi)}&t=${cp.frame_ts}` }) };
    }
    const age = Math.max(0, now - cp.frame_ts);
    body = [f.el, h("div", { class: "note" + (age > 3 ? " a" : ""),
      title: `Frames from ${pi}'s USB camera, sent to host-pi about 2 per second. Kept in the hub's memory only.` },
    age > 3 ? `Old frame: ${ago(age)}` : `Frame ${age < 1 ? "under 1 s" : `${Math.round(age)} s`} old`)];
  } else body = none(`No frame from ${pi} yet.`);
  return panel("Camera", ctrText(pi), cp, body);
}

function want(cp) { return cp.desired || (cp.telemetry || {}).setpoints || null; }

function nudge(pi, cp, def, dir) {
  const base = want(cp)[def.key] ?? ((cp.telemetry || {}).setpoints || {})[def.key];
  if (base == null) return;
  const d = drafts[pi] || (drafts[pi] = {});
  const cur = def.key in d ? d[def.key] : base;
  let next = Math.round((cur + dir * stepFor(def, cur, dir)) * 1e6) / 1e6;
  next = Math.min(def.hi, Math.max(def.lo, next));
  if (Math.abs(next - base) < 1e-9) delete d[def.key]; else d[def.key] = next;
  if (!Object.keys(d).length) delete drafts[pi];
  const u = U(pi);
  if (u.confirm === "send") u.confirm = null;   // the list changed: ask again
  u.sendErr = null;
  redraw();
}

function setDirect(pi, cp, def, rawVal) {
  const numVal = Number(rawVal);
  if (!Number.isFinite(numVal)) { redraw(); return; }
  const base = want(cp)[def.key] ?? ((cp.telemetry || {}).setpoints || {})[def.key];
  if (base == null) return;
  const clamped = Math.round(Math.min(def.hi, Math.max(def.lo, numVal)) * 1e6) / 1e6;
  const d = drafts[pi] || (drafts[pi] = {});
  if (Math.abs(clamped - base) < 1e-9) delete d[def.key]; else d[def.key] = clamped;
  if (!Object.keys(d).length) delete drafts[pi];
  const u = U(pi);
  if (u.confirm === "send") u.confirm = null;
  u.sendErr = null;
  redraw();
}

function changeWords(pi, cp) {
  const base = { ...((cp.telemetry || {}).setpoints || {}), ...want(cp) }, d = drafts[pi] || {};
  return SETS.filter((def) => def.key in d).map((def) =>
    `${def.word} ${fmt(base[def.key], def.dec)} → ${fmt(d[def.key], def.dec)} ${def.unit}`);
}

function setPanel(pi, cp, ctx) {
  const ops = isOps(ctx), u = U(pi);
  const w = want(cp);
  if (!w) return panel("Setpoints", ctrText("sent to fred-core"), cp,
    none(`No setpoints yet. They appear once fred-core on ${pi} reports.`), "fp-setpoints");
  const inForce = (cp.telemetry || {}).setpoints || {};
  const parts = cp.stale ? null : (cp.telemetry || {}).parts;      // which parts fred-core has switched on
  const running = (cp.telemetry || {}).state === "running";
  const d = drafts[pi] || {};
  const rows = SETS.map((def) => {
    const piHas = inForce[def.key];
    const base = w[def.key] ?? piHas, changed = def.key in d, v = changed ? d[def.key] : base;
    const known = base != null;
    const small = [changed ? `was ${fmt(base, def.dec)} · ` : "", `allowed ${fmt(def.lo, def.dec)}–${fmt(def.hi, def.dec)}`,
      def.note ? ` · ${def.note}` : "",
      piHas != null && known && Math.abs(piHas - base) > 1e-9 ? ` · ${pi} still has ${fmt(piHas, def.dec)}` : ""].join("");
    const on = !!(def.part && parts && parts[def.part]);
    // Off works from here; On is on the host-pi screen, so whoever starts a part is in the room.
    const off = on && ops ? h("button", { class: "hb fp-sp-off", type: "button", disabled: u.busy === `${def.part}_off` || null,
      "aria-label": `Switch ${def.word === "temperature" ? "heater" : def.word} off`, title: "Switch it off now. One press.",
      on: { click: () => request(pi, `${def.part}_off`, ctx) } }, "Off") : h("span", { class: "fp-sp-off" });
    const tag = def.part && parts && running ? h("span", { class: "fp-sp-tag" + (on ? " on" : ""),
      title: on ? "Switched on, as fred-core reports." : "Switched off. Switch it on from the host-pi screen." },
      on ? "On" : "Off") : null;
    const flipped = def.part === "extruder" ? (cp.telemetry || {}).extruder_flipped : null;   // undefined: older fred-core
    const dir = flipped == null || !ops ? null : h("button", { class: "hb fp-sp-dir", type: "button",
      title: on ? "Switch the extruder off to change its direction." : `Turn the extruder the other way. Saved on ${pi}.`,
      disabled: on || cp.stale || String(u.busy).startsWith("extruder_dir") || null,
      on: { click: () => request(pi, `extruder_dir_${flipped ? "normal" : "flipped"}`, ctx) } },
      `⇄ Direction: ${flipped ? "flipped" : "normal"}`);
    return h("div", { class: "fp-sp-row" + (changed ? " changed" : "") },
      h("div", { class: "name" }, def.name, tag, " ", h("b", null, `${fmt(v, def.dec)} ${def.unit}`), h("small", null, small), dir),
      ops && known ? h("div", { class: "fp-sp-ctl" }, off,
        h("button", { class: "hb sq", type: "button", "aria-label": `Lower ${def.word}`, title: `− ${stepFor(def, v, -1)} ${def.unit}`,
          disabled: v <= def.lo || u.busy === "send" || null, on: { click: () => nudge(pi, cp, def, -1) } }, "−"),
        h("input", {
          class: "fp-sp-in num", type: "number",
          min: String(def.lo), max: String(def.hi), step: String(def.fine ? def.fine.step : def.step),
          value: fmt(v, def.dec), "aria-label": `${def.name} (${def.unit})`,
          disabled: u.busy === "send" || null,
          on: { change: (e) => setDirect(pi, cp, def, e.target.value) },
        }),
        h("button", { class: "hb sq", type: "button", "aria-label": `Raise ${def.word}`, title: `+ ${stepFor(def, v, 1)} ${def.unit}`,
          disabled: v >= def.hi || u.busy === "send" || null, on: { click: () => nudge(pi, cp, def, 1) } }, "+")) : null);
  });
  const changes = changeWords(pi, cp);
  let foot = null;
  if (!ops) foot = h("div", { class: "note" }, `Your role (${ctx.me.role}) can see the setpoints. Changing them needs operator access.`);
  else if (changes.length && u.confirm === "send") {
    const list = changes.join(", ");
    foot = h("div", { class: "confirm fp-actions", role: "group", "aria-label": `Confirm setpoints for ${pi}` },
      h("span", { class: "q" }, "Send ", h("b", null, list), ` to ${pi}?`),
      h("button", { class: "hb warnbtn", type: "button", disabled: u.busy === "send" || null, on: { click: () => sendSetpoints(pi, ctx) } },
        u.busy === "send" ? [h("span", { class: "spin" }), "Sending…"] : "Send"),
      h("button", { class: "hb", type: "button", on: { click: () => { u.confirm = null; redraw(); } } }, "Cancel"));
  } else if (changes.length) {
    foot = h("div", { class: "fp-actions" },
      h("button", { class: "hb pri", type: "button", title: "Two presses: check the list, then send it to fred-core.",
        on: { click: () => { u.confirm = "send"; redraw(); } } }, "Send…"),
      h("button", { class: "hb", type: "button", title: "Forget the changes made here.",
        on: { click: () => { delete drafts[pi]; u.sendErr = null; redraw(); } } }, "Undo changes"));
  }
  return panel("Setpoints", ctrText("sent to fred-core", "What the hub sends to fred-core on this Pi every 0.5 s. Amber: changed here, not sent yet."),
    cp, [rows, foot, u.sendErr ? h("div", { class: "note r" }, `Not sent: ${u.sendErr}`) : null], "fp-setpoints");
}

async function sendSetpoints(pi, ctx) {
  const u = U(pi);
  u.busy = "send"; redraw();
  const r = await post("/api/core/setpoints", { pi, changes: { ...(drafts[pi] || {}) } });
  u.busy = null; u.confirm = null;
  if (r && r.ok) { delete drafts[pi]; u.sendErr = null; toast(`Setpoints sent to ${pi}.`, true); }
  else { u.sendErr = (r && r.error) || "no answer from the hub."; toast(`${pi} setpoints not sent: ${u.sendErr}`); }
  ctx.refresh();
}

// ------------------------------------------------------------------ column 3: safety guard, events, this Pi
async function request(pi, action, ctx) {
  const u = U(pi);
  u.busy = action; u.confirm = null; redraw();
  const r = await post("/api/core/request", { pi, action });
  u.busy = null;
  const err = (r && r.error) || "no answer from the hub.";
  if (action === "stop") {
    if (r && r.ok) toast(`${pi} stopped: heater, fan and motors off.`, true);
    else toast(`${pi}: stop not confirmed. ${err.includes("12 V") ? err : `${err} Use the 12 V switch.`}`);
  } else if (!(r && r.ok)) {
    const what = action.startsWith("extruder_dir") ? "Extruder direction"
      : { cancel: "Cancel", clear_trip: "Clear trip" }[action] || action.replace("_", " ");
    toast(`${what} on ${pi}: ${err}`);
  }
  else if (action === "clear_trip") toast(`Trip cleared on ${pi}. It is idle: nothing runs until Start.`, true);
  ctx.refresh();
}

const spinning = (label) => [h("span", { class: "spin" }), label];

function gl(tone, k, v, hint) {
  return h("div", { class: "gl", title: hint }, h("span", { class: "lamp" + (tone ? ` fp-lamp-${tone}` : "") }),
    h("span", { class: "k" }, k), h("span", { class: "v" + (tone ? ` ${tone}` : "") }, v));
}

function guardPanel(pi, cp, ctx) {
  const t = cp.telemetry || {}, u = U(pi), ops = isOps(ctx);
  const linked = t.mode === "shared" || t.mode === "own";
  const la = t.link_age_s;
  const linkTone = !cp.telemetry ? "" : la == null ? (linked ? "r" : "") : linked && la > LINK_TIMEOUT_S ? "r"
    : linked && la > LINK_TIMEOUT_S / 2 ? "a" : "";
  const thermFault = t.trip && /thermistor/i.test(t.trip);
  const thermTone = !cp.telemetry ? "" : thermFault ? "r" : t.temp_c == null ? "a" : "";
  const st = t.state;
  const cut = cutoffOf(t);
  const clearAt = cut == null ? `${CLEAR_MARGIN_C} °C under the cutoff` : `${cut - CLEAR_MARGIN_C} °C`;
  const rows = h("div", { class: "fp-guard" },
    gl(t.temp_c != null && cut != null && t.temp_c >= cut ? "r" : "", "Over-temperature cutoff",
      cut == null ? "?" : `${cut} °C`,
      "fred-core turns the heater off and latches it when the 2-second average reaches this. A person has to clear it, "
      + `${cut == null ? CLEAR_MARGIN_C + " °C below it" : "below " + (cut - CLEAR_MARGIN_C) + " °C"}. `
      + "Changed on the host-pi touchscreen (Limits)."),
    gl(linkTone, "Link to host-pi", !cp.telemetry ? "?" : la == null ? "never" : `${num(la, 1)} s`,
      linked ? `Time since the last setpoints from host-pi. Over ${LINK_TIMEOUT_S} s: heater and motors off.`
        : "Time since the last setpoints from host-pi. Normal mode: losing the hub keeps the last settings."),
    gl(thermTone, "Thermistor", !cp.telemetry ? "?" : thermFault ? "Fault" : t.temp_c == null ? "No reading" : "OK",
      "OK: fred-core gets a plausible reading. Fault: it read open or short several times in a row and tripped."));
  const busy = u.busy;
  const ledRow = h("div", { class: "fp-led-box" }, ledStrip(cp.led_mode || t.led_mode || "idle_ready"), helpBtn("led_strip"));
  const parts = [ledRow, rows];

  if (st === "tripped") {
    parts.push(h("div", { class: "fp-trip", role: "alert" },
      h("span", { class: "q" }, h("b", null, "Tripped: "), t.trip || "no reason given",
        ". Heater and motors are off until someone clears it."),
      ops && u.confirm !== "clear" ? h("button", { class: "hb", type: "button", disabled: !!busy || null,
        title: `Two presses. Allowed only below ${clearAt}. The machine goes back to idle.`,
        on: { click: () => { u.confirm = "clear"; redraw(); } } }, "Clear trip") : null));
    if (ops && u.confirm === "clear") {
      parts.push(h("div", { class: "confirm", role: "group", "aria-label": `Confirm clear trip on ${pi}` },
        h("span", { class: "q" }, `Clear the trip on ${pi}? Allowed only below ${clearAt}. `
          + "It goes back to idle. Nothing starts until Start is pressed twice on the host-pi screen."),
        h("button", { class: "hb warnbtn", type: "button", disabled: !!busy || null, on: { click: () => request(pi, "clear_trip", ctx) } },
          busy === "clear_trip" ? spinning("Clearing…") : "Clear"),
        h("button", { class: "hb", type: "button", on: { click: () => { u.confirm = null; redraw(); } } }, "Cancel")));
    }
  }

  if (st === "armed") {
    countEl = h("span", { class: "count", "aria-label": "seconds left" }, secondsLeft(u.deadline));
    parts.push(h("div", { class: "armed fp-armed", role: "status" }, countEl,
      h("span", { class: "q" }, "Waiting for the second press on the ", h("b", null, "host-pi screen"), "."),
      ops ? h("button", { class: "hb", type: "button", disabled: !!busy || null, title: "Cancel the start. Nothing runs.",
        on: { click: () => request(pi, "cancel", ctx) } }, busy === "cancel" ? spinning("Cancelling…") : "Cancel") : null));
  } else countEl = null;

  if (st === "idle") {
    parts.push(h("div", { class: "fp-startrow", title: `Start ${pi} on the host-pi touchscreen (two presses), `
      + "so whoever starts it is in the room. Stop works from here." }, "Start: host-pi screen"));
  }

  // STOP is always here, one press, no confirm, for every role. It sits outside .body so a stale panel keeps it red.
  const stop = h("div", { class: "fp-stoprow" },
    h("button", { class: "hb stop fp-big", type: "button",
      title: `Heater, fan and motors off on ${pi}. One press, no confirm. The 12 V switch is the real e-stop.`,
      on: { click: () => request(pi, "stop", ctx) } }, busy === "stop" ? spinning("Stopping…") : `STOP ${pi}`));
  const sec = panel("Safety guard", ctrText(`runs on ${pi}`, "The guard is part of fred-core on the FrED Pi. It holds even if the hub is gone."),
    cp, parts);
  sec.append(stop);
  return sec;
}

function eventsPanel(pi, cp) {
  const ev = (cp.events || []).slice(0, 5);
  const body = ev.length ? h("ul", { class: "fp-events" }, ev.map((e) => {
    const [word, tone] = EVENT_WORDS[e.kind] || [e.kind, ""];
    return h("li", { title: e.detail || null }, h("span", { class: "t" }, e.ts ? hms(e.ts) : "?"),
      h("b", { class: tone || null }, word), h("span", { class: "d" }, e.detail || ""));
  })) : h("div", { class: "empty" }, "No events since the hub started.");
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Recent events"), helpBtn("fred_events"), h("span", { class: "rule" }),
      ctrText("from fred-core", "Times are the Pi's clock. Hover a row for the full text.")),
    h("div", { class: "body" }, body));
}

function thisPiPanel(pi, p, cp, coreMode) {
  const ft = (p && p.telemetry) || {};
  const t = cp.telemetry || {};
  const m = (x) => h("span", { class: "m" }, x);
  const cpu = ft.cpu_c;
  const tw = throttleWords(ft.throttled);
  const slowed = Boolean(ft.throttled && (ft.throttled.softtemp_now || ft.throttled.throttled_now));
  const agent = !p || p.status === "unknown" ? m("no data yet") : p.status === "online" ? "online"
    : h("span", { class: p.status === "offline" ? "r" : "a" }, `${p.status === "offline" ? "Offline" : "Stale"} · last heard ${ago(p.age_s)}`);
  return h("section", { class: "pnl" + (p && p.status !== "online" ? " stale" : "") },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "This Pi"), h("span", { class: "rule" }), ctrText(pi)),
    h("div", { class: "body" }, kv([
      ["Mode", cp.telemetry ? [modeLabel(t.mode), t.mode !== coreMode ? m(` · switching to ${modeLabel(coreMode)}`) : ""] : m("unknown"),
        "The mode fred-core on this Pi runs in now, from its own telemetry."],
      ["CPU temp", cpu == null ? m("unknown") : h("span", { class: slowed ? "r" : cpu >= CPU_HOT_C ? "a" : null }, `${Math.round(cpu)} °C`),
        `From the fleet agent (vcgencmd). Amber from ${CPU_HOT_C} °C, red while the Pi is slowing itself.`],
      ["Throttling", ft.throttled == null || ft.throttled.raw == null ? m("unknown")
        : tw.length ? tw.map(([w, tone], i) => [i ? ", " : "", h("span", { class: tone }, w)]) : "None",
      "From vcgencmd get_throttled, via the fleet agent: low voltage or heat, now or since boot."],
      ["Fleet agent", agent, "The fleet agent sends these numbers every 2 s, separately from fred-core."],
    ])));
}

// ------------------------------------------------------------------ tab
function sigOf(...parts) { return JSON.stringify(parts); }

export function render(root, ctx) {
  last = { root, ctx };
  const s = ctx.state;
  const core = s.core;
  if (!core || !core.pis) {
    root.replaceChildren(h("section", { class: "pnl" }, h("div", { class: "empty" },
      "The hub doesn't report fred-core yet. Update the hub to the version with the FrED tab.")));
    return;
  }
  const pis = s.order.filter((pi) => s.pis[pi] && s.pis[pi].machine);
  if (!pis.length) { root.replaceChildren(h("div", { class: "empty" }, "No FrED machines.")); return; }
  const hashParts = (location.hash || "").replace("#", "").split("/");
  if (hashParts[0] === "fred" && hashParts[1] && pis.includes(hashParts[1]) && hashParts[1] !== sel) {
    sel = hashParts[1];
    try { localStorage.setItem("fred-tab-pi", sel); } catch {}
    window.dispatchEvent(new CustomEvent("fred:pick", { detail: { pi: sel } }));
  }
  if (!sel || !pis.includes(sel)) sel = pis[0];
  let box = root.querySelector(".fp");
  if (!box) {
    box = h("div", { class: "fp" },
      h("div", { class: "fp-mode" }), h("div", { class: "fp-picker-wrap" }, h("div", { class: "fp-picker", role: "group", "aria-label": "Machine" }), helpBtn("fred_compare")),
      h("div", { class: "fp-grid" }, h("div", { class: "fp-col c1" }), h("div", { class: "fp-col c2" }), h("div", { class: "fp-col c3" })));
    root.replaceChildren(box);
  }
  const ops = isOps(ctx);
  ctx.keyed(box.querySelector(".fp-mode"), [{ key: "m",
    sig: sigOf(core.mode, modePend, modeBusy, ops, ctx.me.role,
      Object.entries(core.pis).map(([pi, cp]) => [pi, cp.telemetry && cp.telemetry.mode, cp.stale])),
    build: () => modeBar(core, ctx) }]);
  ctx.keyed(box.querySelector(".fp-picker"), picker(pis, core));

  const pi = sel;
  const cp = core.pis[pi] || { telemetry: null, stale: true, events: [] };
  const t = cp.telemetry || {};
  const u = U(pi);
  if (t.state === "armed" && !cp.stale) {
    u.deadline = Date.now() + Math.max(0, (t.arm_remaining_s || 0) - (cp.age_s || 0)) * 1000;
  } else u.deadline = 0;
  loadHistory(pi);
  const now = s.now;
  const h_at = hist[pi] && hist[pi].at;
  const live = !!cp.telemetry && !cp.stale;
  const tsig = (keys) => keys.map((k) => t[k]);
  // Each panel is rebuilt only when what it shows changed, so buttons keep focus between polls.
  ctx.keyed(box.querySelector(".c1"), [
    { key: `t-${pi}`, sig: sigOf(live, tsig(["temp_filtered_c", "temp_c", "heater_pct", "setpoints"]), h_at, Math.floor(now / 2)),
      build: () => tempPanel(pi, cp, now) },
    { key: `d-${pi}`, sig: sigOf(live, tsig(["diameter_mm", "diameter_src", "setpoints"]), h_at, Math.floor(now / 2)),
      build: () => diamPanel(pi, cp, now) },
    { key: `m-${pi}`, sig: sigOf(live, tsig(["spool_rpm", "spool_pct", "spool_ma", "spool_bus_v", "extruder_rpm", "fan_pct", "loop_period_s",
      "setpoints"]), h_at, Math.floor(now / 2)), build: () => motorsPanel(pi, cp, now) },
  ]);
  ctx.keyed(box.querySelector(".c2"), [
    { key: `s-${pi}`, sig: sigOf(live, cp.desired, t.setpoints, t.parts, t.state, t.extruder_flipped, drafts[pi], u.confirm, u.busy, u.sendErr, ops, ctx.me.role),
      build: () => setPanel(pi, cp, ctx) },
    { key: `c-${pi}`, sig: sigOf(live, t.mode, cp.frame_ts, Math.round(Math.max(0, now - (cp.frame_ts || now)))),
      build: () => cameraPanel(pi, cp, now) },
  ]);
  ctx.keyed(box.querySelector(".c3"), [
    { key: `g-${pi}`, sig: sigOf(live, !!cp.telemetry, tsig(["state", "trip", "mode", "temp_c"]), num(t.link_age_s, 1), cp.led_mode || t.led_mode,
      u.confirm, u.busy, ops),
      build: () => guardPanel(pi, cp, ctx) },
    { key: `t2-${pi}`, sig: sigOf(cp.tier2_enabled, cp.tier2_held, cp.tier2_last_action, core.learned_rules_count, u.confirm, u.busy, ops),
      build: () => tier2Panel(pi, cp, core, ctx) },
    { key: `e-${pi}`, sig: sigOf(cp.events && cp.events.slice(0, 5)), build: () => eventsPanel(pi, cp) },
    { key: `p-${pi}`, sig: sigOf(s.pis[pi] && [s.pis[pi].status, Math.round((s.pis[pi].telemetry || {}).cpu_c || 0),
      (s.pis[pi].telemetry || {}).throttled, s.pis[pi].status === "online" ? 0 : ago(s.pis[pi].age_s)], t.mode, core.mode, !!cp.telemetry),
      build: () => thisPiPanel(pi, s.pis[pi], cp, core.mode) },
  ]);
}
