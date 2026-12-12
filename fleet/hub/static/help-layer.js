// The help layer: one "?" button in the header switches a dim layer on over the whole page. Each part that has help
// gets a numbered outline; tap it and a card says what it means (the same words as the little "?" circles) and has a
// box to type or dictate a note about it. "Add note" is the same box with nothing pointed at, for runtime notes.
// Nothing under the layer is touched (it only draws), STOP buttons stay live through holes in it, and pressing the "?"
// again, Esc, or saying "close" takes it away. Notes: fleet/hub/ui_notes.py.
import { h, post, toast, ago, machineState, partsOn } from "./util.js";
import { HELP, helpBody, onCloseHelp } from "./help-tip.js";
import { dictateButton } from "./dictate.js";

const KIOSK = document.documentElement.classList.contains("kiosk");
const PAGE = KIOSK ? "kiosk" : "laptop";
const TICK_MS = 600;
const NOTE_MAX = 600;
const STOPS = "button.stop";

// Parts with no "?" of their own: [selector, HELP key].
const EXTRA = [
  [".brand", "header_overview"], ["#head .emb", "kiosk_overview"], [".ledbar.sline", "ai_line"], ["#tabs", "tabs_nav"],
  ["#partybtn, .kparty", "party_mode"], ["#stopall", "stop_all"], ["#bar .stop", "stop_all"],
  ["#tab-fleet article.pnl-click", "fleet_card"], [".ktile", "kiosk_tile"], ["#bar", "kiosk_bar"],
  [".ktabs-btn", "kiosk_menu"],
];

let source = () => null;                  // () => the page's last /api/state
let on = false, spots = [], picked = null, general = false, listOpen = false, listAll = false, notes = null;
let layer = null, dim = null, marks = null, card = null, pill = null, countEl = null, toggleBtn = null, timer = null;
let dictation = null, voiceUsed = false;

export function setHelpSource(fn) { source = fn; }
export function helpToggle(existing) {
  toggleBtn = existing || h("button", { class: "helpbtn", type: "button" }, "?");
  toggleBtn.classList.add("helpbtn");
  toggleBtn.addEventListener("click", () => (on ? off() : start()));
  draw();
  return toggleBtn;
}
export const helpIsOn = () => on;

function draw() {
  if (!toggleBtn) return;
  toggleBtn.setAttribute("aria-pressed", String(on));
  toggleBtn.setAttribute("aria-label", on ? "Help layer on: press to turn off" : "Help layer: what each part means, and notes");
  toggleBtn.title = on ? "Help layer is on. Press again to turn it off."
    : "Help layer: shows what each part of the screen means and lets you leave a note about it.";
  toggleBtn.classList.toggle("on", on);
}

// ------------------------------------------------------------------ what is on screen
const keyOf = (entry) => Object.keys(HELP).find((k) => HELP[k] === entry) || entry.title || "";

function targetOf(btn) {
  const key = btn.dataset.help;
  if (key === "stop_all") return document.getElementById("stopall");
  if (key === "party_mode") return document.querySelector("#partybtn, .kparty");
  const head = btn.closest(".ph");
  if (head && head.parentElement) return head.parentElement;
  return btn.closest(".fleet-led-grp, .fp-led-box, .fp-mode, .fp-picker-wrap, #voice") || btn.parentElement;
}

function shown(el) {
  if (!el || !el.isConnected || layer.contains(el) || el.closest("[hidden]")) return null;
  const r = el.getBoundingClientRect();
  const vw = window.innerWidth, vh = window.innerHeight;
  const box = { x: Math.max(r.left, 0), y: Math.max(r.top, 0), r: Math.min(r.right, vw), b: Math.min(r.bottom, vh) };
  box.w = box.r - box.x; box.h = box.b - box.y;
  return el.getClientRects().length && box.w >= 18 && box.h >= 14 ? box : null;
}

function gather() {
  const seen = new Map();
  const add = (el, entry) => {
    if (!el || !entry || seen.has(el)) return;
    const box = shown(el);
    if (box) seen.set(el, { el, entry, key: keyOf(entry), box, keep: el.matches(STOPS), area: box.w * box.h });
  };
  for (const btn of document.querySelectorAll(".htip-btn")) add(targetOf(btn), btn._helpEntry || HELP[btn.dataset.help]);
  for (const [sel, key] of EXTRA) for (const el of document.querySelectorAll(sel)) add(el, HELP[key]);
  const list = [...seen.values()];
  list.sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x).forEach((s, i) => { s.no = i + 1; });
  return list;
}

// ------------------------------------------------------------------ the layer
function start() {
  if (on) return;
  on = true;
  closeHelpBubbles();
  document.body.classList.add("help-on");
  dim = h("div", { class: "hl-dim", on: { click: onDim, wheel: onWheel } });
  marks = h("div", { class: "hl-marks" });
  countEl = h("span", { class: "hl-count" });
  pill = h("div", { class: "hl-pill", role: "toolbar", "aria-label": "Help layer" },
    h("button", { class: "hb pri", type: "button", title: "Write or say a note about what is happening now, with nothing pointed at.",
      on: { click: () => openCard(null) } }, "Add note"),
    h("button", { class: "hb", type: "button", title: "Read what the team has noted.",
      on: { click: toggleList } }, "Notes ", countEl));
  layer = h("div", { class: "hl", "data-page": PAGE }, dim, marks, pill);
  document.body.append(layer);
  draw();
  refresh();
  timer = setInterval(refresh, TICK_MS);
  window.addEventListener("resize", refresh);
  window.addEventListener("scroll", refresh, true);
  document.addEventListener("keydown", onKey, true);
  loadNotes();
}

function off() {
  if (!on) return;
  on = false; picked = null; general = false; listOpen = false;
  clearInterval(timer); timer = null;
  window.removeEventListener("resize", refresh);
  window.removeEventListener("scroll", refresh, true);
  document.removeEventListener("keydown", onKey, true);
  if (dictation) dictation.cancel();
  dictation = null;
  layer.remove();
  layer = dim = marks = card = pill = null;
  document.body.classList.remove("help-on");
  draw();
}

onCloseHelp(() => { if (!on) return false; off(); return true; });
function closeHelpBubbles() { const x = document.querySelector(".htip-pop .htip-close"); if (x) x.click(); }

function onKey(e) {
  if (e.key !== "Escape") return;
  e.stopPropagation();
  if (card || listOpen) closeCard(); else off();
}

function onWheel(e) { window.scrollBy(0, e.deltaY); }

// A tap on the dim picks the smallest outlined part under it; a tap on nothing closes the card.
function onDim(e) {
  const hit = spots.filter((s) => e.clientX >= s.box.x && e.clientX <= s.box.r && e.clientY >= s.box.y && e.clientY <= s.box.b)
    .sort((a, b) => a.area - b.area)[0];
  if (hit) openCard(hit); else closeCard();
}

function refresh() {
  if (!on) return;
  spots = gather();
  if (picked && !spots.some((s) => s.el === picked.el)) { picked = null; if (!general) closeCard(); }
  else if (picked) picked = spots.find((s) => s.el === picked.el);
  paintMarks();
  paintHoles();
  place();
}

function paintMarks() {
  const keep = new Map([...marks.children].map((m) => [m._el, m]));
  for (const s of spots) {
    let m = keep.get(s.el);
    if (!m) {
      m = h("button", { class: "hl-spot", type: "button", tabindex: "0", on: { click: () => openCard(m._spot) } },
        h("i", { class: "hl-no" }));
      m._el = s.el;
      marks.append(m);
    } else keep.delete(s.el);
    m._spot = s;
    m.firstChild.textContent = String(s.no);
    m.classList.toggle("sel", Boolean(picked && picked.el === s.el));
    m.classList.toggle("live", s.keep);
    m.setAttribute("aria-label", `${s.no}. ${s.entry.title}`);
    Object.assign(m.style, { left: `${s.box.x}px`, top: `${s.box.y}px`, width: `${s.box.w}px`, height: `${s.box.h}px` });
  }
  for (const m of keep.values()) m.remove();
  // small parts above big ones
  [...marks.children].sort((a, b) => b._spot.area - a._spot.area).forEach((m, i) => { m.style.zIndex = String(i + 1); });
}

// Holes in the dim: the STOP buttons and the "?" itself stay pressable and bright.
function paintHoles() {
  const vw = window.innerWidth, vh = window.innerHeight;
  const found = new Map();       // one hole per place: two holes on top of each other would fill in again
  const put = (b) => { if (b) found.set([b.x, b.y, b.r, b.b].map(Math.round).join(","), b); };
  for (const el of document.querySelectorAll(STOPS)) put(shown(el));
  if (toggleBtn) put(shown(toggleBtn));
  const holes = [...found.values()];
  const pts = [`0px 0px`, `${vw}px 0px`, `${vw}px ${vh}px`, `0px ${vh}px`, `0px 0px`];
  for (const b of holes) {
    const x = Math.max(0, b.x - 3), y = Math.max(0, b.y - 3), r = Math.min(vw, b.r + 3), d = Math.min(vh, b.b + 3);
    pts.push(`${x}px ${y}px`, `${r}px ${y}px`, `${r}px ${d}px`, `${x}px ${d}px`, `${x}px ${y}px`, `0px 0px`);
  }
  dim.style.clipPath = `polygon(evenodd, ${pts.join(", ")})`;
}

// ------------------------------------------------------------------ the card
function openCard(spot) {
  listOpen = false;
  general = !spot;
  picked = spot;
  buildCard(spot);
  refresh();
}

function closeCard() {
  picked = null; general = false; listOpen = false;
  if (dictation) dictation.cancel();
  dictation = null;
  if (card) { card.remove(); card = null; }
  if (on) refresh();
}

function where(spot) {
  const hash = (location.hash || "").replace("#", "");
  const tab = hash || (KIOSK ? "home" : "fleet");
  return { tab, label: spot ? spot.entry.title : "General note" };
}

function buildCard(spot) {
  if (card) card.remove();
  if (dictation) dictation.cancel();
  voiceUsed = false;
  const entry = spot && spot.entry;
  const ta = h("textarea", { class: "hl-ta", rows: KIOSK ? "2" : "3", maxlength: String(NOTE_MAX), "aria-label": "Note",
    placeholder: spot ? "Something wrong, unclear or missing here? Type it, or press Dictate." : "What is happening, or what did you notice?" });
  ta.addEventListener("input", (e) => { if (e.inputType === undefined) voiceUsed = true; });
  dictation = dictateButton(ta);
  const msg = h("div", { class: "hl-msg", role: "status", "aria-live": "polite" });
  const save = h("button", { class: "hb pri", type: "button", on: { click: async () => {
    const text = ta.value.trim();
    if (!text) { msg.textContent = "Write or say something first."; return; }
    save.disabled = true;
    const w = where(spot);
    const r = await post("/api/notes/add", { page: PAGE, tab: w.tab, key: spot ? spot.key : "general", label: w.label,
      text, how: voiceUsed ? "voice" : "typed", context: fleetContext() });
    save.disabled = false;
    if (!r || r.ok === false) { msg.textContent = (r && r.error) || "Not saved."; return; }
    ta.value = ""; voiceUsed = false;
    msg.textContent = "Saved. The team can read it under Notes.";
    loadNotes();
  } } }, "Save note");
  const text = entry ? h("div", { class: "hl-text" }, ...helpBody(entry))
    : h("div", { class: "hl-text" }, h("p", null, "A note about what is happening now, for example while a machine runs. The hub keeps who wrote it, when, and what each machine was doing."));
  card = h("div", { class: "hl-card", role: "dialog", "aria-label": entry ? entry.title : "Add a note" },
    h("div", { class: "hl-head" },
      h("div", { class: "hl-title" }, spot ? h("span", { class: "hl-no sm" }, String(spot.no)) : null,
        h("b", null, entry ? entry.title : "Add a note"), entry && entry.tag ? h("small", null, entry.tag) : null),
      h("button", { class: "htip-close", type: "button", "aria-label": "Close", on: { click: closeCard } }, "×")),
    text,
    h("div", { class: "hl-note" },
      h("label", null, spot ? `A note about “${entry.title}”` : "A note for the team"),
      ta,
      h("div", { class: "hl-row" }, dictation.el, save, h("span", { class: "hl-hint" }, "Names, addresses and keys are refused.")),
      msg));
  layer.append(card);
  ta.focus({ preventScroll: true });
}

// the toolbar rides the bottom of the screen, clear of the Stop buttons
function placePill() {
  const vh = window.innerHeight;
  const pill = document.querySelector(".hl-pill");
  if (pill) {
    const strip = KIOSK ? document.querySelector("#bar .kbar-l") : document.getElementById("voice");
    const s = strip && shown(strip);
    if (KIOSK && s) Object.assign(pill.style, { left: `${s.x}px`, top: `${s.y}px`, width: `${s.w}px`, height: `${s.h}px`, bottom: "auto", transform: "none" });
    else if (s) pill.style.bottom = `${vh - s.y + 10}px`;
  }
}

// Beside the part on a laptop; a sheet on the other half of the screen on the touchscreen.
function place() {
  placePill();
  const panel = card || (listOpen ? document.querySelector(".hl-list") : null);
  if (!panel) return;
  const vw = window.innerWidth, vh = window.innerHeight, pad = 8;
  const pr = panel.getBoundingClientRect();
  let left, top;
  if (KIOSK || vw < 700) {
    left = pad;
    const spot = picked && picked.box;
    const upper = spot ? spot.y + spot.h / 2 < vh / 2 : false;
    // the sheet must stay clear of the Add note / Notes buttons that sit over the bottom bar
    const strip = KIOSK ? document.querySelector("#bar .kbar-l") : null;
    const floor = strip && shown(strip) ? shown(strip).y - pad : vh - pad;
    panel.style.width = `${vw - 2 * pad}px`;
    panel.style.maxHeight = `${Math.round(Math.min(vh * 0.62, floor - pad))}px`;
    top = upper ? floor - panel.getBoundingClientRect().height : pad;
    if (!spot || listOpen) top = pad;
  } else {
    const b = picked ? picked.box : null;
    const w = pr.width || 400, hgt = pr.height || 300;
    if (!b || listOpen) { left = vw - w - pad; top = 64; }
    else if (b.r + 12 + w <= vw - pad) { left = b.r + 12; top = b.y; }
    else if (b.x - 12 - w >= pad) { left = b.x - 12 - w; top = b.y; }
    else { left = Math.min(vw - w - pad, Math.max(pad, b.x)); top = b.b + 10 + hgt <= vh - pad ? b.b + 10 : Math.max(pad, b.y - hgt - 10); }
    top = Math.max(pad, Math.min(vh - pad - hgt, top));
  }
  Object.assign(panel.style, { left: `${Math.round(left)}px`, top: `${Math.round(top)}px` });
}

// ------------------------------------------------------------------ what each machine is doing, for the note
function fleetContext() {
  const s = source();
  const parts = [];
  for (const [pi, p] of Object.entries((s && s.pis) || {})) {
    if (!p.machine) continue;
    const word = machineState(p).word || "Idle";
    const on = partsOn(p);
    parts.push(`${pi.replace(/-pi$/, "")} ${word}${on.length ? ` (${on.join(", ")})` : ""}`);
  }
  const ai = document.querySelector(".ledbar.sline .sline-t");
  return [parts.join("; "), ai ? ai.textContent.trim() : ""].filter(Boolean).join(" · ");
}

// ------------------------------------------------------------------ the notes list
async function loadNotes() {
  const r = await post("/api/notes/list", { status: listAll ? "all" : "open" });
  if (!on) return;
  notes = r && r.ok ? r : null;
  if (countEl) countEl.textContent = notes ? `(${notes.open})` : "";
  if (listOpen) paintList();
}

function toggleList() {
  if (listOpen) { closeCard(); return; }
  closeCard();
  listOpen = true;
  paintList();
  loadNotes();
}

function paintList() {
  const old = document.querySelector(".hl-list");
  const role = ((source() || {}).me || {}).role;
  const canClose = role === "admin" || role === "operator";
  const rows = !notes ? [h("p", { class: "hl-empty" }, "The hub did not answer.")]
    : !notes.notes.length ? [h("p", { class: "hl-empty" }, listAll ? "No notes yet." : "No open notes.")]
    : notes.notes.map((n) => h("li", { class: "hl-n" + (n.done ? " done" : "") },
      h("div", { class: "hl-n-top" },
        h("b", null, `#${n.n} ${n.label || "General note"}`),
        h("small", null, ` ${n.user} · ${ago(Date.now() / 1000 - n.ts)} · ${n.page}/${n.tab || "-"}${n.how === "voice" ? " · voice" : ""}`)),
      h("div", { class: "hl-n-text" }, n.text),
      n.context ? h("small", { class: "hl-n-ctx", title: "What the machines were doing when it was written" }, n.context) : null,
      canClose ? h("button", { class: "hb sm", type: "button", on: { click: async () => {
        const r = await post("/api/notes/done", { n: n.n, done: !n.done });
        if (!r || r.ok === false) toast((r && r.error) || "Not changed."); else loadNotes();
      } } }, n.done ? "Reopen" : "Done") : null));
  const list = h("div", { class: "hl-card hl-list", role: "dialog", "aria-label": "Notes" },
    h("div", { class: "hl-head" }, h("div", { class: "hl-title" }, h("b", null, "Notes"), h("small", null, "from everyone")),
      h("button", { class: "hb sm", type: "button", "aria-pressed": String(listAll), on: { click: () => { listAll = !listAll; loadNotes(); } } },
        listAll ? "Showing all" : "Open only"),
      h("button", { class: "htip-close", type: "button", "aria-label": "Close", on: { click: closeCard } }, "×")),
    h("ul", { class: "hl-ns" }, ...rows));
  if (old) old.replaceWith(list); else layer.append(list);
  place();
}
