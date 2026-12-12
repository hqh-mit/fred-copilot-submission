// Advisor tab (Tier 3): centered hero composer that smoothly docks to the bottom once asked,
// live tool-call trace, live thought/token stream from the 4-Pi cluster, model buttons, human-gated proposals,
// Recent 2 Hz Runs input view, and Active Tier 2 Fast Rules sidebar.
import { h, getJSON, post, toast, clock, ago } from "./util.js";
import { helpBtn } from "./help-tip.js";
import { dictateButton } from "./dictate.js";
import { modelPicker, modelName } from "./model-picker.js";
import { modelTools } from "./model-tools.js";

const CONFIRM_MS = 5000;
const RUNS_REFRESH_MS = 10000;
const PRESETS = [
  "Compare all 4 FrEDs: is this one-machine drift or a fleet-wide issue?",
  "Diagnose the latest 2 Hz run and propose a verified Tier 2 fast rule.",
  "Cross-check operator notes against heater duty, fan, and diameter.",
];
// With anything but the 27B loaded the Advisor only looks things up (decision of 7 Dec; the hub enforces it).
const LOOKUPS = [
  "What is each FrED's temperature and state right now?",
  "What happened on the fleet in the last hour?",
  "Which Tier 2 rules are active?",
];
const SCOPE = {
  one: ["One machine", "amb", "The model's call: the problem belongs to one machine"],
  fleet: ["Whole fleet", "amb", "The model's call: the problem is on every machine"],
  none: ["No problem", "", "The model found nothing that needs doing"],
  unclear: ["Unclear", "grey", "The model did not say whether this is one machine or the fleet"],
};

let shell = null;
let sig = "";
let sideSig = "";
const HOW_KEY = "fred-t3-how";   // whether "How it got there" is open, kept across redraws and reloads
let asking = false;
let forceHero = false;       // lets operator click "New prompt" to smoothly re-center before a demo take
let think = false;           // "Thinking" button: off until someone asks for it, off again after a reload
const confirm = {};          // item id -> timer
const ruleConfirm = {};      // rule id -> timer
const busy = {};             // item id -> true
const ruleBusy = {};         // rule id -> true
let runsCache = { at: 0, loading: false, runs: [] };
let last = null;
let name = "27B";            // the model on the Pis now (set on every render)
let lookupRule = false;      // the hub sends lookup_only: true only if it restricts small models to look-ups
const lookupOnly = () => lookupRule && name !== "27B";

function redraw() { if (last) { sig = ""; sideSig = ""; render(last.root, last.ctx); } }
const say = (r, fallback) => (r && (r.error || r.note)) || fallback;
const T3_HELP = {
  "Steps": "tier3_tools",
  "Live Thought Stream": "tier3_stream",
  "Diagnosis": "tier3_diagnosis",
  "Lookup": "tier3_diagnosis",
  "Proposed changes": "tier3_proposals",
  "Active Tier 2 Fast Rules": "tier3_rules",
  "Recent 2 Hz Runs (Model Input)": "tier3_runs",
};
const panel = (title, ...kids) => h("section", { class: "pnl" },
  h("div", { class: "ph" }, h("h2", { class: "lbl" }, title), T3_HELP[title] ? helpBtn(T3_HELP[title]) : null, h("span", { class: "rule" }), kids.shift() || null), ...kids);

function loadRuns(force = false) {
  const now = Date.now();
  if (runsCache.loading || (!force && now - runsCache.at < RUNS_REFRESH_MS)) return;
  runsCache.loading = true;
  getJSON("/api/core/rules")
    .then((d) => {
      runsCache = { at: Date.now(), loading: false, runs: Array.isArray(d.recent_runs) ? d.recent_runs : [] };
      redraw();
    })
    .catch(() => { runsCache.loading = false; });
}

// ------------------------------------------------------------------ actions
async function ask(ctx, presetText = null) {
  if (presetText != null && shell) shell.note.value = presetText;
  if (shell) shell.mic.cancel();
  asking = true;
  forceHero = false;
  redraw();
  const r = await post("/api/tier3/run", { note: shell ? shell.note.value : "", think });
  asking = false;
  if (r.ok) {
    if (shell) shell.note.value = "";
    loadRuns(true);
  } else {
    toast(`${name} Advisor: ${say(r, "could not start.")}`);
  }
  ctx.refresh();
}

async function askAgain(run, ctx) {
  if (asking) return;
  asking = true;
  const r = await post("/api/tier3/run", { note: run.note || "", think: !!run.think });
  asking = false;
  if (!r.ok) toast(`${name} Advisor: ${say(r, "could not start.")}`);
  ctx.refresh();
}

async function decide(run, item, approve, ctx) {
  clearTimeout(confirm[item.id]); delete confirm[item.id];
  busy[item.id] = true; redraw();
  const r = await post("/api/tier3/decide", { run: run.id, item: item.id, approve });
  delete busy[item.id];
  if (!approve) { if (!r.ok) toast(say(r, "Could not dismiss.")); }
  else if (item.kind === "setting") toast(r.ok ? say(r, "Recorded.") : say(r, "Could not approve."), !!r.ok);
  else if (item.kind === "rule") toast(r.ok ? say(r, "Rule graduated to Tier 2!") : say(r, "Could not approve rule."), !!r.ok);
  else toast(r.ok ? `${item.label} on ${item.pi}: ${say(r, "done.")}` : `${item.label} on ${item.pi}: ${say(r, "failed.")}`, !!r.ok);
  ctx.refresh();
}

function firstPress(item) {
  confirm[item.id] = setTimeout(() => { delete confirm[item.id]; redraw(); }, CONFIRM_MS);
  redraw();
}

function firstRuleRemove(id) {
  ruleConfirm[id] = setTimeout(() => { delete ruleConfirm[id]; redraw(); }, CONFIRM_MS);
  redraw();
}

async function removeRule(id, ctx) {
  clearTimeout(ruleConfirm[id]); delete ruleConfirm[id];
  ruleBusy[id] = true; redraw();
  const r = await post("/api/core/rules/remove", { id });
  delete ruleBusy[id];
  toast(r.ok ? `Removed Tier 2 rule ${id}.` : say(r, "Could not remove rule."), !!r.ok);
  ctx.refresh();
}

// ------------------------------------------------------------------ pieces
function modelLine(t3) {
  const m = t3.model || {};
  const where = `dllama-api at ${m.url || "?"}, checked every 30 s`;
  if (t3.models && t3.models.job) return h("span", { class: "word grey", title: where }, "Switching");
  if (t3.latest && t3.latest.status === "running") {
    const tps = t3.latest.tok_per_s ? ` · ${t3.latest.tok_per_s} tok/s` : "";
    const writing = t3.latest.tokens_out > 0;
    return h("span", { class: "ctr", title: writing ? `Live from the ${name} model` : "The model sends nothing while it reads" },
      h("span", { class: "spin" }), writing ? ` Answering${tps}` : " Reading the question");
  }
  if (m.ok) return h("span", { class: "ctr", title: `${where}. Last check ${ago(Date.now() / 1000 - m.checked)}.` },
    h("span", { class: "lamp" }), ` 4× rPi-4 · ${name} Ready`);
  if (m.ok === false) return h("span", { class: "word red", title: `${where}. Not answering: is the cluster started?` }, "Cluster Offline");
  return h("span", { class: "word grey", title: where }, "Not checked");
}

function buildShell(root, ctx) {
  const note = h("input", {
    type: "text", maxlength: "1000", "aria-label": "Ask the FrEDge Advisor",
    placeholder: "Ask about a fault, a note or drift…",
    on: { keydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !askBtn.disabled) { e.preventDefault(); ask(ctx); } } },
  });
  const mic = dictateButton(note);
  const askBtn = h("button", { class: "hb pri", type: "button", on: { click: () => ask(ctx) } }, "Ask");
  const thinkBtn = h("button", {
    class: "hb t3-think", type: "button", "aria-pressed": String(think),
    title: "Off: the model answers straight away. On: it reasons first, which takes much longer.",
    on: { click: () => {
      think = !think;
      thinkBtn.setAttribute("aria-pressed", String(think));
      thinkBtn.textContent = think ? "Thinking on" : "Thinking off";
    } },
  }, think ? "Thinking on" : "Thinking off");
  const centerBtn = h("button", {
    class: "hb sm", type: "button", title: "Center the prompt for a clean new question",
    on: { click: () => { forceHero = true; redraw(); setTimeout(() => note.focus(), 60); } },
  }, "New prompt");
  const modelSlot = h("span", { class: "t3-model" });
  const chip = (txt) => h("button", {
    class: "t3-chip", type: "button",
    on: { click: () => { note.value = txt; note.focus(); } },
  }, txt);
  const chips = h("div", { class: "t3-chips" });
  const only = h("span", { class: "word grey", title: "The 4B only looks things up. Diagnosis and proposals need the 27B: press it above." }, "Lookup only");
  const heroRuns = h("div", { class: "t3-hero-runs" });
  const picker = modelPicker(() => ctx.refresh());
  const tools = modelTools();

  const heroHead = h("div", { class: "t3-hero-head" },
    h("div", { class: "t3-hero-kicker" }, "Self-Improving FrEDge Loop · Slow Teacher"),
    h("h1", { class: "t3-hero-title" }, "FrEDge Advisor"),
    h("p", { class: "t3-hero-sub" },
      "Reasons across all 4 FrEDs, 2 Hz extrusion logs, and operator notes on your local 4-Pi cluster — then auto-verifies new <1 ms Tier 2 rules before you approve."));

  const composerHeadRight = h("span", { class: "t3-comp-right" }, only, modelSlot, centerBtn);
  const composerPnl = h("section", { class: "pnl t3-composer-pnl" },
    h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Ask the Advisor"), helpBtn("tier3_overview"), h("span", { class: "rule" }), composerHeadRight),
    picker.el,
    h("div", { class: "t3-ask" }, note, mic.el, thinkBtn, askBtn),
    chips,
    h("p", { class: "t3-src" }, "Runs by itself: read the fleet → read run logs → ask the model → check proposals → replay check."),
    tools.el);

  const composerWrap = h("div", { class: "t3-composer-wrap" }, heroHead, composerPnl, heroRuns);
  const body = h("div", { class: "t3-body stack" });
  const side = h("div", { class: "stack t3-side" });
  const work = h("div", { class: "t3-work" }, body, side);
  const stage = h("div", { class: "t3-stage is-hero" }, work, composerWrap);

  root.replaceChildren(stage);
  return { root, stage, chips, chip, only, picker, tools, mic, note, askBtn, centerBtn, modelSlot, composerWrap, composerPnl, heroRuns, work, body, side };
}

function stepDur(st, now) {
  if (!st.started) return "";
  const end = st.finished || now;
  const s = Math.max(0, end - st.started);
  return s < 10 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`;
}

function tracePanel(run, now) {
  const trace = (run && Array.isArray(run.trace)) ? run.trace : [];
  if (!trace.length) return null;
  const doneN = trace.filter((t) => t.status === "done").length;
  const head = h("span", { class: "ctr" },
    run.status === "running" ? h("span", { class: "spin" }) : null,
    ` ${doneN}/${trace.length} done`);
  return panel("Steps", head,
    h("ul", { class: "t3-trace" }, ...trace.map((st) => h("li", { class: `t3-step ${st.status || ""}` },
      h("div", { class: "t3-step-row" },
        st.status === "running" ? h("span", { class: "spin" }) : h("span", { class: "t3-step-dot" }),
        h("span", { class: "t3-step-lbl", title: st.tool ? `Tool: ${st.tool}` : null }, st.label || st.tool || "step"),
        h("span", { class: "t3-step-sum" }, `${st.summary || (st.status === "running" ? "running…" : "")} · ${stepDur(st, now)}`)),
      st.detail ? h("details", { class: "t3-step-det" }, h("summary", null, "Output"), h("pre", null, st.detail)) : null))));
}

function streamPanel(run, now) {
  if (!run || run.lookup || run.withdrawn) return null;     // the hub sends none of a small model's raw words
  const running = run.status === "running";
  const thought = run.stream_thought || "";
  const output = run.stream_output || "";
  if (!running && !thought && !output) return null;

  const elapsed = run.model_start ? Math.max(0, (run.model_end || now) - run.model_start) : 0;
  const metaBits = [];
  if (run.tokens_out) metaBits.push(`${run.tokens_out} tok`);
  if (run.tok_per_s) metaBits.push(`${run.tok_per_s} tok/s`);
  if (elapsed > 0) metaBits.push(`${Math.round(elapsed)} s`);
  const head = h("span", { class: "ctr" },
    running ? h("span", { class: "spin" }) : null,
    metaBits.length ? " " + metaBits.join(" · ") : (running ? " waiting for first token…" : ""));

  const boxes = [];
  if (thought || (running && !output)) {
    const pre = h("pre", { class: "t3-stream-pre" },
      thought || "Reading the question across 4× rPi-4 nodes. Nothing shows until it has read it all.",
      running && !output ? h("span", { class: "t3-cursor" }) : null);
    boxes.push(h("div", { class: "t3-stream-box thought" },
      h("div", { class: "t3-stream-hdr" }, thought || run.think ? "Thought Stream" : "Waiting", running && !output ? " · live" : ""), pre));
  }
  if (output) {
    const pre = h("pre", { class: "t3-stream-pre" }, output, running ? h("span", { class: "t3-cursor" }) : null);
    boxes.push(h("div", { class: "t3-stream-box output" },
      h("div", { class: "t3-stream-hdr" }, "Structured Output Stream", running ? " · live" : ""), pre));
  }

  return panel("Live Thought Stream", head, h("div", { class: "t3-stream-grid" }, ...boxes));
}

function latestPanel(run, t3) {
  if (!run) return null;
  const title = run.lookup ? "Lookup" : "Diagnosis";
  if (run.status === "running") {
    const s = Math.max(0, Math.round(last.ctx.state.now - run.started));
    return panel(title, null,
      h("div", { class: "t3-state" }, h("span", { class: "spin" }), ` ${run.stage || "Working"} · ${s} s`),
      run.note ? h("p", { class: "t3-src" }, `Your prompt: ${run.note}`) : null);
  }
  if (run.status === "error") {
    return panel(title, h("span", { class: "word red" }, "Error"),
      h("div", { class: "note r" }, run.error || "Failed."),
      run.note ? h("p", { class: "t3-src" }, `Your prompt: ${run.note}`) : null,
      t3.can_run ? h("button", { class: "hb pri t3-again", type: "button", title: "Sends the same question again, with the fleet data as it is now.",
        on: { click: () => askAgain(run, last.ctx) } }, "Ask again") : null,
      meta(run), raw(t3));
  }
  const sum = run.summary || {};
  const asked = run.note ? h("p", { class: "t3-src" }, `Your prompt: ${run.note}`) : null;
  if (run.withdrawn) {
    return panel("Diagnosis", h("span", { class: "word grey" }, "Withdrawn"),
      h("p", { class: "t3-src" }, `A ${run.model} answer. Small models may not diagnose under this rule.`), asked, meta(run));
  }
  if (run.lookup) {
    return panel("Lookup", sum.needs_27b ? h("span", { class: "word amb", title: "Press 27B above, then ask again." }, "Needs 27B") : null,
      h("p", { class: "t3-diag" }, sum.answer || "No answer from this model."), asked, meta(run),
      (run.rejected || []).length ? h("p", { class: "t3-src" }, "Suggestions from this model were dropped.") : null);
  }
  const sc = SCOPE[sum.scope] || SCOPE.unclear;
  return panel("Diagnosis", h("span", { class: "word" + (sc[1] ? " " + sc[1] : ""), title: sc[2] }, sc[0]),
    h("p", { class: "t3-diag" }, sum.diagnosis || "The model gave no diagnosis."),
    sum.learning_note ? h("p", { class: "t3-src" }, `Learning note: ${sum.learning_note}`) : null,
    run.note ? h("p", { class: "t3-src" }, `Your prompt: ${run.note}`) : null,
    meta(run));
}

function meta(run) {
  const secs = run.model_start && run.model_end ? Math.round(run.model_end - run.model_start) : null;
  return h("div", { class: "t3-meta" },
    h("span", null, "Asked by ", h("b", null, run.user)),
    h("span", null, clock(run.started)),
    run.model ? h("span", null, h("b", null, run.model)) : null,
    h("span", null, "Thinking ", h("b", null, run.think ? "on" : "off")),
    secs != null ? h("span", { title: "Inference start to end, measured by the hub" }, "Model ", h("b", null, `${secs} s`)) : null,
    run.tok_per_s ? h("span", { title: "Writing speed, from the first token written" }, h("b", null, `${run.tok_per_s}`), " tok/s") : null);
}

function raw(t3) {
  return t3.latest_raw ? h("details", { class: "t3-more" }, h("summary", null, "Model's raw answer"), h("pre", null, t3.latest_raw)) : null;
}

function ruleSummary(rule) {
  if (!rule || !Array.isArray(rule.when_all)) return "";
  return `${rule.when_all.map((c) => `${c.metric} ${c.op} ${c.value}`).join(" & ")} · ${rule.window_s} s`;
}

// What a proposal would do: the words, its tag and (rules) the condition.
function whatOf(it) {
  if (it.kind === "setting") {
    return { words: [it.label, " ", h("span", { class: "num" }, `${it.value} ${it.unit}`)],
      tag: h("span", { class: "t3-tag", title: "Updates fred-core desired setpoints if connected; otherwise records a note." },
        it.applied_to_core ? "fred-core" : "next run") };
  }
  if (it.kind === "rule") {
    const r = it.rule || {};
    const ver = it.verification;
    const tag = ver && ver.badge
      ? h("span", { class: "t3-tag " + (ver.passed ? "ok" : "fail"),
          title: ver.passed ? "Replay check passed on stored runs." : "Blocked: false alarms on healthy runs." }, ver.badge)
      : h("span", { class: "t3-tag" }, "tier 2 rule");
    return { words: [r.id || it.label, " → ", h("span", { class: "num" }, r.action || "")], tag,
      cond: h("span", { class: "t3-cond" }, ruleSummary(r)) };
  }
  return { words: [it.label], tag: it.action === "start_app" ? h("span", { class: "t3-tag vio",
    title: "The stock app is not used. To start a FrED, use the host-pi screen." }, "start on host-pi") : null };
}

// Proposals that do the same thing on different FrEDs. Each FrED keeps its own row and its own buttons.
function sameAs(it) {
  const r = it.rule || {};
  return JSON.stringify([it.kind, it.action, it.name, it.value, r.id, r.action, ruleSummary(r)]);
}

// shared: what the group heading already says (null for a proposal on its own).
function itemRow(run, it, t3, ctx, shared = null) {
  const w = whatOf(it);
  const own = !shared ? [w.words, w.tag, w.cond] : [shared.tag ? null : w.tag];
  const why = shared && shared.why ? null : it.why;

  let end;
  if (busy[it.id] || it.status === "sending") end = h("span", { class: "t3-res" }, h("span", { class: "spin" }), " Sending…");
  else if (it.status === "rejected") end = h("span", { class: "t3-res r", title: it.result || "Blocked by replay check" }, "Blocked");
  else if (it.status !== "pending") {
    const word = { done: "Done", failed: "Failed", approved: "Approved", dismissed: "Dismissed" }[it.status] || it.status;
    end = h("span", { class: "t3-res" + (it.status === "failed" ? " r" : ""), title: it.result || null }, `${word} · ${it.by || "?"}`);
  } else if (!t3.can_decide) end = h("span", { class: "t3-res", title: "Operators and admins approve" }, "Waiting");
  else {
    const armed = !!confirm[it.id];
    end = h("span", { class: "t3-btns" },
      it.action === "start_app" ? null : h("button", { class: "hb sm" + (armed ? " warnbtn" : ""), type: "button",
        on: { click: () => (armed ? decide(run, it, true, ctx) : firstPress(it)) } },
        armed ? "Press again to approve" : (it.kind === "rule" ? "Approve & Graduate" : "Approve")),
      h("button", { class: "hb sm", type: "button", on: { click: () => decide(run, it, false, ctx) } }, "Dismiss"));
  }
  return h("li", { class: "t3-item " + it.status },
    h("span", { class: "t3-pi" }, it.pi),
    h("span", { class: "t3-what" }, own, why ? h("span", { class: "t3-why" }, why) : null,
      it.result && (it.status === "failed" || it.status === "rejected" || it.kind === "setting" || it.kind === "rule" || it.result !== "Done.") && it.status !== "pending"
        ? h("span", { class: "t3-why" + (it.status === "failed" || it.status === "rejected" ? " r" : "") }, it.result) : null,
      it.reply ? h("details", { class: "t3-more" }, h("summary", null, "What the machine sent back"), h("pre", null, it.reply)) : null),
    end);
}

function groupRow(run, items, t3, ctx) {
  if (items.length === 1) return itemRow(run, items[0], t3, ctx);
  const first = whatOf(items[0]);
  const same = (f) => items.every((it) => f(it) === f(items[0]));
  const shared = { tag: same((it) => (whatOf(it).tag || {}).textContent), why: same((it) => it.why) };
  return h("li", { class: "t3-group" },
    h("div", { class: "t3-group-head" }, h("span", { class: "t3-what" }, first.words, shared.tag ? first.tag : null, first.cond,
      shared.why && items[0].why ? h("span", { class: "t3-why" }, items[0].why) : null)),
    h("ul", { class: "t3-items" }, items.map((it) => itemRow(run, it, t3, ctx, shared))));
}

function proposalsPanel(run, t3, ctx) {
  if (!run || run.status !== "done" || run.lookup) return null;
  const items = run.items || [], refused = run.rejected || [];
  const waiting = items.filter((i) => i.status === "pending").length;
  const groups = new Map();
  for (const it of items) { const k = sameAs(it); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(it); }
  const head = h("span", { class: "ctr" }, h("b", null, String(waiting)), " waiting · ", h("b", null, String(items.length - waiting)), " decided");
  return panel("Proposed changes", head,
    items.length ? h("ul", { class: "t3-items" }, [...groups.values()].map((g) => groupRow(run, g, t3, ctx)))
      : h("div", { class: "empty" }, "The model proposed nothing."),
    refused.length ? h("details", { class: "t3-more" }, h("summary", null, `${refused.length} refused by safety checks`),
      h("ul", null, refused.map((x) => h("li", null, `${x.what}: ${x.reason}`)))) : null,
    raw(t3));
}

function activeRulesPanel(ctx, canDecide) {
  const rules = (ctx.state.core && ctx.state.core.learned_rules) || [];
  const head = h("span", { class: "ctr" }, h("b", null, String(rules.length)), " active (<1 ms)");
  return panel("Active Tier 2 Fast Rules", head,
    rules.length ? h("ul", { class: "t3-rules-list" }, ...rules.map((r) => {
      const armed = !!ruleConfirm[r.id];
      const del = canDecide ? h("button", {
        class: "hb sm t3-rule-del" + (armed ? " warnbtn" : ""), type: "button",
        disabled: !!ruleBusy[r.id],
        on: { click: () => (armed ? removeRule(r.id, ctx) : firstRuleRemove(r.id)) },
      }, ruleBusy[r.id] ? "…" : (armed ? "Confirm remove" : "Remove")) : null;
      return h("li", { class: "t3-rule-card" },
        h("div", { class: "t3-rule-top" },
          h("span", { class: "t3-rule-id" }, r.id),
          h("span", null, "→"),
          h("span", { class: "t3-rule-act" }, r.action),
          del),
        h("div", { class: "t3-rule-cond" }, ruleSummary(r)),
        r.reason ? h("div", { class: "t3-rule-why" }, r.reason) : null);
    })) : h("div", { class: "empty" }, "No graduated Tier 2 rules yet. Approve a verified rule proposal to graduate it here."));
}

function recentRunsPanel() {
  const runs = runsCache.runs || [];
  const head = h("span", { class: "ctr" }, h("b", null, String(runs.length)), " stored");
  return panel("Recent 2 Hz Runs (Model Input)", head,
    runs.length ? h("ul", { class: "t3-runs-list" }, ...runs.slice(0, 4).map((r) => h("li", { class: "t3-run-card" },
      h("div", { class: "t3-run-top" },
        h("span", { class: "t3-rule-id" }, r.pi || "?"),
        h("span", { class: "t3-src-pill" + (r.synthetic ? " sim" : "") }, r.synthetic ? "SIMULATED" : "PHYSICAL"),
        h("span", { class: "t3-step-sum" }, r.duration_s != null ? `${Math.round(r.duration_s)} s` : "")),
      h("div", { class: "t3-run-stats" },
        r.diam_mean_mm != null ? h("span", null, `Ø ${r.diam_mean_mm.toFixed(3)}±${(r.diam_std_mm || 0).toFixed(3)} mm`) : null,
        r.diam_in_spec_pct != null ? h("span", null, `${r.diam_in_spec_pct.toFixed(0)}% in-spec`) : null,
        r.heater_duty_mean_pct != null ? h("span", null, `heater ${r.heater_duty_mean_pct.toFixed(0)}%`) : null))))
    : h("div", { class: "empty" }, "No 2 Hz CSV runs stored yet."));
}

function pastPanel(t3) {
  const past = t3.past || [];
  return panel("Earlier Reflections", null, past.length
    ? h("ul", { class: "t3-past" }, past.map((r) => h("li", null,
        h("span", null, `${clock(r.started)} · ${r.user}`),
        h("span", { class: r.status === "error" ? "r" : "" },
          r.status === "error" ? "Error" : r.lookup ? "lookup" : r.n ? `${r.n} proposal${r.n === 1 ? "" : "s"}` : "none needed"))))
    : h("div", { class: "empty" }, "None yet."));
}

// The working steps and the raw words, closed under the answer once a run is over.
function howPanel(...kids) {
  const inside = kids.filter(Boolean);
  if (!inside.length) return null;
  let open = false;
  try { open = sessionStorage.getItem(HOW_KEY) === "1"; } catch {}
  return h("details", { class: "t3-how", open, on: { toggle: (e) => {
    try { sessionStorage.setItem(HOW_KEY, e.target.open ? "1" : "0"); } catch {}
  } } }, h("summary", null, "How it got there"), h("div", { class: "stack" }, inside));
}

// ------------------------------------------------------------------ render
export function render(root, ctx) {
  last = { root, ctx };
  const t3 = ctx.state.tier3;
  if (!t3) {
    shell = null; sig = ""; sideSig = "";
    root.replaceChildren(panel("Advisor", null, h("div", { class: "empty" }, "Tier 3 is not set up on this hub.")));
    return;
  }
  loadRuns(false);
  if (!shell || shell.root !== root || !root.contains(shell.stage)) { shell = buildShell(root, ctx); sig = ""; sideSig = ""; }

  const run = t3.latest;
  const running = Boolean(run && run.status === "running");
  const switching = Boolean(t3.models && t3.models.job);
  name = modelName(t3.models);
  lookupRule = Boolean(t3.lookup_only);
  shell.picker.update(t3.models, running || asking, ctx.state.now);
  shell.tools.update(t3.tools);
  shell.only.hidden = !lookupOnly();
  if (shell.chips.dataset.for !== String(lookupOnly())) {
    shell.chips.dataset.for = String(lookupOnly());
    shell.chips.replaceChildren(...(lookupOnly() ? LOOKUPS : PRESETS).map(shell.chip));
    shell.note.placeholder = lookupOnly() ? "Look something up: a reading, a state, a past run…" : "Ask about a fault, a note or drift…";
  }
  const isHero = forceHero || (!run && !asking);
  shell.stage.classList.toggle("is-hero", isHero);
  shell.stage.classList.toggle("is-docked", !isHero);
  shell.centerBtn.hidden = isHero || running || !t3.can_run;

  shell.composerPnl.hidden = !t3.can_run && !isHero;
  shell.mic.allow(Boolean(t3.can_run));
  shell.askBtn.disabled = asking || running || switching || !t3.can_run || (t3.model || {}).ok === false;
  shell.askBtn.title = !t3.can_run ? "Operators and admins can ask the Advisor."
    : running ? "The cluster is currently reasoning."
    : switching ? "The model is being switched."
    : (t3.model || {}).ok === false ? "The cluster is offline: start dllama-api first."
    : lookupOnly() ? "Look it up in the fleet data. No diagnosis or proposals."
    : "Stream reasoning across all 4 FrEDs and recent 2 Hz logs. Nothing runs until you approve.";
  shell.askBtn.replaceChildren(...(asking ? [h("span", { class: "spin" }), " Starting…"] : [`Ask ${name}`]));
  shell.modelSlot.replaceChildren(modelLine(t3));

  const rules = (ctx.state.core && ctx.state.core.learned_rules) || [];
  // The answer and the side lists redraw separately, so a new run log never closes something being read.
  const main = JSON.stringify([isHero, isHero ? [rules, runsCache.at] : [run, t3.can_decide,
    t3.latest_raw && t3.latest_raw.length, Object.keys(confirm), Object.keys(busy),
    running ? Math.floor(ctx.state.now * 2) : 0]]);

  if (isHero) {
    if (main === sig) return;
    sig = main; sideSig = "";
    const runs = runsCache.runs || [];
    shell.heroRuns.replaceChildren(
      ...runs.slice(0, 4).map((r) => h("span", { class: "t3-run-pill" },
        h("span", { class: "t3-src-pill" + (r.synthetic ? " sim" : "") }, r.synthetic ? "SIM" : "PHYS"),
        `${r.pi || "?"} · Ø ${r.diam_mean_mm != null ? r.diam_mean_mm.toFixed(2) : "?"} mm`)),
      ...(rules.length ? [h("span", { class: "t3-run-pill" }, `${rules.length} active Tier 2 rule${rules.length === 1 ? "" : "s"}`)] : []));
    return;
  }
  if (main !== sig) {
    sig = main;
    const now = ctx.state.now;
    // While it works: status, words and steps. Once done: the answer first, then what to approve.
    const bodyKids = running
      ? [latestPanel(run, t3), streamPanel(run, now), tracePanel(run, now)]
      : [latestPanel(run, t3), proposalsPanel(run, t3, ctx), run && howPanel(tracePanel(run, now), streamPanel(run, now))];
    shell.body.replaceChildren(...bodyKids.filter(Boolean));
    // Keep live thought/output stream scrolled to the newest token
    shell.body.querySelectorAll(".t3-stream-pre").forEach((el) => { el.scrollTop = el.scrollHeight; });
  }
  const side = JSON.stringify([t3.past, t3.can_decide, t3.can_run, rules, runsCache.at,
    Object.keys(ruleConfirm), Object.keys(ruleBusy)]);
  if (side !== sideSig) {
    sideSig = side;
    shell.side.replaceChildren(...[
      !t3.can_run ? h("section", { class: "pnl" }, h("div", { class: "empty" },
        "Read-only view. Operators and admins ask and approve.")) : null,
      activeRulesPanel(ctx, t3.can_decide),
      recentRunsPanel(),
      pastPanel(t3),
    ].filter(Boolean));
  }
}
