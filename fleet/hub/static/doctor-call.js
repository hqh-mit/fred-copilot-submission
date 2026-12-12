// Doctor mode, the live part: pull the room's picture, play the room's sound, and send the caller's voice.
// All plain HTTPS to the hub (frames are JPEGs, sound is 16 kHz PCM pieces): no WebRTC, nothing from the internet.
// Contract: fleet/doctor/contract.py.

const RATE = 16000;
const TALK_PIECE_S = 0.25;
const AudioCtx = typeof window !== "undefined" && (window.AudioContext || window.webkitAudioContext);

// ---------------------------------------------------------------- picture
// Pulls /api/doctor/frame one at a time into an <img>: a slow link gets fewer frames, never a growing queue.
export function watch(img, { size = "live", gapMs = 66, onState } = {}) {   // 66 ms: the camera's 15 a second
  let on = true, url = null, bad = 0, timer = null;
  const say = (s) => { if (onState) try { onState(s); } catch {} };
  async function next() {
    if (!on) return;
    if (document.hidden) { timer = setTimeout(next, 1000); return; }
    const t0 = performance.now();
    try {
      const r = await fetch(`/api/doctor/frame?size=${size}`, { cache: "no-store", signal: AbortSignal.timeout(5000) });
      if (!on) return;
      if (!r.ok) throw new Error(String(r.status));
      const blob = await r.blob();
      if (!on) return;
      const old = url;
      url = URL.createObjectURL(blob);
      img.src = url;
      if (old) URL.revokeObjectURL(old);
      if (bad || bad === 0) say("live");
      bad = -1;
    } catch (e) {
      bad = bad < 0 ? 1 : bad + 1;
      if (bad >= 3) say("lost");
    }
    const wait = bad > 0 ? Math.min(3000, 500 * bad) : Math.max(0, gapMs - (performance.now() - t0));
    timer = setTimeout(next, wait);
  }
  next();
  return { stop() { on = false; clearTimeout(timer); if (url) URL.revokeObjectURL(url); url = null; } };
}

// ---------------------------------------------------------------- room sound
// Long-polls /api/doctor/sound and plays the pieces back to back, about 0.3 s behind the room.
export function listen({ onState, onLevel } = {}) {
  if (!AudioCtx) return null;
  const ctx = new AudioCtx();
  const gain = ctx.createGain();
  gain.connect(ctx.destination);
  let on = true, seq = 0, playAt = 0, fails = 0;
  const say = (s) => { if (onState) try { onState(s); } catch {} };
  function play(buf) {
    const n = buf.byteLength >> 1;
    if (!n) return;
    const pcm = new Int16Array(buf, 0, n);
    const ab = ctx.createBuffer(1, n, RATE);
    const ch = ab.getChannelData(0);
    let sum = 0;
    for (let i = 0; i < n; i++) { ch[i] = pcm[i] / 32768; sum += ch[i] * ch[i]; }
    if (onLevel) try { onLevel(Math.min(1, Math.sqrt(sum / n) * 4)); } catch {}
    const src = ctx.createBufferSource();
    src.buffer = ab;
    src.connect(gain);
    const now = ctx.currentTime;
    if (playAt < now + 0.05 || playAt > now + 1.5) playAt = now + 0.25;    // fell behind or ran ahead: start again
    src.start(playAt);
    playAt += n / RATE;
  }
  (async () => {
    try { if (ctx.state === "suspended") await ctx.resume(); } catch {}
    while (on) {
      try {
        const r = await fetch(`/api/doctor/sound?after=${seq}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
        if (!on) break;
        if (!r.ok) throw new Error(String(r.status));
        const first = seq === 0;
        seq = parseInt(r.headers.get("X-Seq") || "0", 10) || seq;
        const buf = await r.arrayBuffer();
        if (!first) play(buf);              // the first answer holds up to 5 s of old sound: skip it
        if (fails) say("live");
        fails = 0;
      } catch (e) {
        fails += 1;
        if (fails === 3) say("lost");
        await new Promise((res) => setTimeout(res, Math.min(3000, 400 * fails)));
      }
    }
  })();
  return {
    mute(m) { gain.gain.value = m ? 0 : 1; },
    stop() { on = false; try { ctx.close().catch(() => {}); } catch {} },
  };
}

// ---------------------------------------------------------------- talk to the room
// Hold to talk: the browser's mic, cut into 0.25 s pieces of 16 kHz PCM, each posted to /api/doctor/talk.
export function canTalk() {
  return Boolean(AudioCtx && window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
    typeof window.AudioWorkletNode === "function");
}

function micError(err) {
  const name = (err && err.name) || "";
  if (name === "NotAllowedError" || name === "SecurityError") return "The microphone is blocked. Allow it in the browser's site settings.";
  if (name === "NotFoundError" || name === "NotReadableError") return "No microphone found.";
  return "This browser can't record here.";
}

export function talk({ onError, onLevel } = {}) {
  let on = true, stream = null, ctx = null, node = null, pos = 0, sending = Promise.resolve();
  let acc = [], accLen = 0;
  const fail = (m) => { if (on && onError) try { onError(m); } catch {} stop(); };
  function send(int16) {
    sending = sending.then(async () => {
      if (!on && !int16.length) return;
      try {
        const r = await fetch("/api/doctor/talk", { method: "POST", cache: "no-store",
          headers: { "Content-Type": "application/octet-stream", "X-Fred": "1" }, body: int16.buffer });
        const j = await r.json().catch(() => ({}));
        if (j.ok === false && j.error !== "Too fast.") fail(j.error || "The room did not get it.");
      } catch (e) { fail("Couldn't reach the hub."); }
    });
  }
  function flush(inRate, all) {
    // box-average down to 16 kHz, keeping the fractional position between pieces
    const ratio = inRate / RATE;
    const flat = new Float32Array(accLen);
    let o = 0;
    for (const c of acc) { flat.set(c, o); o += c.length; }
    const outLen = Math.floor((accLen - pos) / ratio);
    if (outLen <= 0) return;
    const out = new Int16Array(outLen);
    let sum = 0;
    for (let i = 0; i < outLen; i++) {
      const a = Math.floor(pos + i * ratio), b = Math.max(a + 1, Math.floor(pos + (i + 1) * ratio));
      let s = 0;
      for (let k = a; k < b; k++) s += flat[k];
      s = Math.max(-1, Math.min(1, s / (b - a)));
      sum += s * s;
      out[i] = s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
    }
    if (onLevel) try { onLevel(Math.min(1, Math.sqrt(sum / outLen) * 4)); } catch {}
    const used = pos + outLen * ratio;
    const keep = flat.subarray(Math.min(accLen, Math.floor(used)));
    pos = used - Math.floor(used);
    acc = all ? [] : [keep];
    accLen = all ? 0 : keep.length;
    send(out);
  }
  function stop() {
    if (!on) return;
    on = false;
    if (node) { try { node.port.onmessage = null; node.port.postMessage("stop"); node.disconnect(); } catch {} }
    if (stream) for (const t of stream.getTracks()) { try { t.stop(); } catch {} }
    if (ctx) { try { ctx.close().catch(() => {}); } catch {} }
    if (onLevel) try { onLevel(0); } catch {}
  }
  (async () => {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (e) { return fail(micError(e)); }
    if (!on) { for (const t of stream.getTracks()) t.stop(); return; }
    try {
      ctx = new AudioCtx();
      if (ctx.state === "suspended") await ctx.resume();
      await ctx.audioWorklet.addModule("/static/voice-worklet.js");
      const src = ctx.createMediaStreamSource(stream);
      node = new AudioWorkletNode(ctx, "fred-rec", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1 });
      const quiet = ctx.createGain();
      quiet.gain.value = 0;
      src.connect(node); node.connect(quiet); quiet.connect(ctx.destination);
    } catch (e) { return fail("This browser can't record here."); }
    if (!on) return stop();
    const inRate = ctx.sampleRate || 48000;
    node.port.onmessage = (ev) => {
      if (!on || !(ev.data instanceof Float32Array)) return;
      acc.push(ev.data);
      accLen += ev.data.length;
      if (accLen >= inRate * TALK_PIECE_S) flush(inRate, false);
    };
  })();
  return { stop };
}
