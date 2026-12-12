// Browser microphone recorder (16 kHz mono 16-bit PCM WAV) and Web Audio WAV player.
// No external libraries, no inline/blob scripts, no blob: media URLs (CSP default-src 'self').

const TARGET_RATE = 16000;
const MAX_WAV_BYTES = 512 * 1024;
const MAX_SAMPLES = Math.floor((MAX_WAV_BYTES - 44) / 2);
const WORKLET_URL = "/static/voice-worklet.js";
const NO_SPEECH_MS = 5000;
const CALIB_MS = 300;
const LEVEL_STEP_MS = 50; // ~20 updates/s

const AudioCtx = typeof window !== "undefined" && (window.AudioContext || window.webkitAudioContext);

export function supported() {
  return Boolean(
    typeof window !== "undefined" &&
    window.isSecureContext &&
    typeof navigator !== "undefined" &&
    navigator.mediaDevices &&
    typeof navigator.mediaDevices.getUserMedia === "function" &&
    AudioCtx &&
    typeof window.AudioWorkletNode === "function" &&
    "audioWorklet" in AudioCtx.prototype
  );
}

function micError(err) {
  const name = (err && err.name) || "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") {
    return new Error("The microphone is blocked. Allow it in the browser's site settings.");
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "NotReadableError" || name === "TrackStartError") {
    return new Error("No microphone found.");
  }
  return new Error("This browser can't record here.");
}

export function downsample(chunks, totalSamples, inRate, outRate = TARGET_RATE) {
  const buf = new Float32Array(totalSamples);
  let off = 0;
  for (const c of chunks) {
    buf.set(c, off);
    off += c.length;
  }
  if (inRate === outRate) {
    return buf.length > MAX_SAMPLES ? buf.subarray(0, MAX_SAMPLES) : buf;
  }
  const ratio = inRate / outRate;
  const outLen = Math.min(MAX_SAMPLES, Math.floor(totalSamples / ratio));
  const out = new Float32Array(outLen);
  if (ratio > 1) {
    // Weighted box average acts as a simple anti-aliasing filter when downsampling.
    for (let i = 0; i < outLen; i++) {
      const start = i * ratio;
      const end = Math.min(totalSamples, (i + 1) * ratio);
      let sum = 0;
      let weight = 0;
      let idx = Math.floor(start);
      while (idx < end) {
        const lo = Math.max(start, idx);
        const hi = Math.min(end, idx + 1);
        const w = hi - lo;
        sum += buf[idx] * w;
        weight += w;
        idx++;
      }
      out[i] = weight > 0 ? sum / weight : 0;
    }
  } else {
    // Linear interpolation if the hardware sample rate is below 16 kHz.
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const lo = Math.floor(pos);
      const hi = Math.min(totalSamples - 1, lo + 1);
      const frac = pos - lo;
      out[i] = buf[lo] * (1 - frac) + buf[hi] * frac;
    }
  }
  return out;
}

function writeAscii(view, offset, str) {
  for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
}

export function encodeWav(samples, sampleRate = TARGET_RATE) {
  const dataBytes = samples.length * 2;
  const buf = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buf);
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);             // PCM format chunk size
  view.setUint16(20, 1, true);              // PCM format
  view.setUint16(22, 1, true);              // mono
  view.setUint32(24, sampleRate, true);     // 16000 Hz
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true);              // block align
  view.setUint16(34, 16, true);             // bits per sample
  writeAscii(view, 36, "data");
  view.setUint32(40, dataBytes, true);
  let p = 44;
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(p, s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff), true);
    p += 2;
  }
  return new Blob([buf], { type: "audio/wav" });
}

// onFrame(frame: Float32Array, sampleRate) gets every frame of microphone audio as it comes (voice-stream.js sends
// them to the hub while the person speaks); the clip itself is still made at the end, as before.
export function startRecording({ maxMs = 10000, silenceMs = 1500, minMs = 400, onLevel, onFrame } = {}) {
  let settled = false;
  let cancelled = false;
  let stopRequested = false;
  let stream = null;
  let ctx = null;
  let src = null;
  let node = null;
  let silentGain = null;
  let wallTimer = null;
  let inRate = TARGET_RATE;

  const chunks = [];
  let totalSamples = 0;

  let resolveDone;
  let rejectDone;
  const done = new Promise((res, rej) => {
    resolveDone = res;
    rejectDone = rej;
  });

  function emitLevel(v) {
    if (typeof onLevel === "function") {
      try { onLevel(v); } catch {}
    }
  }

  function cleanup() {
    if (wallTimer != null) {
      clearTimeout(wallTimer);
      wallTimer = null;
    }
    if (node) {
      try { node.port.onmessage = null; } catch {}
      try { node.port.postMessage("stop"); } catch {}
      try { node.disconnect(); } catch {}
      node = null;
    }
    if (src) {
      try { src.disconnect(); } catch {}
      src = null;
    }
    if (silentGain) {
      try { silentGain.disconnect(); } catch {}
      silentGain = null;
    }
    if (stream) {
      for (const track of stream.getTracks()) {
        try { track.stop(); } catch {}
      }
      stream = null;
    }
    if (ctx) {
      const c = ctx;
      ctx = null;
      try { c.close().catch(() => {}); } catch {}
    }
    emitLevel(0);
  }

  function finish(reason) {
    if (settled) return;
    settled = true;
    const capturedSamples = totalSamples;
    const rate = inRate;
    cleanup();
    if (reason === "cancel" || reason === "no_speech") {
      resolveDone(null);
      return;
    }
    const ms = Math.round((capturedSamples / rate) * 1000);
    if (capturedSamples === 0 || ms < minMs) {
      resolveDone(null);
      return;
    }
    const pcm = downsample(chunks, capturedSamples, rate, TARGET_RATE);
    const wav = encodeWav(pcm, TARGET_RATE);
    resolveDone({ wav, ms: Math.round((pcm.length / TARGET_RATE) * 1000), reason });
  }

  function fail(err) {
    if (settled) return;
    settled = true;
    cleanup();
    rejectDone(err);
  }

  function stop() {
    if (settled) return;
    stopRequested = true;
    // If audio is already running, finalize immediately; otherwise setup checks stopRequested.
    if (node) finish("stop");
  }

  function cancel() {
    if (settled) return;
    cancelled = true;
    finish("cancel");
  }

  (async () => {
    if (!supported()) {
      fail(new Error("This browser can't record here."));
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
    } catch (err) {
      if (!settled) fail(micError(err));
      return;
    }
    if (settled || cancelled) {
      cleanup();
      return;
    }
    if (stopRequested) {
      finish("stop");
      return;
    }

    try {
      ctx = new AudioCtx();
      inRate = ctx.sampleRate || 48000;
      if (ctx.state === "suspended") await ctx.resume();
      await ctx.audioWorklet.addModule(WORKLET_URL);
      if (settled || cancelled) {
        cleanup();
        return;
      }
      if (stopRequested) {
        finish("stop");
        return;
      }
      src = ctx.createMediaStreamSource(stream);
      node = new AudioWorkletNode(ctx, "fred-rec", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1 });
      // Connect through a zero-gain node so Chromium always pulls the worklet without speaker feedback.
      silentGain = ctx.createGain();
      silentGain.gain.value = 0;
      src.connect(node);
      node.connect(silentGain);
      silentGain.connect(ctx.destination);
    } catch (err) {
      fail(new Error("This browser can't record here."));
      return;
    }

    // VAD + ~20 Hz level metering state
    const winSamples = Math.max(128, Math.round((inRate * LEVEL_STEP_MS) / 1000));
    let winSumSq = 0;
    let winCount = 0;
    const calibRms = [];
    let calibrated = false;
    let startThreshold = 0.02;
    let holdThreshold = 0.014;
    let speechStarted = false;
    let loudFrames = 0;
    let silentMs = 0;

    // Wall-clock guard in case the audio device stops delivering frames.
    wallTimer = setTimeout(() => {
      if (!settled) finish(speechStarted || maxMs < NO_SPEECH_MS ? "max" : "no_speech");
    }, maxMs + 600);

    node.port.onmessage = (ev) => {
      if (settled) return;
      const frame = ev.data;
      if (!(frame instanceof Float32Array) || frame.length === 0) return;

      chunks.push(frame);
      totalSamples += frame.length;
      if (typeof onFrame === "function") {
        try { onFrame(frame, inRate); } catch {}
      }
      const elapsedMs = (totalSamples / inRate) * 1000;

      for (let i = 0; i < frame.length; i++) {
        const v = frame[i];
        winSumSq += v * v;
      }
      winCount += frame.length;

      if (winCount >= winSamples) {
        const rms = Math.sqrt(winSumSq / winCount);
        const stepMs = (winCount / inRate) * 1000;
        winSumSq = 0;
        winCount = 0;
        emitLevel(Math.min(1, rms * 3.5));

        if (!calibrated) {
          calibRms.push(rms);
          if (rms >= 0.08) {
            speechStarted = true;
            silentMs = 0;
          }
          if (elapsedMs >= CALIB_MS) {
            calibrated = true;
            calibRms.sort((a, b) => a - b);
            const floor = Math.min(calibRms[Math.floor(calibRms.length * 0.25)] || 0, 0.05);
            startThreshold = Math.max(0.015, Math.min(floor * 2.5 + 0.008, 0.085));
            holdThreshold = Math.max(0.01, startThreshold * 0.72);
          }
        } else if (!speechStarted) {
          if (rms >= startThreshold) {
            loudFrames++;
            if (loudFrames >= 2 || rms >= startThreshold * 1.6) {
              speechStarted = true;
              silentMs = 0;
            }
          } else {
            loudFrames = 0;
            if (elapsedMs >= NO_SPEECH_MS) {
              finish("no_speech");
              return;
            }
          }
        } else {
          if (rms >= holdThreshold) {
            silentMs = 0;
          } else {
            silentMs += stepMs;
            if (silentMs >= silenceMs) {
              finish("silence");
              return;
            }
          }
        }
      }

      if (elapsedMs >= maxMs) {
        finish(speechStarted || maxMs < NO_SPEECH_MS ? "max" : "no_speech");
      }
    };
  })();

  return { stop, cancel, done };
}

// ------------------------------------------------------------------ Web Audio playback (no blob: URLs)
let playCtx = null;
let activePlay = null;
let playSeq = 0;

export function stopPlayback() {
  playSeq++;
  if (activePlay) {
    const cur = activePlay;
    activePlay = null;
    cur.stop();
  }
}

export async function playWav(arrayBuffer) {
  stopPlayback();
  const mySeq = playSeq;
  if (!AudioCtx) throw new Error("This browser can't record here.");
  if (!playCtx || playCtx.state === "closed") playCtx = new AudioCtx();
  if (playCtx.state === "suspended") await playCtx.resume();
  const copy = arrayBuffer instanceof ArrayBuffer
    ? arrayBuffer.slice(0)
    : arrayBuffer.buffer.slice(arrayBuffer.byteOffset, arrayBuffer.byteOffset + arrayBuffer.byteLength);
  const audioBuf = await playCtx.decodeAudioData(copy);
  if (mySeq !== playSeq) {
    return { stop() {}, ended: Promise.resolve() };
  }
  const src = playCtx.createBufferSource();
  src.buffer = audioBuf;
  src.connect(playCtx.destination);
  let resolveEnded;
  const ended = new Promise((r) => { resolveEnded = r; });
  let stopped = false;
  const done = () => {
    if (stopped) return;
    stopped = true;
    if (activePlay && activePlay.src === src) activePlay = null;
    try { src.disconnect(); } catch {}
    resolveEnded();
  };
  const stop = () => {
    if (stopped) return;
    try { src.stop(); } catch {}
    done();
  };
  src.onended = done;
  activePlay = { src, stop, ended };
  src.start(0);
  return { stop, ended };
}

// ------------------------------------------------------------------ phrase-by-phrase playback
// The hub's speech stream (format: fleet/voice/tts_server.py): pieces of [4-byte big-endian length][a WAV file], one
// per phrase as Piper makes it, then a length of 0 at the end. The first phrase plays while the rest is made.
export const STREAM_TYPE = "application/x-fred-wav-stream";
const MAX_PIECE_BYTES = 2 * 1024 * 1024;
const LEAD_S = 0.02; // a piece that arrives after the last one ended starts this soon

// pieceReader() -> push(bytes) -> { pieces: [ArrayBuffer, ...], end: bool }. Cuts the stream into WAV files whatever
// way the network splits the bytes. Throws on a length that can't be right.
export function pieceReader() {
  let buf = new Uint8Array(0);
  let end = false;
  return function push(chunk) {
    const pieces = [];
    if (end) return { pieces, end };
    if (chunk && chunk.byteLength) {
      const bytes = chunk instanceof Uint8Array ? chunk : new Uint8Array(chunk);
      const next = new Uint8Array(buf.length + bytes.length);
      next.set(buf, 0);
      next.set(bytes, buf.length);
      buf = next;
    }
    let off = 0;
    while (buf.length - off >= 4) {
      const n = buf[off] * 16777216 + buf[off + 1] * 65536 + buf[off + 2] * 256 + buf[off + 3];
      if (n === 0) { end = true; off += 4; break; }
      if (n > MAX_PIECE_BYTES) throw new Error("Bad speech stream.");
      if (buf.length - off - 4 < n) break;
      pieces.push(buf.slice(off + 4, off + 4 + n).buffer);
      off += 4 + n;
    }
    buf = buf.slice(off);
    return { pieces, end };
  };
}

// streamPlayer() -> { push(wavArrayBuffer) -> Promise, finish(), stop(), ended: Promise, played: number }.
// Each piece is decoded and scheduled to start right as the one before ends. stopPlayback() (and playWav()) stop it
// at once, every scheduled piece included.
export function streamPlayer() {
  stopPlayback();
  const mySeq = playSeq;
  if (!AudioCtx) throw new Error("This browser can't play sound here.");
  if (!playCtx || playCtx.state === "closed") playCtx = new AudioCtx();
  const ctx = playCtx;
  const sources = new Set();
  let chain = ctx.state === "suspended" ? ctx.resume() : Promise.resolve();
  let nextAt = 0, finished = false, stopped = false, played = 0;
  let resolveEnded;
  const ended = new Promise((r) => { resolveEnded = r; });
  const live = () => !stopped && mySeq === playSeq;
  const settle = () => { if (stopped || (finished && sources.size === 0)) resolveEnded(); };
  const stop = () => {
    if (stopped) return;
    stopped = true;
    for (const s of sources) {
      try { s.stop(); } catch {}
      try { s.disconnect(); } catch {}
    }
    sources.clear();
    if (activePlay && activePlay.stop === stop) activePlay = null;
    resolveEnded();
  };
  const push = (wav) => {
    chain = chain.then(async () => {
      if (!live()) return;
      const audioBuf = await ctx.decodeAudioData(wav);
      if (!live()) return;
      const src = ctx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(ctx.destination);
      const at = Math.max(ctx.currentTime + LEAD_S, nextAt);
      nextAt = at + audioBuf.duration;
      sources.add(src);
      src.onended = () => {
        sources.delete(src);
        try { src.disconnect(); } catch {}
        settle();
      };
      src.start(at);
      played += 1;
    });
    return chain;
  };
  const finish = () => {
    chain = chain.then(() => { finished = true; settle(); }, () => { finished = true; settle(); });
    return chain;
  };
  activePlay = { src: null, stop, ended };
  return { push, finish, stop, ended, get played() { return played; } };
}
