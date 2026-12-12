// The voice button on host-pi's screen: one touch starts listening, one click stops (hub side:
// fleet/hub/voice_handsfree.py), with the speaker's volume next to it.
// The mic stays open and each sentence is cut out by loudness: /api/voice/dictate turns it into words (a Stop acts
// there at once), then /api/voice/say with via "handsfree". The mic is deaf while the speaker talks, so the hub's
// own "Say confirm" can never confirm itself.
// The same sound also goes to the hub while it is spoken, for a first look at a question (fleet/hub/first_look.py).
import { h, svg } from "./util.js";
import { createAsk, createWords } from "./kiosk-ask.js";
import * as wordKey from "./word-key.js";
import { downsample, encodeWav, playWav, stopPlayback, supported } from "./voice-rec.js";

const STEP_MS = 50;
const PRE_MS = 400;          // kept from before the sound starts, so first syllables survive
const END_MS = 650;          // this much quiet ends a sentence
const MIN_MS = 300;          // shorter is a click or a knock
const MAX_MS = 8000;
const LONG_MS = 14000;       // while a question or task is being waited for (the hub takes 15 s)
const SLOW_MS = 900;         // words not back by now: whisper is writing them down (the fast recogniser is quicker)
const TAIL_MS = 400;         // stay deaf this long after the speaker finishes
const PIECE_MS = 300;        // sound sent on this often while a sentence is being said

const AudioCtx = window.AudioContext || window.webkitAudioContext;

// openMic(onSentence, onLevel, long(), hear()) -> { deaf(bool), close() }
async function openMic(onSentence, onLevel, long, hear) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  const ctx = new AudioCtx();
  if (ctx.state === "suspended") await ctx.resume();
  await ctx.audioWorklet.addModule("/static/voice-worklet.js");
  const rate = ctx.sampleRate || 48000;
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "fred-rec", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1 });
  const mute = ctx.createGain();
  mute.gain.value = 0;
  src.connect(node); node.connect(mute); mute.connect(ctx.destination);

  let deaf = false, floor = 0.006, sum = 0, count = 0;
  let pre = [], preLen = 0, clip = null, clipLen = 0, quietMs = 0, loudMs = 0, loud = 0, startedAt = 0;
  let ear = null, sent = 0, sentLen = 0;                          // the first look, and how much of the clip it has
  const unsent = () => downsample(clip.slice(sent), clipLen - sentLen, rate);
  const reset = () => {
    if (ear) ear.cancel();
    ear = null;
    pre = []; preLen = 0; clip = null; clipLen = 0; quietMs = 0; loudMs = 0; loud = 0;
  };

  node.port.onmessage = (ev) => {
    const frame = ev.data;
    if (deaf || !(frame instanceof Float32Array) || !frame.length) return;
    for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
    count += frame.length;
    if (clip) { clip.push(frame); clipLen += frame.length; }
    else {
      pre.push(frame); preLen += frame.length;
      while (pre.length > 1 && preLen - pre[0].length > (rate * PRE_MS) / 1000) preLen -= pre.shift().length;
    }
    if (count < (rate * STEP_MS) / 1000) return;
    const rms = Math.sqrt(sum / count), ms = (count / rate) * 1000;
    sum = 0; count = 0;
    onLevel(Math.min(1, rms * 8));
    const start = Math.max(0.015, Math.min(floor * 2.5 + 0.008, 0.085));
    if (!clip) {
      loud = rms >= start ? loud + 1 : 0;
      if (loud >= 2 || rms >= start * 1.6) {
        clip = pre.slice(); clipLen = preLen; startedAt = Date.now(); quietMs = 0; loudMs = ms;
        ear = hear(); sent = 0; sentLen = 0;
      } else if (rms < start) floor = floor * 0.95 + rms * 0.05;       // follow the room's own noise (fans)
      return;
    }
    if (rms >= start * 0.72) { quietMs = 0; loudMs += ms; } else quietMs += ms;
    const full = (clipLen / rate) * 1000 >= (long() ? LONG_MS : MAX_MS);
    if (quietMs < END_MS && !full) {
      if (((clipLen - sentLen) / rate) * 1000 >= PIECE_MS) { ear.add(unsent()); sent = clip.length; sentLen = clipLen; }
      return;
    }
    if (full && quietMs < END_MS) floor = Math.min(rms, 0.05);          // a new steady noise: learn it
    const done = clip, len = clipLen, at = startedAt, said = loudMs, heard = ear, rest = unsent();
    ear = null;
    reset();
    if (said >= MIN_MS) onSentence(encodeWav(downsample(done, len, rate)), at, heard, heard.end(rest));
    else heard.cancel();
  };

  return {
    deaf(on) { deaf = on; reset(); sum = 0; count = 0; },
    close() {
      deaf = true;
      try { node.port.postMessage("stop"); node.disconnect(); src.disconnect(); mute.disconnect(); } catch {}
      for (const t of stream.getTracks()) t.stop();
      ctx.close().catch(() => {});
    },
  };
}

async function post(url, body, type = "application/json") {
  try {
    const r = await fetch(url, {
      method: "POST", cache: "no-store", headers: { "X-Fred": "1", "Content-Type": type },
      body: type === "application/json" ? JSON.stringify(body) : body,
    });
    return await r.json();
  } catch { return { ok: false, error: "Couldn't reach the hub." }; }
}

// One sentence's sound, sent on while it is spoken, one request at a time. end() -> rough cards to show, or null.
function firstLook() {
  const id = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
  let sent = Promise.resolve({}), stopped = false;
  const push = (samples, extra = "") => {
    sent = sent.then(async () => {
      if (stopped) return {};
      const res = await post(`/api/voice/stream?peek=1&sid=${id}${extra}`, encodeWav(samples).slice(44),
        "application/octet-stream");
      stopped = !res.ok || Boolean(res.off);
      return res;
    });
    return sent;
  };
  return {
    add: (samples) => { push(samples); },
    end: (samples) => push(samples, "&end=1").then((res) => res.ask || null),
    cancel: () => { push(new Float32Array(0), "&cancel=1"); },
  };
}

async function finished(turn) {
  // A command still running: wait for its last words (the hub itself gives up after a few seconds).
  for (let i = 0; i < 40 && turn && (turn.state === "running" || turn.state === "understood"); i++) {
    await new Promise((r) => setTimeout(r, 250));
    try {
      const d = await (await fetch("/api/voice/turns?since=0", { cache: "no-store" })).json();
      turn = (d.turns || []).find((t) => t.id === turn.id) || turn;
    } catch {}
  }
  return turn;
}

function micIcon() {
  return svg("svg", { class: "mic", viewBox: "0 0 24 24", "aria-hidden": "true" },
    svg("rect", { x: 9, y: 3, width: 6, height: 11, rx: 3 }),
    svg("path", { d: "M5 11a7 7 0 0 0 14 0" }),
    svg("line", { x1: 12, y1: 18, x2: 12, y2: 21 }),
    svg("line", { x1: 9, y1: 21, x2: 15, y2: 21 }));
}

// A short beep through the speaker, so a volume press can be heard.
async function beep() {
  try {
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.frequency.value = 880; gain.gain.value = 0.35;
    osc.connect(gain); gain.connect(ctx.destination);
    osc.onended = () => ctx.close().catch(() => {});
    osc.start(); osc.stop(ctx.currentTime + 0.18);
  } catch (e) { console.error("beep", e); }
}

// "yes", "no", "send it", "forty percent": only an answer to something already asked.
function isAnswer(words) {
  const said = String(words || "").toLowerCase().match(/[a-z0-9']+/g) || [];
  if (!said.length || /^(yes|yeah|yep|confirm|confirmed)$/.test(said[0])) return true;
  return said.length <= 2 && said[0] !== "question" && said[0] !== "task";
}

// mount({ say, showTurn, target, screen, clear, unsay }) -> { button, volume: [quieter, louder], panel, words, off(), trips(state) }
export function mount({ say, showTurn, target, screen, clear, unsay }) {
  const label = h("span", { class: "tlabel" }, "Talk");
  const fill = h("span", { class: "vfill" });
  const track = h("span", { class: "vbar", "aria-hidden": "true" }, fill);
  const button = h("button", { class: "hb talk", type: "button", "aria-pressed": "false", hidden: !supported(),
    title: "Press once and talk. Start and On are asked aloud: say confirm. Press again to stop listening." },
  h("span", { class: "trow" }, micIcon(), label), track);
  const volButton = (step, text, title) => h("button", { class: "hb vol", type: "button", title,
    hidden: !supported(), on: { click: async () => {
      const res = await post("/api/voice/switch", { name: "volume", on: step });
      say(res.ok ? `Speaker volume ${res.percent} %` : res.error || "No speaker.", res.ok ? "g" : "r", 4000, { crit: false });
      if (res.ok) beep();
    } } }, text);
  const volume = [volButton(-1, "Vol −", "Speaker quieter"), volButton(1, "Vol +", "Speaker louder")];
  let mic = null, on = false, busy = false, spokenAt = 0, idleMs = 600000, idleTimer = null, chain = Promise.resolve();

  let mode = null;            // "Question" or "Task" while the next sentence belongs to it
  const words = createWords();
  const asking = createAsk({
    send: async (text) => {
      const res = await post("/api/voice/switch", { name: "task", on: text });
      if (!res.ok) { say(res.error || "Not sent.", "r", 8000, { crit: false }); return; }
      asking.show(res.ask);
      chain = chain.then(() => aloud(res.turn));
    },
    onMode: (m) => { mode = m; paint(); },
    onShow: clear,
  });

  function paint() {
    button.classList.toggle("listening", on);
    button.classList.toggle("asking", on && Boolean(mode));
    button.setAttribute("aria-pressed", on ? "true" : "false");
    label.textContent = on ? mode || "Command" : "Talk";
    if (!on) fill.style.width = "0%";
  }

  const level = (v) => { fill.style.width = `${Math.round(v * 100)}%`; };

  function keep() {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => off("Stopped listening: quiet too long."), idleMs);
  }

  function off(message = "Stopped listening.") {
    if (!on) return;
    on = false;
    clearTimeout(idleTimer);
    wordKey.hide();
    asking.quiet();
    words.set(false);
    stopPlayback();
    if (mic) mic.close();
    mic = null;
    paint();
    post("/api/voice/switch", { name: "handsfree", on: false });
    say(message, "g", 8000, { crit: false });
  }

  async function speak(turn) {
    if (!on || !turn || !turn.reply) return;
    try {
      const r = await fetch("/api/voice/speak", { method: "POST", cache: "no-store",
        headers: { "X-Fred": "1", "Content-Type": "application/json" }, body: JSON.stringify({ id: turn.id }) });
      if (!r.ok || !(r.headers.get("Content-Type") || "").startsWith("audio/")) return;
      const wav = await r.arrayBuffer();
      if (!on || !mic) return;
      mic.deaf(true);
      await (await playWav(wav)).ended;
      await new Promise((res) => setTimeout(res, TAIL_MS));
    } catch (e) { console.error("handsfree speak", e); }
    finally { spokenAt = Date.now(); if (mic) mic.deaf(false); }
  }

  const oops = (e) => console.error("handsfree", e);

  // The words are asked for at once, so a spoken Stop acts even while an earlier sentence is still being written down.
  function sentence(wav, startedAt, ear, rough) {
    if (!on) return;
    const coming = post("/api/voice/dictate", wav, "audio/wav");
    let back = false;
    const hint = mode ? `Hearing your ${mode.toLowerCase()}…` : "Hearing you…";
    let shown = false;
    const timer = setTimeout(() => { if (on) { shown = true; say(hint, "a", 60000, { crit: false, spin: true }); } }, SLOW_MS);
    const quiet = () => { clearTimeout(timer); if (shown) unsay(hint); };    // a quick sentence leaves a slow one's hint
    coming.finally(() => { back = true; quiet(); });
    // Rough cards, only while the real words are still on their way.
    rough.then((ask) => { if (ask && on && !back) { quiet(); clear(); asking.first(ask, ear); } }).catch(oops);
    // The sentence a "question" is waiting for keeps its place; anything else is taken as its words come in.
    if (mode) chain = chain.then(async () => handle(await coming, startedAt, ear)).catch(oops);
    else coming.then((res) => { chain = chain.then(() => handle(res, startedAt, ear)).catch(oops); });
  }

  // What the hub made of the words: its answer, or null when there is nothing to show.
  async function acted(res, startedAt) {
    if (on && res.key) wordKey.show("Didn't catch that", `heard: "${res.key}"`);  // some command words: no speech
    if (!on || !res.ok) return null;                  // a noise whisper made nothing of: stay quiet
    words.close();
    if (res.turn) return res;                         // a Stop that already acted
    // Said before the last answer had been spoken: it can't be an answer to it, so an answer is dropped.
    if (startedAt < spokenAt && isAnswer(res.heard)) return null;
    res = await post("/api/voice/say", { text: res.heard, via: "handsfree", target: target() });
    if (res.handsfree === false) { off(); return null; }
    if (res.ignored) return null;
    if (res.screen) { keep(); wordKey.hide(); screen(res.screen); return null; }  // "show storage": nothing to say
    if (!res.ok) { say(res.error || "That failed.", "r", 8000, { crit: false }); return null; }
    return res;
  }

  async function handle(heard, startedAt, ear) {
    const res = await acted(heard, startedAt);
    if (!res || !res.ask) asking.drop(ear);           // the first look was wrong: take it down
    if (!res) return;
    keep();
    if (res.ask) { wordKey.hide(); clear(); asking.show(res.ask); await speak(res.turn); return; }
    asking.fold();
    showTurn(res.turn, res.turn.heard);
    wordKey.forTurn(res.turn);
    await speak(await finished(res.turn));
  }

  async function turnOn() {
    busy = true;
    const res = await post("/api/voice/switch", { name: "handsfree", on: true });
    if (!res.ok) { busy = false; say(res.error || "Could not turn it on.", "r", 8000, { crit: false }); return; }
    try {
      mic = await openMic(sentence, level, () => Boolean(mode), firstLook);
    } catch (e) {
      busy = false;
      post("/api/voice/switch", { name: "handsfree", on: false });
      say("No microphone.", "r", 8000, { crit: false });
      return;
    }
    busy = false;
    on = true;
    idleMs = (res.idle_s || 600) * 1000;
    keep();
    paint();
    clear();
    words.set(true);
  }

  // Read aloud with Talk on or off: a trip, or what came of a task.
  async function aloud(turn) {
    try {
      const r = await fetch("/api/voice/speak", { method: "POST", cache: "no-store",
        headers: { "X-Fred": "1", "Content-Type": "application/json" }, body: JSON.stringify({ id: turn.id }) });
      if (!r.ok || !(r.headers.get("Content-Type") || "").startsWith("audio/")) return;
      const wav = await r.arrayBuffer();
      if (mic) mic.deaf(true);
      await (await playWav(wav)).ended;
      await new Promise((done) => setTimeout(done, TAIL_MS));
    } catch (e) { console.error("read aloud", e); }
    finally { spokenAt = Date.now(); if (mic) mic.deaf(false); }
  }
  // A FrED that trips is read aloud. Only a change into "tripped" seen by this page counts.
  const states = {};
  async function announce(pi) {
    const res = await post("/api/voice/switch", { name: "alert", on: pi });
    if (res.ok && res.turn) await aloud(res.turn);
  }
  async function answered(run) {
    const res = await post("/api/voice/switch", { name: "answer", on: run });
    if (!res.ok) return;
    asking.show(res.ask);
    await aloud(res.turn);
  }
  // Given up on after a while, so a speaker that never starts can't hold up the next command.
  const queue = (job, ms) => {
    chain = chain.then(() => Promise.race([job(), new Promise((done) => setTimeout(done, ms))]))
      .catch((e) => console.error(e));
  };
  function trips(state) {
    const done = asking.watch(state);
    if (done) queue(() => answered(done), 90000);
    const pis = (state && state.core && state.core.pis) || {};
    for (const [pi, core] of Object.entries(pis)) {
      const now = core.telemetry && core.telemetry.state;
      if (!now) continue;
      if (now === "tripped" && states[pi] && states[pi] !== "tripped") queue(() => announce(pi), 15000);
      states[pi] = now;
    }
  }

  button.addEventListener("click", () => { if (busy) return; if (on) off(); else turnOn(); });
  return { button, volume, panel: asking.el, words, off, trips };
}
