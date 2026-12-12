// Doctor mode on host-pi's touchscreen. Off: one "Doctor" button in the header. On: the four tiles become rows on
// the left and a pane on the right shows what the camera sees (to aim it), who is watching, the last line heard,
// the last capture, and Photo / Rec / End. The lamp in the header says the camera is on. Contract:
// fleet/doctor/contract.py. Talk (kiosk.js) already carries the doctor words: "image this", "start video", "note: …".
import { h, post, clock } from "./util.js";
import { watch } from "./doctor-call.js";

const KIND = { photo: "Photo", video: "Video", audio: "Sound", note: "Note" };
let st = null, say = () => {}, page = null, frames = null, timer = null, sig = "", recTick = null;

const btn = h("button", { class: "hb kd-btn", type: "button", title: "Turn on the webcam and mic so someone can help from far away",
  on: { click: () => send("/api/doctor/session", { on: true }, "Camera on.") } }, "Doctor");
const lamp = h("span", { class: "word amb kd-lamp", hidden: true }, "Camera on");
const view = h("img", { class: "kd-view", alt: "What the webcam sees" });
const blank = h("div", { class: "kd-blank", hidden: true });
const who = h("div", { class: "kd-who" });
const heard = h("div", { class: "kd-line" });
const last = h("div", { class: "kd-line" });
const photoBtn = h("button", { class: "hb", type: "button", on: { click: () => send("/api/doctor/capture", { kind: "photo" }) } }, "Photo");
const recBtn = h("button", { class: "hb", type: "button", on: { click: toggleRec } }, "Rec");
const endBtn = h("button", { class: "hb", type: "button", title: "Camera and mic off",
  on: { click: () => send("/api/doctor/session", { on: false }, "Camera off.") } }, "End");
const pane = h("aside", { class: "pnl kd-pane", "aria-label": "Doctor mode", hidden: true },
  h("div", { class: "kd-stage" }, view, blank), who, heard, last,
  h("div", { class: "kd-acts" }, photoBtn, recBtn, endBtn));

async function send(url, body, okText) {
  const r = await post(url, body);
  if (!r || r.ok === false) say((r && r.error) || "No answer from the hub.", "r");
  else if (okText) say(okText, "good", 4000);
  poll();
}

function toggleRec() {
  const rec = st && st.session && st.session.recording;
  if (rec) send("/api/doctor/stop_capture", {});
  else send("/api/doctor/capture", { kind: "video", hold: true });
}

function mmss(s) { return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`; }

function paint() {
  const s = st && st.session;
  const on = !!s;
  page.classList.toggle("doc", on);
  pane.hidden = !on;
  lamp.hidden = !on;
  btn.hidden = on || !st || !st.can.includes("session");
  btn.disabled = !st || !st.media.ok;
  btn.textContent = st && !st.media.ok ? "Doctor offline" : "Doctor";   // a touchscreen has no hover to say why
  if (!on) {
    if (frames) { frames.stop(); frames = null; }
    clearInterval(recTick); recTick = null; sig = "";
    return;
  }
  if (!frames && st.media.ok) frames = watch(view, { gapMs: 100, onState: (x) => { view.classList.toggle("lost", x === "lost"); } });
  blank.hidden = st.media.ok;
  blank.textContent = st.media.ok ? "" : "No picture: the camera service is not answering.";
  const rec = s.recording;
  const next = JSON.stringify([s.callers, s.talker, s.last_heard, s.last_item && [s.last_item.no, s.last_item.state], rec && rec.item,
    s.room_voice, s.listen, st.disk.full]);
  if (next === sig) return;
  sig = next;
  who.replaceChildren(s.callers.length ? h("b", null, s.callers.join(", ")) : "Nobody", s.callers.length ? " watching" : " is watching",
    s.talker ? ` · ${s.talker} talking` : "", s.room_voice ? h("span", { class: "a" }, ` · voice control as ${s.room_voice.by}`) : "",
    s.listen ? h("span", { class: "a" }, " · hands-free") : "");
  heard.textContent = s.last_heard ? `Heard: “${s.last_heard}”` : "Press Talk: “image this”, “start video”, “note: …”";
  const it = s.last_item;
  last.textContent = st.disk.full ? "Storage full: delete captures on the website." : it ? `Last: #${it.no} ${KIND[it.kind]} · ${clock(it.ts)}${it.state === "failed" ? " · failed" : ""}` : "No captures yet";
  last.classList.toggle("r", st.disk.full);
  clearInterval(recTick); recTick = null;
  recBtn.classList.toggle("warnbtn", !!rec);
  const label = () => { recBtn.textContent = rec ? `Stop ${mmss(Math.max(0, Date.now() / 1000 - rec.started))}` : "Rec"; };
  label();
  if (rec) recTick = setInterval(label, 1000);
  photoBtn.disabled = st.disk.full;
  recBtn.disabled = st.disk.full && !rec;
}

async function poll() {
  clearTimeout(timer);
  try {
    const r = await fetch("/api/doctor/state", { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (r.ok) st = await r.json();
  } catch (e) { /* kiosk.js already shows a lost hub */ }
  if (st) paint();
  timer = setTimeout(poll, st && st.session ? 1000 : 2000);
}

// head: the header element; grid: the tiles' <main>; sayFn(text, tone, ms): the bar's message line.
export function mount({ head, grid, sayFn }) {
  page = document.getElementById("page");
  say = sayFn || say;
  (head.querySelector(".kparty") || head.lastElementChild).before(lamp, btn);   // Doctor sits left of Party
  grid.after(pane);
  poll();
}
