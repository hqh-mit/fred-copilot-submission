// The Dictate button beside the Advisor's question box: speak, the words appear in the box, check them, press Ask.
// Nothing said here is run as a command, except a short "stop" (fleet/hub/dictate.py).
import { h, toast } from "./util.js";
import { supported, startRecording } from "./voice-rec.js";
import { micIcon } from "./voice.js";

const MAX_MS = 14500;      // the hub takes at most 15 s in one recording; press again to add more
const PAUSE_MS = 2500;     // a pause this long ends it (longer than for commands: people think mid-question)
const HINT = "Speak your question; the words appear in the box. Press again when done. A short \"stop\" still stops.";

export function dictateButton(input) {
  let rec = null, phase = "idle", allowed = true;
  const icon = micIcon();
  const label = h("span", null, "Dictate");
  const btn = h("button", { class: "hb t3-mic", type: "button", on: { click: () => press() } }, icon, label);

  function draw() {
    const can = Boolean(supported());
    btn.disabled = phase === "hearing" || !allowed || !can;
    btn.setAttribute("aria-pressed", String(phase === "listening"));
    label.textContent = phase === "listening" ? "Listening" : phase === "hearing" ? "Hearing…" : "Dictate";
    btn.title = !allowed ? "Operators and admins can ask the Advisor."
      : !can ? "No microphone here (the page needs HTTPS or localhost). Type instead." : HINT;
  }

  function add(words) {
    const before = input.value.trim();
    input.value = (before ? `${before} ${words}` : words).slice(0, Number(input.maxLength) || 1000);
    input.dispatchEvent(new Event("input"));   // lets a box that cares know the words came from speech
    input.focus();
  }

  async function send(wav) {
    let data = null;
    try {
      const r = await fetch("/api/voice/dictate", {
        method: "POST", cache: "no-store", headers: { "X-Fred": "1", "Content-Type": "audio/wav" }, body: wav,
      });
      data = await r.json();
    } catch { data = { ok: false, error: "Couldn't reach the hub." }; }
    if (!data.ok) toast(data.error || "Couldn't turn that into words.");
    else if (data.turn) toast(`Heard "${data.heard}". ${data.turn.reply || "Stop sent."}`);
    else add(data.heard);
  }

  async function press() {
    if (phase === "listening") { rec.stop(); return; }
    if (phase !== "idle") return;
    phase = "listening"; draw();
    const mine = rec = startRecording({ maxMs: MAX_MS, silenceMs: PAUSE_MS });
    let got = null;
    try { got = await mine.done; } catch (err) { toast((err && err.message) || "Microphone error."); }
    if (rec !== mine) return;                    // cancelled
    if (got && got.wav) { phase = "hearing"; draw(); await send(got.wav); }
    phase = "idle"; rec = null; draw();
  }

  draw();
  return {
    el: btn,
    allow(yes) { allowed = yes; draw(); },
    cancel() {
      if (!rec || phase !== "listening") return;
      const mine = rec;
      rec = null; phase = "idle"; mine.cancel(); draw();
    },
  };
}
