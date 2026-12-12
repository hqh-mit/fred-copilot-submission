// Tests tab: who holds each Pi now, the running and waiting tests, the last 12 hours and the finished tests.
// Data: /api/state -> queue (fleet/hub/test_queue.py, docs/design-memos/test-queue/SPEC.md) and
// GET /api/queue/history. The page never holds a job's key: the runner that started a test holds it.
import { h, ago, clock, getJSON, post, toast } from "./util.js";
import { helpBtn } from "./help-tip.js";

const LLM = ["hung-pi", "isaac-pi", "baran-pi", "yoon-pi"];   // the four Pis that run the shared model
const STALE_S = 45;            // three missed 15 s beats: say "Stale" before the hub calls it Lost
const SPAN_S = 12 * 3600;      // the timeline window
const HIST_EVERY_MS = 30000;

const ui = { open: null, busy: null, days: 7, all: false };   // open: "stop:<id>" | "cancel:<id>"; busy: a key while a POST runs
let last = null;               // { root, ctx }
let base = { s: Date.now() / 1000, l: Date.now() };   // hub clock at the last poll, and when it arrived here
let mode = "";                 // "none" (older hub) or "queue"
const sigs = {};
let hist = null, histErr = null, histAt = 0, histLoading = false, histDays = 7, histSeen = "";

// ------------------------------------------------------------------ small helpers
const serverNow = () => base.s + (Date.now() - base.l) / 1000;
function redraw() { if (last) render(last.root, last.ctx); }
const isLLM = (pis) => LLM.every((p) => (pis || []).includes(p));
const word = (text, tone, title) => h("span", { class: `word ${tone}`, title: title || null }, text);
const chip = (text, title) => h("span", { class: "chip", title: title || null }, text);
const empty = (text) => h("div", { class: "empty" }, text);

function pisLabel(pis) {
  pis = pis || [];
  return isLLM(pis) ? ["LLM group", ...pis.filter((p) => !LLM.includes(p))] : pis;
}
function dur(s) {
  if (s == null || !isFinite(s)) return "—";
  s = Math.max(0, s);
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  const hrs = Math.floor(s / 3600), min = Math.round((s - hrs * 3600) / 60);
  return min ? `${hrs} h ${min} min` : `${hrs} h`;
}
const mins = (s) => (s == null ? "—" : s < 5400 ? `${Math.round(Math.max(0, s) / 60)} min` : dur(s));
function elapsed(s) {
  s = Math.max(0, Math.floor(s));
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  const p2 = (n) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p2(mm)}:${p2(ss)}` : `${mm}:${p2(ss)}`;
}
function shortLog(log) {
  if (!log) return "—";
  if (log.length <= 32) return log;
  return "…/" + log.split("/").filter(Boolean).slice(-3).join("/");
}
function unqueuedList(q) {
  const u = q.unqueued;
  if (Array.isArray(u)) return u;
  if (u && u.pi) return [u];
  return [];
}
const earlier = (j) => ((j.prev_took_s || []).length
  ? `ran ${j.prev_took_s.map((s) => (s < 5400 ? Math.round(s / 60) : dur(s))).join(", ")} min`.replace(/ h( \d+ min)? min$/, " h$1")
  : "first run");

// A number that moves between polls: the hub's time at the last poll plus the seconds since, on this page.
function live(from, fmt, cls) {
  return h("span", { class: "tq-live" + (cls ? " " + cls : ""), "data-from": String(from), "data-fmt": fmt }, liveText(from, fmt));
}
function liveText(from, fmt) {
  const s = serverNow() - Number(from);
  if (fmt === "clock") return elapsed(s);
  if (fmt === "ago") return ago(Math.max(0, s));
  return mins(s);
}
setInterval(() => {
  if (!last || last.root.hidden) return;
  for (const el of last.root.querySelectorAll(".tq-live")) el.textContent = liveText(el.dataset.from, el.dataset.fmt);
}, 1000);

// ------------------------------------------------------------------ actions
async function send(key, url, body, okText, what) {
  ui.busy = key; redraw();
  const r = await post(url, body);
  ui.busy = null; ui.open = null;
  toast(r.ok ? okText(r) : `${what}: ${r.error || "failed."}`, !!r.ok);
  redraw();
  if (last) last.ctx.refresh();
}
const stopJob = (j) => send("stop:" + j.id, "/api/queue/cancel", { id: j.id },
  () => `Stop sent for "${j.name}". The runner ends it at its next heartbeat, then runs its restore command.`, "Stop");
const cancelJob = (j) => send("cancel:" + j.id, "/api/queue/cancel", { id: j.id },
  () => `"${j.name}" left the line. Its runner exits.`, "Cancel");
const firstJob = (j) => send("first:" + j.id, "/api/queue/first", { id: j.id },
  () => `"${j.name}" is first in line.`, "Move first");
const setPause = (on) => send("pause", "/api/queue/pause", { on },
  (r) => (r.paused ? "Queue paused. Running tests carry on." : "Queue on. Waiting tests can start."), on ? "Pause" : "Resume");

function btn(label, cls, onClick, title, busyKey) {
  const busy = busyKey && ui.busy === busyKey;
  return h("button", { class: "hb sm" + (cls ? " " + cls : ""), type: "button", title: title || null,
    disabled: ui.busy ? true : null, on: { click: onClick } }, busy ? "Sending…" : label);
}
function toggle(key) { ui.open = ui.open === key ? null : key; redraw(); }

// ------------------------------------------------------------------ 1. On the Pis now
function heldCell(group, j) {
  const grp = group.length === LLM.length && isLLM(group);
  const many = group.length > 1;
  return h("div", { class: `cell held tq-span${group.length}`,
    title: grp ? `Held by one test: the four Pis that run the shared model. ${j.by ? "Started by " + j.by + "." : ""}`
      : `Held by the test "${j.name}"${j.by ? ", started by " + j.by : ""}.` },
    many ? h("div", { class: "pis" }, group.map((p) => h("span", null, p)))
      : h("div", { class: "pn" }, h("span", { class: "lamp" }), group[0]),
    h("div", { class: "what" }, grp ? word("LLM group", "amb") : null, grp ? " " : null, j.name, " · ",
      live(j.start_ts || serverNow(), "min"), j.stop_requested ? " · stopping" : null));
}
function freeCell(pi, p, u, d) {
  if (d) {
    return h("div", { class: "cell unq tq-span1",
      title: `Left dirty by "${d.job_name || "last test"}": ${d.reason || "not restored"}. `
        + "No queued test using this Pi will start until you fix it and press Resume." },
      h("div", { class: "pn" }, h("span", { class: "lamp" }), pi),
      h("div", { class: "what" }, word("Dirty", "red"), " · held"));
  }
  if (u) {
    return h("div", { class: "cell unq tq-span1",
      title: `No queued test holds ${pi}, but its 1-minute CPU load is ${u.load1} (from the fleet agent). `
        + "Something is running outside the queue: CPU load, not a known test." },
      h("div", { class: "pn" }, h("span", { class: "lamp" }), pi),
      h("div", { class: "what" }, h("span", { class: "a" }, "Busy, not queued"), ` · load ${Number(u.load1).toFixed(1)}`));
  }
  const st = p.status;
  const w = st === "offline" ? word("Offline", "red", "The fleet agent's last-will message arrived")
    : st === "stale" ? word("Stale", "grey", "No telemetry for over 10 s")
    : st === "unknown" ? word("No data", "grey", "No telemetry since the hub started") : null;
  return h("div", { class: "cell free tq-span1", title: `No queued test holds ${pi}.` },
    h("div", { class: "pn" }, h("span", { class: "lamp" }), pi),
    h("div", { class: "what" }, w || "Free"));
}
function stripPanel(s, q) {
  const order = s.order || [];
  const holder = {};
  for (const j of q.running || []) for (const p of j.pis || []) holder[p] = j;
  const unq = {};
  for (const u of unqueuedList(q)) unq[u.pi] = u;
  const dirty = q.dirty_pis || {};
  const dirtyKeys = Object.keys(dirty);
  const cells = [];
  for (let i = 0; i < order.length;) {
    const j = holder[order[i]];
    if (!j) { cells.push(freeCell(order[i], (s.pis || {})[order[i]] || {}, unq[order[i]], dirty[order[i]])); i++; continue; }
    let k = i;
    while (k + 1 < order.length && holder[order[k + 1]] === j) k++;
    cells.push(heldCell(order.slice(i, k + 1), j));
    i = k + 1;
  }
  const state = q.paused
    ? h("span", { class: "ctr", title: "Nothing new starts while paused; running tests carry on" },
      word("Paused", "amb"), q.paused_by ? ` by ${q.paused_by}` : null)
    : dirtyKeys.length
    ? h("span", { class: "ctr", title: `Held after dirty restore: ${dirtyKeys.join(", ")}. Fix and press Resume.` },
      word("Dirty", "red"), ` ${dirtyKeys.join(", ")}`)
    : h("span", { class: "ctr", title: "Nothing new starts while paused; running tests carry on" }, "Queue ", h("b", null, "on"));
  const canResume = q.paused || dirtyKeys.length > 0;
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "On the Pis now"), helpBtn("tests_queue"), h("span", { class: "rule" }), state,
      q.can_manage ? btn(canResume ? "Resume" : "Pause", "", () => setPause(!canResume),
        canResume ? "Let waiting tests start again (clears any dirty-Pi holds)."
          : "Nothing new starts while paused. Running tests carry on.", "pause") : null),
    h("div", { class: "strip" }, cells),
    h("div", { class: "strip-note" },
      "Amber: a queued test holds it. Striped: CPU busy with no queued test, or Pi held dirty after a failed restore."));
}

// ------------------------------------------------------------------ 2. Running
function runningJob(j, q) {
  const now = serverNow();
  const heard = now - (j.beat_ts || j.start_ts || now);
  const stale = heard > STALE_S;
  const lostMin = Math.round(((q.lost_s || {}).running || 180) / 60);
  const pis = j.pis || [];
  const open = ui.open === "stop:" + j.id;
  return h("div", { class: "job" + (stale ? " stale" : ""), "data-job": j.id },
    h("div", null,
      h("div", { class: "nm" }, j.name, stale ? " " : null, stale ? h("span", { class: "stalechip",
        title: `No heartbeat for over ${STALE_S} s. After ${lostMin} min of silence the test is marked Lost and its Pis are freed.` }, "Stale") : null,
        j.stop_requested ? " " : null, j.stop_requested ? word("Stopping", "amb",
          `${j.stopped_by ? j.stopped_by + " pressed Stop. " : ""}The runner ends the test at its next heartbeat.`) : null),
      h("div", { class: "by" }, [j.by, j.user, j.host ? `from ${j.host}` : null].filter(Boolean).join(" · ") || "—")),
    h("div", { class: "big", title: j.start_ts ? `Since the queue gave it the Pis at ${clock(j.start_ts)}` : null },
      j.start_ts ? live(j.start_ts, "clock") : "—", h("small", null, j.start_ts ? `started ${clock(j.start_ts)}` : "")),
    h("dl", { class: "kv" },
      h("dt", null, "Pis"), h("dd", null, isLLM(pis) ? [chip("LLM group", LLM.join(", ")),
        pis.filter((p) => !LLM.includes(p)).map((p) => chip(p)),
        h("span", { class: "m" }, LLM.map((p) => p.replace(/-pi$/, "")).join(", "))] : pis.map((p) => chip(p))),
      h("dt", null, "Now"), h("dd", { class: "tq-prog", title: "Last line of the test's progress file, sent with each heartbeat" },
        j.progress || h("span", { class: "d" }, "No progress line")),
      h("dt", null, "Heard"), h("dd", { class: stale ? "a" : null,
        title: `The runner reports every 15 s. After ${lostMin} minutes of silence the test is marked Lost and its Pis are freed.` },
        live(j.beat_ts || j.start_ts || now, "ago", "tq-heard")),
      h("dt", null, "Earlier"), h("dd", { title: "How long the last runs with the same name took (done or failed), from the queue's log" },
        (j.prev_took_s || []).length ? j.prev_took_s.map(dur).join(", ") : h("span", { class: "d" }, "First run")),
      h("dt", null, "Log"), h("dd", null, j.log ? h("span", { class: "mono" }, `${j.host ? j.host + ":" : ""}${j.log}`)
        : h("span", { class: "d" }, "Not given")),
      h("dt", null, "Afterwards"), h("dd", { title: "The runner runs this when the test ends, however it ends" },
        j.restore ? h("span", { class: "mono" }, j.restore) : h("span", { class: "d" }, "Nothing to restore"))),
    q.can_manage && !j.stop_requested ? h("div", { class: "acts" }, open
      ? h("div", { class: "confirm", role: "group", "aria-label": `Confirm stop of ${j.name}` },
        h("span", { class: "q" }, `Stop "${j.name}"? It is ${dur(now - (j.start_ts || now))} in. `,
          j.restore ? "The runner then runs its restore command." : "It has no restore command."),
        btn("Stop it", "stop", () => stopJob(j), "The runner sends SIGTERM to the test, then SIGKILL after 30 s.", "stop:" + j.id),
        btn("Keep running", "", () => toggle("stop:" + j.id)))
      : btn("Stop test", "", () => toggle("stop:" + j.id),
        "Two presses. Asks the runner to stop the test. It sends SIGTERM, then runs the 'afterwards' command.") ) : null);
}

// ------------------------------------------------------------------ 3. Waiting
function waitRow(j, q) {
  const open = ui.open === "cancel:" + j.id;
  const wf = (j.waiting_for || []).length ? `waiting for: ${j.waiting_for.join(", ")}`
    : q.paused ? "next, once the queue is resumed" : "starting now";
  return h("div", { class: "wrow" },
    h("div", { class: "pos", title: "Place in line" }, String(j.pos ?? "—")),
    h("div", null, h("div", { class: "nm" }, j.name),
      h("div", { class: "m" }, [j.by || j.user, j.host ? `from ${j.host}` : null].filter(Boolean).join(" · "))),
    h("div", { class: "wf" }, pisLabel(j.pis && j.pis.length ? j.pis : j.needs).map((p) => chip(p)),
      h("div", { class: "d" }, wf)),
    h("div", { class: "t", title: `Waited since ${clock(j.queued_ts)}. ${(j.prev_took_s || []).length
      ? "Earlier runs with this name took " + j.prev_took_s.map(dur).join(", ") + "." : "No earlier run with this name."}` },
      live(j.queued_ts, "min"), h("div", { class: "d" }, earlier(j))),
    h("div", { class: "end" },
      q.can_manage && j.pos > 1 ? btn("First", "", () => firstJob(j), "Move to the front of the line (operators and admins)", "first:" + j.id) : null,
      q.can_manage && !open ? btn("Cancel", "", () => toggle("cancel:" + j.id), "Two presses. Removes it from the line; the runner exits.") : null),
    open ? h("div", { class: "confirm", role: "group", "aria-label": `Confirm cancel of ${j.name}` },
      h("span", { class: "q" }, `Take "${j.name}" out of the line? Its runner exits without running anything.`),
      btn("Cancel it", "warnbtn", () => cancelJob(j), null, "cancel:" + j.id),
      btn("Keep waiting", "", () => toggle("cancel:" + j.id))) : null);
}

// ------------------------------------------------------------------ 4. Last 12 hours
const barCls = (j) => (j.status === "running" ? "running" : j.status === "done" ? "done"
  : j.status === "failed" ? "failed" : "stopped-lost");
function resultText(j) {
  if (j.status === "failed") return `failed (exit ${j.exit_code})`;
  if (j.status === "stopped") return j.stopped_by ? `stopped by ${j.stopped_by}` : "stopped";
  return j.status;
}
function timelineJobs(q, now) {
  const t0 = now - SPAN_S;
  return [...(q.running || []), ...(q.recent || [])].filter((j) => j.start_ts && (j.end_ts || now) > t0);
}
function timelinePanel(s, q) {
  const now = serverNow(), t0 = now - SPAN_S;
  const lanes = new Map();
  const add = (lane, j) => { if (!lanes.has(lane)) lanes.set(lane, []); lanes.get(lane).push(j); };
  for (const j of timelineJobs(q, now)) {
    const pis = j.pis || [], grp = isLLM(pis);
    if (grp) add("LLM group", j);
    for (const p of pis) if (!(grp && LLM.includes(p))) add(p, j);
  }
  const order = s.order || [];
  const names = [...(lanes.has("LLM group") ? ["LLM group"] : []), ...order.filter((p) => lanes.has(p)),
    ...[...lanes.keys()].filter((k) => k !== "LLM group" && !order.includes(k))];
  const pct = (x) => `${x.toFixed(2)}%`;
  const bar = (j) => {
    const a = Math.max(j.start_ts, t0), b = Math.min(j.end_ts || now, now);
    const w = Math.max(0.5, ((b - a) / SPAN_S) * 100);
    const l = Math.min(((a - t0) / SPAN_S) * 100, 100 - w);
    const took = j.status === "running" ? `${dur(now - j.start_ts)} so far` : dur((j.end_ts || now) - j.start_ts);
    return h("div", { class: `tq-bar ${barCls(j)}`, pctl: pct(l), pctw: pct(w),
      title: `${j.name} · ${resultText(j)} · ${took} · ${clock(j.start_ts)} to ${j.end_ts ? clock(j.end_ts) : "now"}`
        + `\n${pisLabel(j.pis).join(", ")}` }, j.name);
  };
  const ticks = [];
  const d = new Date(t0 * 1000);
  d.setMinutes(0, 0, 0);
  do d.setHours(d.getHours() + 1); while (d.getHours() % 3);
  for (; d.getTime() / 1000 < now - 0.08 * SPAN_S; d.setHours(d.getHours() + 3)) {
    ticks.push(h("span", { pctl: pct(((d.getTime() / 1000 - t0) / SPAN_S) * 100) }, clock(d.getTime() / 1000)));
  }
  ticks.push(h("span", { class: "end", pctl: "100%" }, "now"));
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Last 12 hours"), h("span", { class: "rule" }),
      h("span", { class: "ctr" }, `${clock(t0)} to now`)),
    names.length ? [
      h("div", { class: "tl" }, h("div"), h("div", { class: "axis" }, ticks),
        names.map((n) => [h("div", { class: "rn", title: n === "LLM group" ? LLM.join(", ") : null }, n),
          h("div", { class: "tq-lane" }, lanes.get(n).map(bar))])),
      h("div", { class: "legend" }, h("span", null, h("i", { class: "l1" }), "done"), h("span", null, h("i", { class: "l2" }), "running"),
        h("span", null, h("i", { class: "l3" }), "failed"), h("span", null, h("i", { class: "l4" }), "stopped or lost"),
        h("span", null, "Hover a bar for name, result and time. Rows for single Pis appear when a test held one alone."))]
      : empty("No tests in the last 12 hours."));
}

// ------------------------------------------------------------------ 5. Finished
function loadHistory(force) {
  if (histLoading || (!force && Date.now() - histAt < HIST_EVERY_MS)) return;
  histLoading = true;
  const days = ui.days;
  getJSON(`/api/queue/history?days=${days}`)
    .then((r) => {
      if (!r.ok) throw new Error(r.error || "The hub said no.");
      hist = r.jobs || []; histErr = null; histDays = days;
    })
    .catch((e) => { histErr = e.message; })
    .finally(() => { histAt = Date.now(); histLoading = false; redraw(); });
}

function dayLabel(ts, now) {
  const d = new Date(ts * 1000), today = new Date(now * 1000);
  const y = new Date(now * 1000); y.setDate(y.getDate() - 1);
  const wd = d.toLocaleDateString("en-GB", { weekday: "short" });
  const mon = d.toLocaleDateString("en-GB", { month: "short" });
  const pre = d.toDateString() === today.toDateString() ? "Today, " : d.toDateString() === y.toDateString() ? "Yesterday, " : "";
  return `${pre}${wd} ${d.getDate()} ${mon}`;
}

function resultWord(j, q) {
  const lostMin = Math.round(((q.lost_s || {}).running || 180) / 60);
  switch (j.status) {
    case "done": return word("Done", "teal", "The test's command ended with exit code 0");
    case "failed": return word(`Failed · ${j.exit_code}`, "red", `The test's command ended with exit code ${j.exit_code}`);
    case "stopped": return word("Stopped", "grey", `${j.stopped_by ? j.stopped_by + " pressed Stop" : "Stopped by Ctrl-C or SIGTERM"}`
      + `${j.end_ts ? " (ended " + clock(j.end_ts) + ")" : ""}.`);
    case "lost": return word("Lost", "grey", j.start_ts
      ? `The runner stopped reporting for ${lostMin} minutes. Its Pis were freed.`
      : "The runner stopped polling while it waited. It never ran.");
    case "cancelled": return word("Cancelled", "grey", "Cancelled while waiting; it never ran");
    default: return word(j.status || "?", "grey");
  }
}
function subLine(j) {
  const restoreBad = j.restored !== true && j.start_ts && ((j.restore && j.status === "lost") || j.restored === false);
  if (restoreBad) {
    return h("span", { class: "sub a", title: j.note || (j.status === "lost"
      ? "The runner was lost, so nobody knows if the restore command ran. Run it by hand if the service is down."
      : "The runner reported that the restore failed or left a Pi dirty.") },
      j.restore ? ["Not restored: run ", h("span", { class: "mono" }, j.restore)] : (j.note || "Not restored: Pi left dirty"));
  }
  if (j.status === "stopped") {
    return h("span", { class: "sub" }, j.stopped_by ? `stopped by ${j.stopped_by}` : "stopped by the runner",
      j.restore && j.restored === true ? " · restore command ran" : null);
  }
  if (j.status === "cancelled") return h("span", { class: "sub" }, `cancelled${j.stopped_by ? " by " + j.stopped_by : ""} while waiting`);
  const who = [j.by, j.user && j.user !== j.by ? j.user : null].filter(Boolean).join(" · ");
  return who ? h("span", { class: "sub" }, who) : null;
}
function took(j) {
  if (!j.start_ts) return "—";
  if (j.status === "lost") return `≥ ${mins((j.beat_ts || j.end_ts) - j.start_ts)}`;
  return dur(j.end_ts - j.start_ts);
}

function finishedPanel(q) {
  const now = serverNow();
  const jobs = hist || [];
  const shown = ui.all ? jobs : jobs.slice(0, 15);
  const rows = [];
  let lastDay = "";
  for (const j of shown) {
    const ts = j.end_ts || j.start_ts || j.queued_ts;
    const dk = new Date(ts * 1000).toDateString();
    if (dk !== lastDay) { lastDay = dk; rows.push(h("tr", { class: "day" }, h("td", { colspan: "7" }, dayLabel(ts, now)))); }
    rows.push(h("tr", { title: j.note || null },
      h("td", null, resultWord(j, q)),
      h("td", null, j.name, subLine(j)),
      h("td", { class: "o2" }, pisLabel(j.pis && j.pis.length ? j.pis : j.needs).join(", ")),
      h("td", { class: "mono" }, j.start_ts ? clock(j.start_ts) : "—"),
      h("td", { class: "t", title: j.status === "lost" ? "At least this long: until its last heartbeat" : null }, took(j)),
      h("td", { class: "t o2" }, mins((j.start_ts || j.end_ts) - j.queued_ts)),
      h("td", { class: "o1" }, j.log ? h("span", { class: "mono d", title: `${j.host ? j.host + ":" : ""}${j.log}` }, shortLog(j.log))
        : h("span", { class: "d" }, "—"))));
  }
  const body = hist == null
    ? empty(histErr ? `Couldn't load the finished tests: ${histErr}` : "Loading the finished tests…")
    : !jobs.length ? empty(`No finished tests in the last ${histDays} days.`)
    : h("table", { class: "tq-tbl" },
      h("thead", null, h("tr", null, h("th", null, "Result"), h("th", null, "Test"), h("th", { class: "o2" }, "Pis"),
        h("th", null, "Started"),
        h("th", { class: "t", title: "From the queue giving it the Pis to the runner reporting the end" }, "Took"),
        h("th", { class: "t o2", title: "Time in line before it started" }, "Waited"), h("th", { class: "o1" }, "Log"))),
      h("tbody", null, rows));
  return h("section", { class: "pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Finished"), h("span", { class: "rule" }),
      h("span", { class: "ctr" }, `last ${histDays} days`, hist ? [" · ", h("b", null, String(jobs.length)), " tests"] : null)),
    body,
    histErr && hist ? h("div", { class: "note a" }, `Couldn't refresh: ${histErr}`) : null,
    h("div", { class: "more" },
      jobs.length > 15 ? h("button", { class: "hb sm", type: "button", on: { click: () => { ui.all = !ui.all; redraw(); } } },
        ui.all ? "Show the latest 15" : `Show all (${jobs.length})`) : null,
      h("button", { class: "hb sm", type: "button", disabled: histLoading ? true : null,
        on: { click: () => { ui.days = ui.days === 7 ? 30 : 7; loadHistory(true); redraw(); } } },
        histLoading && ui.days !== histDays ? "Loading…" : ui.days === 7 ? "Show 30 days" : "Show 7 days"),
      h("span", { class: "d" }, "Kept 30 days on host-pi.")));
}

// ------------------------------------------------------------------ tab
function skeleton(root) {
  for (const k of Object.keys(sigs)) delete sigs[k];
  root.replaceChildren(h("div", { class: "tq" },
    h("div", { class: "tq-strip" }),
    h("div", { class: "tq-cols" },
      h("section", { class: "pnl" },
        h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Running"), h("span", { class: "rule" }), h("span", { class: "ctr tq-rc" })),
        h("div", { class: "tq-run" }), empty("Nothing running.")),
      h("section", { class: "pnl" },
        h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Waiting"), h("span", { class: "rule" }), h("span", { class: "ctr tq-wc" })),
        h("div", { class: "tq-wait" }), empty("Nobody waiting."))),
    h("div", { class: "tq-time" }),
    h("div", { class: "tq-done" })));
}
function put(root, sel, key, sig, build) {
  if (sigs[key] === sig) return;
  sigs[key] = sig;
  root.querySelector(sel).replaceChildren(build());
}
const noBeat = (j) => { const { beat_ts, progress, ...rest } = j; return rest; };

export function render(root, ctx) {
  last = { root, ctx };
  const s = ctx.state;
  const q = s.queue;
  base = { s: typeof s.now === "number" ? s.now : Date.now() / 1000, l: Date.now() };
  if (!q) {
    if (mode !== "none") {
      mode = "none";
      root.replaceChildren(h("div", { class: "tq" }, h("section", { class: "pnl" },
        h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Tests"), h("span", { class: "rule" })),
        empty("This hub has no test queue yet."))));
    }
    return;
  }
  if (mode !== "queue" || !root.querySelector(".tq-strip")) { mode = "queue"; skeleton(root); }
  const running = q.running || [], waiting = q.waiting || [];
  const now = serverNow();

  // Something started or ended since the last history load: load it again.
  const seen = JSON.stringify([running.map((j) => j.id), waiting.map((j) => j.id), (q.recent || []).length]);
  if (seen !== histSeen) { histSeen = seen; loadHistory(hist != null); } else loadHistory(false);

  put(root, ".tq-strip", "strip", JSON.stringify([s.order, running.map((j) => [j.id, j.name, j.pis, j.start_ts, j.stop_requested]),
    unqueuedList(q), (s.order || []).map((p) => ((s.pis || {})[p] || {}).status), q.paused, q.paused_by, q.dirty_pis, q.can_manage, ui.busy]),
  () => stripPanel(s, q));

  root.querySelector(".tq-rc").replaceChildren(h("b", null, String(running.length)));
  root.querySelector(".tq-run + .empty").hidden = running.length > 0;
  ctx.keyed(root.querySelector(".tq-run"), running.map((j) => ({ key: j.id,
    sig: JSON.stringify([noBeat(j), now - (j.beat_ts || now) > STALE_S, q.can_manage, q.lost_s, ui.open, ui.busy]),
    build: () => runningJob(j, q) })));
  for (const j of running) {     // heartbeat and progress change every beat: patch them, keep an open confirm intact
    const el = root.querySelector(`.tq-run [data-job="${j.id}"]`);
    if (!el) continue;
    const hd = el.querySelector(".tq-heard");
    if (hd && j.beat_ts) { hd.dataset.from = String(j.beat_ts); hd.textContent = liveText(j.beat_ts, "ago"); }
    const pg = el.querySelector(".tq-prog");
    if (pg && pg.dataset.v !== String(j.progress)) {
      pg.dataset.v = String(j.progress);
      pg.replaceChildren(j.progress || h("span", { class: "d" }, "No progress line"));
    }
  }

  root.querySelector(".tq-wc").replaceChildren(h("b", null, String(waiting.length)), " in line");
  root.querySelector(".tq-wait + .empty").hidden = waiting.length > 0;
  ctx.keyed(root.querySelector(".tq-wait"), waiting.map((j) => ({ key: j.id,
    sig: JSON.stringify([noBeat(j), q.can_manage, q.paused, ui.open, ui.busy]), build: () => waitRow(j, q) })));

  put(root, ".tq-time", "time", JSON.stringify([timelineJobs(q, now).map((j) => [j.id, j.name, j.status, j.start_ts, j.end_ts,
    j.pis, j.stopped_by, j.exit_code]), Math.floor(now / 60), s.order]), () => timelinePanel(s, q));

  put(root, ".tq-done", "done", JSON.stringify([hist, histErr, histDays, ui.days, ui.all, histLoading, q.lost_s,
    new Date(now * 1000).toDateString()]), () => finishedPanel(q));
}

// The count on the tab button: "running·waiting", or null when the queue is idle.
export function badge(state) {
  const q = state && state.queue;
  if (!q) return null;
  const r = (q.running || []).length, w = (q.waiting || []).length;
  const dirtyN = Object.keys(q.dirty_pis || {}).length;
  if (!r && !w && !dirtyN) return null;
  const warn = q.paused || dirtyN > 0;
  return { text: dirtyN && !r && !w ? "!" : `${r}·${w}`,
    title: `${r} running · ${w} waiting${q.paused ? " · queue paused" : ""}${dirtyN ? ` · ${dirtyN} dirty Pi` : ""}`,
    cls: warn ? "a" : "" };
}
