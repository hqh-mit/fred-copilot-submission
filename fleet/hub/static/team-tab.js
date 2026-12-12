// Team tab: who owns which Pi, tracks progress, semi-auto suggestions, live Team Todo Manager, links, and fleet at a glance.
import { h, day, getJSON, post, toast, machineState, reading } from "./util.js";
import { helpBtn } from "./help-tip.js";

const TEAM_EVERY_MS = 60000;
const TODOS_EVERY_MS = 10000;

const STATUS_LABELS = {
  open: "Open",
  doing: "In progress",
  blocked: "Blocked",
  done: "Done",
};

const VIEW_FILTERS = [
  ["left", "Left to do"],
  ["done", "Already done"],
  ["all", "All"],
  ["blocked", "Blocked"],
  ["at_pi", "Needs someone at a Pi"],
];

let team = null;
let teamAt = 0;
let teamErr = null;
let teamLoading = false;

let todoData = null;
let todosAt = 0;
let todosErr = null;
let todosLoading = false;

let viewFilter = "left";
let ownerFilter = "all";
let trackFilter = null;
let exportOpen = false;
let editingId = null;
let editDraft = null;
let confirmDeleteId = null;
let adding = false;
let last = null;

let whoSig = "";
let tracksSig = "";
let sugsSig = "";
let filtersSig = "";
let addFormSig = "";
let todoHeadSig = "";
let linksSig = "";
let glanceSig = "";

function redraw() {
  if (last) render(last.root, last.ctx);
}

function loadTeam() {
  if (teamLoading || Date.now() - teamAt < TEAM_EVERY_MS) return;
  teamLoading = true;
  getJSON("/api/team")
    .then((t) => { team = t; teamErr = null; })
    .catch((e) => { teamErr = e.message; })
    .finally(() => { teamAt = Date.now(); teamLoading = false; redraw(); });
}

function loadTodos(force = false) {
  if (todosLoading) return;
  if (!force && Date.now() - todosAt < TODOS_EVERY_MS) return;
  todosLoading = true;
  getJSON("/api/todos")
    .then((d) => { todoData = d; todosErr = null; })
    .catch((e) => { todosErr = e.message; })
    .finally(() => { todosAt = Date.now(); todosLoading = false; redraw(); });
}

async function copyText(text, label = "Copied to clipboard.", fallbackEl = null) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      toast(label, true);
      return;
    }
  } catch {
    // fall through to execCommand / selection fallback
  }
  try {
    const ta = h("textarea", { class: "sr-copy", "aria-hidden": "true" }, text);
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand && document.execCommand("copy");
    ta.remove();
    if (ok) {
      toast(label, true);
      return;
    }
  } catch {
    // fall through to selection fallback
  }
  if (fallbackEl) {
    const sel = window.getSelection();
    if (sel) {
      const range = document.createRange();
      range.selectNodeContents(fallbackEl);
      sel.removeAllRanges();
      sel.addRange(range);
    }
  }
  toast("Selected Markdown text — press Ctrl+C / Cmd+C to copy.");
}

// ------------------------------------------------------------------ mutations
async function addTodo(titleEl, trackEl, ownerEl, atPiEl) {
  if (adding) return;
  const title = titleEl.value.trim();
  if (!title) {
    toast("Enter a todo title first.");
    titleEl.focus();
    return;
  }
  adding = true;
  const r = await post("/api/todos/add", {
    title,
    track: trackEl.value,
    owner: ownerEl.value,
    at_pi: atPiEl.checked,
  });
  adding = false;
  if (!r || !r.ok) {
    toast((r && r.error) || "Could not add todo.");
    return;
  }
  titleEl.value = "";
  atPiEl.checked = false;
  toast("Todo added.", true);
  loadTodos(true);
}

let focusProofId = null;

async function updateTodo(id, patch, opts = {}) {
  const r = await post("/api/todos/update", { id, ...patch });
  if (!r || !r.ok) {
    toast((r && r.error) || "Could not update todo.");
    loadTodos(true);
    return false;
  }
  if (opts.openEdit && r.todo) {
    editingId = r.todo.id;
    focusProofId = r.todo.id;
    editDraft = {
      title: r.todo.title,
      track: r.todo.track,
      at_pi: !!r.todo.at_pi,
      proof: r.todo.proof || "",
    };
  }
  if (opts.closeEdit) {
    editingId = null;
    editDraft = null;
    focusProofId = null;
  }
  if (opts.msg) toast(opts.msg, true);
  loadTodos(true);
  return true;
}

async function deleteTodo(id) {
  const r = await post("/api/todos/delete", { id });
  if (!r || !r.ok) {
    toast((r && r.error) || "Could not delete todo.");
    return;
  }
  if (editingId === id) { editingId = null; editDraft = null; }
  if (confirmDeleteId === id) confirmDeleteId = null;
  toast("Todo deleted.", true);
  loadTodos(true);
}

// ------------------------------------------------------------------ Who owns which Pi
function whoSection() {
  if (!team) {
    return h("section", { class: "pnl" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Who owns which Pi"), h("span", { class: "rule" })),
      h("div", { class: "empty" }, teamErr ? `Couldn't load docs/TEAM.md: ${teamErr}` : "Loading team table…"));
  }
  const sec = (team.sections || []).find((s) => s.file === "TEAM.md");
  if (!sec) {
    return h("section", { class: "pnl" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Who owns which Pi"), h("span", { class: "rule" })),
      h("div", { class: "empty" }, "No TEAM.md found on the hub."));
  }
  const doc = h("div", { class: "doc doc-compact" });
  doc.innerHTML = sec.html;   // existing server-rendered markdown from docs/TEAM.md only
  for (const a of doc.querySelectorAll("a[href^='http']")) { a.target = "_blank"; a.rel = "noopener"; }
  return h("section", { class: "pnl" },
    h("div", { class: "ph" },
      h("h2", { class: "lbl" }, "Who owns which Pi"),
      h("span", { class: "rule" }),
      h("span", { class: "ctr", title: "From docs/TEAM.md in the repo" }, `updated ${day(sec.mtime)}`)),
    doc);
}

// ------------------------------------------------------------------ Tracks progress & Markdown export
function toMarkdown(todos, tracks) {
  const lines = ["# Team Todos", ""];
  for (const tr of tracks) {
    const items = todos.filter((t) => t.track === tr);
    if (!items.length) continue;
    lines.push(`## ${tr}`);
    for (const t of items) {
      const box = t.status === "done" ? "x" : " ";
      const tags = [];
      if (t.status === "doing") tags.push("in progress");
      if (t.status === "blocked") tags.push("BLOCKED");
      if (t.at_pi) tags.push("@Pi");
      const meta = [t.owner !== "Unassigned" ? t.owner : null, ...tags].filter(Boolean).join(", ");
      lines.push(`- [${box}] ${t.title}${meta ? ` (${meta})` : ""}`);
      if (t.proof) lines.push(`  - Note: ${t.proof}`);
    }
    lines.push("");
  }
  return lines.join("\n").trim() + "\n";
}

function tracksPanel() {
  if (!todoData) {
    return h("section", { class: "pnl" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Tracks progress"), h("span", { class: "rule" })),
      h("div", { class: "empty" }, todosErr ? `Couldn't load todos: ${todosErr}` : "Loading tracks…"));
  }
  const { todos, tracks } = todoData;
  const totalDone = todos.filter((t) => t.status === "done").length;

  const cards = tracks.map((tr) => {
    const items = todos.filter((t) => t.track === tr);
    const done = items.filter((t) => t.status === "done").length;
    const blocked = items.filter((t) => t.status === "blocked").length;
    const active = items.filter((t) => t.status === "open" || t.status === "doing").length;
    const pct = items.length ? Math.round((done / items.length) * 100) : 0;
    const tone = blocked > 0 ? " warn-r" : active > 0 ? " warn-a" : "";
    const isSel = trackFilter === tr;
    return h("button", {
      type: "button",
      class: "tcard" + (isSel ? " active" : ""),
      "aria-pressed": isSel ? "true" : "false",
      title: isSel ? "Click to show all tracks" : `Filter todos to ${tr}`,
      on: { click: () => { trackFilter = isSel ? null : tr; redraw(); } },
    },
    h("div", { class: "tcard-top" },
      h("span", { class: "tcard-nm" }, tr),
      h("span", { class: "tcard-cnt num" }, `${done}/${items.length}`)),
    h("div", { class: "bar tcard-bar" + tone },
      h("div", { class: "trk" }, h("div", { class: "fill", pctw: `${pct}%` }))),
    blocked ? h("div", { class: "tcard-sub r" }, `${blocked} blocked`)
      : active ? h("div", { class: "tcard-sub a" }, `${active} left`)
        : h("div", { class: "tcard-sub" }, items.length ? "All done" : "Empty"));
  });

  const md = exportOpen ? toMarkdown(todos, tracks) : "";
  const preEl = exportOpen ? h("pre", { class: "md-pre" }, md) : null;
  return h("section", { class: "pnl" },
    h("div", { class: "ph" },
      h("h2", { class: "lbl" }, "Tracks progress"),
      h("span", { class: "rule" }),
      h("span", { class: "ctr" }, h("b", null, String(totalDone)), ` of ${todos.length} done`),
      h("button", {
        type: "button",
        class: "hb sm" + (exportOpen ? " pri" : ""),
        "aria-expanded": exportOpen ? "true" : "false",
        on: { click: () => { exportOpen = !exportOpen; redraw(); } },
      }, exportOpen ? "Hide Markdown" : "Export Markdown")),
    h("div", { class: "track-grid" }, cards),
    exportOpen ? h("div", { class: "md-export" },
      h("div", { class: "md-acts" },
        h("span", { class: "m" }, "Plain-text Markdown snapshot of live todos"),
        h("button", { type: "button", class: "hb sm", on: { click: () => copyText(md, "Copied Markdown checklist.", preEl) } }, "Copy")),
      preEl) : null);
}

// ------------------------------------------------------------------ Semi-auto suggestions
function suggestionsPanel() {
  if (!todoData) return null;
  const sugs = todoData.todos.filter((t) => t.suggestion);
  if (!sugs.length) return null;
  const canEdit = !!todoData.can_edit;
  return h("section", { class: "pnl sugbox", "aria-label": "Semi-auto suggestions" },
    h("div", { class: "ph" },
      h("h2", { class: "lbl" }, "Semi-auto suggestions"),
      h("span", { class: "rule" }),
      h("span", { class: "ctr" }, `${sugs.length} pending`)),
    h("div", { class: "sug-list" }, sugs.map((t) =>
      h("div", { class: "sug-row" },
        h("div", { class: "sug-info" },
          h("div", { class: "sug-title" },
            t.title, " ",
            h("span", { class: "sug-arrow" }, `${STATUS_LABELS[t.status] || t.status} → ${STATUS_LABELS[t.suggestion.to] || t.suggestion.to}`)),
          h("div", { class: "sug-why" }, t.suggestion.why)),
        canEdit ? h("div", { class: "sug-acts" },
          h("button", {
            type: "button",
            class: "hb sm warnbtn",
            on: { click: () => updateTodo(t.id, { accept_suggestion: true }, { msg: `Accepted → ${STATUS_LABELS[t.suggestion.to] || t.suggestion.to}` }) },
          }, `Accept → ${STATUS_LABELS[t.suggestion.to] || t.suggestion.to}`),
          h("button", {
            type: "button",
            class: "hb sm",
            on: { click: () => updateTodo(t.id, { dismiss_suggestion: true }, { msg: "Suggestion dismissed." }) },
          }, "Dismiss")) : null))));
}

// ------------------------------------------------------------------ Team Todo Manager
function myOwnerName(me, owners) {
  const u = ((me && me.user) || "").trim();
  if (!u || u === "unknown" || u === "host-pi screen") return null;
  const ul = u.toLowerCase();
  const exact = owners.find((o) => o !== "Unassigned" && o.toLowerCase() === ul);
  if (exact) return exact;
  const first = ul.split(/[\s@.]/)[0];
  return owners.find((o) => o !== "Unassigned" && o.toLowerCase() === first) || null;
}

function filterTodos(todos, mineOwner) {
  const wantOwner = ownerFilter === "mine" ? mineOwner : ownerFilter;
  return todos.filter((t) => {
    if (trackFilter && t.track !== trackFilter) return false;
    if (wantOwner && wantOwner !== "all" && t.owner !== wantOwner) return false;
    if (viewFilter === "left" && t.status === "done") return false;
    if (viewFilter === "done" && t.status !== "done") return false;
    if (viewFilter === "blocked" && t.status !== "blocked") return false;
    if (viewFilter === "at_pi" && !t.at_pi) return false;
    return true;
  }).sort((a, b) => Number(a.status === "done") - Number(b.status === "done") || a.id - b.id);
}

function filtersBlock(mineOwner) {
  if (!todoData) return h("div");
  const { owners } = todoData;
  const ownerChoices = [["all", "Everyone"]];
  if (mineOwner) ownerChoices.push(["mine", "Mine"]);
  for (const o of owners) ownerChoices.push([o, o]);
  return h("div", { class: "tfilters" },
    h("div", { class: "chip-row", role: "group", "aria-label": "View filter" },
      VIEW_FILTERS.map(([key, label]) =>
        h("button", {
          type: "button",
          class: "hb sm chip" + (viewFilter === key ? " pri" : ""),
          "aria-pressed": viewFilter === key ? "true" : "false",
          on: { click: () => { viewFilter = key; redraw(); } },
        }, label))),
    h("div", { class: "chip-row", role: "group", "aria-label": "Owner filter" },
      ownerChoices.map(([key, label]) =>
        h("button", {
          type: "button",
          class: "hb sm chip" + (ownerFilter === key ? " pri" : ""),
          "aria-pressed": ownerFilter === key ? "true" : "false",
          title: key === "mine" ? `Filter to ${mineOwner}` : null,
          on: { click: () => { ownerFilter = key; redraw(); } },
        }, label)),
      trackFilter ? h("button", {
        type: "button",
        class: "hb sm chip warnbtn",
        title: "Clear track filter",
        on: { click: () => { trackFilter = null; redraw(); } },
      }, `Track: ${trackFilter} ×`) : null));
}

function buildAddForm() {
  if (!todoData || !todoData.can_edit) return null;
  const titleEl = h("input", {
    id: "new-title",
    type: "text",
    class: "tin",
    placeholder: "Add a todo…",
    maxlength: "240",
    "aria-label": "New todo title",
  });
  const trackEl = h("select", { class: "tsel", "aria-label": "New todo track" },
    todoData.tracks.map((tr) => h("option", { value: tr, selected: trackFilter === tr ? true : null }, tr)));
  const ownerEl = h("select", { class: "tsel", "aria-label": "New todo owner" },
    todoData.owners.map((o) => h("option", { value: o }, o)));
  const atPiEl = h("input", { type: "checkbox" });
  return h("form", {
    class: "tadd",
    on: { submit: (e) => { e.preventDefault(); addTodo(titleEl, trackEl, ownerEl, atPiEl); } },
  },
  titleEl,
  trackEl,
  ownerEl,
  h("label", { class: "tchk", title: "Requires someone physically standing at a Pi" }, atPiEl, "At a Pi"),
  h("button", { type: "submit", class: "hb pri sm" }, "+ Add todo"));
}

function rowEditor(t) {
  const d = editDraft || { title: t.title, track: t.track, at_pi: !!t.at_pi, proof: t.proof || "" };
  editDraft = d;
  const titleIn = h("input", {
    type: "text",
    class: "tin",
    value: d.title,
    maxlength: "240",
    "aria-label": "Edit title",
    on: { input: (e) => { d.title = e.target.value; } },
  });
  const trackSel = h("select", {
    class: "tsel",
    "aria-label": "Edit track",
    on: { change: (e) => { d.track = e.target.value; } },
  }, todoData.tracks.map((tr) => h("option", { value: tr, selected: d.track === tr ? true : null }, tr)));
  const atPiChk = h("input", {
    type: "checkbox",
    checked: d.at_pi ? true : null,
    on: { change: (e) => { d.at_pi = e.target.checked; } },
  });
  const proofIn = h("input", {
    type: "text",
    class: "tin tproof-in",
    value: d.proof,
    maxlength: "300",
    placeholder: t.status === "blocked" ? "Why is this blocked?" : "Proof or note…",
    "aria-label": "Proof or blocker note",
    on: { input: (e) => { d.proof = e.target.value; } },
  });
  if (focusProofId === t.id) {
    focusProofId = null;
    queueMicrotask(() => { if (proofIn.isConnected) proofIn.focus(); });
  }
  const save = () => {
    const cleanTitle = d.title.trim();
    if (!cleanTitle) { toast("Title cannot be empty."); titleIn.focus(); return; }
    updateTodo(t.id, { title: cleanTitle, track: d.track, at_pi: d.at_pi, proof: d.proof.trim() },
      { closeEdit: true, msg: "Todo saved." });
  };
  return h("div", { class: "tedit" },
    h("div", { class: "tedit-row" },
      titleIn,
      trackSel,
      h("label", { class: "tchk" }, atPiChk, "At a Pi")),
    h("div", { class: "tedit-row" },
      proofIn,
      h("button", { type: "button", class: "hb pri sm", on: { click: save } }, "Save"),
      h("button", { type: "button", class: "hb sm", on: { click: () => { editingId = null; editDraft = null; focusProofId = null; redraw(); } } }, "Cancel")));
}

function todoRow(t) {
  const canEdit = !!(todoData && todoData.can_edit);
  const isEditing = canEdit && editingId === t.id;
  const isConfirmDel = canEdit && confirmDeleteId === t.id;

  const badges = [];
  if (t.status === "doing") badges.push(h("span", { class: "word amb" }, "In progress"));
  else if (t.status === "blocked") badges.push(h("span", { class: "word red" }, "Blocked"));
  if (t.at_pi) badges.push(h("span", { class: "word vio", title: "Needs someone physically at a Pi" }, "At a Pi"));
  if (t.suggestion) badges.push(h("span", { class: "word sug", title: t.suggestion.why }, "Signal ready"));

  const metaParts = [h("span", { class: "ttrack" }, t.track)];
  if (t.signal_note) metaParts.push(" · ", h("span", { class: "tsig" }, t.signal_note));
  if (t.proof) {
    metaParts.push(" · ", h("span", { class: t.status === "blocked" ? "tblk" : "tproof" },
      t.status === "blocked" ? `Blocker: ${t.proof}` : `Note: ${t.proof}`));
  }
  if (t.updated_by && t.updated_by !== "seed") {
    metaParts.push(" · ", h("span", { class: "tm" }, `updated ${day(t.updated_at)} by ${t.updated_by}`));
  }

  let controls;
  if (canEdit) {
    const ownerSel = h("select", {
      class: "tsel sm",
      "aria-label": `Owner for ${t.title}`,
      on: { change: (e) => updateTodo(t.id, { owner: e.target.value }) },
    }, todoData.owners.map((o) => h("option", { value: o, selected: t.owner === o ? true : null }, o)));

    const statusSel = h("select", {
      class: "tsel sm",
      "aria-label": `Status for ${t.title}`,
      on: {
        change: (e) => {
          const val = e.target.value;
          updateTodo(t.id, { status: val }, { openEdit: val === "blocked" });
        },
      },
    }, todoData.statuses.map((st) => h("option", { value: st, selected: t.status === st ? true : null }, STATUS_LABELS[st] || st)));

    const delGroup = isConfirmDel
      ? [
          h("button", { type: "button", class: "hb sm warnbtn", on: { click: () => deleteTodo(t.id) } }, "Confirm delete"),
          h("button", { type: "button", class: "hb sm", on: { click: () => { confirmDeleteId = null; redraw(); } } }, "Cancel"),
        ]
      : [h("button", {
          type: "button",
          class: "hb sm",
          on: { click: () => { confirmDeleteId = t.id; redraw(); } },
        }, "Delete")];

    controls = h("div", { class: "tctrl" },
      ownerSel,
      statusSel,
      h("button", {
        type: "button",
        class: "hb sm" + (isEditing ? " pri" : ""),
        on: {
          click: () => {
            if (isEditing) {
              editingId = null;
              editDraft = null;
              focusProofId = null;
            } else {
              editingId = t.id;
              editDraft = { title: t.title, track: t.track, at_pi: !!t.at_pi, proof: t.proof || "" };
            }
            redraw();
          },
        },
      }, isEditing ? "Close" : "Edit"),
      delGroup);
  } else {
    controls = h("div", { class: "tctrl tctrl-ro" },
      h("span", { class: "tro" }, t.owner),
      h("span", { class: "tro" }, STATUS_LABELS[t.status] || t.status));
  }

  return h("div", {
    class: "trow" + (t.status === "done" ? " is-done" : ""),
    "data-ui": `${canEdit}|${isEditing}|${isConfirmDel}`,
  },
  h("div", { class: "trow-top" },
    h("div", { class: "tmain" },
      h("div", { class: "ttitle-line" }, badges, h("span", { class: "ttitle" }, t.title)),
      h("div", { class: "tmeta" }, metaParts)),
    controls),
  isEditing ? rowEditor(t) : null);
}

function rowSig(t, rowsBox) {
  const canEdit = !!(todoData && todoData.can_edit);
  const isEditing = canEdit && editingId === t.id;
  const isConfirmDel = canEdit && confirmDeleteId === t.id;
  const uiKey = `${canEdit}|${isEditing}|${isConfirmDel}`;
  const cur = rowsBox && rowsBox._keyed && rowsBox._keyed.get(t.id);
  if (cur && cur.el && cur.el.contains(document.activeElement) && cur.el.dataset.ui === uiKey) {
    return cur.sig;
  }
  return JSON.stringify([
    t.title, t.track, t.owner, t.status, t.at_pi, t.signal_note, t.proof,
    t.updated_at, t.updated_by, t.suggestion || null,
    canEdit, isEditing, isConfirmDel,
  ]);
}

// ------------------------------------------------------------------ right column
function links() {
  const list = (team && team.links) || [];
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Links"), h("span", { class: "rule" })),
    list.length ? h("div", { class: "links" }, list.map((l) =>
      h("a", { class: "hb", href: l.url, target: "_blank", rel: "noopener", title: l.url }, l.label)))
      : h("div", { class: "empty" }, team ? "No links." : "Loading…"));
}

function glanceLine(pi, p) {
  const ms = machineState(p);
  const r = reading(p);
  const what = ms.word ? h("span", { class: `word ${ms.tone}` }, ms.word)
    : r.text ? h("span", { class: "num" + (r.odd ? " odd" : ""), title: r.odd ? r.note : "Thermistor, from the fleet agent" }, `${r.text} °C`)
      : h("span", { class: "m" }, p.machine ? "Idle" : "Hub");
  return h("li", { class: ms.cls }, h("span", { class: "lamp" }), h("span", { class: "nm" }, pi), what);
}

function glance(s) {
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Fleet at a glance"), h("span", { class: "rule" })),
    h("ul", { class: "glance" }, s.order.map((pi) => glanceLine(pi, s.pis[pi]))));
}

// ------------------------------------------------------------------ tab render
export function render(root, ctx) {
  last = { root, ctx };
  loadTeam();
  loadTodos(false);

  if (!root.querySelector(".team-who")) {
    whoSig = tracksSig = sugsSig = filtersSig = addFormSig = todoHeadSig = linksSig = glanceSig = "";
    root.replaceChildren(h("div", { class: "cols" },
      h("div", { class: "stack" },
        h("div", { class: "team-who" }),
        h("div", { class: "team-tracks" }),
        h("div", { class: "team-sugs" }),
        h("section", { class: "pnl team-todos" },
          h("div", { class: "ph team-todo-head" }),
          h("div", { class: "team-todo-filters" }),
          h("div", { class: "team-todo-add" }),
          h("div", { class: "trows" }))),
      h("div", { class: "stack" },
        h("div", { class: "team-links" }),
        h("div", { class: "team-glance" }))));
  }

  const ws = JSON.stringify([team && (team.sections || []).find((s) => s.file === "TEAM.md"), teamErr]);
  if (ws !== whoSig) {
    whoSig = ws;
    root.querySelector(".team-who").replaceChildren(whoSection());
  }

  const ts = JSON.stringify([todoData && [todoData.todos, todoData.tracks], todosErr, trackFilter, exportOpen]);
  if (ts !== tracksSig) {
    tracksSig = ts;
    root.querySelector(".team-tracks").replaceChildren(tracksPanel());
  }

  const sugs = todoData ? todoData.todos.filter((t) => t.suggestion) : [];
  const ss = JSON.stringify([sugs.map((t) => [t.id, t.status, t.suggestion]), todoData && todoData.can_edit]);
  if (ss !== sugsSig) {
    sugsSig = ss;
    const box = root.querySelector(".team-sugs");
    const pnl = suggestionsPanel();
    if (pnl) box.replaceChildren(pnl);
    else box.replaceChildren();
  }

  const mineOwner = todoData ? myOwnerName(ctx.me, todoData.owners) : null;
  if (ownerFilter === "mine" && todoData && !mineOwner) ownerFilter = "all";
  const filtered = todoData ? filterTodos(todoData.todos, mineOwner) : [];
  const canEdit = !!(todoData && todoData.can_edit);
  const role = (ctx.me && ctx.me.role) || "viewer";

  const hs = JSON.stringify([todoData ? [filtered.length, todoData.todos.length, canEdit] : null, role]);
  if (hs !== todoHeadSig) {
    todoHeadSig = hs;
    const ctrText = todoData
      ? `${filtered.length} of ${todoData.todos.length} shown` + (canEdit ? "" : ` · Read-only (${role})`)
      : "Loading…";
    root.querySelector(".team-todo-head").replaceChildren(
      h("h2", { class: "lbl" }, "Team todo manager"), helpBtn("team_todos"),
      h("span", { class: "rule" }),
      h("span", { class: "ctr" }, ctrText));
  }

  const fs = JSON.stringify([viewFilter, ownerFilter, trackFilter, mineOwner, todoData && todoData.owners]);
  if (fs !== filtersSig) {
    filtersSig = fs;
    root.querySelector(".team-todo-filters").replaceChildren(filtersBlock(mineOwner));
  }

  const addHost = root.querySelector(".team-todo-add");
  const afs = JSON.stringify([canEdit, todoData && todoData.tracks, todoData && todoData.owners]);
  if (afs !== addFormSig && !addHost.contains(document.activeElement)) {
    addFormSig = afs;
    const form = buildAddForm();
    if (form) addHost.replaceChildren(form);
    else addHost.replaceChildren();
  }

  const rowsBox = root.querySelector(".trows");
  if (!todoData) {
    rowsBox._keyed = null;
    rowsBox.replaceChildren(h("div", { class: "empty" }, todosErr ? `Couldn't load todos: ${todosErr}` : "Loading todos…"));
  } else if (!filtered.length) {
    rowsBox._keyed = null;
    rowsBox.replaceChildren(h("div", { class: "empty" }, "No todos match the current filters."));
  } else {
    if (!rowsBox._keyed) rowsBox.replaceChildren();
    ctx.keyed(rowsBox, filtered.map((t) => ({
      key: t.id,
      sig: rowSig(t, rowsBox),
      build: () => todoRow(t),
    })));
  }

  const ls = JSON.stringify([team && team.links]);
  if (ls !== linksSig) {
    linksSig = ls;
    root.querySelector(".team-links").replaceChildren(links());
  }

  const s = ctx.state;
  const gs = JSON.stringify(s.order.map((pi) => {
    const p = s.pis[pi];
    return [p.status, machineState(p).word, reading(p).text];
  }));
  if (gs !== glanceSig) {
    glanceSig = gs;
    root.querySelector(".team-glance").replaceChildren(glance(s));
  }
}
