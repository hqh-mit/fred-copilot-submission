// Speech to text while the person speaks (design: docs/design-memos/voice-mode/STREAMING-STT.md).
// After the Talk press the recording goes to the hub in pieces of about 0.1 s (POST /api/voice/stream, 16 kHz mono
// 16-bit PCM); each answer carries the running guess, shown live in the voice bar. The hub acts as soon as its rules
// allow (fleet/voice/stream_rules.py) and answers "done"; then the microphone stops. If no command was found when the
// person stops, the hub sends the whole recording to whisper, as before. Plain POSTs, one at a time, work through
// `tailscale serve` and the kiosk's http://127.0.0.1:8081 alike; audio that piles up while one is on its way goes in
// the next. If a piece can't be delivered, the page falls back to sending the whole clip to /api/voice/audio.
import { startRecording } from "./voice-rec.js";

const RATE = 16000;
const PIECE_SAMPLES = 1600;        // 0.1 s
const MAX_PIECE_SAMPLES = 32000;   // 2 s: the hub takes at most 64 KB per piece
const RETRY_MS = 150;              // one retry of a piece whose answer was lost (the hub never acts twice on it)

function newId() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

function toInt16(v) {
  const s = Math.max(-1, Math.min(1, v));
  return s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
}

// makeResampler(inRate) -> (frame: Float32Array) -> Int16Array at 16 kHz. A box average going down (a simple
// anti-alias filter, as voice-rec.js uses for the whole clip), linear going up; keeps its place between frames.
export function makeResampler(inRate) {
  const ratio = inRate / RATE;
  let buf = new Float32Array(0);
  let t = 0; // where the next output sample starts, counted in buf's samples
  return (frame) => {
    const next = new Float32Array(buf.length + frame.length);
    next.set(buf, 0);
    next.set(frame, buf.length);
    buf = next;
    const out = [];
    if (ratio >= 1) {
      while (t + ratio <= buf.length) {
        const start = t, end = t + ratio;
        let sum = 0, weight = 0;
        for (let i = Math.floor(start); i < end; i++) {
          const w = Math.min(end, i + 1) - Math.max(start, i);
          sum += buf[i] * w;
          weight += w;
        }
        out.push(toInt16(weight > 0 ? sum / weight : 0));
        t += ratio;
      }
    } else {
      while (t + 1 < buf.length) {
        const lo = Math.floor(t), f = t - lo;
        out.push(toInt16(buf[lo] * (1 - f) + buf[lo + 1] * f));
        t += ratio;
      }
    }
    const used = Math.floor(t);
    buf = buf.slice(used);
    t -= used;
    return Int16Array.from(out);
  };
}

// streamTalk({ target, onGuess(text), onHearing(), onLevel, maxMs, silenceMs }) -> { stop(), cancel(), done }.
// done resolves to the hub's final answer ({ state: "done", ok, turn, heard, error, by }), to null (cancelled or
// nothing said), or to { fallback: wavBlob } when the stream broke: then send that clip the old way.
export function streamTalk({ target = null, onGuess, onHearing, onLevel, maxMs = 10000, silenceMs = 1500 } = {}) {
  const sid = newId();
  const queue = [];
  let queued = 0, seq = 0, resample = null;
  let sending = null, broken = false, ended = false, result = null;

  const failed = (d) => !d || (d.ok === false && d.state !== "done");

  function take(limit) {
    const n = Math.min(queued, limit);
    const out = new Int16Array(n);
    let off = 0;
    while (off < n) {
      const c = queue[0], k = Math.min(c.length, n - off);
      out.set(c.subarray(0, k), off);
      off += k;
      if (k === c.length) queue.shift(); else queue[0] = c.subarray(k);
    }
    queued -= n;
    return out;
  }

  async function post(flags = {}) {
    const body = take(MAX_PIECE_SAMPLES).buffer;
    const q = new URLSearchParams({ sid, seq: String(seq) });
    if (target) q.set("target", target);
    if (flags.end) q.set("end", "1");
    if (flags.cancel) q.set("cancel", "1");
    seq += 1;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const r = await fetch(`/api/voice/stream?${q}`, {
          method: "POST", cache: "no-store", body,
          headers: { "X-Fred": "1", "Content-Type": "application/octet-stream" },
        });
        return await r.json();
      } catch {
        if (attempt === 0) await new Promise((res) => setTimeout(res, RETRY_MS));
      }
    }
    return null;
  }

  function answer(d) {
    if (failed(d)) { broken = true; return; }
    if (d.state === "done") {
      result = d;
      try { rec.cancel(); } catch { /* already over */ }
      return;
    }
    if (d.state === "listening" && typeof onGuess === "function") onGuess(d.guess || "");
  }

  function pump() {
    if (sending || broken || result || ended || queued < PIECE_SAMPLES) return;
    sending = post().then((d) => { sending = null; answer(d); pump(); });
  }

  function onFrame(frame, rate) {
    if (broken || result || ended) return;
    if (!resample) resample = makeResampler(rate);
    const pcm = resample(frame);
    if (pcm.length) { queue.push(pcm); queued += pcm.length; }
    pump();
  }

  const rec = startRecording({ maxMs, silenceMs, onLevel, onFrame });

  const done = (async () => {
    let clip = null, err = null;
    try { clip = await rec.done; } catch (e) { err = e; }
    ended = true;
    while (sending) await sending;
    if (result) return result;
    if (err || !clip || !clip.wav) {               // cancelled, nothing said, or a microphone error
      if (!broken) post({ cancel: true });
      if (err) throw err;
      return null;
    }
    if (!broken) {
      if (typeof onHearing === "function") onHearing();
      while (!broken && !result && queued > MAX_PIECE_SAMPLES) answer(await post());
      if (result) return result;
      if (!broken) {
        const d = await post({ end: true });
        if (!failed(d)) return d;
      }
    }
    return { fallback: clip.wav };
  })();

  return { stop: () => rec.stop(), cancel: () => rec.cancel(), done };
}
