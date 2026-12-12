// FrED Copilot team site: header, STOP ALL, tabs and the 2 s poll of /api/state.
// Each tab lives in its own module and exports render(root, ctx).
import { h, post, toast, emblem, ago, keyed, act, held, withCore } from "./util.js";
import * as fleet from "./fleet-tab.js";
import * as control from "./control-tab.js";
import * as fred from "./fred-tab.js";
import * as doctor from "./doctor-tab.js";
import * as storage from "./storage-tab.js";
import * as team from "./team-tab.js";
import * as learnings from "./learnings-tab.js";
import * as tests from "./tests-tab.js";
import * as tier3 from "./tier3-tab.js";
import * as voice from "./voice.js";
import * as party from "./party.js";
import { wireHelpAttrs } from "./help-tip.js";
import { helpToggle, setHelpSource } from "./help-layer.js";
import { aiLine } from "./ai-line.js";

const TABS = [
  { id: "fleet", label: "Fleet", mod: fleet, group: "main", hint: "Live state of the five Pis" },
  { id: "fred", label: "FrED", mod: fred, group: "main", hint: "Run each FrED through fred-core, compare all 4 live, toggle Tier 2 rules" },
  { id: "tier3", label: "Advisor", mod: tier3, group: "main",
    hint: "Ask the model on the 4 FrED Pis; choose 27B or 4B; graduate verified Tier 2 rules",
    badge: (st) => {
      const lr = st.tier3 && st.tier3.latest;
      if (lr && lr.status === "running") return { text: "LIVE", cls: "run", title: "The cluster is answering" };
      if (st.tier3 && st.tier3.models && st.tier3.models.job) return { text: "SWITCH", cls: "run", title: "Changing the model" };
      const pending = lr && lr.status === "done" ? (lr.items || []).filter((i) => i.status === "pending").length : 0;
      return pending ? { text: String(pending), cls: "a", title: `${pending} waiting approval` } : null;
    } },
  { id: "learnings", label: "Learnings", mod: learnings, group: "main", hint: "What we learned: findings with their numbers, history and evidence" },
  { id: "control", label: "Control", mod: control, group: "tools", hint: "Stop, start, checks, logs, remote access" },
  { id: "doctor", label: "Doctor", mod: doctor, group: "tools", hint: "See and hear host-pi's room, capture and replay" },
  { id: "storage", label: "Storage", mod: storage, group: "tools", hint: "What is on each Pi, free disk, labels" },
  { id: "team", label: "Team", mod: team, group: "tools", hint: "Who does what, checklist, links" },
  { id: "tests", label: "Tests", mod: tests, group: "tools", hint: "Tests on the Pis: running, waiting and finished",
    badge: (st) => tests.badge(st) },
];
const POLL_MS = 2000;
const FAST_POLL_MS = 500;
let toolsOpen = false;
const STATE_TIMEOUT_MS = 5000;   // a hub that accepts but never answers counts as lost
const $ = (id) => document.getElementById(id);

let state = null;       // last good /api/state
let lastOk = 0;         // Date.now() of the last good answer
let timer = null;
let busy = false;
let current = "fleet";
let headSig = "";
const line = aiLine(() => { location.hash = "tier3"; });

function ctx() {
  return { state, me: state.me, keyed, act, refresh: poll,
           can: (name) => !!(state.actions[name] && state.actions[name].allowed) };
}

// ------------------------------------------------------------------ header
const THROTTLE_NOW = (th) => !!(th && (th.undervolt_now || th.throttled_now || th.softtemp_now));

// Machines and their heaters are on the tiles. Only a Stop that was not confirmed is repeated up here, on every tab.
const unstopped = (s) => s.order.filter((p) => ((s.pis[p].telemetry || {}).last_stop || {}).ok === false);

function glowClass(s) {
  let crit = false, warn = false;
  for (const name of s.order) {
    const p = s.pis[name], t = p.telemetry || {};
    if (t.last_stop && t.last_stop.ok === false) crit = true;
    if (p.status === "offline" && t.app_running) crit = true;
    if (p.status !== "online") warn = true;
    if (THROTTLE_NOW(t.throttled)) warn = true;
  }
  return crit ? "g-crit" : warn ? "g-warn" : "g-ok";
}

function renderHead() {
  const s = state;
  const stuck = unstopped(s);
  const pOn = party.isActive();
  const hype = pOn ? party.hypeText() : "";
  if (!line.el.isConnected) $("sit").replaceWith(Object.assign(line.el, { id: "sit" }));
  line.ai(s, s.now);      // its clock moves on every poll, so it is outside the check below
  const sig = JSON.stringify([stuck, s.me, glowClass(s), s.actions.stop, pOn, hype]);
  if (sig === headSig) return;
  headSig = sig;
  $("glow").className = "topglow " + glowClass(s);
  line.note(stuck.length ? [h("span", { class: "r" }, `${stuck.join(", ")} stop not confirmed: use the 12 V switch`)]
    : pOn ? [h("span", { class: "party-ticker" }, "✦ ", hype)] : []);
  const me = s.me || {};
  const name = me.user && me.user !== "unknown" ? me.user : "Not signed in";
  $("who").replaceChildren(h("b", { title: me.login || "No Tailscale login on this request" }, name), ` · ${me.role}`);
  const stop = $("stopall");
  stop.hidden = !(s.actions.stop && s.actions.stop.allowed);
  if ($("stopall-help")) $("stopall-help").hidden = stop.hidden;
}

async function stopAll() {
  party.forceOff();
  const btn = $("stopall");
  btn.disabled = true;
  btn.textContent = "Stopping…";
  const sent = post("/api/stop_all", {});
  try { voice.stopSpeech(); } catch (e) { console.error("voice", e); }   // after the stop is on its way
  const r = await sent;
  btn.disabled = false;
  btn.textContent = "STOP ALL";
  if (!r || r.ok === false || typeof r !== "object") {
    toast(`STOP ALL failed: ${(r && r.error) || "no answer"}. Use the 12 V switch on every machine.`);
    return poll();
  }
  const good = [], bad = [];
  for (const [pi, rep] of Object.entries(r)) (rep && rep.ok ? good : bad).push([pi, rep]);
  if (!bad.length) toast(`Stopped all ${good.length} machines. Pins held low.`, true);
  else {
    const failed = bad.map(([pi, rep]) => `${pi} (${(rep && rep.error) || "no answer"})`).join("; ");
    toast(`Stopped: ${good.map(([pi]) => pi).join(", ") || "none"}. Not confirmed: ${failed} Use the 12 V switch on those.`);
  }
  poll();
}

// ------------------------------------------------------------------ lost hub
function setLost(isLost) {
  document.body.classList.toggle("st-unknown", isLost);
  const box = $("lost");
  if (!isLost) { box.hidden = true; return; }
  const heard = lastOk ? `last heard ${ago((Date.now() - lastOk) / 1000)}` : "no answer since this page opened";
  box.replaceChildren(
    h("div", { class: "qr", "aria-hidden": "true" }, "?"),
    h("div", null, h("div", { class: "big" }, "Can't reach the hub"),
      h("div", { class: "sm" }, `${heard}. What you see below may be out of date. If anything might be running, use the 12 V switch.`)),
    h("div", { class: "sp" }),
    h("button", { class: "hb", type: "button", on: { click: () => poll() } }, "Retry"));
  box.hidden = false;
  $("glow").className = "topglow g-unk";
  headSig = "";
}

// ------------------------------------------------------------------ tabs
let tabSig = "";
function tabBadge(t) {
  if (!t.badge || !state) return null;
  try { return t.badge(state); } catch (e) { console.error("tab badge", e); return null; }
}
function renderTabs() {
  const badges = TABS.map(tabBadge);
  const sig = current + "|" + toolsOpen + "|" + JSON.stringify(badges);
  if (sig === tabSig) return;
  tabSig = sig;
  const mainTabs = TABS.map((t, i) => [t, badges[i]]).filter(([t]) => t.group === "main");
  const toolTabs = TABS.map((t, i) => [t, badges[i]]).filter(([t]) => t.group === "tools");
  const activeTool = toolTabs.find(([t]) => t.id === current);
  const toolBadge = toolTabs.map(([, b]) => b).find(Boolean) || null;

  const mkBtn = (t, b) => h("button", {
    class: "tab" + (t.id === current ? " here" : ""), type: "button", title: t.hint,
    "aria-current": t.id === current ? "page" : null,
    on: { click: () => { toolsOpen = false; location.hash = t.id; } } }, t.label,
    b ? h("span", { class: "n" + (b.cls ? " " + b.cls : ""), title: b.title || null }, b.text) : null);

  const menu = toolsOpen ? h("div", { class: "tools-menu", role: "menu" },
    ...toolTabs.map(([t, b]) => h("button", {
      class: "tools-item" + (t.id === current ? " here" : ""), type: "button", role: "menuitem", title: t.hint,
      on: { click: () => { toolsOpen = false; location.hash = t.id; } } },
      h("span", null, t.label),
      b ? h("span", { class: "n" + (b.cls ? " " + b.cls : "") }, b.text) : null))) : null;

  const toolsBtn = h("div", { class: "tools-wrap" },
    h("button", {
      class: "tab tools-btn" + (activeTool ? " here" : ""), type: "button",
      "aria-expanded": toolsOpen ? "true" : "false",
      title: "Ops & dev tabs: Control, Doctor, Storage, Team, Tests",
      on: { click: (e) => { e.stopPropagation(); toolsOpen = !toolsOpen; renderTabs(); } },
    }, activeTool ? `Tools · ${activeTool[0].label}` : "Tools",
      toolBadge ? h("span", { class: "n" + (toolBadge.cls ? " " + toolBadge.cls : "") }, toolBadge.text) : null,
      h("span", { class: "caret", "aria-hidden": "true" }, toolsOpen ? "▴" : "▾")),
    menu);

  $("tabs").replaceChildren(
    ...mainTabs.map(([t, b]) => mkBtn(t, b)),
    h("span", { class: "tab-sep", "aria-hidden": "true" }),
    toolsBtn);
}

function showTab() {
  const want = (location.hash || "").replace("#", "").split("/")[0];   // "#learnings/L-001" -> "learnings"
  current = TABS.some((t) => t.id === want) ? want : "fleet";
  for (const t of TABS) $("tab-" + t.id).hidden = t.id !== current;
  renderTabs();
  renderBody();
}

function renderBody() {
  if (!state) return;
  const t = TABS.find((x) => x.id === current);
  t.mod.render($("tab-" + t.id), ctx());
}

// ------------------------------------------------------------------ poll
export async function poll() {
  clearTimeout(timer);
  if (busy) return;
  if (document.hidden) return;
  busy = true;
  try {
    const r = await fetch("/api/state", { cache: "no-store", signal: AbortSignal.timeout(STATE_TIMEOUT_MS) });
    if (!r.ok) throw new Error(`The hub answered ${r.status}.`);
    state = withCore(await r.json());
    lastOk = Date.now();
    setLost(false);
    try { party.sync(state); } catch (e) { console.error("party", e); }
    if (!held()) {
      renderHead();
      renderTabs();
      renderBody();
    }
    try { voice.update(state); } catch (e) { console.error("voice bar", e); }   // never shows the hub as lost
  } catch (e) {
    setLost(true);
  } finally {
    busy = false;
    const t3Running = Boolean(state && state.tier3 && state.tier3.latest && state.tier3.latest.status === "running");
    if (!document.hidden) timer = setTimeout(poll, t3Running ? FAST_POLL_MS : POLL_MS);   // a model switch is slow: 2 s is enough
  }
}

function start() {
  $("emb").replaceWith(emblem());
  wireHelpAttrs(document);
  $("stopall").addEventListener("click", stopAll);
  setHelpSource(() => state);
  helpToggle($("helpbtn"));
  window.addEventListener("hashchange", showTab);
  document.addEventListener("click", () => { if (toolsOpen) { toolsOpen = false; renderTabs(); } });
  try {
    party.mount({
      button: $("partybtn"),
      onChange: () => { if (state) { headSig = ""; renderHead(); } },
    });
  } catch (e) { console.error("party mount", e); }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timer);
    else poll();
  });
  // The voice bar on every tab (fleet/hub/static/voice.js; contract: fleet/voice/contract.py).
  try { voice.mount($("voice"), { getState: () => state, refresh: poll, fredPick: fred.picked, tab: () => current }); }
  catch (e) { console.error("voice bar", e); }
  showTab();
  poll();
}

start();
