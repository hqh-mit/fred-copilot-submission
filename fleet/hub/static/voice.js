// Voice bar and conversation drawer (design: docs/design-memos/voice-mode/SYNTHESIS.md; contract: fleet/voice/contract.py).
// Mounted once on every tab by app.js; updated in place on each 2 s /api/state poll and every 400 ms while a turn runs.
import { h, svg, post, toast, ago, clock } from "./util.js";
import { supported, playWav, stopPlayback, pieceReader, streamPlayer, STREAM_TYPE } from "./voice-rec.js";
import { streamTalk } from "./voice-stream.js";
import { helpBtn } from "./help-tip.js";
import { keyList, needsKey } from "./word-key.js";

const TERMINAL = new Set(["done", "unconfirmed", "failed", "refused", "answered", "cancelled", "expired"]);
const OPS = new Set(["admin", "operator"]);
const SWITCHES = [
  { name: "control", label: "Voice control", onCls: "von-ctl" },
];
const FALLBACK_MACHINES = ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi"];
const SPEAK_KEY = "fred-voice-speak";
const HOLD_MS = 400;
const FAST_POLL_MS = 400;
const TTS_TIMEOUT_MS = 4000;    // longest wait for the first phrase
const PIECE_WAIT_MS = 10000;    // longest wait for each later part of the stream
const TURNS_KEEP = 50;

let api = null, mounted = false, state = null, serverOffsetMs = 0;
let targetOverride = null, targetMenuSlot = null, drawerOpen = false, initialTurnsLoaded = false;
let lastSince = 0, turnsBusy = false, fastTimer = null, undoTimer = null, sendingText = false, lastError = "";
let recState = "idle", recHandle = null, recPressAt = 0, recStartedByPress = false, spaceHeld = false;
let speakOn = true, speakSeq = 0, activeSpeakAbort = null, ttsNote = "";
let liveGuess = "";             // what the hub has heard so far while the person speaks (voice-stream.js)

const turnsMap = new Map();     // id -> turn
const turnNodes = new Map();    // id -> { el, sig, undoBtn }
const autoOpened = new Set();   // `${id}:${state}`
const spokenKeys = new Set();   // `${id}:${state}`
const quietHandled = new Set(); // turn ids
const busyTurns = new Set();
const busySwitches = new Set();
const voiceMeta = { switches: { control: false }, services: { stt: null, tts: null, model: null }, busy: false };
const els = {};

function loadSpeakPref() {
  try { const v = localStorage.getItem(SPEAK_KEY); return v === null ? true : v === "1"; } catch { return true; }
}
function saveSpeakPref(on) {
  try { localStorage.setItem(SPEAK_KEY, on ? "1" : "0"); } catch { /* private window */ }
}

const serverNow = () => (Date.now() - serverOffsetMs) / 1000;
const currentRole = () => (state && state.me && state.me.role) || "viewer";
const isOps = () => OPS.has(currentRole());
const micSupported = () => { try { return Boolean(supported()); } catch { return false; } };

function getMachines() {
  if (state && Array.isArray(state.order) && state.pis) {
    return state.order.filter((p) => state.pis[p] && state.pis[p].machine);
  }
  return [];
}
function currentTarget() {
  const machines = getMachines();
  if (targetOverride && (!machines.length || machines.includes(targetOverride))) return targetOverride;
  const fp = api && typeof api.fredPick === "function" ? api.fredPick() : null;
  if (fp && (!machines.length || machines.includes(fp))) return fp;
  return null;
}
function talkDisabledReason() {
  if (!micSupported()) return "Microphone recording is unavailable in this browser (needs HTTPS or localhost). Typing still works.";
  if (voiceMeta.services.stt === false) return "Speech recognition (whisper) is offline on host-pi. Typing still works.";
  if (recState === "hearing") return "Transcribing your voice…";
  return "";
}
const canTalk = () => !talkDisabledReason();

function isTextField(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const tag = (el.tagName || "").toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag === "INPUT") return !["button", "submit", "reset", "checkbox", "radio"].includes((el.type || "text").toLowerCase());
  return false;
}

// ------------------------------------------------------------------ speech output
function stopAllSpeech() {
  speakSeq += 1;
  if (activeSpeakAbort) { try { activeSpeakAbort.abort(); } catch { /* ignore */ } activeSpeakAbort = null; }
  try { stopPlayback(); } catch { /* ignore */ }
  try { if (typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel(); } catch { /* ignore */ }
}

function speakLocalFallback(text, mySeq) {
  const synth = typeof window !== "undefined" ? window.speechSynthesis : null;
  if (!synth || typeof SpeechSynthesisUtterance === "undefined") {
    ttsNote = "Piper did not answer and this browser has no local voice: staying silent.";
    updateBar();
    return;
  }
  const voices = typeof synth.getVoices === "function" ? synth.getVoices() : [];
  const local = voices.filter((v) => v && v.localService === true);
  const chosen = local.find((v) => /^en\b/i.test(v.lang || "")) || local[0];
  if (!chosen) {
    ttsNote = "Piper did not answer and this browser has no local voice (network voices are never used): staying silent.";
    updateBar();
    return;
  }
  ttsNote = "Using a local browser voice (Piper did not answer in time).";
  updateBar();
  try {
    synth.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.voice = chosen;
    u.lang = chosen.lang || "en-US";
    if (mySeq === speakSeq && speakOn) synth.speak(u);
  } catch { /* stay silent */ }
}

// The reply is asked for phrase by phrase ({stream: true}): the first phrase plays while Piper makes the rest
// (format: fleet/voice/tts_server.py). A hub that answers with one WAV file is still played. Only when not even the
// first phrase came does a local browser voice read the reply. A new reply, Quiet, Talk, Speak off or STOP ALL
// (stopAllSpeech) cancels the download and everything scheduled, at once.
async function speakTurn(turn) {
  if (!speakOn || !turn || !turn.reply) return;
  stopAllSpeech();
  const mySeq = speakSeq;
  const live = () => mySeq === speakSeq && speakOn;
  const ctrl = new AbortController();
  activeSpeakAbort = ctrl;
  let timer = setTimeout(() => ctrl.abort(), TTS_TIMEOUT_MS);
  let wavBuf = null, player = null;
  try {
    const r = await fetch("/api/voice/speak", {
      method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Fred": "1" },
      body: JSON.stringify({ id: turn.id, stream: true }), signal: ctrl.signal,
    });
    const ctype = (r.headers.get("content-type") || "").toLowerCase();
    if (r.ok && ctype.includes(STREAM_TYPE) && r.body && live()) {
      const reader = r.body.getReader();
      const cut = pieceReader();
      player = streamPlayer();
      while (live()) {
        const { value, done } = await reader.read();
        if (done) break;
        const got = cut(value);
        for (const wav of got.pieces) {
          if (!live()) break;
          await player.push(wav);
          if (ttsNote) { ttsNote = ""; updateBar(); }
        }
        if (got.end) break;
        if (player.played) { clearTimeout(timer); timer = setTimeout(() => ctrl.abort(), PIECE_WAIT_MS); }
      }
    } else if (r.ok && ctype.includes("audio/wav")) wavBuf = await r.arrayBuffer();
  } catch { /* aborted, cut off, or a piece that wouldn't decode: play what came */ } finally {
    clearTimeout(timer);
    if (activeSpeakAbort === ctrl) activeSpeakAbort = null;
  }
  if (player) {
    if (!live()) { player.stop(); return; }
    if (player.played) { player.finish(); await player.ended; return; }
    player.stop();
  }
  if (!live()) return;
  if (wavBuf && wavBuf.byteLength > 44) {
    if (ttsNote) { ttsNote = ""; updateBar(); }
    try {
      const playing = await playWav(wavBuf);
      if (!live()) { if (playing && playing.stop) playing.stop(); return; }
      if (playing && playing.ended) await playing.ended;
      return;
    } catch { /* fall back to local voice */ }
  }
  if (live()) speakLocalFallback(turn.reply, mySeq);
}

// STOP ALL on the page (app.js) silences any reply at once; the stop itself never waits for this.
export function stopSpeech() {
  stopAllSpeech();
}

function maybeSpeakOrQuiet(turn, allowSpeak) {
  if (!turn || !turn.id) return;
  if (turn.intent && turn.intent.action === "quiet") {
    if (!quietHandled.has(turn.id)) {
      quietHandled.add(turn.id);
      if (allowSpeak) stopAllSpeech();
    }
    return;
  }
  const speakable = TERMINAL.has(turn.state) || turn.state === "needs_confirm" || turn.state === "needs_machine";
  if (!speakable || !turn.reply) return;
  const key = `${turn.id}:${turn.state}`;
  if (spokenKeys.has(key)) return;
  spokenKeys.add(key);
  if (allowSpeak && speakOn && turn.speak) speakTurn(turn);
}

// ------------------------------------------------------------------ recording & upload
function setLevel(lv) {
  const pct = Math.max(0, Math.min(100, Math.round((Number(lv) || 0) * 100)));
  if (els.levelFill) els.levelFill.style.width = `${pct}%`;
}
function stopRecordingNow() {
  if (recHandle && typeof recHandle.stop === "function") { try { recHandle.stop(); } catch { /* ignore */ } }
}

// The recording streams to the hub while the person speaks; the hub acts as soon as it has a command, or sends the
// whole recording to whisper when they stop. Only a broken stream makes the page upload the clip itself.
async function beginRecording() {
  if (recState !== "idle" || !canTalk()) return;
  stopAllSpeech();
  lastError = ""; liveGuess = ""; recState = "listening"; setLevel(0); updateBar();
  let handle;
  try {
    handle = streamTalk({ target: currentTarget(), maxMs: 10000, silenceMs: 1500, onLevel: setLevel,
      onGuess: (text) => { if (recHandle === handle && recState === "listening") { liveGuess = text; updateLastResult(); } },
      onHearing: () => { if (recHandle === handle) { recState = "hearing"; setLevel(0); updateBar(); } } });
    recHandle = handle;
  } catch (err) {
    recState = "idle"; recHandle = null; setLevel(0);
    lastError = (err && err.message) || "Couldn't start the microphone.";
    toast(lastError); updateBar(); return;
  }
  let res = null;
  try { res = await handle.done; } catch (err) {
    recState = "idle"; recHandle = null; setLevel(0); liveGuess = "";
    lastError = (err && err.message) || "Microphone error.";
    toast(lastError); updateBar(); return;
  }
  recHandle = null; setLevel(0); liveGuess = "";
  if (!res) { recState = "idle"; updateBar(); return; }
  if (res.fallback) { await uploadAudio(res.fallback); return; }
  heardResult(res);
}

async function uploadAudio(wav) {
  recState = "hearing"; lastError = ""; updateBar();
  let data = null;
  try {
    const r = await fetch(`/api/voice/audio?target=${encodeURIComponent(currentTarget() || "")}`, {
      method: "POST", cache: "no-store", headers: { "X-Fred": "1", "Content-Type": "audio/wav" }, body: wav,
    });
    data = await r.json();
  } catch { data = { ok: false, error: "Couldn't reach the hub to transcribe audio." }; }
  heardResult(data);
}

function heardResult(data) {
  recState = "idle";
  if (!data || data.ok === false) {
    lastError = (data && data.error) || "Couldn't transcribe that audio.";
    toast(lastError); updateBar(); return;
  }
  if (data.turn) { setDrawerOpen(true); ingestTurns([data.turn], true); }
  updateBar(); scheduleFastPoll(); pollTurns();
  if (api && api.refresh && data.turn && TERMINAL.has(data.turn.state)) api.refresh();
}

// ------------------------------------------------------------------ hub requests
async function sendText(text, via = "text") {
  const clean = String(text || "").trim();
  if (!clean) return;
  lastError = ""; setDrawerOpen(true); sendingText = true; updateBar();
  const r = await post("/api/voice/say", { text: clean, via, target: currentTarget() });
  sendingText = false;
  if (r && r.turn) ingestTurns([r.turn], true);
  else if (!r || r.ok === false) { lastError = (r && r.error) || "Couldn't send that command."; toast(lastError); }
  updateBar(); scheduleFastPoll();
  if (api && api.refresh && r && r.turn && TERMINAL.has(r.turn.state)) api.refresh();
}

async function turnAction(id, url, body, fallbackErr) {
  if (busyTurns.has(id)) return;
  busyTurns.add(id); renderTurns();
  const r = await post(url, body);
  busyTurns.delete(id);
  if (r && r.turn) ingestTurns([r.turn], true);
  else if (!r || r.ok === false) toast((r && r.error) || fallbackErr);
  renderTurns(); updateBar(); scheduleFastPoll();
  if (api && api.refresh) api.refresh();
}

async function toggleSwitch(name) {
  if (!isOps() || busySwitches.has(name)) return;
  busySwitches.add(name); updateBar();
  const r = await post("/api/voice/switch", { name, on: !voiceMeta.switches[name] });
  busySwitches.delete(name);
  if (r && r.ok && r.switches) voiceMeta.switches = { ...voiceMeta.switches, ...r.switches };
  else if (!r || r.ok === false) toast((r && r.error) || "Couldn't change that switch.");
  updateBar();
  if (api && api.refresh) api.refresh();
}

// ------------------------------------------------------------------ turns polling & merging
const sortedTurns = () => Array.from(turnsMap.values()).sort((a, b) => (a.ts || 0) - (b.ts || 0) || String(a.id).localeCompare(String(b.id)));
const hasPendingTurn = () => Array.from(turnsMap.values()).some((t) => !TERMINAL.has(t.state));

function scheduleFastPoll() {
  clearTimeout(fastTimer); fastTimer = null;
  if (document.hidden || !hasPendingTurn()) return;
  fastTimer = setTimeout(() => { fastTimer = null; pollTurns(); }, FAST_POLL_MS);
}

function scheduleUndoTick() {
  const now = serverNow();
  const anyUndo = Array.from(turnsMap.values()).some((t) => t.undo_until && t.undo_until > now);
  if (!anyUndo) { clearInterval(undoTimer); undoTimer = null; return; }
  if (undoTimer) return;
  undoTimer = setInterval(() => {
    const n = serverNow();
    let still = false, expired = false;
    for (const [id, t] of turnsMap) {
      if (!t.undo_until) continue;
      const left = Math.ceil(t.undo_until - n);
      const rec = turnNodes.get(id);
      if (left > 0) {
        still = true;
        if (rec && rec.undoBtn && !busyTurns.has(id)) rec.undoBtn.textContent = `Undo (${left} s)`;
      } else if (rec && rec.undoBtn) expired = true;
    }
    if (expired) renderTurns();
    if (!still) { clearInterval(undoTimer); undoTimer = null; }
  }, 500);
}

function ingestTurns(list, allowSpeak) {
  if (!Array.isArray(list) || !list.length) return false;
  let changed = false, becameTerminal = false;
  for (const t of list) {
    if (!t || !t.id) continue;
    const prev = turnsMap.get(t.id);
    if (!prev || (t.updated || 0) >= (prev.updated || 0)) {
      if (prev && !TERMINAL.has(prev.state) && TERMINAL.has(t.state)) becameTerminal = true;
      turnsMap.set(t.id, t);
      changed = true;
    }
    if (typeof t.updated === "number" && t.updated > lastSince) lastSince = t.updated;
    if (!TERMINAL.has(t.state)) {
      const openKey = `${t.id}:${t.state}`;
      if (!autoOpened.has(openKey)) { autoOpened.add(openKey); setDrawerOpen(true); }
    }
    maybeSpeakOrQuiet(t, allowSpeak);
  }
  if (turnsMap.size > TURNS_KEEP) {
    const ordered = sortedTurns();
    for (let i = 0; i < ordered.length - TURNS_KEEP; i++) turnsMap.delete(ordered[i].id);
  }
  if (changed) { renderTurns(); updateBar(); scheduleUndoTick(); }
  if (becameTerminal && api && api.refresh) api.refresh();
  return changed;
}

async function pollTurns() {
  if (turnsBusy || document.hidden) return;
  turnsBusy = true;
  try {
    const r = await fetch(`/api/voice/turns?since=${encodeURIComponent(String(lastSince))}`, {
      cache: "no-store", signal: AbortSignal.timeout(5000),
    });
    if (!r.ok) return;
    const data = await r.json();
    if (!data || typeof data !== "object") return;
    if (typeof data.now === "number") serverOffsetMs = Date.now() - data.now * 1000;
    if (data.switches) voiceMeta.switches = { ...voiceMeta.switches, ...data.switches };
    if (data.services) voiceMeta.services = { ...voiceMeta.services, ...data.services };
    const allowSpeak = initialTurnsLoaded;
    initialTurnsLoaded = true;
    ingestTurns(data.turns || [], allowSpeak);
    updateBar();
  } catch { /* hub unreachable or voice route not ready yet */ } finally {
    turnsBusy = false;
    scheduleFastPoll();
  }
}

// ------------------------------------------------------------------ drawer & turn DOM
function setDrawerOpen(open) {
  const next = Boolean(open);
  const opening = next && !drawerOpen;
  drawerOpen = next;
  if (!drawerOpen && targetMenuSlot === "drawer") targetMenuSlot = null;
  if (els.drawer) els.drawer.hidden = !drawerOpen;
  updateBar();
  if (opening && els.list) els.list.scrollTop = els.list.scrollHeight;
}

const viaLabel = (via) => (via === "voice" ? "You (voice)" : via === "button" ? "You (button)" : "You (typed)");

function stateDisplay(turn) {
  switch (turn.state) {
    case "understood": return { word: "Understood", cls: "vst-pend", spin: true };
    case "running": return { word: "Sending", cls: "vst-pend", spin: true };
    case "thinking": return { word: "Thinking", cls: "vst-pend", spin: true };
    case "needs_confirm": return { word: "Confirm", cls: "vst-ask", spin: false };
    case "needs_machine": return { word: "Which FrED?", cls: "vst-ask", spin: false };
    case "done": return { word: "Done", cls: "vst-done", spin: false };
    case "unconfirmed": return { word: "Not confirmed", cls: "vst-unconf", spin: false };
    case "failed": return { word: "Failed", cls: "vst-fail", spin: false };
    case "refused": return { word: /\boff\b/i.test(`${turn.reply || ""} ${turn.detail || ""}`) ? "Off" : "Not allowed", cls: "vst-ref", spin: false };
    case "answered": return { word: "Answered", cls: "vst-ans", spin: false };
    case "cancelled": return { word: "Cancelled", cls: "vst-dim", spin: false };
    case "expired": return { word: "Expired", cls: "vst-dim", spin: false };
    default: return { word: turn.state || "", cls: "vst-dim", spin: false };
  }
}

function buildTurnEl(turn) {
  const st = stateDisplay(turn), busy = busyTurns.has(turn.id), now = serverNow();
  const undoLeft = turn.undo_until ? Math.ceil(turn.undo_until - now) : 0;
  const modelOffline = turn.kind === "unknown" && voiceMeta.services.model === false;

  const youRow = h("div", { class: "vyou" },
    h("span", { class: "vyou-who" }, viaLabel(turn.via)),
    turn.heard != null ? h("span", { class: "vyou-text" }, `"${turn.heard}"`) : null,
    turn.ts ? h("span", { class: "vyou-time", title: ago(Math.max(0, now - turn.ts)) }, clock(turn.ts)) : null);

  const badge = h("span", { class: `vcard-st ${st.cls}`, title: turn.detail || null },
    st.spin ? h("span", { class: "spin", "aria-hidden": "true" }) : null, st.word);
  const headKids = [
    turn.summary ? h("span", { class: "vcard-sum" }, turn.summary) : null,
    modelOffline ? h("span", { class: "vchip vchip-dim", title: "The language model service on host-pi is offline." }, "Model offline") : null,
    badge,
  ];

  const results = turn.results && typeof turn.results === "object" ? Object.entries(turn.results) : [];
  const resRow = results.length > 1
    ? h("div", { class: "vcard-res" }, results.map(([pi, res]) => {
      const ok = Boolean(res && res.ok);
      const msg = ok ? (res.state || "ok") : ((res && res.error) || "failed");
      return h("span", { class: `vcard-res-item${ok ? "" : " vfail"}`, title: `${pi}: ${msg}` }, `${pi}: ${msg}`);
    })) : null;

  const acts = [];
  let undoBtn = null;
  if (turn.state === "needs_confirm") {
    acts.push(
      h("button", { class: "hb warnbtn", type: "button", disabled: busy || null,
        on: { click: () => turnAction(turn.id, "/api/voice/answer", { id: turn.id, answer: "send" }, "Couldn't send that answer.") } },
      busy ? [h("span", { class: "spin" }), "Sending…"] : "Send"),
      h("button", { class: "hb", type: "button", disabled: busy || null,
        on: { click: () => turnAction(turn.id, "/api/voice/answer", { id: turn.id, answer: "cancel" }, "Couldn't cancel.") } }, "Cancel"));
  } else if (turn.state === "needs_machine") {
    const choices = Array.isArray(turn.choices) && turn.choices.length ? turn.choices : (getMachines().length ? getMachines() : FALLBACK_MACHINES);
    for (const pi of choices) {
      acts.push(h("button", { class: "hb pri", type: "button", disabled: busy || null,
        on: { click: () => turnAction(turn.id, "/api/voice/answer", { id: turn.id, answer: pi }, "Couldn't pick that machine.") } }, pi));
    }
    acts.push(h("button", { class: "hb", type: "button", disabled: busy || null,
      on: { click: () => turnAction(turn.id, "/api/voice/answer", { id: turn.id, answer: "cancel" }, "Couldn't cancel.") } }, "Cancel"));
  }
  if (undoLeft > 0) {
    undoBtn = h("button", { class: "hb", type: "button", disabled: busy || null, title: "Put the previous value back.",
      on: { click: () => turnAction(turn.id, "/api/voice/undo", { id: turn.id }, "Couldn't undo that change.") } },
    busy ? [h("span", { class: "spin" }), "Undoing…"] : `Undo (${undoLeft} s)`);
    acts.push(undoBtn);
  }
  if (Array.isArray(turn.examples)) {
    for (const phrase of turn.examples) {
      acts.push(h("button", { class: "hb", type: "button", title: `Send: ${phrase}`,
        on: { click: () => sendText(phrase, "button") } }, phrase));
    }
  }

  const card = h("div", { class: `vcard ${st.cls}${turn.state === "done" ? " fresh" : ""}`, title: turn.detail || null },
    h("div", { class: "vcard-head" }, headKids),
    turn.reply ? h("div", { class: "vcard-reply" }, turn.reply) : null,
    resRow, needsKey(turn) ? keyList(false) : null, acts.length ? h("div", { class: "vcard-acts" }, acts) : null);
  return { el: h("div", { class: "vturn" }, youRow, card), undoBtn };
}

function turnSig(t) {
  return JSON.stringify([t.updated, t.state, t.summary, t.reply, t.detail, t.heard, t.via, t.needs, t.choices,
    t.examples, t.results, Boolean(t.undo_until && t.undo_until > serverNow()), busyTurns.has(t.id),
    t.kind === "unknown" && voiceMeta.services.model === false]);
}

function renderTurns() {
  if (!els.list) return;
  const list = sortedTurns();
  const nearBottom = els.list.scrollHeight - els.list.scrollTop - els.list.clientHeight < 64;
  if (!list.length) {
    for (const rec of turnNodes.values()) rec.el.remove();
    turnNodes.clear();
    if (!els.empty.isConnected) els.list.replaceChildren(els.empty);
    return;
  }
  if (els.empty.isConnected) els.empty.remove();
  const keep = new Set();
  let prev = null, touched = false;
  for (const t of list) {
    keep.add(t.id);
    const sig = turnSig(t);
    let rec = turnNodes.get(t.id);
    if (!rec || rec.sig !== sig) {
      const built = buildTurnEl(t);
      if (rec) rec.el.replaceWith(built.el);
      rec = { el: built.el, sig, undoBtn: built.undoBtn };
      turnNodes.set(t.id, rec);
      touched = true;
    }
    const want = prev ? prev.nextSibling : els.list.firstChild;
    if (want !== rec.el) els.list.insertBefore(rec.el, want);
    prev = rec.el;
  }
  for (const [id, rec] of turnNodes) if (!keep.has(id)) { rec.el.remove(); turnNodes.delete(id); }
  if (drawerOpen && touched && nearBottom) els.list.scrollTop = els.list.scrollHeight;
}

// ------------------------------------------------------------------ bar & target menu updates
function machineDotClass(pi) {
  const p = state && state.pis && state.pis[pi];
  if (!p) return "";
  const t = p.telemetry || {};
  if (p.status === "offline") return " vdot-off";
  if (p.status === "stale" || p.status === "unknown") return " vdot-st";
  if (t.arm && t.arm.state === "armed") return " vdot-arm";
  return t.app_running ? " vdot-run" : "";
}

function renderTargetMenu(menuEl, open) {
  menuEl.hidden = !open;
  if (!open) return;
  const cur = currentTarget(), machines = getMachines();
  const list = machines.length ? machines : FALLBACK_MACHINES;
  menuEl.replaceChildren(...list.map((pi) => h("button", {
    class: `hb${pi === cur ? " vpicked" : ""}`, type: "button", "aria-pressed": pi === cur ? "true" : "false",
    on: { click: () => { targetOverride = pi; targetMenuSlot = null; updateBar(); } },
  }, h("span", { class: `vmenu-dot${machineDotClass(pi)}` }), pi)));
}

function updateSwitchButton(btn, def) {
  const ops = isOps(), on = Boolean(voiceMeta.switches[def.name]);
  btn.className = `hb vsw${on ? ` ${def.onCls}` : ""}`;
  btn.disabled = !ops || busySwitches.has(def.name);
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn._text.textContent = `${def.label}: ${on ? "On" : "Off"}`;
  if (!ops) btn.title = `Your role (${currentRole()}) may not change ${def.label.toLowerCase()}. Status, photo and Stop still work.`;
  else btn.title = on
    ? "Voice control is on: changes run at once (big jumps still ask). Turns off after 30 min idle. Press to turn off."
    : "Voice control is off: changes show Send and Cancel instead of running on their own. Press to turn on (auto-off after 30 min idle).";
}

function updateSpeakButton(btn) {
  btn.className = `hb vspeak ${speakOn ? "von" : "voff"}`;
  btn.setAttribute("aria-pressed", speakOn ? "true" : "false");
  btn.textContent = `Speak: ${speakOn ? "On" : "Off"}`;
  const base = "Reads spoken replies aloud with Piper on host-pi (falls back to a local browser voice). Typed turns stay quiet.";
  const extra = ttsNote ? ` ${ttsNote}` : voiceMeta.services.tts === false ? " Piper is offline on host-pi: will try a local browser voice." : "";
  btn.title = base + extra;
}

function updateLastResult() {
  const btn = els.last;
  if (!btn) return;
  const list = sortedTurns(), latest = list.length ? list[list.length - 1] : null;
  if (recState === "hearing") {
    btn.className = "vlast vlast-pend"; btn.title = "Transcribing your voice on host-pi…";
    btn.replaceChildren(h("span", { class: "spin", "aria-hidden": "true" }), h("span", { class: "vlast-txt" }, "Hearing…"));
    return;
  }
  if (recState === "listening") {
    btn.className = "vlast vlast-pend";
    btn.title = liveGuess ? `Heard so far (speech to text on host-pi, still listening): "${liveGuess}"`
      : "Listening… Tap Talk or release to send.";
    btn.replaceChildren(h("span", { class: "vlast-dot" }), h("span", { class: "vlast-txt" }, liveGuess ? `"${liveGuess}"` : "Listening…"));
    return;
  }
  if (lastError) {
    btn.className = "vlast vlast-fail"; btn.title = lastError;
    btn.replaceChildren(h("span", { class: "vlast-dot" }), h("span", { class: "vlast-txt" }, lastError));
    return;
  }
  if (!latest) {
    btn.className = "vlast"; btn.title = "Open the voice log.";
    btn.replaceChildren(h("span", { class: "vlast-txt" }, "No commands yet"));
    return;
  }
  const st = stateDisplay(latest);
  const text = latest.reply || latest.summary || (latest.heard ? `"${latest.heard}"` : st.word);
  const tone = st.spin ? " vlast-pend"
    : (latest.state === "needs_confirm" || latest.state === "needs_machine") ? " vlast-ask"
    : latest.state === "failed" ? " vlast-fail"
    : (latest.state === "done" || latest.state === "answered") ? " vlast-done" : " vlast-ref";
  btn.className = "vlast" + tone;
  btn.title = `${latest.summary ? `${latest.summary} — ` : ""}${text}${latest.detail ? ` (${latest.detail})` : ""}`;
  btn.replaceChildren(st.spin ? h("span", { class: "spin", "aria-hidden": "true" }) : h("span", { class: "vlast-dot" }),
    h("span", { class: "vlast-txt" }, text));
}

function updateBar() {
  if (!mounted) return;
  const reason = talkDisabledReason();
  els.talk.disabled = Boolean(reason);
  els.talk.className = `hb vtalk${recState === "listening" ? " vlistening" : recState === "hearing" ? " vhearing" : ""}`;
  els.talk.setAttribute("aria-pressed", recState === "listening" ? "true" : "false");
  els.talk.title = reason || "Tap to talk and tap again to stop, or hold (> 0.4 s) and release. Hold Space outside a text box.";
  els.talkIco.hidden = recState === "hearing";
  els.talkSpin.hidden = recState !== "hearing";
  els.talkLabel.textContent = recState === "listening" ? "Stop" : recState === "hearing" ? "Hearing…" : "Talk";
  els.level.hidden = recState !== "listening";

  const target = currentTarget();
  for (const slot of ["bar", "drawer"]) {
    const tbtn = els.targets[slot], open = targetMenuSlot === slot;
    tbtn.className = `hb vtarget${target ? "" : " vunset"}`;
    tbtn.setAttribute("aria-expanded", open ? "true" : "false");
    tbtn.title = target
      ? `Target machine: ${target}. Press to pick another FrED (follows the FrED tab until changed here).`
      : "No target machine picked. Press to pick a FrED.";
    tbtn._label.textContent = target || "Pick FrED";
    renderTargetMenu(els.targetMenus[slot], open);
  }
  els.send.disabled = sendingText;
  els.send.textContent = sendingText ? "…" : "Send";
  updateLastResult();

  for (const def of SWITCHES) {
    updateSwitchButton(els.switches.bar[def.name], def);
    updateSwitchButton(els.switches.drawer[def.name], def);
  }
  updateSpeakButton(els.speaks.bar);
  updateSpeakButton(els.speaks.drawer);

  let waiting = 0;
  for (const t of turnsMap.values()) if (t.state === "needs_confirm" || t.state === "needs_machine") waiting += 1;
  els.toggle.className = `hb vtoggle${drawerOpen ? " vopen" : ""}`;
  els.toggle.setAttribute("aria-expanded", drawerOpen ? "true" : "false");
  els.toggleLabel.textContent = drawerOpen ? "Close" : "Open";
  els.toggleBadge.hidden = waiting === 0;
  els.toggleBadge.textContent = String(waiting);
  els.modelChip.hidden = voiceMeta.services.model !== false;
}

// ------------------------------------------------------------------ build static DOM once
export function micIcon() {
  return svg("svg", { class: "vtalk-ico", viewBox: "0 0 24 24", "aria-hidden": "true" },
    svg("rect", { x: 9, y: 3, width: 6, height: 11, rx: 3 }),
    svg("path", { d: "M5 11a7 7 0 0 0 14 0" }),
    svg("line", { x1: 12, y1: 18, x2: 12, y2: 21 }),
    svg("line", { x1: 8, y1: 21, x2: 16, y2: 21 }));
}

function makeTargetControl(slot) {
  const label = h("span", null, "Pick FrED");
  const btn = h("button", { class: "hb vtarget vunset", type: "button", "aria-haspopup": "true", "aria-expanded": "false",
    on: { click: (e) => { e.stopPropagation(); targetMenuSlot = targetMenuSlot === slot ? null : slot; updateBar(); } },
  }, label, h("span", { class: "vcaret", "aria-hidden": "true" }, "▾"));
  btn._label = label;
  const menu = h("div", { class: "vmenu", role: "group", "aria-label": "Pick target FrED", hidden: true });
  els.targets[slot] = btn; els.targetMenus[slot] = menu;
  return h("div", { class: "vtarget-wrap" }, btn, menu);
}

function makeSwitchControl(slot, def) {
  const text = h("span", null, `${def.label}: Off`);
  const btn = h("button", { class: "hb vsw", type: "button", "aria-pressed": "false", on: { click: () => toggleSwitch(def.name) } },
    h("span", { class: "vsw-dot", "aria-hidden": "true" }), text);
  btn._text = text; els.switches[slot][def.name] = btn;
  return btn;
}

function makeSpeakControl(slot) {
  const btn = h("button", { class: "hb vspeak von", type: "button", "aria-pressed": "true",
    on: { click: () => { speakOn = !speakOn; saveSpeakPref(speakOn); if (!speakOn) stopAllSpeech(); updateBar(); } } }, "Speak: On");
  els.speaks[slot] = btn;
  return btn;
}

function wireTalkEvents(btn) {
  btn.addEventListener("pointerdown", (e) => {
    if ((e.button && e.button !== 0) || btn.disabled || recState === "hearing") return;
    stopAllSpeech();
    if (recState === "listening") { recStartedByPress = false; stopRecordingNow(); return; }
    recPressAt = performance.now(); recStartedByPress = true;
    try { btn.setPointerCapture(e.pointerId); } catch { /* ignore */ }
    beginRecording();
  });
  const endHold = () => {
    if (!recStartedByPress) return;
    const held = performance.now() - recPressAt;
    recStartedByPress = false;
    if (held > HOLD_MS && recState === "listening") stopRecordingNow();
  };
  btn.addEventListener("pointerup", endHold);
  btn.addEventListener("pointercancel", endHold);
  btn.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.repeat || btn.disabled) return;
    e.preventDefault(); stopAllSpeech();
    if (recState === "listening") stopRecordingNow(); else beginRecording();
  });
}

function wireGlobalEvents(root) {
  window.addEventListener("fred:pick", () => { targetOverride = null; updateBar(); });
  document.addEventListener("click", (e) => {
    if (targetMenuSlot && !root.contains(e.target)) { targetMenuSlot = null; updateBar(); }
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (recState === "listening" && recHandle && recHandle.cancel) recHandle.cancel();
      else if (targetMenuSlot) { targetMenuSlot = null; updateBar(); }
      else if (drawerOpen) setDrawerOpen(false);
      return;
    }
    if (e.code !== "Space" || e.ctrlKey || e.metaKey || e.altKey || isTextField(document.activeElement) || !canTalk()) return;
    if (e.repeat) { if (spaceHeld) e.preventDefault(); return; }
    if (recState !== "idle") return;
    e.preventDefault(); spaceHeld = true; stopAllSpeech(); beginRecording();
  });
  window.addEventListener("keyup", (e) => {
    if (e.code !== "Space" || !spaceHeld) return;
    e.preventDefault(); spaceHeld = false;
    if (recState === "listening") stopRecordingNow();
  });
  window.addEventListener("blur", () => {
    if (!spaceHeld) return;
    spaceHeld = false;
    if (recState === "listening") stopRecordingNow();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { clearTimeout(fastTimer); fastTimer = null; } else pollTurns();
  });
}

// ------------------------------------------------------------------ public API
export function mount(root, hubApi) {
  if (!root || mounted) return;
  api = hubApi || {}; mounted = true; speakOn = loadSpeakPref();
  els.targets = {}; els.targetMenus = {}; els.switches = { bar: {}, drawer: {} }; els.speaks = {};
  try { if (window.speechSynthesis && window.speechSynthesis.getVoices) window.speechSynthesis.getVoices(); } catch { /* ignore */ }

  els.talkIco = micIcon();
  els.talkSpin = h("span", { class: "spin", hidden: true, "aria-hidden": "true" });
  els.talkLabel = h("span", null, "Talk");
  els.levelFill = h("div", { class: "vlevel-fill" });
  els.level = h("div", { class: "vlevel", hidden: true, "aria-hidden": "true" }, els.levelFill);
  els.talk = h("button", { class: "hb vtalk", type: "button", "aria-pressed": "false" },
    els.talkIco, els.talkSpin, els.talkLabel, els.level);
  wireTalkEvents(els.talk);

  els.input = h("input", { class: "vinput", type: "text", placeholder: "Type a command or question",
    "aria-label": "Type a command or question", maxlength: "300", autocomplete: "off" });
  els.send = h("button", { class: "hb pri vsend", type: "submit" }, "Send");
  els.form = h("form", { class: "vform", on: { submit: (e) => {
    e.preventDefault();
    const text = els.input.value.trim();
    if (!text || sendingText) return;
    els.input.value = "";
    sendText(text, "text");
  } } }, els.input, els.send);

  els.last = h("button", { class: "vlast", type: "button", title: "Open the voice log.",
    on: { click: () => setDrawerOpen(!drawerOpen) } }, h("span", { class: "vlast-txt" }, "No commands yet"));

  els.toggleLabel = h("span", null, "Open");
  els.toggleBadge = h("span", { class: "vbadge", hidden: true }, "0");
  els.toggle = h("button", { class: "hb vtoggle", type: "button", "aria-expanded": "false",
    title: "Open or close the voice conversation drawer.", on: { click: () => setDrawerOpen(!drawerOpen) } },
  els.toggleLabel, els.toggleBadge);

  const barCtrls = h("div", { class: "vctrls" }, ...SWITCHES.map((d) => makeSwitchControl("bar", d)), makeSpeakControl("bar"));

  els.modelChip = h("span", { class: "vchip vchip-dim", hidden: true,
    title: "The language model service on host-pi is offline. Commands and status questions still work." }, "Model offline");
  els.empty = h("div", { class: "vempty" }, "No voice or typed commands yet. Try \"what's the temperature on hung-pi\" or \"stop all\".");
  els.list = h("div", { class: "vdrawer-list", role: "log", "aria-live": "polite" }, els.empty);

  const drawerExtras = h("div", { class: "vdrawer-extras" },
    makeTargetControl("drawer"), ...SWITCHES.map((d) => makeSwitchControl("drawer", d)), makeSpeakControl("drawer"));
  const drawerHead = h("div", { class: "vdrawer-head" },
    h("h2", { class: "vdrawer-title" }, "Voice and commands"), helpBtn("voice_dock"),
    h("span", { class: "vdrawer-rule" }),
    els.modelChip,
    h("button", { class: "hb", type: "button", title: "Close the drawer.", on: { click: () => setDrawerOpen(false) } }, "Close"),
    drawerExtras);

  els.drawer = h("section", { class: "vdrawer", "aria-label": "Voice conversation", hidden: true },
    h("div", { class: "vdrawer-in" }, drawerHead, els.list));

  const barRow = h("div", { class: "vrow" }, els.talk, helpBtn("voice_dock"), makeTargetControl("bar"), els.form, els.last, barCtrls, els.toggle);
  root.replaceChildren(els.drawer, barRow);
  wireGlobalEvents(root);
  updateBar();
  pollTurns();
}

export function update(nextState) {
  if (!nextState || typeof nextState !== "object") return;
  state = nextState;
  if (typeof nextState.now === "number") serverOffsetMs = Date.now() - nextState.now * 1000;
  if (nextState.voice && typeof nextState.voice === "object") {
    if (nextState.voice.switches) voiceMeta.switches = { ...voiceMeta.switches, ...nextState.voice.switches };
    if (nextState.voice.services) voiceMeta.services = { ...voiceMeta.services, ...nextState.voice.services };
    voiceMeta.busy = Boolean(nextState.voice.busy);
  }
  updateBar();
  pollTurns();
}
