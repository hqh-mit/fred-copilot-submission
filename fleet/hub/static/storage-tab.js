// Storage tab: what is on each Pi (every thing in a home folder or /opt), free disk, labels, who has it open.
// Data: GET /api/storage (fleet/hub/storage_view.py), filled by each Pi's agent every 10 min
// (fleet/agent/storage_scan.py). Read-only: nothing on this tab can change a Pi.
import { h, ago, day, getJSON, toast } from "./util.js";
import { helpBtn } from "./help-tip.js";

const EVERY_MS = 60000;
const LOW_FREE = 5e9;   // amber below 5 GB free: the largest per-Pi model slice needs ~4.4 GB plus 1 GB spare
const PIS = ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi", "host-pi"];
const KINDS = [["any", "Any kind"], ["model", "Models"], ["backup", "Backups"], ["code", "Code"], ["data", "Data"]];

let data = null, at = 0, err = null, loading = false, last = null, sig = "";
const f = { pi: "all", kind: "any", nolabel: false, standard: false, q: "", all: false };
let search = null;   // one input element, kept across redraws so typing is never interrupted

function load(force) {
  if (loading || (!force && Date.now() - at < EVERY_MS)) return;
  loading = true;
  getJSON("/api/storage")
    .then((d) => { data = d; err = null; })
    .catch((e) => { err = e.message; })
    .finally(() => { at = Date.now(); loading = false; if (last) render(last.root, last.ctx); });
}

export function size(n) {
  if (n == null) return "?";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}
const short = (pi) => pi.replace(/-pi$/, "");

// ------------------------------------------------------------------ rows
function rowsFor(pi, p) {
  const out = [];
  for (const it of p.items || []) {
    out.push({ pi, it, child: false, stale: p.stale });
    const kids = [...(it.children || [])].sort((a, b) => (b.size || 0) - (a.size || 0));
    for (const c of kids) out.push({ pi, it: c, child: true, parent: it, stale: p.stale });
  }
  return out;
}

function unlabelled(r) { return !r.it.label && !r.it.standard && !r.child; }

function matches(r) {
  const it = r.it, lab = it.label || {};
  if (f.pi !== "all" && r.pi !== f.pi) return false;
  if (it.standard && !f.standard && !r.child) return false;
  if (r.child && r.parent.standard && !f.standard && !lab.what) return false;
  if (f.nolabel && !unlabelled(r)) return false;
  if (f.kind !== "any" && (lab.kind || "") !== f.kind) return false;
  if (f.q) {
    const hay = [it.path, lab.what, lab.who, lab["used-by"], lab.notes, r.pi, ...(it.in_use || [])].join(" ").toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).every((w) => hay.includes(w))) return false;
  }
  return true;
}

function allRows() {
  const out = [];
  for (const pi of PIS) {
    const p = data && data.pis[pi];
    if (p && p.known) out.push(...rowsFor(pi, p));
  }
  return out;
}

function sorted(rows) {
  // Top-level things by size, biggest first; a child stays under its parent.
  const groups = [];
  for (const r of rows) {
    if (!r.child) groups.push([r]);
    else if (groups.length && groups[groups.length - 1][0].it === r.parent) groups[groups.length - 1].push(r);
    else groups.push([r]);   // parent filtered out: the child stands alone
  }
  groups.sort((a, b) => (b[0].it.size || 0) - (a[0].it.size || 0));
  return groups.flat();
}

// ------------------------------------------------------------------ pieces
function diskCard(pi) {
  const p = data && data.pis[pi];
  if (!p || !p.known || !p.disk) {
    return h("div", { class: "dk st-unknown-pi", title: "This Pi's agent hasn't sent a storage list since the hub started." },
      h("span", { class: "lamp" }), " ", h("span", { class: "pname" }, pi),
      h("div", { class: "free none" }, "No list yet"));
  }
  const d = p.disk, pct = Math.round((d.used / d.total) * 100), low = d.free < LOW_FREE;
  const big = (p.items || []).filter((i) => !i.standard).sort((a, b) => b.size - a.size).slice(0, 2)
    .map((i) => i.path.split("/").pop());
  return h("div", { class: "dk" + (low ? " low" : "") + (p.stale ? " stale" : ""),
    title: `SD card ${size(d.total)}. From the file system at ${day(p.scanned)} (scan took ${p.took_s} s).` },
    h("span", { class: p.stale ? "stalechip" : "lamp" }, p.stale ? "Stale" : null), " ",
    h("span", { class: "pname" }, pi), pi === "host-pi" ? h("span", { class: "role-hub" }, " hub") : null,
    h("div", { class: "free" }, h("span", { class: "v" }, (d.free / 1e9).toFixed(1)), h("span", { class: "u" }, "GB free")),
    h("div", { class: "trk" }, h("div", { class: "fill", pctw: `${pct}%` }), h("div", { class: "thr" })),
    h("div", { class: "sub" }, h("b", null, `${pct}%`), ` of ${size(d.total)} used`, big.length ? ` · ${big.join(", ")}` : "",
      ` · listed ${ago(p.age_s)}`));
}

function whatCell(r) {
  const it = r.it, lab = it.label;
  const path = h("div", { class: "p", title: it.path }, r.child ? it.path.slice(r.parent.path.length + 1) : it.path);
  if (lab && lab.what) return [h("b", { title: lab.notes || null }, lab.what), path];
  if (it.standard) return [h("span", { class: "m", title: "A folder or file every Raspberry Pi has. Labelled automatically." }, "Standard Pi folder"), path];
  return [h("span", { class: "word none", title: "No .label file. Whoever put it here: add one (see Rules)." }, "No label"), path];
}

function usedCell(it) {
  const chips = (it.in_use || []).map((c) => h("span", { class: "chip live", title: "This program has it open right now." }, `${c} · live`));
  const u = it.label && it.label["used-by"];
  if (u) chips.push(h("span", { class: "chip", title: "From the label." }, u));
  return chips.length ? h("div", { class: "chips" }, chips) : h("span", { class: "m" }, it.standard ? "" : "unknown");
}

function copiesCell(it, rule) {
  const c = it.copies || [];
  return c.length ? h("div", { class: "chips", title: `Matched by ${rule}.` }, c.map((p) => h("span", { class: "chip" }, p)))
    : h("span", { class: "m" }, "none");
}

function row(r, rule) {
  const it = r.it, lab = it.label || {};
  return h("tr", { class: (r.child ? "child" : "") + (r.stale ? " stalerow" : "") },
    h("td", { class: "what" }, whatCell(r)),
    h("td", { class: "m" }, r.pi),
    h("td", { class: "sz", title: `${(it.files || 0).toLocaleString()} files, blocks on disk` }, size(it.size)),
    h("td", null, lab.who || h("span", { class: "m" }, it.standard ? "" : "unknown")),
    h("td", null, usedCell(it)),
    h("td", null, copiesCell(it, rule)));
}

function seg(label, opts, key) {
  return h("div", { class: "seg", role: "group", "aria-label": label }, opts.map(([v, text]) =>
    h("button", { class: "hb sm" + (f[key] === v ? " here" : ""), type: "button", "aria-pressed": f[key] === v ? "true" : "false",
      on: { click: () => { f[key] = v; redraw(); } } }, text)));
}

function toggle(text, key, hint, warn) {
  return h("button", { class: "hb sm" + (warn ? " warnbtn" : "") + (f[key] ? " here" : ""), type: "button", title: hint,
    "aria-pressed": f[key] ? "true" : "false", on: { click: () => { f[key] = !f[key]; redraw(); } } }, text);
}

function filterBar(nNoLabel) {
  if (!search) {
    search = h("input", { class: "srch", type: "search", placeholder: "Search name, label, who, program", "aria-label": "Search" });
    search.addEventListener("input", () => { f.q = search.value.trim(); redraw(); });
  }
  return h("div", { class: "fbar" },
    seg("Pi", [["all", "All"], ...PIS.map((p) => [p, short(p)])], "pi"),
    seg("Kind", KINDS, "kind"),
    h("div", { class: "seg" },
      toggle(`No label ${nNoLabel}`, "nolabel", "Only things nobody has labelled yet.", nNoLabel > 0),
      toggle("Show standard", "standard", "Desktop, .config, .cache, Pictures and other things every Raspberry Pi has. Labelled automatically.")),
    search);
}

function agentsPanel() {
  const cmd = `curl -s ${location.origin}/api/storage`;
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "For agents"), h("span", { class: "rule" })),
    h("div", { class: "body" },
      h("div", { class: "cmd" }, h("code", null, cmd),
        h("button", { class: "hb sm", type: "button", title: "Copy the command.",
          on: { click: () => navigator.clipboard.writeText(cmd).then(() => toast("Copied.", true), () => toast("Couldn't copy.")) } }, "Copy")),
      h("p", { class: "note" }, "The same list as JSON. Read it before copying a model to a Pi or deleting anything. Works from the tailnet only.")));
}

function rulesPanel() {
  const li = (t) => h("li", { class: "todo" }, t);
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Rules"), h("span", { class: "rule" })),
    h("div", { class: "body doc" }, h("ul", null,
      li(["Everything you put in a home folder or /opt gets a label: a folder's is ", h("code", null, ".label"),
        " inside it, a file's is ", h("code", null, "name.label"), " next to it."]),
      li(["Label lines: ", h("code", null, "what:"), " ", h("code", null, "who:"), " ", h("code", null, "used-by:"), " ",
        h("code", null, "kind:"), " (model, backup, code, data, other). One plain line also works."]),
      li("Keep 1 GB free on every Pi after a job's files are in."),
      li("Backups never on the machine they back up."),
      li("Delete only with a copy listed here, or the owner's OK."))));
}

// ------------------------------------------------------------------ render
function redraw() { sig = ""; if (last) render(last.root, last.ctx); }

export function render(root, ctx) {
  last = { root, ctx };
  load(false);
  const s = JSON.stringify([data && data.ts, err, f]);
  if (s === sig) return;
  sig = s;
  const hadFocus = document.activeElement === search;

  const rows = allRows();
  const rule = (data && data.copies_rule) || "name and size";
  const found = sorted(rows.filter(matches));
  const searching = f.pi !== "all" || f.kind !== "any" || f.nolabel || f.q;   // a search or filter shows every match
  const shown = searching || f.all ? found : found.slice(0, 25);
  const nNoLabel = rows.filter(unlabelled).length;
  const status = !data ? (err ? `Couldn't load the storage list: ${err}` : "Loading the storage list…") : null;

  const table = shown.length
    ? h("table", { class: "tbl" },
      h("thead", null, h("tr", null, h("th", null, "What"), h("th", null, "Pi"), h("th", { class: "sz" }, "Size ▾"),
        h("th", null, "Who"), h("th", null, "Used by"), h("th", { title: `Same thing on another Pi, matched by ${rule}.` }, "Copies"))),
      h("tbody", null, shown.map((r) => row(r, rule))))
    : h("div", { class: "empty" }, status || "Nothing matches these filters.");

  root.replaceChildren(h("div", { class: "stack storage" },
    h("section", { class: "pnl", "aria-label": "Free disk" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Free disk"), helpBtn("storage_disk"), h("span", { class: "rule" }),
        h("span", { class: "ctr", title: "Amber below 5 GB free: the largest per-Pi model slice needs about 4.4 GB plus 1 GB spare." },
          "amber under ", h("b", null, "5 GB"))),
      h("div", { class: "body disk" }, PIS.map(diskCard))),
    h("section", { class: "pnl files", "aria-label": "What is on the Pis" },
      h("div", { class: "ph" }, h("h2", { class: "lbl" }, "What is on the Pis"), helpBtn("storage_labels"), h("span", { class: "rule" }),
        h("span", { class: "ctr" }, h("b", null, String(shown.length)), ` of ${rows.length} shown`,
          f.standard ? "" : " · standard Pi folders hidden")),
      filterBar(nNoLabel),
      h("div", { class: "body" }, table,
        !searching && found.length > 25 ? h("button", { class: "hb sm", type: "button",
          on: { click: () => { f.all = !f.all; redraw(); } } }, f.all ? "Show the 25 largest" : `Show all (${found.length})`) : null,
        h("div", { class: "foot" }, "Every folder and file in a home folder or in /opt on each Pi, with no size cut-off. ",
          "Sizes are blocks on disk. \"Live\" means a running program has it open now. ",
          "Each Pi's agent sends its list every 10 minutes; a Pi goes grey after 25 minutes without one."))),
    h("div", { class: "side" }, agentsPanel(), rulesPanel())));
  if (hadFocus) { search.focus(); }
}
