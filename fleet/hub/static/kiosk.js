// host-pi's touchscreen: four machine tiles, a Stop on every machine not known idle, Talk, and STOP ALL.
// Role "kiosk" may look, take photos and stop only. Stop and STOP ALL act on one press, by design (no confirm).
// Tiles are built once and updated in place, so a 2 s refresh never swallows a press on Stop.
import { h, svg, ago, post, machineState, reading, emblem, held, withCore, knownIdle, machineActive,
  CPU_HOT_C } from "./util.js";
import * as doctor from "./kiosk-doctor.js";
import * as party from "./party.js";
import { ledStrip } from "./led-strip.js";
import { closeHelp } from "./help-tip.js";
import { helpToggle, setHelpSource } from "./help-layer.js";
import { createKioskFred } from "./kiosk-fred.js";
import { aiLine } from "./ai-line.js";
import * as tabs from "./kiosk-tabs.js";
import * as handsfree from "./kiosk-handsfree.js";

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 4000;
const RESULT_MS = 15000;
const GOOD_MS = 6000;
const TURN_POLL_MS = 400;
const TURN_POLL_MAX_MS = 65000;
const MACHINE_WAIT_MS = 60000;
const TERMINAL_STATES = new Set(["done", "unconfirmed", "failed", "refused", "answered", "cancelled", "expired"]);
const SWITCH = "Use the 12 V switch.";
// Same order as fleet/common.py FRED_MACHINES; replaced by the hub's own order once it answers.
const DEFAULT_MACHINES = ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi"];

const $ = (id) => document.getElementById(id);
let state = null;          // last /api/state that answered
let lastHeard = null;      // Date.now() of that answer
let hubDown = false;
let note = null;           // {text, tone, until, spin, crit, fresh}: last action's result in the bar
let stopAllBusy = false;
const tiles = new Map();   // pi -> element refs
let order = [];

// Voice state (no text box or drawer here; the voice button is kiosk-handsfree.js)
let pollTimer = null;
let pollSeq = 0;
let pendingPick = null;    // { turnId, until }
let waitingCard = null;    // { turnId, heard, until }: a Send/Cancel card the hub is still holding

let selectedPi = null;     // per-FrED control sheet on host-pi touchscreen
let onState = () => {};    // Talk's trip announcements (kiosk-handsfree.js)

// ------------------------------------------------------------------ build once
const line = aiLine(() => tabs.go("tier3"));
const clk = h("div", { class: "clk num" });
const msg = h("div", { class: "msg", role: "status", "aria-live": "polite" });
const pickRow = h("div", { class: "kpick", hidden: true, role: "group", "aria-label": "Choose a FrED machine" });
const msgArea = h("div", { class: "kbar-mid" }, msg);
// What was just said or done: a big card in the middle (Hung, 7 Dec). It stops short of the bar, so STOP ALL is
// never covered. The bar itself keeps only the standing status.
const popHeard = h("div", { class: "kpop-heard" });
const popText = h("div", { class: "kpop-text" });
const popCard = h("div", { class: "kpop-card", role: "status", "aria-live": "polite", title: "Tap to close",
  on: { click: dismissPop } }, popHeard, popText, pickRow);
const pop = h("div", { class: "kpop", hidden: true }, popCard);

const stopAllBtn = h("button", { class: "hb stop", type: "button", title: "Stops every FrED machine at once",
  on: { click: stopAll } }, "STOP ALL");

const kioskFred = createKioskFred({
  onClose: () => { selectedPi = null; kioskFred.resetSig(); $("grid").classList.remove("kctrl-mode"); buildGrid(order.length ? order : DEFAULT_MACHINES); render(); },
  onSay: (text, tone) => say(text, tone, RESULT_MS, { crit: tone === "r" }),
  onRefresh: (refetch) => { if (refetch) fetchState().then((s) => { state = s; render(); }).catch(() => {}); else render(); },
});

// A tab or "Machines" was picked from the drop-down: leave the machine sheet.
function closeViews() {
  if (selectedPi) { selectedPi = null; kioskFred.resetSig(); $("grid").classList.remove("kctrl-mode"); buildGrid(order.length ? order : DEFAULT_MACHINES); }
}

function openFred(pi) {
  selectedPi = pi;
  $("grid").classList.add("kctrl-mode");
  render();
}

// What Talk asked to see (fleet/voice/screen.py). It only changes what is drawn, never a machine.
function voiceScreen({ view, pi }) {
  const covered = !pop.hidden;
  note = null;
  const helped = closeHelp();
  renderBar();
  glow();
  if (view === "close" && (covered || helped)) { clearPick(); return; }
  if (view === "up" || view === "down") { scrollView(view === "up" ? -1 : 1); return; }
  if (view === "help") {                     // "show help" again takes it away (closeHelp above already switched it off)
    if (!helped) document.querySelector("#head .helpbtn").click();
    return;
  }
  if (view === "close" || view === "back") {
    clearPick();
    if (!(selectedPi && kioskFred.back(selectedPi))) tabs.go("");
  } else if (view === "home") tabs.go("");
  else if (view === "learned") tabs.go("learnings");   // one place for what we learned: the Learnings tab
  else if (view === "machine" || view === "limits" || view === "status") {
    const which = pi || selectedPi;
    if (!which) { say("Say which FrED.", "a", 8000, { crit: false }); return; }
    tabs.go("");
    kioskFred.show(which, view === "machine" ? "" : view);
    openFred(which);
  } else tabs.go(view);
  render();
}

// "scroll up/down": the first thing on show that has more than fits.
function scrollView(dir) {
  const box = [".htip-pop", ".htip-pop *", ".ktabpage:not([hidden])", ".ktabpage:not([hidden]) *", "#grid", "#grid *"]
    .flatMap((q) => [...document.querySelectorAll(q)])
    .find((el) => el.offsetParent && el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY));
  if (box) box.scrollBy({ top: dir * box.clientHeight * 0.8 });
}

function buildTile(pi) {
  const r = {
    lamp: h("span", { class: "lamp" }),
    name: h("span", { class: "pname" }, pi),
    word: h("span", { class: "word", hidden: true }),
    ctr: h("span", { class: "ctr", hidden: true }),
    v: h("span", { class: "v" }),
    u: h("span", { class: "u" }, "°C"),
    label: h("span", { class: "rlab" }),
    cpuVal: h("b"),
    memVal: h("b"),
    t2: h("span", { class: "kt2 num", hidden: true }),
    ledBox: h("div", { class: "kled" }),
    ledMode: "",
    quiet: h("span", { class: "quiet body" }),
    busy: false,
  };
  r.cpu = h("span", { class: "cpu body" }, "CPU ", r.cpuVal, " °C");
  r.mem = h("span", { class: "mem body", hidden: true }, "Memory ", r.memVal, " %");
  r.src = h("span", { class: "src rside" }, r.cpu, r.mem);     // right of the temperature: CPU temp and memory
  r.stop = h("button", { class: "hb stop", type: "button", title: `Stop everything on ${pi}`, hidden: true,
    on: { click: (e) => { e.stopPropagation(); stopOne(pi); } } }, "Stop");
  r.reading = h("div", { class: "reading none body" },
    h("div", { class: "rleft" }, h("div", { class: "rtop" }, r.v, r.u), r.label), r.src);
  r.root = h("section", {
    class: "ktile pnl st-unknown-pi stale", "aria-label": `${pi} — tap to control`,
    on: { click: (e) => { if (!e.target.closest("button")) openFred(pi); } },
  },
    h("div", { class: "ph" }, r.lamp, r.name, r.word, h("span", { class: "rule" }), r.t2, r.ctr),
    r.ledBox,
    r.reading,
    // The foot itself is not .body: a greyed tile keeps its Stop button red.
    h("div", { class: "foot" }, h("span", { class: "sp" }), r.quiet, h("span", { class: "ktap" }, "Tap →"), r.stop));
  return r;
}

function buildGrid(list) {
  order = list.slice();
  tiles.clear();
  for (const pi of order) tiles.set(pi, buildTile(pi));
  if (!selectedPi) $("grid").replaceChildren(...order.map((pi) => tiles.get(pi).root));
}

function build() {
  const emb = emblem();
  emb.classList.add("emb");
  const partyBtn = h("button", { class: "hb party-btn kparty", type: "button", "aria-pressed": "false" }, "Party");
  setHelpSource(() => state);
  $("head").replaceChildren(emb, line.el, helpToggle(), partyBtn, clk);
  const voice = handsfree.mount({ say, showTurn, target: () => selectedPi, screen: voiceScreen,
    clear: () => { note = null; clearPick(); renderBar(); glow(); },
    unsay: (text) => { if (note && note.text === text) { note = null; renderBar(); glow(); } } });
  onState = voice.trips;
  // Left group: status. Right group: volume, Talk, STOP ALL; on the machines screen it spans the right
  // tile column, so Vol − lines up with the tiles above it (kiosk.css, .kbar-r).
  $("bar").replaceChildren(voice.words.strip, h("div", { class: "kbar-l" }, msgArea),
    h("div", { class: "kbar-r" }, ...voice.volume, voice.button, stopAllBtn));
  $("page").append(pop, voice.panel, voice.words.card);
  buildGrid(DEFAULT_MACHINES);
  tabs.mount({ head: $("head"), grid: $("grid"), bar: $("bar"), onLeave: closeViews,
    refresh: () => fetchState().then((s) => { state = s; render(); }).catch(() => {}) });
  renderBar();
  tick();
  try { party.mount({ button: partyBtn, onChange: () => renderHead() }); }
  catch (e) { console.error("party", e); }
  // Doctor mode (kiosk-doctor.js): never allowed to break the tiles or the stops.
  try { doctor.mount({ head: $("head"), grid: $("grid"), sayFn: (text, tone, ms) => say(text, tone, ms, { crit: false }) }); }
  catch (e) { console.error("doctor", e); }
}

// ------------------------------------------------------------------ update in place
function hhmm(d) {
  return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}

function noteWords(p, r) {
  // reading() gives the reason there is no number; shorter words for the small screen.
  const t = p.telemetry || {};
  if (p.status === "offline") return "Offline · no reading";
  if (p.status === "unknown") return "No data from this Pi yet";
  if (t.app_running) return "Running · temperature in the app";
  return r.note || "No reading";
}

function updateTile(pi, p) {
  const r = tiles.get(pi);
  const t = p.telemetry || {};
  const ms = machineState(p);
  const greyed = p.status === "stale" || p.status === "unknown";
  r.root.className = `ktile pnl ${ms.cls}` + (greyed ? " stale" : "");

  r.word.hidden = !ms.word;
  r.word.className = `word ${ms.tone}`;
  r.word.textContent = ms.word;

  const showAge = (p.status === "stale" || p.status === "offline") && p.age_s != null;
  r.ctr.hidden = !showAge;
  r.ctr.textContent = showAge ? `seen ${ago(p.age_s)}` : "";

  const rd = reading(p);
  if (rd.text != null) {
    r.reading.className = "reading body" + (rd.odd ? " odd" : "");
    r.v.textContent = rd.text;
    r.u.hidden = false;
    r.label.hidden = false;
    r.label.textContent = rd.odd ? "Not room temperature · check the wires"
      : "Thermistor" + (rd.volts != null ? ` · ${rd.volts.toFixed(3)} V` : "");
  } else {
    r.reading.className = "reading none body";
    r.v.textContent = noteWords(p, rd);
    r.u.hidden = true;
    r.label.hidden = true;
  }

  const known = p.status === "online" || p.status === "stale";
  const cpu = known && t.cpu_c != null ? Math.round(t.cpu_c) : null;
  r.cpu.hidden = cpu == null;
  r.cpu.className = "cpu body" + (cpu != null && cpu >= CPU_HOT_C ? " hot" : "");
  r.cpuVal.textContent = cpu == null ? "" : String(cpu);
  const mem = known && t.mem_used_pct != null ? Math.round(t.mem_used_pct) : null;
  r.mem.hidden = mem == null;
  r.mem.className = "mem body" + (mem != null && mem > 90 ? " hot" : "");
  r.memVal.textContent = mem == null ? "" : String(mem);

  const cp = state && state.core && state.core.pis && state.core.pis[pi];
  const t2On = Boolean(cp && cp.tier2_enabled);
  const t2Act = cp && cp.tier2_last_action;
  if (t2Act && t2Act.action) {
    r.t2.hidden = false;
    r.t2.className = "kt2 num act";
    r.t2.textContent = `T2: ${t2Act.action}`;
  } else if (t2On) {
    r.t2.hidden = false;
    r.t2.className = "kt2 num";
    r.t2.textContent = "T2 ON";
  } else {
    r.t2.hidden = true;
  }

  r.stop.hidden = knownIdle(p) && !r.busy;      // anything not freshly idle keeps its Stop
  r.quiet.hidden = !r.stop.hidden;
  const lm = (cp && (cp.led_mode || (cp.telemetry && cp.telemetry.led_mode))) || "idle_ready";
  if (lm !== r.ledMode) {
    r.ledMode = lm;
    r.ledBox.replaceChildren(ledStrip(lm, { compact: true }));
  }
  r.quiet.textContent = t.stop_pins_held ? "Stopped" : "Idle";     // shown only when knownIdle
}

// On the machines screen the AI strip ends where the left tile column ends, so the header lines up with the tiles
// below it (kiosk.css, .slines.fit). Elsewhere (tabs, Doctor, machine sheet) it keeps its own width.
function fitLine() {
  const el = line.el, tile = document.querySelector("#grid .ktile"), page = $("page");
  const on = Boolean(tile && tile.offsetParent && !page.classList.contains("doc") && !page.classList.contains("tabbed"));
  el.classList.toggle("fit", on);
  el.style.width = "";                        // measure from its natural left edge
  if (!on) return;
  // A note beside the strip (the party ticker) goes into the free space to its right, so the strip keeps its width.
  const note = el.querySelector(".sline-note");
  const extra = note && note.offsetWidth ? note.offsetWidth + (parseFloat(getComputedStyle(el).columnGap) || 0) : 0;
  const w = Math.round(tile.getBoundingClientRect().right - el.getBoundingClientRect().left + extra);
  if (w > 120) el.style.width = `${w}px`;
}
window.addEventListener("resize", fitLine);

function renderHead() {
  clk.textContent = hhmm(new Date());
  fitLine();
  if (!state) { line.note([hubDown ? "Hub not answering" : "Waiting for the hub"]); line.ai(null); return; }
  // Hub down is said in the bottom-left message (renderBar), not up here.
  line.note(!hubDown && party.isActive() ? [h("span", { class: "party-ticker" }, "✦ 4× Pi · 27B")] : []);
  const rN = (state.core && state.core.learned_rules_count) || 0;
  line.ai(state, state.now, rN ? ` · ${rN} Tier 2 rules` : "");
}

function hubWords() {
  // The hub's own state for the bar: what is wrong now, with numbers. History stays in the detail views.
  if (!state) return null;
  const slowed = [], hot = [], volts = [], voltsEarlier = [];
  for (const pi of state.order || []) {
    const p = (state.pis || {})[pi];
    if (!p || !p.telemetry || p.status === "offline") continue;
    const t = p.telemetry, th = t.throttled || {}, name = pi.replace(/-pi$/, "");
    const temp = t.cpu_c == null ? "" : ` ${Math.round(t.cpu_c)}°`;
    if (th.softtemp_now || th.throttled_now) slowed.push(name + temp);
    else if (t.cpu_c != null && t.cpu_c >= CPU_HOT_C) hot.push(name + temp);
    if (th.undervolt_now) volts.push(name);
    else if (th.undervolt_since_boot) voltsEarlier.push(name);
  }
  const t3 = state.tier3 || {};
  const working = (t3.latest && t3.latest.status === "running") || (t3.model && t3.model.busy);
  const out = [];
  if (volts.length) out.push(`Low voltage: ${volts.join(", ")}`);
  if (slowed.length) out.push(`Slowed by heat: ${slowed.join(", ")}`);
  if (hot.length) out.push(`${working ? "Hot while the AI works" : "Hot"}: ${hot.join(", ")}`);
  if (voltsEarlier.length) out.push(`Low voltage earlier: ${voltsEarlier.join(", ")}`);
  return out.length ? { text: out.join(" · "), tone: volts.length || slowed.length ? "r" : "a" } : null;
}

function renderPop() {
  const live = note && (note.until == null || Date.now() < note.until);
  pop.hidden = !live;
  if (!live) return;
  const parts = /^Heard "(.*?)"(?: [→·] (.*))?$/s.exec(note.text);
  const heard = parts && parts[2] && parts[1] !== "(unclear)" ? `Heard "${parts[1]}"` : "";
  const body = parts && parts[2] ? parts[2] : note.text;
  popCard.className = "kpop-card" + (note.tone ? " " + note.tone : "") + (note.fresh ? " fresh" : "") +
    (body.length > 110 ? " long" : "") + (parts && parts[2] ? " cmd" : "");       // several FrEDs and parts in one question: smaller words, none cut off
  popHeard.hidden = !heard;
  popHeard.textContent = heard;
  if (note.spin) popText.replaceChildren(h("span", { class: "spin", "aria-hidden": "true" }), " ", body);
  else popText.textContent = body;
}

function dismissPop(ev) {
  if (ev.target.closest("button") || !pickRow.hidden) return;   // a question waits for its answer
  note = null;
  renderBar();
  glow();
}

function renderBar() {
  if (pendingPick && Date.now() >= pendingPick.until) clearPick();
  renderPop();
  let text, tone;
  if (hubDown) {
    const s = lastHeard == null ? null : (Date.now() - lastHeard) / 1000;
    text = "Hub not answering · showing last known · last heard " + (s == null ? "never" : ago(s));
    tone = "g";
  } else {
    const w = hubWords();
    if (w) ({ text, tone } = w);
    else {
      const on = state ? order.filter((pi) => state.pis[pi] && machineActive(state.pis[pi])) : [];
      text = (on.length ? `On: ${on.join(", ")}.` : "All quiet.") + " STOP ALL stops every FrED machine at once.";
      tone = "";
    }
  }
  msg.className = "msg" + (tone ? " " + tone : "");
  msg.textContent = text;
}

function glow() {
  const g = $("glow");
  let cls = "g-ok";
  if (hubDown) cls = "g-unk";
  else if (state) {
    const ps = order.map((pi) => (state.pis || {})[pi]).filter(Boolean);
    const critNote = note && note.tone === "r" && note.crit !== false && (note.until == null || Date.now() < note.until);
    if (ps.some((p) => p.status === "offline" || machineState(p).word === "Tripped") || critNote) cls = "g-crit";
    else if (ps.some((p) => p.status !== "online" || reading(p).odd)) cls = "g-warn";
  }
  g.className = "topglow " + cls;
}

function render() {
  if (state) {
    try { party.sync(state); } catch (e) { console.error("party", e); }
    const pis = state.pis || {};
    const machines = (state.order || []).filter((pi) => pis[pi] && pis[pi].machine);
    if (machines.length && machines.join() !== order.join()) buildGrid(machines);
    if (selectedPi) {
      kioskFred.render($("grid"), selectedPi, state);
    } else {
      for (const pi of order) if (pis[pi]) updateTile(pi, pis[pi]);
    }
  }
  document.body.classList.toggle("st-unknown", hubDown);
  tabs.update(state, anyMachine(machineActive));
  renderHead();
  renderBar();
  glow();
}

// ------------------------------------------------------------------ poll
async function fetchState() {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), POLL_TIMEOUT_MS);
  try {
    const r = await fetch("/api/state", { cache: "no-store", signal: ctl.signal });
    if (!r.ok) throw new Error(`hub answered ${r.status}`);
    return withCore(await r.json());
  } finally {
    clearTimeout(timer);
  }
}

async function tick() {
  try {
    state = await fetchState();
    lastHeard = Date.now();
    hubDown = false;
    onState(state);
  } catch (e) {
    hubDown = true;
  }
  if (!held()) render();
  setTimeout(tick, POLL_MS);
}

// ------------------------------------------------------------------ stopping
function say(text, tone, ms = RESULT_MS, opts = {}) {
  if (tone === "good" && ms === RESULT_MS) ms = GOOD_MS;   // good news covers the screen only briefly
  note = {
    text,
    tone,
    until: ms == null ? null : Date.now() + ms,
    spin: Boolean(opts.spin),
    crit: opts.crit !== undefined ? opts.crit : true,
    fresh: Boolean(opts.fresh),
  };
  if (ms != null) setTimeout(renderBar, ms + 50);
  renderBar();
  glow();
}

function failWord(reply) {
  const e = (reply && reply.error) || "";
  if (/couldn't reach/i.test(e)) return "unreached";
  return /did not answer/i.test(e) ? "no answer" : "not confirmed";
}

async function stopAll() {
  try { party.forceOff(); } catch {}   // never block STOP ALL
  try { cancelVoice(); } catch (e) { console.error("voice", e); }   // a voice problem must never block STOP ALL
  if (stopAllBusy) return;   // one STOP ALL at a time; the first is already reaching every machine
  stopAllBusy = true;
  say("Stopping every machine…", "a", null);
  const res = await post("/api/stop_all", {});
  stopAllBusy = false;
  const isMap = res && typeof res === "object" && Object.keys(res).length > 0
    && Object.values(res).every((v) => v && typeof v === "object" && "ok" in v);
  if (!isMap) {
    say(`STOP ALL did not reach the hub. ${SWITCH}`, "r");
    return;
  }
  const ok = [], fails = {};
  for (const [pi, reply] of Object.entries(res)) {
    if (reply.ok) ok.push(pi);
    else (fails[failWord(reply)] ||= []).push(pi);
  }
  if (!Object.keys(fails).length) { say(`Stopped all: ${ok.join(", ")}.`, "good"); return; }
  const parts = [];
  if (ok.length) parts.push(`Stopped ${ok.join(", ")}.`);
  if (fails["no answer"]) parts.push(`No answer: ${fails["no answer"].join(", ")}.`);
  if (fails["not confirmed"]) parts.push(`Not confirmed: ${fails["not confirmed"].join(", ")}.`);
  parts.push(SWITCH);
  say(parts.join(" "), "r");
}

async function stopOne(pi) {
  try { cancelVoice(); } catch (e) { console.error("voice", e); }   // a voice problem must never block Stop
  const r = tiles.get(pi);
  if (!r || r.busy) return;
  r.busy = true;
  r.stop.disabled = true;
  r.stop.textContent = "Stopping";
  say(`Stopping ${pi}…`, "a", null);
  const res = await post("/api/act", { pi, action: "stop" });
  r.busy = false;
  r.stop.disabled = false;
  r.stop.textContent = "Stop";
  if (res && res.ok) say(`${pi} stopped.`, "good");
  else if (failWord(res) === "unreached") say(`Stop did not reach the hub. ${SWITCH}`, "r");
  else if (failWord(res) === "no answer") say(`${pi} did not answer. ${SWITCH}`, "r");
  else say(`${pi}: stop not confirmed. ${SWITCH}`, "r");
  render();
}

function anyMachine(test) {
  const pis = (state && state.pis) || {};
  return order.some((pi) => pis[pi] && test(pis[pi]));
}

// ------------------------------------------------------------------ voice (the cards and answers in the bar)
function stopTurnPoll() {
  pollSeq++;
  if (pollTimer != null) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

function clearPick() {
  pendingPick = null;
  pickRow.hidden = true;
  pickRow.replaceChildren();
}

function cancelVoice() {
  waitingCard = null;
  stopTurnPoll();
  clearPick();
}

function formatTurn(turn, fallbackHeard) {
  const heard = (turn && turn.heard) || fallbackHeard || "";
  const reply = (turn && turn.reply) || "";
  if (heard && reply) return `Heard "${heard}" → ${reply}`;
  if (reply) return reply;
  if (heard) return `Heard "${heard}"`;
  return "Done.";
}

function toneForState(st) {
  if (st === "done" || st === "answered") return "good";
  if (st === "failed" || st === "refused") return "r";
  if (st === "unconfirmed" || st === "cancelled" || st === "expired") return "g";
  return "a";
}

function showTurn(turn, fallbackHeard = "") {
  if (!turn) {
    say(fallbackHeard ? `Heard "${fallbackHeard}"` : "Done.", "good", RESULT_MS, { crit: false });
    return;
  }
  const st = turn.state || "";
  if (turn.needs === "machine" || st === "needs_machine") {
    stopTurnPoll();
    const choices = Array.isArray(turn.choices) && turn.choices.length ? turn.choices : order;
    showPick(turn.id, choices, turn.heard || fallbackHeard || "", turn.reply || "Which FrED?");
    return;
  }
  if (turn.needs === "confirm" || st === "needs_confirm") {
    stopTurnPoll();
    showConfirm(turn.id, turn.heard || fallbackHeard || "", turn.reply || turn.summary || "Confirm?");
    return;
  }
  // A spoken "confirm" the hub refuses leaves the card waiting: put its Send button back (Talk had removed it).
  if (st === "refused" && String(turn.summary || "").startsWith("Confirm · ")
      && waitingCard && Date.now() < waitingCard.until) {
    showConfirm(waitingCard.turnId, waitingCard.heard, turn.reply, waitingCard.until);
    return;
  }
  clearPick();
  const isTerminal = TERMINAL_STATES.has(st);
  const text = formatTurn(turn, fallbackHeard);
  say(text, toneForState(st), isTerminal ? RESULT_MS : null, {
    spin: !isTerminal,
    crit: false,
    fresh: st === "done",
  });
  if (!isTerminal && turn.id) {
    startTurnPoll(turn.id, turn.heard || fallbackHeard || "");
  }
}

function startTurnPoll(turnId, heard) {
  stopTurnPoll();
  const mySeq = ++pollSeq;
  const deadline = Date.now() + TURN_POLL_MAX_MS;

  const step = async () => {
    if (mySeq !== pollSeq) return;
    let data = null;
    try {
      const r = await fetch("/api/voice/turns?since=0", { cache: "no-store" });
      if (r.ok) data = await r.json();
    } catch {}
    if (mySeq !== pollSeq) return;
    const found = data && Array.isArray(data.turns) ? data.turns.find((t) => t && t.id === turnId) : null;
    if (found) {
      if (found.needs === "machine" || found.state === "needs_machine"
          || found.needs === "confirm" || found.state === "needs_confirm") {
        showTurn(found, heard);
        return;
      }
      const isTerminal = TERMINAL_STATES.has(found.state);
      say(formatTurn(found, heard), toneForState(found.state), isTerminal ? RESULT_MS : null, {
        spin: !isTerminal,
        crit: false,
        fresh: found.state === "done",
      });
      if (isTerminal) return;
    }
    if (Date.now() < deadline) {
      pollTimer = setTimeout(step, TURN_POLL_MS);
    }
  };

  pollTimer = setTimeout(step, TURN_POLL_MS);
}

function showPick(turnId, choices, heard, reply) {
  pendingPick = { turnId, until: Date.now() + MACHINE_WAIT_MS };
  const list = choices.slice(0, 4);
  pickRow.setAttribute("aria-label", "Choose a FrED machine");
  pickRow.replaceChildren(...list.map((pi) => h("button", {
    class: "hb pickbtn",
    type: "button",
    on: { click: () => answerMachine(turnId, pi, heard) },
  }, pi)));
  pickRow.hidden = false;
  const prompt = heard ? `Heard "${heard}" · ${reply}` : reply;
  say(prompt, "a", MACHINE_WAIT_MS, { crit: false });
}

function showConfirm(turnId, heard, reply, until = Date.now() + MACHINE_WAIT_MS) {
  waitingCard = { turnId, heard, until };
  pendingPick = { turnId, until };
  pickRow.setAttribute("aria-label", "Confirm voice command");
  pickRow.replaceChildren(
    h("button", {
      class: "hb pickbtn ksend",
      type: "button",
      on: { click: () => answerConfirm(turnId, "send", heard) },
    }, "Send"),
    h("button", {
      class: "hb pickbtn kcancel",
      type: "button",
      on: { click: () => answerConfirm(turnId, "cancel", heard) },
    }, "Cancel"),
  );
  pickRow.hidden = false;
  const prompt = heard ? `Heard "${heard}" · ${reply}` : reply;
  say(prompt, "a", until - Date.now(), { crit: false });
}

async function answerMachine(turnId, machine, heard) {
  for (const btn of pickRow.querySelectorAll("button")) btn.disabled = true;
  say(`Sending ${machine}…`, "a", null, { spin: true, crit: false });
  const res = await post("/api/voice/answer", { id: turnId, answer: machine });
  clearPick();
  if (stopAllBusy) return;
  if (!res || !res.ok) {
    say((res && res.error) || "Could not answer.", "r", RESULT_MS, { crit: false });
    return;
  }
  showTurn(res.turn, heard);
}

async function answerConfirm(turnId, ans, heard) {
  waitingCard = null;
  for (const btn of pickRow.querySelectorAll("button")) btn.disabled = true;
  say(ans === "send" ? "Sending…" : "Cancelling…", "a", null, { spin: true, crit: false });
  const res = await post("/api/voice/answer", { id: turnId, answer: ans });
  clearPick();
  if (stopAllBusy) return;
  if (!res || !res.ok) {
    say((res && res.error) || "Could not answer.", "r", RESULT_MS, { crit: false });
    return;
  }
  showTurn(res.turn, heard);
  if (ans === "send") pollOnce();
}

build();

