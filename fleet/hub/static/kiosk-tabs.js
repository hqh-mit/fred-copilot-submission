// The touchscreen's tab drop-down: the website's own tabs, drawn between the header and the bottom bar, so
// STOP ALL stays on screen. Doctor keeps its own header button (kiosk-doctor.js). This screen's role may look
// and stop only: the hub refuses the rest, and the tabs grey their own buttons.
// host-pi's screen reports a finger as a mouse (labwc mouseEmulation), so dragging has to scroll by hand.
import { h, keyed, act, held } from "./util.js";
import * as fleet from "./fleet-tab.js";
import * as fred from "./fred-tab.js";
import * as tier3 from "./tier3-tab.js";
import * as learnings from "./learnings-tab.js";
import * as control from "./control-tab.js";
import * as storage from "./storage-tab.js";
import * as team from "./team-tab.js";
import * as tests from "./tests-tab.js";

const TABS = [
  { id: "", label: "Machines" }, { id: "fleet", label: "Fleet", mod: fleet }, { id: "fred", label: "FrED", mod: fred },
  { id: "tier3", label: "Advisor", mod: tier3 }, { id: "learnings", label: "Learnings", mod: learnings },
  { id: "control", label: "Control", mod: control }, { id: "storage", label: "Storage", mod: storage },
  { id: "team", label: "Team", mod: team }, { id: "tests", label: "Tests", mod: tests },
];
const DRAG_PX = 12;

let state = null, current = "", busy = null, refresh = () => {}, onLeave = () => {};

const label = h("span", null, "Machines");
const menu = h("div", { class: "ktabs-menu pnl", role: "menu", hidden: true },
  ...TABS.map((t) => h("button", { class: "hb", type: "button", role: "menuitem", "data-tab": t.id,
    on: { click: () => pick(t.id) } }, t.label)));
const dropBtn = h("button", { class: "hb ktabs-btn", type: "button", "aria-haspopup": "menu", "aria-expanded": "false",
  title: "Choose what this screen shows", on: { click: () => openMenu(menu.hidden) } },
  label, h("span", { "aria-hidden": "true" }, "▾"));
const sections = Object.fromEntries(TABS.filter((t) => t.mod).map((t) => [t.id,
  h("section", { id: "tab-" + t.id, "aria-label": t.label, hidden: true })]));
const page = h("main", { class: "ktabpage", hidden: true }, ...Object.values(sections));
const scrollBtn = (dir, mark, word) => h("button", { class: "hb kscroll", type: "button", hidden: true, "aria-label": `Scroll ${word}`,
  on: { click: () => page.scrollBy({ top: dir * page.clientHeight * 0.8 }) } }, mark);
const up = scrollBtn(-1, "▲", "up"), down = scrollBtn(1, "▼", "down");

function openMenu(open) {
  menu.hidden = !open;
  dropBtn.setAttribute("aria-expanded", open ? "true" : "false");
  for (const b of menu.children) b.classList.toggle("on", b.dataset.tab === current);
}

function pick(id) {
  openMenu(false);
  onLeave();
  if (id) location.hash = id;
  else if (location.hash) { history.replaceState(null, "", location.pathname); show(); }
}

// Talk's "show <tab>" and "go home" ("" is Machines).
export function go(id) { pick(id); }

function draw() {
  const t = TABS.find((x) => x.id === current);
  if (!t.mod || !state) return;
  try {
    t.mod.render(sections[t.id], { state, me: state.me, keyed, act, refresh,
      can: (name) => !!(state.actions[name] && state.actions[name].allowed) });
  } catch (e) { console.error("tab", t.id, e); }
}

function show() {
  const want = (location.hash || "").replace("#", "").split("/")[0];
  const next = TABS.some((t) => t.id === want) ? want : "";
  if (next !== current) page.scrollTop = 0;
  current = next;
  label.textContent = TABS.find((t) => t.id === current).label;
  document.getElementById("page").classList.toggle("tabbed", !!current);
  page.hidden = !current;
  up.hidden = down.hidden = !current;
  for (const [id, el] of Object.entries(sections)) el.hidden = id !== current;
  draw();
}

// Called on every poll. A machine that starts brings its tile (and Stop) back.
export function update(next, machinesBusy) {
  state = next;
  if (machinesBusy && busy === false && current) pick("");   // not on the first poll
  if (next) busy = machinesBusy;
  draw();
}

function dragToScroll() {
  let from = null, moved = false;
  const scroller = (el) => {
    for (; el && el !== page; el = el.parentElement) {
      if (el.scrollHeight > el.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(el).overflowY)) return el;
    }
    return page;
  };
  page.addEventListener("pointerdown", (e) => {
    moved = false;
    from = e.target.closest("input,select,textarea") ? null : { y: e.clientY, box: scroller(e.target) };
  });
  window.addEventListener("pointermove", (e) => {
    if (!from || !(e.buttons & 1)) return;
    if (!moved && Math.abs(e.clientY - from.y) < DRAG_PX) return;
    moved = true;
    from.box.scrollTop -= e.clientY - from.y;
    from.y = e.clientY;
  });
  window.addEventListener("pointerup", () => { from = null; });
  page.addEventListener("click", (e) => { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
}

// head, grid, bar: the touchscreen's three parts; onLeave: close the machine sheet;
// extra: one more menu button that is not a tab.
export function mount(o) {
  refresh = o.refresh;
  onLeave = o.onLeave;
  o.head.firstElementChild.after(dropBtn);
  o.grid.before(page);
  o.bar.firstElementChild.after(up, down);
  if (o.extra) menu.append(o.extra);
  document.getElementById("page").append(menu);
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target) && !dropBtn.contains(e.target)) openMenu(false); });
  window.addEventListener("hashchange", () => { if (!held() || location.hash) show(); });
  dragToScroll();
  show();
}
