// Doctor tab: see and hear host-pi's room, talk to the person there, take photos / clips / sound, and replay them
// with notes. State: GET /api/doctor/state every second while this tab shows (contract: fleet/doctor/contract.py).
import { h, post, toast, day, bytes, getJSON } from "./util.js";
import { watch, listen, talk, canTalk } from "./doctor-call.js";
import { startRecording, supported as recSupported } from "./voice-rec.js";
import { helpBtn } from "./help-tip.js";

const POLL_MS = 1000;
const KIND = { photo: "Photo", video: "Video", audio: "Sound", note: "Note" };
const HOW = { voice: "by voice", button: "button", typed: "typed", room: "room mic" };

let root = null, ctx = null, el = null;
let st = null, err = null, timer = null, busy = false;
let picked = null;          // item id being replayed, or null = live
let frames = null, sound = null, talking = null, noteRec = null;
let confirmDel = null;      // "item:<id>" / "note:<id>" awaiting the second press
let confirmTimer = null;
let stageSig = "", ctlSig = "", listSig = "", headSig = "";
let tick = null;

const can = (what) => !!(st && st.can.includes(what));
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const fileUrl = (id) => `/api/doctor/file?id=${id}`;

async function act(url, body, okText) {
  const r = await post(url, body);
  if (!r || r.ok === false) toast((r && r.error) || "The hub did not answer.");
  else if (okText) toast(okText, true);
  poll();
  return r;
}

// ---------------------------------------------------------------- build once
function build() {
  el = {
    word: h("span", { class: "word", hidden: true }),
    ctr: h("span", { class: "ctr" }),
    stage: h("div", { class: "dr-stage" }),
    stageNote: h("div", { class: "dr-under" }),
    ctl: h("div", { class: "dr-ctl" }),
    noteIn: h("input", { class: "dr-in", type: "text", maxlength: "1000", placeholder: "Type a note…", "aria-label": "Note text",
      on: { keydown: (e) => { if (e.key === "Enter") sendNote(); } } }),
    noteRow: h("div", { class: "dr-note" }),
    list: h("div", { class: "dr-list" }),
    listCtr: h("span", { class: "ctr" }),
    disk: h("div", { class: "stamp" }),
  };
  root.replaceChildren(h("div", { class: "cols dr-cols" },
    h("section", { class: "pnl dr-room" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Room · host-pi"), helpBtn("doctor_room"), el.word, h("span", { class: "rule" }), el.ctr),
      el.stage, el.stageNote, el.ctl, el.noteRow),
    h("section", { class: "pnl dr-items" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Captures"), helpBtn("doctor_captures"), h("span", { class: "rule" }), el.listCtr),
      el.list, el.disk)));
  stageSig = ctlSig = listSig = headSig = "";
}

// ---------------------------------------------------------------- the stage: live picture or a replay
function stopLive() {
  if (frames) { frames.stop(); frames = null; }
}
function stopSound() {
  if (sound) { sound.stop(); sound = null; }
}
function stopTalk() {
  if (talking) { talking.stop(); talking = null; }
}

function renderStage() {
  const s = st.session;
  const item = picked ? st.items.find((i) => i.id === picked) : null;
  if (picked && !item) picked = null;
  // the blank messages name the camera service's state, so they are redrawn when it changes
  const media = st.media.ok ? "ok" : `lost:${st.media.error || ""}`;
  const mode = item ? `item:${item.id}:${item.state}:${item.file_ok}` : s ? (st.media.ok ? "live" : `no${media}`) : `off:${media}:${can("session")}`;
  if (mode === stageSig) return;
  stageSig = mode;
  stopLive();
  if (item) {
    const src = fileUrl(item.id);
    let body;
    if (!item.file_ok) body = h("div", { class: "dr-blank" }, item.state === "recording" ? "Still recording…" : item.kind === "note" ? "A note with no picture." : "The file is missing.");
    else if (item.kind === "photo") body = h("img", { class: "dr-pic", src, alt: `Photo #${item.no}` });
    else if (item.kind === "video") body = h("video", { class: "dr-pic", src, controls: true, preload: "metadata", playsinline: true });
    else body = h("div", { class: "dr-blank" }, h("div", null, `${KIND[item.kind]} #${item.no}`), h("audio", { class: "dr-audio", src, controls: true, preload: "metadata" }));
    el.stage.replaceChildren(body, h("div", { class: "dr-tag" }, `Replay #${item.no}`));
    return;
  }
  if (!s) {
    el.stage.replaceChildren(h("div", { class: "dr-blank" },
      h("div", { class: "big" }, "Camera and mic are off"),
      h("div", null, !st.media.ok ? `The camera service on host-pi is not answering. ${st.media.error || ""}`
        : can("session") ? "Start doctor mode to see the room. The room hears a chime when the camera comes on."
          : "The room is not being watched.")));
    return;
  }
  if (!st.media.ok) {
    el.stage.replaceChildren(h("div", { class: "dr-blank" }, h("div", { class: "big" }, "No picture"), h("div", null, st.media.error || "")));
    return;
  }
  const img = h("img", { class: "dr-pic", alt: "Live picture from host-pi's webcam" });
  const lost = h("div", { class: "dr-tag grey", hidden: true }, "Picture lost");
  el.stage.replaceChildren(img, lost, ...(st.media.fake ? [h("div", { class: "dr-tag" }, "Test picture (no camera)")] : []));
  frames = watch(img, { onState: (x) => { lost.hidden = x !== "lost"; } });
}

function renderHead() {
  const s = st.session, rec = s && s.recording;
  const sig = JSON.stringify([!!s, rec && rec.item, s && s.callers, s && s.talker, st.media.ok, picked]);
  clearInterval(tick);
  tick = null;
  const setWord = () => {
    if (rec) { el.word.className = "word red"; el.word.textContent = `Rec ${mmss(Math.max(0, Date.now() / 1000 - rec.started))}`; el.word.hidden = false; }
    else if (s && !st.media.ok) { el.word.className = "word grey"; el.word.textContent = "Lost"; el.word.hidden = false; }
    else if (s) { el.word.className = "word amb"; el.word.textContent = "Live"; el.word.hidden = false; }
    else el.word.hidden = true;
  };
  setWord();
  if (rec) tick = setInterval(setWord, 500);
  if (sig === headSig) return;
  headSig = sig;
  const who = s ? (s.callers.length ? `Watching: ${s.callers.join(", ")}` : "Nobody watching") : "Off";
  el.ctr.textContent = s && s.talker ? `${who} · ${s.talker} talking` : who;
  el.ctr.title = s ? `Started by ${s.by} at ${day(s.started)}. Everyone watching is listed here and in the audit log.` : "";
}

// ---------------------------------------------------------------- controls
function btn(label, title, onClick, cls = "", off = false) {
  return h("button", { class: `hb ${cls}`, type: "button", title, disabled: off, on: { click: onClick } }, label);
}

function capture(kind, extra) {
  return act("/api/doctor/capture", { kind, ...extra });
}

function toggleSound() {
  if (sound) { stopSound(); ctlSig = ""; return render(root, ctx); }
  sound = listen({ onState: (x) => { if (x === "lost") toast("Room sound lost. Trying again."); } });
  if (!sound) toast("This browser can't play the room sound.");
  ctlSig = "";
  render(root, ctx);
}

function talkBtn() {
  const b = h("button", { class: "hb dr-talk", type: "button",
    title: "Hold to talk to the room through host-pi's speaker. One person at a time. While the speaker plays, the room mic is muted to you so you don't hear yourself." },
    h("span", null, "Hold to talk"), h("span", { class: "dr-lvl" }, h("span", { class: "dr-fill" })));
  const fill = b.querySelector(".dr-fill");
  const down = (e) => {
    e.preventDefault();
    if (talking) return;
    b.classList.add("on");
    talking = talk({ onLevel: (v) => { fill.style.width = `${Math.round(v * 100)}%`; },
      onError: (m) => { toast(m); up(); } });
  };
  const up = () => { b.classList.remove("on"); stopTalk(); fill.style.width = "0%"; };
  b.addEventListener("pointerdown", down);
  for (const ev of ["pointerup", "pointercancel", "pointerleave", "blur"]) b.addEventListener(ev, up);
  b.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) down(e); });
  b.addEventListener("keyup", up);
  return b;
}

function renderCtl() {
  const s = st.session, rec = s && s.recording;
  const sig = JSON.stringify([!!s, rec && [rec.item, rec.kind], st.can, st.media.ok, st.disk.full, !!sound, picked,
    s && s.room_voice, s && s.listen, st.media.listen_why, !!noteRec]);
  if (sig === ctlSig) return;
  ctlSig = sig;
  stopTalk();
  const rows = [];
  if (!s) {
    rows.push(h("div", { class: "dr-row" },
      can("session") ? btn("Start doctor mode", "Turns on host-pi's webcam and mic. The room hears a chime, and the touchscreen shows who is watching.",
        () => act("/api/doctor/session", { on: true }), "pri", !st.media.ok)
        : h("span", { class: "note" }, "Doctor mode is off. An operator or the person at host-pi can start it."),
      h("span", { class: "sp" }),
      picked ? btn("Close replay", "Put the replay away.", () => { picked = null; render(root, ctx); }) : null));
  } else {
    const off = !st.media.ok || !can("capture") || st.disk.full;
    const cap = [
      btn("Photo", "A 1280×720 photo from host-pi's webcam.", () => capture("photo"), "", off),
      rec && rec.kind === "video"
        ? btn("Stop video", "Stops the recording and saves it.", () => act("/api/doctor/stop_capture", {}), "warnbtn", !can("capture"))
        : btn("Record", `Video with sound until you press Stop (it stops itself after ${st.limits.max_clip_s / 60} min).`,
          () => capture("video", { hold: true }), "", off || !!rec),
      btn(`Video ${st.limits.short_s} s`, `A ${st.limits.short_s} s video with sound.`, () => capture("video"), "", off || !!rec),
      rec && rec.kind === "audio"
        ? btn("Stop sound", "Stops the sound recording and saves it.", () => act("/api/doctor/stop_capture", {}), "warnbtn", !can("capture"))
        : btn(`Sound ${st.limits.short_s} s`, `${st.limits.short_s} s of room sound only.`, () => capture("audio"), "", off || !!rec),
    ];
    rows.push(h("div", { class: "dr-row" }, cap, h("span", { class: "sp" }),
      picked ? btn("Back to live", "Show the live picture again.", () => { picked = null; render(root, ctx); }) : null));
    const call = [btn(sound ? "Room sound on" : "Hear the room", "Play host-pi's mic here, about half a second behind.", toggleSound, sound ? "pri" : "")];
    if (can("talk")) call.push(canTalk() ? talkBtn() : h("span", { class: "note" }, "Talking needs a browser with a microphone (https)."));
    rows.push(h("div", { class: "dr-row" }, call, h("span", { class: "sp" }),
      can("session") ? btn("End", "Turns the camera and mic off for everyone.", () => { stopSound(); act("/api/doctor/session", { on: false }); }) : null));
    if (can("switch")) {
      const rv = s.room_voice;
      rows.push(h("div", { class: "dr-row dr-sw" },
        btn(rv ? `Room voice control: on (${rv.by})` : "Room voice control: off",
          "On: FrED commands spoken at host-pi run under your name ('you via host-pi mic') with your role, until the session ends or 30 min pass. Off: the room can only look, capture and stop.",
          () => act("/api/doctor/switch", { name: "room_voice", on: !rv }), rv ? "warnbtn" : ""),
        st.media.listen_why
          ? btn("Hands-free: not installed", st.media.listen_why, null, "", true)
          : btn(s.listen ? "Hands-free: on" : "Hands-free: off",
            "On: host-pi listens for lines that start with the word 'doctor' (and for stop), with no button press. Turns itself off after 30 min.",
            () => act("/api/doctor/switch", { name: "listen", on: !s.listen }), s.listen ? "warnbtn" : "")));
    }
  }
  el.ctl.replaceChildren(...rows);
  // notes
  const item = picked && st.items.find((i) => i.id === picked);
  if (!can("note")) { el.noteRow.replaceChildren(); return; }
  el.noteIn.placeholder = item ? `Note on #${item.no}…` : "Note (goes on the newest capture)…";
  el.noteRow.replaceChildren(el.noteIn,
    btn("Add note", "Adds the typed note. With a capture picked it goes on that one; otherwise on the clip being recorded, or the newest capture of the last 10 min.", sendNote),
    ...(recSupported() ? [btn(noteRec ? "Stop" : "Voice note", `Record a note with this device's microphone (up to ${st.limits.note_max_s} s). The sound is kept; the words are filled in after.`,
      voiceNote, noteRec ? "warnbtn" : "")] : []));
}

async function sendNote() {
  const text = el.noteIn.value.trim();
  if (!text) return;
  const r = await act("/api/doctor/note", { text, item: picked || undefined });
  if (r && r.ok) { el.noteIn.value = ""; toast(`Note added to #${r.item.no}.`, true); }
}

async function voiceNote() {
  if (noteRec) { noteRec.stop(); return; }
  noteRec = startRecording({ maxMs: st.limits.note_max_s * 1000, silenceMs: 2500 });
  ctlSig = ""; renderCtl();
  let out = null;
  try { out = await noteRec.done; } catch (e) { toast(e.message || "No recording."); }
  noteRec = null;
  ctlSig = ""; renderCtl();
  if (!out) return;
  try {
    const r = await fetch(`/api/doctor/note_audio${picked ? `?item=${picked}` : ""}`, { method: "POST", cache: "no-store",
      headers: { "Content-Type": "audio/wav", "X-Fred": "1" }, body: out.wav });
    const j = await r.json();
    if (j.ok === false) toast(j.error || "The note was not kept.");
    else toast(`Voice note added to #${j.item.no}.`, true);
  } catch (e) { toast("Couldn't reach the hub."); }
  poll();
}

// ---------------------------------------------------------------- the list
function twoPress(key, label, title, go) {
  const armed = confirmDel === key;
  return btn(armed ? "Press again to delete" : label, title, () => {
    if (!armed) {
      confirmDel = key;
      clearTimeout(confirmTimer);
      confirmTimer = setTimeout(() => { confirmDel = null; listSig = ""; renderList(); }, 4000);
      listSig = ""; return renderList();
    }
    confirmDel = null;
    go();
  }, armed ? "sm warnbtn" : "sm");
}

function noteLine(item, n) {
  const words = n.text_state === "pending" ? h("span", { class: "m" }, "Writing down the words…")
    : n.text_state === "failed" && !n.text ? h("span", { class: "m" }, "Words not recognised: play the sound.")
    : n.text;
  const seek = n.offset_s != null && item.kind !== "photo";
  return h("div", { class: "dr-n" },
    seek ? h("button", { class: "dr-at", type: "button", title: "Said at this point of the clip. Press to jump there.",
      on: { click: (e) => { e.stopPropagation(); jump(item.id, n.offset_s); } } }, mmss(n.offset_s)) : null,
    h("span", { class: "dr-nt" }, words),
    h("span", { class: "dr-nw" }, `${n.who} · ${day(n.ts)}`),
    n.has_audio ? h("audio", { class: "dr-na", src: fileUrl(n.id), controls: true, preload: "none", title: "The note as it was said" }) : null,
    can("delete") ? twoPress(`note:${n.id}`, "Delete", "Delete this note (two presses).", () => act("/api/doctor/delete", { note: n.id })) : null);
}

function jump(id, at) {
  picked = id;
  render(root, ctx);
  const v = el.stage.querySelector("video, audio");
  if (!v) return;
  const go = () => { v.currentTime = Math.max(0, at - 1); v.play().catch(() => {}); };
  if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
}

function telemetryTitle(it) {
  const t = it.telemetry && it.telemetry.pis;
  if (!t) return "No FrED readings were kept with this capture.";
  const parts = Object.entries(t).map(([pi, v]) => `${pi}: ${v.temp_c != null ? `${v.temp_c.toFixed(1)} °C` : v.app_running ? "app running" : v.status || "no reading"}`);
  return `FrED readings when this was taken (${it.telemetry.source}): ${parts.join("; ")}`;
}

function itemCard(it) {
  const here = picked === it.id;
  const meta = [day(it.ts), it.who, HOW[it.how] || it.how];
  if (it.duration_s) meta.push(mmss(it.duration_s));
  if (it.kind === "video" && !it.has_sound) meta.push("no sound");
  if (it.bytes) meta.push(bytes(it.bytes));
  const tag = can("edit")
    ? h("select", { class: "dr-sel", title: "Which machine this is about", "aria-label": "Machine tag",
      on: { click: (e) => e.stopPropagation(), change: (e) => act("/api/doctor/edit", { item: it.id, machine: e.target.value }) } },
      st.machines.map((m) => h("option", { value: m, selected: m === it.machine }, m)))
    : h("span", { class: "dr-chip" }, it.machine);
  const state = it.state === "recording" ? h("span", { class: "word red" }, "Rec")
    : it.state === "failed" ? h("span", { class: "word grey" }, "Failed")
    : !it.file_ok && it.kind !== "note" ? h("span", { class: "word grey" }, "Missing") : null;
  const ext = { photo: "jpg", video: "mp4", audio: "wav" }[it.kind];
  return h("div", { class: "dr-item" + (here ? " here" : "") },
    h("button", { class: "dr-pick", type: "button", title: telemetryTitle(it), "aria-pressed": here ? "true" : "false",
      on: { click: () => { picked = here ? null : it.id; render(root, ctx); } } },
      it.kind === "photo" && it.file_ok ? h("img", { class: "dr-thumb", src: fileUrl(it.id), alt: "", loading: "lazy" })
        : h("span", { class: "dr-thumb dr-k" }, KIND[it.kind]),
      h("span", { class: "dr-what" }, h("b", null, `#${it.no} ${KIND[it.kind]}`), state, h("span", { class: "dr-meta" }, meta.join(" · ")))),
    h("div", { class: "dr-side" }, tag,
      it.file_ok && ext ? h("a", { class: "hb sm", href: `${fileUrl(it.id)}&download=doctor-${it.no}.${ext}`, title: "Save the file to this device" }, "Save") : null,
      can("delete") && it.state !== "recording" ? twoPress(`item:${it.id}`, "Delete", "Delete this capture and its notes (two presses). The file stays in host-pi's trash for 7 days.",
        () => { if (picked === it.id) picked = null; act("/api/doctor/delete", { item: it.id }); }) : null),
    it.notes.length ? h("div", { class: "dr-notes" }, it.notes.map((n) => noteLine(it, n))) : null);
}

function renderList() {
  const sig = JSON.stringify([st.items, picked, confirmDel, st.can, st.disk]);
  if (sig === listSig) return;
  listSig = sig;
  el.listCtr.textContent = st.items.length ? `${st.items.length} shown` : "";
  if (!st.items.length) {
    el.list._keyed = null;
    el.list.replaceChildren(h("div", { class: "empty" }, "Nothing captured yet. At host-pi, press Talk and say “image this”, “video this”, “start video … stop video”, “audio this”, or “note: …”."));
  } else {
    if (!el.list._keyed) el.list.replaceChildren();          // the "nothing yet" line is not one of the keyed rows
    ctx.keyed(el.list, st.items.map((it) => ({ key: it.id,
      sig: JSON.stringify([it, picked === it.id, confirmDel && confirmDel.endsWith(it.id) || it.notes.some((n) => confirmDel === `note:${n.id}`) ? confirmDel : 0, st.can]),
      build: () => itemCard(it) })));
  }
  const d = st.disk;
  el.disk.className = "stamp" + (d.full ? " r" : d.warn ? " a" : "");
  el.disk.textContent = `${d.full ? "Storage full: delete captures to record more. " : d.warn ? "Storage 80 % full. " : ""}${bytes(d.used)} of ${(d.cap / 1e9).toFixed(0)} GB used on host-pi. Nothing is deleted automatically.`;
  el.disk.title = "From fred-doctor on host-pi (all capture files and the 7-day trash).";
}

// ---------------------------------------------------------------- poll + render
async function poll() {
  clearTimeout(timer);
  timer = null;
  if (busy) return;
  if (!root || root.hidden || document.hidden) { stopLive(); stageSig = ""; return; }
  busy = true;
  try {
    st = await getJSON("/api/doctor/state", 5000);
    err = null;
  } catch (e) { err = e.message; }
  busy = false;
  paint();
  timer = setTimeout(poll, POLL_MS);
}

function paint() {
  if (!root || !el) return;
  if (!st) {
    el.stage.replaceChildren(h("div", { class: "dr-blank" }, err ? `Couldn't load doctor mode: ${err}` : "Loading…"));
    return;
  }
  if (!st.session) { stopSound(); stopTalk(); }
  renderStage(); renderHead(); renderCtl(); renderList();
}

export function render(r, c) {
  ctx = c;
  if (root !== r || !el || !r.firstChild) { root = r; build(); }
  paint();
  if (!timer && !busy) poll();
}

// Leaving the tab: stop pulling frames and sound at once (the caller then drops off the "watching" list).
window.addEventListener("hashchange", () => setTimeout(() => {
  if (root && root.hidden) { stopLive(); stopSound(); stopTalk(); stageSig = ""; clearTimeout(timer); timer = null; }
}, 0));
