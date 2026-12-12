// Small helpers, after Jarvis Dash's dash-util.js: DOM built with calls and text nodes, never HTML strings,
// and no inline style attributes (the page's security policy blocks them; CSSOM via el.style is allowed).
const NS = "http://www.w3.org/2000/svg";

function addKids(el, kids) {
  for (const k of kids) {
    if (k == null || k === false) continue;
    if (Array.isArray(k)) addKids(el, k);
    else el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
function setAttrs(el, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.setAttribute("class", v);
    else if (k === "on") for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
    else if (k === "pctw") el.style.width = v;
    else if (k === "pctl") el.style.left = v;
    else if (k === "style") throw new Error("inline style is not allowed");
    else el.setAttribute(k, v === true ? "" : v);
  }
}
export function h(tag, attrs, ...kids) { const el = document.createElement(tag); setAttrs(el, attrs); addKids(el, kids); return el; }
export function svg(tag, attrs, ...kids) { const el = document.createElementNS(NS, tag); setAttrs(el, attrs); addKids(el, kids); return el; }

export function ago(s) {
  if (s == null) return "never";
  if (s < 5) return "just now";
  if (s < 90) return `${Math.round(s)} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
export function clock(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
export function day(ts) {
  const d = new Date(ts * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? clock(ts) : d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + clock(ts);
}
export function bytes(n) {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

// --- talking to the hub
export async function getJSON(url, timeoutMs = 8000) {
  // A hub that accepts the connection but never answers must still fail, so the page can say so.
  const r = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(timeoutMs) });
  if (!r.ok) throw new Error(`The hub answered ${r.status}.`);
  return r.json();
}
export async function post(url, body) {
  try {
    const r = await fetch(url, { method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Fred": "1" }, body: JSON.stringify(body || {}) });
    return await r.json();
  } catch (e) {
    return { ok: false, error: "Couldn't reach the hub. If anything might be running, use the 12 V switch." };
  }
}

let toastTimer = null;
export function toast(text, good = false) {
  let el = document.getElementById("toast");
  if (!el) { el = h("div", { id: "toast", class: "toast", role: "status" }); document.body.append(el); }
  el.className = "toast" + (good ? " good" : "");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 6000);
}

// Keep a list of children in a container, rebuilding a child only when its signature changed.
// items: [{ key, sig, build }]. Unchanged children keep their DOM (and focus).
export function keyed(box, items) {
  const old = box._keyed || new Map();
  const next = new Map();
  let prev = null;
  for (const it of items) {
    let rec = old.get(it.key);
    if (!rec || rec.sig !== it.sig) {
      const el = it.build();
      if (rec) rec.el.replaceWith(el);
      rec = { sig: it.sig, el };
    }
    next.set(it.key, rec);
    const want = prev ? prev.nextSibling : box.firstChild;
    if (want !== rec.el) box.insertBefore(rec.el, want);
    prev = rec.el;
  }
  for (const [k, r] of old) if (!next.has(k)) r.el.remove();
  box._keyed = next;
}

export function act(pi, action, args) { return post("/api/act", { pi, action, args: args || {} }); }

// A redraw while a finger is down replaces the button under it and the press is lost. Poll loops skip
// their redraw while held() is true; the next poll catches up. Gives up after 4 s.
let heldUntil = 0;
const release = () => { heldUntil = 0; };
export const held = () => Date.now() < heldUntil;
window.addEventListener("pointerdown", () => { heldUntil = Date.now() + 4000; }, true);
window.addEventListener("click", release, true);
for (const ev of ["pointerup", "pointercancel"]) window.addEventListener(ev, () => setTimeout(release), true);

// --- what a machine's state means, in one place (DESIGN.md status vocabulary)
// fred-core drives a FrED, so its report comes first; the agent's own fields still count and the riskier of the two
// wins. Silence is never read as idle.
export function withCore(state) {      // after every fetch: each machine carries fred-core's view as p.core
  const core = (state && state.core && state.core.pis) || {};
  for (const [pi, p] of Object.entries((state && state.pis) || {})) p.core = core[pi] || null;
  return state;
}
export const coreLive = (p) => Boolean(p.core && p.core.telemetry && !p.core.stale);
export function coreDoing(p) {         // from fred-core's last report, however old; null: none at all
  const t = p.core && p.core.telemetry;
  if (!t) return null;
  if (t.state === "tripped") return "Tripped";
  if (t.state === "running" || Object.values(t.parts || {}).some(Boolean)) return "Running";
  return t.state === "armed" ? "Armed" : "Idle";
}
export const partsOn = (p) => Object.entries((p.core && p.core.telemetry && p.core.telemetry.parts) || {})
  .filter(([, on]) => on).map(([name]) => name);
const agentArmed = (t) => Boolean(t.arm && t.arm.state === "armed");
// Stop may be hidden only when both reports say, freshly, that nothing is on.
export const knownIdle = (p) => {
  const t = p.telemetry || {};
  return p.status === "online" && coreLive(p) && coreDoing(p) === "Idle" && !t.app_running && !agentArmed(t);
};
// Something is on (or was, when last heard): the tiles must be what is on screen.
export const machineActive = (p) => ["Running", "Armed", "Tripped"].includes(coreDoing(p))
  || Boolean((p.telemetry || {}).app_running) || agentArmed(p.telemetry || {});
export const machineBusy = (p) => machineActive(p) || (p.status === "online" && !coreLive(p));

const ST = {
  offline: { cls: "st-offline", word: "Offline", tone: "red" },
  nodata: { cls: "st-unknown-pi", word: "No data", tone: "grey" },
  stale: { cls: "st-stale", word: "Stale", tone: "grey" },
  tripped: { cls: "st-offline", word: "Tripped", tone: "red" },
  running: { cls: "st-running", word: "Running", tone: "amb" },
  armed: { cls: "st-armed", word: "Armed", tone: "vio" },
  idle: { cls: "st-ok", word: "", tone: "" },
};
export function machineState(p) {
  const t = p.telemetry || {};
  const live = coreLive(p), doing = coreDoing(p), on = p.status === "online";
  if (live && doing === "Tripped") return ST.tripped;
  if ((live && doing === "Running") || (on && t.app_running)) return ST.running;
  if ((live && doing === "Armed") || (on && agentArmed(t))) return ST.armed;
  if (p.status === "offline") return ST.offline;
  if (p.status === "unknown") return ST.nodata;
  if (p.status === "stale") return ST.stale;
  if (p.machine && !live) return doing == null ? ST.nodata : ST.stale;
  return ST.idle;
}

// Thermistor reading with its source; amber when it can't be room temperature while idle.
export function reading(p) {
  const t = p.telemetry || {};
  if (!p.machine) return { text: null, note: "Hub: no FrED hardware" };
  if (p.status === "offline" || p.status === "unknown") return { text: null, note: "No reading" };
  if (t.app_running) return { text: null, note: "App running: temperature is in the FrED app (VNC)" };
  if (!t.adc || t.adc.temp_c == null) return { text: null, note: t.adc_note || "No reading yet" };
  const c = t.adc.temp_c;
  // Read by the agent only while nothing runs, so near room temperature. fred-core's readings may be mid-heat.
  const odd = !t.adc.core && (c < 15 || c > 35);
  return { text: c.toFixed(1), volts: t.adc.volts, odd,
           note: odd ? "Not room temperature while idle: check the thermistor wires" : "" };
}

export const CPU_HOT_C = 80;          // a Pi 4 slows itself from about here
// Which throttle flags are worth a word. "now" flags are urgent; low voltage since boot points at the supply; having
// been hot earlier is only history (it is on after any long AI answer).
export function throttleWords(th) {
  if (!th || th.raw == null) return [];
  const w = [];
  if (th.undervolt_now) w.push(["Low voltage now", "r"]); else if (th.undervolt_since_boot) w.push(["Low voltage since boot", "a"]);
  if (th.softtemp_now || th.throttled_now) w.push(["Hot: slowed now", "r"]); else if (th.softtemp_since_boot || th.throttled_since_boot) w.push(["Was hot earlier", "m"]);
  return w;
}

export function emblem() {
  return svg("svg", { class: "emb", viewBox: "0 0 40 40", "aria-hidden": "true" },
    svg("circle", { cx: 20, cy: 20, r: 18 }), svg("text", { x: 20, y: 21 }, "FC"));
}

// One −/+ press of a level. A setting with `fine: { step, upTo }` moves in smaller steps at and below `upTo`.
export const stepFor = (def, v, dir) =>
  def.fine && (dir > 0 ? v < def.fine.upTo : v <= def.fine.upTo) ? def.fine.step : def.step;
