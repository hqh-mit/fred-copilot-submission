// Learnings tab: what the team learned, one finding per question, with its number, where it was measured, its earlier
// versions and its evidence. Six columns, number first: docs/design-memos/learning-log/SYNTHESIS.md section 10 and the
// approved mockup.html (v2). Data: GET /api/learnings (fleet/hub/learnings.py; contract docs/learnings/FORMAT.md on
// branch hung/learnings), fetched at most once a minute and again right after a mark or a note.
// app.js calls render() after every 2 s poll. Each part of the tab is rebuilt only when its signature changes, so the
// search box and the note box keep focus. The address #learnings/L-001 opens a finding (set with history.replaceState).
import { h, svg, getJSON, post, toast, ago, day } from "./util.js";
import { helpBtn } from "./help-tip.js";

const EVERY_MS = 60000;       // the copy from jarvis changes at most every 15 min; marks reload right after a press
const RETRY_MS = 10000;       // after a failed first load
const NOTE_MAX = 280;         // fleet/hub/learnings.py NOTE_MAX
const NOTES_SHOWN = 6;
const GROUPS = [["models", "Models"], ["cluster", "Pi cluster"], ["proc", "Processors, heat"],
  ["fred", "FrED and safety"], ["voice", "Voice and UI"], ["pis", "Pis and method"]];
const GROUP_NAME = Object.fromEntries(GROUPS);
const TAGS = ["processors", "function calling", "headless", "voice", "ui"];
const WORDS = ["Decided", "Trap", "Dead end", "Open", "Works", "Fails"];     // FORMAT.md: the fixed words
const KIND_WORD = { decision: "Decided", gotcha: "Trap", "dead end": "Dead end", "open question": "Open" };
const FILTERS = [
  ["all", "All", "Every finding"],
  ["report", "Report", "Report picks for the 9 Dec report: suggested by the model that wrote them, or added by Hung"],
  ["changed", "Changed this week", "Added or corrected in the last 7 days"],
  ["open", "Open", "Open questions still to test"],
  ["flagged", "Flagged", "Flagged by Hung as wrong or needing a fix"],
];
const WHERE_TIP = { Pi: "Measured on our Pis", jarvis: "Measured on jarvis", "real FrED": "Seen on a real FrED",
  Simulated: "From the simulator, not a real FrED", Calculated: "Calculated or estimated, not measured",
  web: "Published results, not ours", Decided: "A decision, not a measurement" };
const EVIDENCE = {
  copy: ["Hub copy", "Opens the copy kept on the hub, in a new tab"],
  repo: ["Repo", "Opens it in the repo on GitHub, in a new tab"],
  jarvis: ["jarvis only", "Only on jarvis (too big, private or not committed): the path, as text"],
  thread: ["Thread only", "Only in a chat thread: its title and time"],
};
const NARROW = window.matchMedia("(max-width: 899px)");

// ------------------------------------------------------------------ state
let data = null;        // last good /api/learnings answer
let goodAt = 0;         // Date.now() of that answer
let triedAt = 0;        // Date.now() of the last try, good or not
let loadErr = null;     // why the last try failed
let loading = false;
let again = false;      // a forced load was asked for while one was running
let ver = 0;            // bumps when the findings or the marks change: part of every signature
let last = null;        // { root, ctx } of the last render
let els = null;         // the tab's fixed boxes, built once
const sigs = {};        // box name -> the signature it was last built with
const S = { filter: "all", tag: null, q: "", more: {}, group: "models", gaps: false, note: false,
            noteGroup: "models", busy: "" };   // busy = "L-001:keep" while a mark is being saved
let tabLogged = false;  // the view log has this showing of the tab
let openSeen = null;    // the finding the view log saw open last
let scrollTo = "";      // "click" or "hash": bring the opened finding into view after the next paint
let week = "";          // "YYYY-MM-DD HH:MM" seven days ago, for "Changed this week"
let lastHash = location.hash;   // the address the tab last saw: tells a re-entered address from a tab switch

function load(force) {
  if (loading) { again = again || !!force; return; }
  if (!force && Date.now() - triedAt < (data || !loadErr ? EVERY_MS : RETRY_MS)) return;
  loading = true;
  getJSON("/api/learnings")
    .then((d) => { data = d; goodAt = Date.now(); loadErr = null; ver++; })
    .catch((e) => { loadErr = e.message || String(e); })
    .finally(() => {
      triedAt = Date.now();
      loading = false;
      if (again) { again = false; load(true); }
      redraw();
    });
}

function redraw() { if (last && !last.root.hidden) render(last.root, last.ctx); }

// ------------------------------------------------------------------ what a finding is
const findings = () => (data && Array.isArray(data.findings) ? data.findings : []);
const byId = (id) => findings().find((f) => f.id === id) || null;
const markOf = (id) => (data && data.marks && data.marks[id]) || {};
const isPick = (f) => { const p = markOf(f.id).pick; return p == null ? !!f.report : !!p; };   // Hung's pin wins
const isKept = (f) => !!markOf(f.id).keep && !markOf(f.id).changed;
const isFlag = (f) => !!markOf(f.id).flag;
const isOpenQ = (f) => f.status === "open";
const valueOf = (f) => f.value || KIND_WORD[f.kind] || "";
const isWord = (f) => WORDS.includes(valueOf(f));
const dateOf = (f) => String(f.date || "");
const newest = (a, b) => (dateOf(a) === dateOf(b) ? (a.id < b.id ? 1 : -1) : dateOf(a) < dateOf(b) ? 1 : -1);
const changedThisWeek = (f) => dateOf(f) >= week;
const idFromHash = () => { const m = /^#learnings\/(L-\d{3,})$/.exec(location.hash); return m ? m[1] : null; };
const setHash = (hash) => { history.replaceState(null, "", hash); lastHash = location.hash; };
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const num = (v) => (Number.isInteger(v) ? String(v) : String(Math.round(v * 1000) / 1000));

function weekAgo() {
  const d = new Date(Date.now() - 7 * 86400e3), p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function when(v) {   // epoch seconds or an ISO time (local) -> "Dec 4 09:00", or just "09:00" today
  if (v == null || v === "") return "";
  const ts = typeof v === "number" ? v : Date.parse(v) / 1000;
  return Number.isFinite(ts) ? day(ts) : String(v);
}

// [lamp class, hover text, short words for the open finding]
function lamp(f) {
  const m = markOf(f.id);
  if (m.flag) return ["flag", "Flagged: wrong or needs a fix, so it leaves the first six of its column", "flagged"];
  if (m.keep && m.changed) return ["pick", "Kept, but changed since: open it and press Keep again", "kept, but changed since"];
  if (m.keep) return ["kept", `Kept${m.by ? ` by ${m.by}` : ""}: checked`, `kept${m.by ? ` by ${m.by}` : ""}`];
  if (isPick(f)) return ["pick", "Report pick waiting for Keep", "report pick waiting for Keep"];
  return ["model", "Written by a model, not checked (Keep is asked only for report picks)", "written by a model, not checked"];
}

function matches(f) {
  if (S.filter === "report" && !isPick(f)) return false;
  if (S.filter === "changed" && !changedThisWeek(f)) return false;
  if (S.filter === "open" && !isOpenQ(f)) return false;
  if (S.filter === "flagged" && !isFlag(f)) return false;
  if (S.tag && !(f.tags || []).includes(S.tag)) return false;
  const words = S.q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = [f.id, f.title, f.claim, f.value, f.method, f.kind, f.note, f.state, (f.tags || []).join(" ")]
    .join(" ").toLowerCase();
  return words.every((w) => hay.includes(w));
}

// The six cards of a column: up to 3 report picks (newest first), then the newest open question, then the newest
// changes. A flagged finding leaves the six (it shows under the Flagged filter and in "N more").
function pickSix(list) {
  const ok = S.filter === "flagged" ? list.slice() : list.filter((f) => !isFlag(f));
  const picks = ok.filter(isPick).sort(newest).slice(0, 3);
  const rest = ok.filter((f) => !picks.includes(f));
  const open = rest.filter(isOpenQ).sort(newest).slice(0, 1);
  const first = [...picks, ...open, ...rest.filter((f) => !open.includes(f)).sort(newest)].slice(0, 6);
  return [first, list.filter((f) => !first.includes(f)).sort(newest)];
}

// ------------------------------------------------------------------ painting
// Rebuild a box only when its signature changed; give focus back to the element with the same data-k.
function paint(key, box, sig, build) {
  if (sigs[key] === sig) return;
  sigs[key] = sig;
  const a = document.activeElement;
  const k = a && a !== document.body && box.contains(a) && a.dataset ? a.dataset.k : null;
  box.replaceChildren(...[build()].flat(Infinity).filter((n) => n != null && n !== false));
  if (k) { const b = box.querySelector(`[data-k="${CSS.escape(k)}"]`); if (b) b.focus({ preventScroll: true }); }
}

function build(root) {
  const search = h("input", { class: "ll-search", type: "search", placeholder: "Search findings",
    "aria-label": "Search findings", title: "Words from the title, the sentence, the number, where it was measured or the L-number",
    on: { input: (e) => { S.q = e.target.value; redraw(); } } });
  els = {
    search,
    head: h("div", { class: "ll-head" }),
    fset: h("span", { class: "ll-fset" }),
    groups: h("div", { class: "ll-groups", role: "group", "aria-label": "Group shown" }),
    detail: h("section", { class: "pnl ll-detail", "aria-label": "The open finding", hidden: true }),
    board: h("div", { class: "ll-board" }),
    gaps: h("div", { class: "ll-gaps" }),
    notesHead: h("div", { class: "ph" }),
    noteSlot: h("div"),
    notesList: h("div"),
  };
  els.notes = h("section", { class: "pnl ll-notes", "aria-label": "Notes from people", hidden: true },
    els.notesHead, els.noteSlot, els.notesList);
  els.wrap = h("div", { class: "ll" }, els.head, h("div", { class: "ll-filters" }, els.fset, search), els.groups,
    els.detail, els.board, h("div", { class: "ll-below" }, els.gaps, els.notes));
  root.replaceChildren(els.wrap);
  for (const k of Object.keys(sigs)) delete sigs[k];
}

// ------------------------------------------------------------------ header line and filters
function headParts() {
  if (!data) return [[loadErr ? `Couldn't load the learning log: ${loadErr}. Trying again shortly.` : "Loading the learning log…"], []];
  const F = findings(), picks = F.filter(isPick), kept = picks.filter(isKept).length, open = F.filter(isOpenQ).length;
  const s = data.sync || {};
  const line0 = F.length ? null : ["No findings on this hub yet"];
  const age = Number.isFinite(s.age_s) ? s.age_s + (Date.now() - goodAt) / 1000 : null;
  const line = [`${kept} of ${picks.length} report picks kept`, ` · ${plural(F.length, "finding")} · ${open} open · `,
    s.synced ? `synced ${ago(age)}` : "never synced", s.synced ? `Last copy of the findings from jarvis to this hub: ${when(s.synced)}` : ""];
  const chips = [];   // [class, word, hover]
  if (s.stale) {
    chips.push(["stalechip", "Stale", s.interval_s > 0
      ? "The 15-minute copy from jarvis has not arrived for over an hour: newer findings may be missing"
      : "The copy from jarvis is over a day old: newer findings may be missing"]);
  }
  if (s.error) chips.push(["word amb", "Sync failed", `${s.error}. Showing the last good copy.`]);
  if (s.paused) chips.push(["word dim", "Paused", "The 15-minute copy from jarvis is paused: the findings stay as they are"]);
  if (s.held_back > 0) {
    const ids = Array.isArray(data.held_back) ? data.held_back.map((x) => `${x.id}: ${x.reason}`).join("; ") : "";
    chips.push(["word amb", `${s.held_back} held back`, `${plural(s.held_back, "finding")} failed the check on jarvis and ` +
      `${s.held_back === 1 ? "was" : "were"} not copied; fix ${s.held_back === 1 ? "it" : "them"} there${ids ? ` (${ids})` : ""}`]);
  }
  if (loadErr) chips.push(["word amb", "Not refreshed", `Couldn't refresh from the hub: ${loadErr}. Showing what loaded ${ago((Date.now() - goodAt) / 1000)}.`]);
  return [line0 || line, chips];
}

function headNodes(parts) {
  const [line, chips] = parts;
  const kids = line.length === 1 ? [h("span", { class: "ll-count" }, line[0])] : [h("span", { class: "ll-count",
    title: "Counted from the copy of the findings on this hub and the marks stored here" },
    h("b", { title: "Hung's Keep is asked only for report picks; other findings stay marked as written by a model" }, line[0]),
    line[1], h("span", { title: line[3] || null }, line[2]))];
  return kids.concat(chips.map(([cls, word, tip]) => h("span", { class: cls, title: tip }, word)));
}

function filterNodes() {
  const F = findings();
  const n = { all: F.length, report: F.filter(isPick).length, changed: F.filter(changedThisWeek).length,
              open: F.filter(isOpenQ).length, flagged: F.filter(isFlag).length };
  const fb = FILTERS.map(([k, label, tip]) => h("button", { class: "hb" + (S.filter === k ? " on" : ""), type: "button",
    "data-k": `f-${k}`, "aria-pressed": S.filter === k ? "true" : "false", title: tip,
    on: { click: () => { S.filter = k; redraw(); } } }, label, " ", h("span", { class: "n" }, String(n[k]))));
  const tb = TAGS.map((t) => h("button", { class: "hb ll-tag" + (S.tag === t ? " on" : ""), type: "button", "data-k": `t-${t}`,
    "aria-pressed": S.tag === t ? "true" : "false", title: `Findings tagged "${t}" (a part too small for its own column)`,
    on: { click: () => { S.tag = S.tag === t ? null : t; redraw(); } } },
    t, " ", h("span", { class: "n" }, String(F.filter((f) => (f.tags || []).includes(t)).length))));
  return [fb, h("span", { class: "ll-sep", "aria-hidden": "true" }), tb];
}

function groupNodes() {
  const pick = (g) => {
    S.group = g;
    const cur = byId(idFromHash());   // a finding from another group can't stay open in place
    if (cur && cur.group !== g) setHash("#learnings");
    redraw();
  };
  return GROUPS.map(([g, name]) => h("button", { class: "hb" + (S.group === g ? " on" : ""), type: "button", "data-k": `g-${g}`,
    "aria-pressed": S.group === g ? "true" : "false", title: "Show this group", on: { click: () => pick(g) } }, name));
}

// ------------------------------------------------------------------ the board
function card(f, sel) {
  const [lc, lt] = lamp(f);
  const n = (f.history || []).length;
  const v = valueOf(f) || "—";
  const where = f.method && f.method !== "Decided" && f.method !== v ? f.method : "";
  const st = !isWord(f) && f.status && f.status !== "current" ? f.status : "";
  return h("button", { class: "ll-card" + (sel ? " sel" : ""), type: "button", "data-k": f.id, "aria-expanded": sel ? "true" : "false",
    title: (f.claim || f.title) + (f.state ? ` (${f.state})` : ""), on: { click: () => open(sel ? null : f.id) } },
    h("span", { class: "ll-l1" },
      h("span", { class: `ll-lamp ${lc}`, role: "img", "aria-label": lt, title: lt }),
      h("span", { class: isWord(f) ? "ll-v ll-word" : "ll-v" }, v),
      where ? h("span", { class: "ll-w", title: WHERE_TIP[where] || null }, where) : null),
    h("span", { class: "ll-t" }, f.title,
      n ? [" ", h("span", { class: "ll-c", title: `Corrected ${plural(n, "time")}; last on ${f.date_label || f.date}` }, `↺${n}`)] : null,
      st ? [" ", h("span", { class: "ll-c" }, `· ${st}`)] : null));
}

function column(g, name, F, cur, narrow) {
  const all = F.filter((f) => f.group === g);
  const shown = all.filter(matches);
  const [first, rest] = pickSix(shown);
  const list = S.more[g] ? first.concat(rest) : first;
  const openN = all.filter(isOpenQ).length;
  const here = narrow && cur && cur.group === g;     // below 900 px the open finding opens in place
  const kids = [];
  if (here && !list.includes(cur)) kids.push(inPlace(cur));
  for (const f of list) {
    kids.push(card(f, f === cur));
    if (here && f === cur) kids.push(inPlace(f));
  }
  if (!shown.length) kids.push(h("div", { class: "empty" }, all.length ? "Nothing matches here." : "No findings yet."));
  const count = shown.length === all.length ? plural(all.length, "finding") : `${shown.length} of ${all.length} match`;
  return h("section", { class: "pnl ll-col", "aria-label": name },
    h("div", { class: "ll-gh" }, h("h2", { class: "lbl", title: name }, name),
      h("div", { class: "ll-gcount", title: "Counted from the copy of the findings on this hub" }, count + (openN ? ` · ${openN} open` : ""))),
    kids,
    rest.length ? h("button", { class: "hb ll-more", type: "button", "data-k": `more-${g}`, "aria-expanded": S.more[g] ? "true" : "false",
      title: S.more[g] ? "Back to the first six" : "Show every finding in this group",
      on: { click: () => { S.more[g] = !S.more[g]; redraw(); } } }, S.more[g] ? "Show fewer" : `${rest.length} more`) : null);
}

function boardNodes(id, narrow) {
  if (!data) {
    return h("section", { class: "pnl ll-wide" }, h("div", { class: "empty" },
      loadErr ? `Couldn't load the learning log: ${loadErr}. Trying again shortly.` : "Loading the learning log…"));
  }
  const F = findings();
  if (!F.length) {
    const why = data.sync && data.sync.error;
    return h("section", { class: "pnl ll-wide" }, h("div", { class: "empty" }, why
      ? `No findings here: ${why.charAt(0).toLowerCase()}${why.slice(1)}.` : "The copy from jarvis has no findings yet."));
  }
  const cur = id ? byId(id) : null;
  return GROUPS.filter(([g]) => !narrow || g === S.group).map(([g, name]) => column(g, name, F, cur, narrow));
}

// ------------------------------------------------------------------ the open finding
function open(id) {
  const was = idFromHash();
  setHash(id ? `#learnings/${id}` : "#learnings");
  if (id) scrollTo = "click";
  redraw();
  if (!id && was && els) { const c = els.board.querySelector(`[data-k="${CSS.escape(was)}"]`); if (c) c.focus(); }
}

const inPlace = (f) => h("div", { class: "ll-inplace", role: "region", "aria-label": `Finding ${f.id}` }, detailNodes(f));

async function mark(f, what, on) {
  if (S.busy) return;
  S.busy = `${f.id}:${what}`;
  redraw();
  const r = await post("/api/learnings/mark", { id: f.id, mark: what, on });
  S.busy = "";
  if (!r || r.ok === false) {
    toast(`Not saved: ${reason(r)}`);
  } else if (data) {
    data.marks = data.marks || {};
    const m = r.marks;   // the hub answers with this finding's marks
    data.marks[f.id] = m && typeof m === "object" && "keep" in m ? m
      : { ...markOf(f.id), [what]: on, ...(what === "keep" ? { changed: false } : {}) };
    ver++;
    load(true);
  }
  redraw();
}

function reason(r) {
  const e = r && r.error;
  if (!e || /^Couldn't reach the hub/.test(e)) return "couldn't reach the hub.";
  return String(e).replace(/^Not saved:\s*/, "");
}

function copyId(id) {
  const hand = () => toast(`Copy it by hand: ${id}`);
  try {
    navigator.clipboard.writeText(id).then(() => toast(`Copied ${id}. Cite it next to the number in the report.`, true), hand);
  } catch (e) { hand(); }
}

function buttons(f) {
  const m = markOf(f.id), pick = isPick(f), kept = !!m.keep && !m.changed;
  const busy = !!S.busy;
  const b = (k, label, tip, cls, fn) => h("button", { class: "hb" + (cls ? ` ${cls}` : ""), type: "button", "data-k": k, title: tip,
    "aria-disabled": busy && ["keep", "flag", "pick"].includes(k) ? "true" : null, on: { click: fn } },
    S.busy === `${f.id}:${k}` ? "Saving…" : label);
  const out = [];
  if (data.can_mark) {
    out.push(
      b("keep", kept ? "Kept (undo)" : m.keep ? "Keep again" : "Keep", kept ? "Take the Keep back"
        : m.keep ? "It changed after it was kept: check it, then keep it again" : "I've checked this finding (saved on the hub, with who and when)",
        kept ? "on" : "", () => mark(f, "keep", !kept)),
      b("flag", m.flag ? "Flagged (undo)" : "Flag", m.flag ? "Take the flag back" : "Wrong or needs a fix: it leaves the first six of its column",
        m.flag ? "warnbtn" : "", () => mark(f, "flag", !m.flag)),
      b("pick", pick ? "Remove from report" : "Add to report", pick ? "Take it out of the report picks"
        : "Report picks sit at the top of their column and go into the report pack", "", () => mark(f, "pick", !pick)));
  }
  out.push(b("copy", "Copy L-id", "Copy the number, to cite this finding in the report", "", () => copyId(f.id)),
    b("close", "Close", "Close this finding (Esc)", "", () => open(null)));
  return out;
}

const oneLine = (v) => !!v && v.length <= 18;   // FORMAT.md: a value is at most 18 characters

function versions(f) {
  const hist = Array.isArray(f.history) ? f.history : [];
  const rows = [{ when: f.date_label || f.date, ans: valueOf(f) || f.claim, num: oneLine(valueOf(f)), where: f.method,
    why: f.why || (hist.length ? "" : "first version"), tip: f.claim, now: true }]
    .concat(hist.slice().reverse().map((x) => ({ when: x.date_label || x.date, ans: x.value || x.claim || "—",
      num: oneLine(x.value), where: x.method || "", why: x.why || "", by: x.noticed_by, tip: x.value && x.claim ? x.claim : "" })));
  return h("table", { class: "tbl ll-hist" },
    h("thead", null, h("tr", null, ["When", "Answer", "Where", "Why it changed"].map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", null, rows.map((r) => h("tr", { class: r.now ? "now" : "old", title: r.tip || null },
      h("td", { class: "m" }, r.when), h("td", { class: r.num ? "ll-ans" : null }, r.ans), h("td", null, r.where),
      h("td", null, r.why, r.by ? ` (noticed by ${r.by})` : "")))));
}

function evidence(f) {
  return (Array.isArray(f.evidence) ? f.evidence : []).map((e) => {
    const [tag, tip] = EVIDENCE[e.where] || EVIDENCE.jarvis;
    const linked = (e.where === "copy" && e.file) || (e.where === "repo" && /^https:\/\//.test(e.url || ""));
    const kids = [h("span", { class: "ll-where" + (linked ? "" : " off") }, tag), h("span", { class: "ll-elab" }, e.label || e.path),
      e.path && e.path !== e.label ? h("span", { class: "ll-path" }, e.path) : null];
    if (!linked) return h("div", { class: "ll-ev", title: tip }, kids);
    const href = e.where === "copy" ? `/learnings/file/${encodeURIComponent(e.file)}` : e.url;
    return h("a", { class: "ll-ev", href, target: "_blank", rel: "noopener noreferrer", title: tip }, kids);
  });
}

function barChart(c, bars, f) {
  const max = Number.isFinite(c.max) && c.max > 0 ? c.max : Math.max(...bars.map((b) => b[1])) || 1;
  const unit = typeof c.unit === "string" ? c.unit : "";
  const sim = f.method === "Simulated" && !/simulat/i.test(c.caption || "") ? "Simulated. " : "";
  const cap = sim + (c.caption || "The chart does not say where its numbers come from.");
  return h("figure", { class: "ll-chart" },
    h("div", { role: "img", "aria-label": `${cap} ${bars.map((b) => `${b[0]}: ${num(b[1])}${unit}`).join("; ")}` },
      bars.map(([name, val, kind]) => {
        const p = Math.max(0, Math.min(100, (val / max) * 100));
        // the bar's length leaves 7.5rem for the number after it, at every width
        return h("div", { class: "ll-crow" + (kind === "hi" || kind === "base" ? ` ${kind}` : ""), "aria-hidden": "true" },
          h("span", { class: "ll-clab" }, String(name)),
          h("span", { class: "ll-ctrk" },
            svg("svg", { class: "ll-cbar", viewBox: "0 0 100 10", preserveAspectRatio: "none",
              pctw: `max(2px, calc(${p.toFixed(2)}% - ${(p * 0.075).toFixed(3)}rem))` },
              svg("rect", { x: 0, y: 0, width: 100, height: 10 })),
            h("b", { class: "ll-cval" }, `${num(val)}${unit}`)));
      })),
    h("figcaption", { class: "ll-cap" }, cap));
}

function chartNodes(f) {
  const c = f.chart;
  if (!c || typeof c !== "object") return [];
  const out = [];
  const bars = Array.isArray(c.bars) ? c.bars.filter((b) => Array.isArray(b) && Number.isFinite(b[1])) : [];
  if (bars.length) out.push(barChart(c, bars, f));
  if (c.page_file) {
    const url = `/learnings/chart/${encodeURIComponent(c.page_file)}`;
    out.push(h("iframe", { class: "ll-frame", sandbox: "allow-scripts", src: url, loading: "lazy", referrerpolicy: "no-referrer",
      title: `Chart page for ${f.id}, copied from jarvis` }),
    h("div", { class: "ll-cacts" }, h("button", { class: "hb sm", type: "button", "data-k": "chartpage",
      title: "Open the chart page by itself, in a new tab", on: { click: () => window.open(url, "_blank", "noopener") } }, "Open chart page")));
  } else if (c.page) {
    out.push(h("p", { class: "note" }, `Chart page on jarvis only: ${c.page}`));
  }
  return out;
}

function reportNote(f) {
  const p = markOf(f.id).pick;
  if (f.report && p == null && isKept(f)) return `A report pick (${f.report}): suggested by the model that wrote it, and kept.`;
  if (f.report && p == null) {
    return data.can_mark ? `Suggested for the report (${f.report}) by the model that wrote it. Keep confirms it; "Remove from report" drops it.`
      : `Suggested for the report (${f.report}) by the model that wrote it; Hung confirms it with Keep.`;
  }
  if (p === true) return `A report pick${f.report ? ` (${f.report})` : ""}, chosen on the hub.`;
  if (p === false && f.report) return `Suggested for the report (${f.report}), but taken out of it on the hub.`;
  return "";
}

function detailNodes(f) {
  const [lc, lt, short] = lamp(f);
  const v = valueOf(f);
  const meta = [isWord(f) || !f.method || f.method === "Decided" ? v : `${v} · ${f.method}`, f.date_label || f.date,
    f.status && f.status !== "current" ? (f.status === "open" ? "open question" : f.status) : "", f.state, short].filter(Boolean);
  const left = [h("div", { class: "ll-dsec" },
    h("span", { class: "lbl" }, f.history && f.history.length ? `How it changed (${f.history.length + 1} versions)` : "Versions"),
    versions(f),
    f.noticed_by ? h("p", { class: "note" }, `Noticed by ${f.noticed_by}`) : null,
    f.replaced_by ? h("p", { class: "note" }, "Dead end. ", h("button", { class: "hb sm", type: "button", "data-k": "replaced",
      title: "Open the finding that took its place", on: { click: () => open(f.replaced_by) } }, `Replaced by ${f.replaced_by}`)) : null,
    f.note ? h("p", { class: "note" }, f.note) : null,
    f.body_html ? bodyEl(f.body_html) : null)];
  left.push(h("div", { class: "ll-dsec" }, h("span", { class: "lbl" }, "Evidence"),
    evidence(f),
    f.thread && f.thread.title ? h("p", { class: "note" }, `Thread: ${f.thread.title}${f.thread.date ? `, ${f.thread.date}` : ""}`) : null,
    f.written_by ? h("p", { class: "note" }, `Written by ${f.written_by}`) : null,
    h("p", { class: "ll-addr", title: "The address of this finding: cite it with the L-number" }, `#learnings/${f.id}`)));
  const chart = chartNodes(f);
  const rn = reportNote(f);
  const right = chart.length ? [h("div", { class: "ll-dsec" }, h("span", { class: "lbl" }, "Chart"), chart,
    rn ? h("p", { class: "note" }, rn) : null)] : [];
  if (!chart.length && rn) left.push(h("p", { class: "note" }, rn));
  return [h("div", { class: "ll-dtop" },
    h("div", { class: "ll-dtitle" },
      h("div", { class: "lbl" }, [f.id, GROUP_NAME[f.group] || f.group, f.kind].filter(Boolean).join(" · ")),
      h("h2", null, f.claim || f.title),
      h("div", { class: "ll-dmeta" }, h("span", { class: `ll-lamp ${lc}`, role: "img", "aria-label": lt, title: lt }), " ", meta.join(" · "))),
    h("div", { class: "ll-dbtns" }, buttons(f))),
  h("div", { class: "ll-dbody" + (right.length ? "" : " one") }, h("div", null, left), right.length ? h("div", null, right) : null)];
}

function bodyEl(html) {
  const doc = h("div", { class: "doc ll-doc" });
  doc.innerHTML = html;   // the one allowed innerHTML: markdown rendered and cleaned by the hub (fleet/hub/learnings.py)
  for (const a of doc.querySelectorAll("a[href^='http']")) { a.target = "_blank"; a.rel = "noopener noreferrer"; }
  return doc;
}

function missingNodes(id) {
  const held = Array.isArray(data.held_back) ? data.held_back.find((x) => x.id === id) : null;
  return h("div", { class: "ll-dtop" },
    h("div", { class: "ll-dtitle" }, h("div", { class: "lbl" }, id), h("h2", null, `${id} is not in the copy on this hub`),
      h("div", { class: "ll-dmeta" }, held ? `It failed the check on jarvis and was held back: ${held.reason}.`
        : "It may be newer than the last copy from jarvis, held back by the check there, or a wrong number.")),
    h("div", { class: "ll-dbtns" }, h("button", { class: "hb", type: "button", "data-k": "close", on: { click: () => open(null) } }, "Close")));
}

// ------------------------------------------------------------------ under the columns: gap list and notes
function gapNodes() {
  const g = data && data.gaps;
  const files = g && Array.isArray(g.files) ? g.files : [];
  if (!files.length) return [];
  const run = when(g.run);
  return [h("button", { class: "hb ll-gapbtn", type: "button", "data-k": "gaps", "aria-expanded": S.gaps ? "true" : "false",
    title: "From the gap check on jarvis (tools/learnings/gaps.py): result files changed lately that no finding points at",
    on: { click: () => { S.gaps = !S.gaps; redraw(); } } },
    `Gap list${run ? `, ${run}` : ""}: ${plural(files.length, "result file")} changed with no finding`),
  S.gaps ? h("ul", { class: "ll-gaplist" }, files.map((x) => h("li", null, h("span", { class: "ll-path" }, String(x.path || "")),
    x.mtime ? h("span", { class: "ll-gwhen" }, `changed ${when(x.mtime)}`) : null))) : null];
}

function noteForm() {
  const ta = h("textarea", { class: "ll-ta", rows: 3, maxlength: NOTE_MAX, "aria-label": "Your note",
    placeholder: "What did you measure, decide or notice? Plain words, the number with its unit." });
  const count = h("span", { class: "ll-ncount" }, `0 of ${NOTE_MAX}`);
  const send = h("button", { class: "hb pri", type: "button", disabled: true, title: "Save the note on the hub" }, "Send");
  const groups = h("div", { class: "ll-ngroups", role: "group", "aria-label": "Which group it belongs to" });
  const paintGroups = () => groups.replaceChildren(...GROUPS.map(([g, name]) => h("button", { class: "hb sm" + (S.noteGroup === g ? " on" : ""),
    type: "button", "aria-pressed": S.noteGroup === g ? "true" : "false", on: { click: () => { S.noteGroup = g; paintGroups(); } } }, name)));
  paintGroups();
  ta.addEventListener("input", () => { count.textContent = `${ta.value.length} of ${NOTE_MAX}`; send.disabled = !ta.value.trim(); });
  send.addEventListener("click", async () => {
    const text = ta.value.trim();
    if (!text) return;
    send.disabled = true;
    send.textContent = "Sending…";
    const r = await post("/api/learnings/note", { text, group: S.noteGroup });
    send.textContent = "Send";
    if (!r || r.ok === false) { send.disabled = false; toast(`Note not saved: ${reason(r)}`); return; }
    toast("Note saved on the hub. The next copy takes it to jarvis, where it becomes a finding.", true);
    closeNote();
    load(true);
  });
  return h("div", { class: "ll-nform" }, ta,
    h("div", { class: "ll-nrow" }, h("span", { class: "lbl" }, "Group"), groups),
    h("div", { class: "ll-nrow" }, count, h("span", { class: "ll-sp" }),
      h("button", { class: "hb", type: "button", on: { click: closeNote } }, "Cancel"), send));
}

function openNote() {
  const f = byId(idFromHash());
  S.note = true;
  S.noteGroup = f ? f.group : S.group;
  redraw();
  const ta = els.noteSlot.querySelector("textarea");
  if (ta) ta.focus();
}

function closeNote() {
  S.note = false;
  redraw();
  const b = els.notesHead.querySelector("[data-k='addnote']");
  if (b) b.focus();
}

function paintNotes() {
  const can = !!(data && data.can_note);
  const notes = data && Array.isArray(data.notes) ? data.notes : [];
  els.notes.hidden = !data || (!can && !notes.length);
  if (els.notes.hidden) return;
  const ctr = notes.length > NOTES_SHOWN ? `newest ${NOTES_SHOWN} of ${notes.length}` : plural(notes.length, "note");
  paint("notesHead", els.notesHead, JSON.stringify([ctr, can, S.note]), () => [h("h2", { class: "lbl" }, "Notes from people"), helpBtn("learnings_overview"),
    h("span", { class: "rule" }), h("span", { class: "ctr", title: "Kept on this hub; the copy to jarvis takes them back, where each becomes a finding" }, ctr),
    can && !S.note ? h("button", { class: "hb sm", type: "button", "data-k": "addnote",
      title: `Write a short note for the learning log (at most ${NOTE_MAX} characters)`, on: { click: openNote } }, "+ Add note") : null]);
  if (S.note && can && !els.noteSlot.firstChild) els.noteSlot.replaceChildren(noteForm());
  if ((!S.note || !can) && els.noteSlot.firstChild) els.noteSlot.replaceChildren();
  paint("notesList", els.notesList, JSON.stringify([ver]), () => (notes.length
    ? h("ul", { class: "ll-nlist" }, notes.slice(0, NOTES_SHOWN).map((n) => h("li", null,
      h("div", { class: "ll-ntext" }, String(n.text || "")),
      h("div", { class: "ll-nmeta" }, [GROUP_NAME[n.group] || "", n.user || "", when(n.ts)].filter(Boolean).join(" · ")))))
    : h("div", { class: "empty" }, "No notes yet.")));
}

// ------------------------------------------------------------------ render (called by app.js)
function bringIntoView(narrow) {
  const target = narrow ? els.board.querySelector(".ll-card.sel") || els.board.querySelector(".ll-inplace")
    : els.detail.hidden ? null : els.detail;
  if (!target) return;    // not drawn yet (the findings are still loading): try after the next paint
  const how = scrollTo;
  scrollTo = "";
  if (narrow && how === "click") return;   // the card was just pressed, so it is on screen already
  target.scrollIntoView({ block: narrow ? "start" : "nearest" });
}

export function render(root, ctx) {
  last = { root, ctx };
  load(false);
  if (!els || !root.contains(els.wrap)) build(root);
  if (!tabLogged) { tabLogged = true; post("/api/learnings/view", { what: "tab" }); }
  const narrow = NARROW.matches;
  const id = idFromHash();
  const cur = id ? byId(id) : null;
  if (id !== openSeen && (cur || !id)) {          // a finding opened (pressed, or the address named it)
    openSeen = id;
    if (cur) {
      S.group = cur.group;
      if (!scrollTo) scrollTo = "hash";
      post("/api/learnings/view", { what: "finding", id });
    }
  }
  week = weekAgo();
  const hour = week.slice(0, 13);                  // "Changed this week" moves with the clock
  const parts = headParts();
  paint("head", els.head, JSON.stringify(parts), () => headNodes(parts));
  paint("filters", els.fset, JSON.stringify([ver, S.filter, S.tag, hour]), filterNodes);
  els.groups.hidden = !narrow || !findings().length;
  paint("groups", els.groups, JSON.stringify([S.group]), groupNodes);
  const missing = !!(id && data && !cur);
  const wide = !!(id && data && (missing || !narrow));
  els.detail.hidden = !wide;
  if (wide) paint("detail", els.detail, JSON.stringify([ver, id, S.busy, missing]), () => (cur ? detailNodes(cur) : missingNodes(id)));
  else if (sigs.detail) { sigs.detail = ""; els.detail.replaceChildren(); }   // drop a closed chart page
  paint("board", els.board, JSON.stringify([ver, S.filter, S.tag, S.q, S.more, narrow, narrow ? S.group : "", id,
    narrow ? S.busy : "", hour, !!loadErr]), () => boardNodes(id, narrow));
  paint("gaps", els.gaps, JSON.stringify([ver, S.gaps]), gapNodes);
  paintNotes();
  if (scrollTo) bringIntoView(narrow);
}

// A new showing of the tab gets its own line in the view log.
window.addEventListener("hashchange", () => {
  lastHash = location.hash;
  if (!/^#learnings(\/|$)/.test(location.hash)) tabLogged = false;
});
// Entering the tab's own address again while on the tab (typing it, a link to it) shows its first view, as a reload
// would; coming back from another tab keeps the filters. (history.replaceState fires no popstate.)
window.addEventListener("popstate", () => {
  const was = lastHash;
  lastHash = location.hash;
  if (location.hash !== "#learnings" || !/^#learnings(\/|$)/.test(was)) return;
  const draft = els && els.noteSlot.querySelector("textarea");
  Object.assign(S, { filter: "all", tag: null, q: "", more: {}, group: "models", gaps: false,
                     note: S.note && !!(draft && draft.value.trim()) });   // a note being written stays
  if (els) els.search.value = "";
  redraw();
});
NARROW.addEventListener("change", redraw);
// Esc closes the open finding while the focus is in this tab (the voice bar keeps its own Esc).
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !els || !last || last.root.hidden || !idFromHash()) return;
  const a = document.activeElement;
  if (!a || !els.wrap.contains(a) || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
  open(null);
});
// Opened straight on the tab: start loading while app.js asks the hub for its state.
if (/^#learnings(\/|$)/.test(location.hash)) load(false);
