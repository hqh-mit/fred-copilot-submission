// Party Mode: purely cosmetic. Fanfare, falling confetti, and screen colours on the same beat as the light sticks.
// Works at any time, warnings or not (Hung, 7 Dec 2026). The only hardware it
// lights is the light stick on each FrED (through the hub), and STOP turns it off.
import { post } from "./util.js";

const HYPE_LINES = [
  "4× rPi-4 · 27B PARAMETERS · ZERO CLOUD · FrEDge FACTORY",
  "HANDWRITTEN V3D GPU + ARM64 ASM · SELF-IMPROVING EDGE",
  "SLOW TEACHER 27B → AUTO-VERIFIED → <1 ms FAST STUDENT",
  "FOUR FrEDs · ONE HUB · EVERYTHING STAYS IN THE ROOM",
];

let active = false;
let hypeIdx = 0;
let hypeTimer = null;
let confettiRaf = 0;
let confettiCanvas = null;
let beatTimer = 0;
let since = 0;            // when the party began, in this page's own stopwatch seconds
let btnEl = null;
let onChangeCb = null;

export function isActive() { return active; }

// The colour beat, the same numbers as fleet/agent/party_lights.py, so the screen and the light sticks match.
const BEAT_S = 0.5;
const COLOURS = ["#00f5ff", "#ff3cc8", "#ffc800", "#3cff78"];
const nowS = () => performance.now() / 1000;

function beat() {
  clearTimeout(beatTimer);
  if (!active) return;
  const t = Math.max(0, nowS() - since);
  document.documentElement.dataset.beat = String(Math.floor(t / BEAT_S) % COLOURS.length);
  beatTimer = setTimeout(beat, (BEAT_S - (t % BEAT_S)) * 1000 + 2);
}

function stopBeat() {
  clearTimeout(beatTimer);
  delete document.documentElement.dataset.beat;
}

/** The hub says how long the party has been on; count on from there (small network jitter is ignored). */
function setElapsed(elapsed) {
  if (!active || typeof elapsed !== "number") return;
  const start = nowS() - elapsed;
  if (Math.abs(start - since) < 0.12) return;
  since = start;
  beat();
}
export function hypeText() { return HYPE_LINES[hypeIdx % HYPE_LINES.length]; }

function playFanfare() {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ctx = new AC();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    const now = ctx.currentTime + 0.02;
    // Crisp 8-bit arpeggio (C5 E5 G5 B5 C6 G5 C6)
    const notes = [523.25, 659.25, 783.99, 987.77, 1046.5, 783.99, 1046.5];
    const times = [0.0, 0.11, 0.22, 0.33, 0.45, 0.62, 0.74];
    const durs  = [0.10, 0.10, 0.10, 0.10, 0.15, 0.10, 0.38];
    const master = ctx.createGain();
    master.gain.setValueAtTime(0.08, now);
    master.connect(ctx.destination);
    notes.forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = i === notes.length - 1 ? "triangle" : "square";
      osc.frequency.setValueAtTime(freq, now + times[i]);
      g.gain.setValueAtTime(0.001, now + times[i]);
      g.gain.linearRampToValueAtTime(0.9, now + times[i] + 0.015);
      g.gain.exponentialRampToValueAtTime(0.001, now + times[i] + durs[i]);
      osc.connect(g);
      g.connect(master);
      osc.start(now + times[i]);
      osc.stop(now + times[i] + durs[i] + 0.02);
    });
    setTimeout(() => { try { ctx.close(); } catch { /* ignore */ } }, 1500);
  } catch { /* audio optional */ }
}

function stopConfetti() {
  if (confettiRaf) { cancelAnimationFrame(confettiRaf); confettiRaf = 0; }
  if (confettiCanvas) { confettiCanvas.remove(); confettiCanvas = null; }
}

// Confetti falls for as long as the party is on. About 30 pictures a second, fewer pieces on the small screen.
function launchConfetti() {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  stopConfetti();
  const c = document.createElement("canvas");
  c.id = "party-confetti";
  document.body.appendChild(c);
  confettiCanvas = c;
  const ctx = c.getContext("2d");
  if (!ctx) return;
  let W = 0, H = 0;
  const fit = () => { W = c.width = window.innerWidth; H = c.height = window.innerHeight; };
  fit();
  const colors = [...COLOURS, "#a7acff", "#ffffff"];
  const piece = (y) => ({
    x: Math.random() * W,
    y,
    vx: (Math.random() - 0.5) * 3,
    vy: 3 + Math.random() * 4,
    w: 5 + Math.random() * 6,
    h: 4 + Math.random() * 5,
    rot: Math.random() * Math.PI * 2,
    vr: (Math.random() - 0.5) * 0.4,
    col: colors[Math.floor(Math.random() * colors.length)],
  });
  const pieces = Array.from({ length: W <= 900 ? 45 : 90 }, () => piece(-Math.random() * H));
  let last = 0;
  function frame(now) {
    if (!active) { stopConfetti(); return; }
    confettiRaf = requestAnimationFrame(frame);
    if (now - last < 31) return;
    last = now;
    if (W !== window.innerWidth || H !== window.innerHeight) fit();
    ctx.clearRect(0, 0, W, H);
    for (let i = 0; i < pieces.length; i++) {
      const p = pieces[i];
      p.x += p.vx;
      p.y += p.vy;
      p.rot += p.vr;
      if (p.y > H + 20) pieces[i] = piece(-12 - Math.random() * 40);
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.col;
      ctx.globalAlpha = 0.9;
      ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
      ctx.restore();
    }
  }
  confettiRaf = requestAnimationFrame(frame);
}

function applyVisual(on, { sound = false } = {}) {
  const changed = on !== active;
  active = on;
  document.documentElement.classList.toggle("party-on", on);
  if (btnEl) {
    btnEl.classList.toggle("on", on);
    btnEl.setAttribute("aria-pressed", on ? "true" : "false");
    btnEl.title = on
      ? "Party Mode ON (cosmetic only; STOP turns it off). Click or press Ctrl+Shift+P to exit."
      : "Party Mode (screen and FrED light sticks, confetti, fanfare; Ctrl+Shift+P)";
  }
  clearInterval(hypeTimer);
  hypeTimer = null;
  if (on) {
    if (changed) {
      since = nowS();
      beat();
      launchConfetti();
      if (sound) playFanfare();
    }
    hypeTimer = setInterval(() => {
      hypeIdx = (hypeIdx + 1) % HYPE_LINES.length;
      if (onChangeCb) onChangeCb();
    }, 3600);
  } else {
    stopBeat();
    stopConfetti();
  }
  if (changed && onChangeCb) onChangeCb();
}

export async function toggle(want) {
  const next = typeof want === "boolean" ? want : !active;
  applyVisual(next, { sound: next });
  const r = await post("/api/party", { on: next });   // never throws: the screen party works without the hub
  setElapsed(r && r.t);
}

export function forceOff() {
  if (!active) return;
  applyVisual(false);
}

export function sync(state) {
  const want = Boolean(state && state.party);
  if (want !== active) applyVisual(want, { sound: want });
  setElapsed(state && state.party_t);
}

export function mount({ button = null, onChange = null } = {}) {
  btnEl = button;
  onChangeCb = onChange;
  if (button) {
    button.addEventListener("click", () => toggle());
  }
  window.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.shiftKey && (e.key === "P" || e.key === "p")) {
      e.preventDefault();
      toggle();
    }
  });
}
