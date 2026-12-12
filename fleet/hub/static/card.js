// The spool paper test: record, ask the 27B about a small card, approve its rule, watch it catch.
// Starting a FrED and switching the spool stay on the host-pi screen. This page can only stop.
import { h, post, toast, clock, keyed, held } from "/static/util.js";

const $ = (id) => document.getElementById(id);
const STEPS = [["normal", "Record normal"], ["changed", "Record with paper"], ["normal_again", "Record normal again"]];
const threshold = (v) => `Plain threshold: ${v ? "different" : "no clear difference"}.`;
let data = null, pi = null, armed = null;      // armed: the button waiting for its second press

function press(key, text, again, cls, run, off) {
  const on = armed && armed.key === key && Date.now() < armed.until;
  return h("button", { type: "button", class: `hb ${on ? "warnbtn" : cls}`, disabled: off, on: { click: () => {
    if (again && !on) { armed = { key, until: Date.now() + 4000 }; setTimeout(draw, 4100); draw(); return; }
    armed = null; run();
  } } }, on ? again : text);
}
async function send(url, body, good) {
  const r = await post(url, body);
  if (!r.ok) toast(r.error || "That didn't work.");
  else if (good) toast(good, true);
  await load();
}
const part = (key, sig, build) => ({ key, sig: JSON.stringify(sig), build });

function drawLive(p) {
  const l = p.live;
  $("warn").hidden = !(l.stale || data.simulated);
  $("warn").textContent = l.stale ? "Stale" : "Simulated";
  const ma = l.stale || l.spool_ma == null ? "no reading" : `${Math.round(l.spool_ma)} mA`;
  keyed($("live"), [part("live", [l, ma], () => h("div", {},
    h("b", { title: "From the INA219 current sensor on this FrED" }, ma), "  ",
    h("span", { class: "mut" }, `${l.state || "?"} · spool ${l.spool_pct ?? "?"} % · heater ${l.heater_pct ?? "?"} %`
      + ` · ${l.bus_v == null ? "?" : l.bus_v.toFixed(1)} V`)))]);
}

function drawSteps(p) {
  keyed($("steps"), STEPS.map(([step, label], i) => {
    const got = p.steps[step], ready = data.can && STEPS.slice(0, i).every(([s]) => p.steps[s]);
    return part(step, [pi, got, ready], () => h("div", { class: "row" },
      press(step, label, null, "pri", () => send("/api/tier3/card", { do: "capture", pi, step }, "Recorded."), !ready),
      got ? h("div", { class: "res" }, h("b", {}, `${Math.round(got.ma_med)} mA`),
        ` median · ${Math.round(got.ma_p5)}–${Math.round(got.ma_p95)} · ${got.n} samples · ${got.duty} % · ${clock(got.ts)}`)
        : h("div", { class: "res" }, "last 20 s, spool running, heater off")));
  }));
}

function drawAsk(p) {
  const run = data.run && data.run.pi === pi ? data.run : null;
  const busy = run && run.status === "running";
  const items = [];
  if (p.card) {
    items.push(part("reads", [data.system, p.card], () => h("div", {},
      h("p", { class: "mut" }, "What the 27B is given: fixed instructions, then the card. It may ask for two more facts."),
      h("pre", {}, data.system), h("pre", {}, p.card))));
  } else items.push(part("none", [], () => h("p", { class: "mut" }, "Make the three recordings first.")));
  if (p.card) items.push(part("plain", [p.differs], () => h("p", { class: "mut" }, threshold(p.differs))));
  items.push(part("go", [pi, !!p.card, busy, data.can], () => h("div", { class: "acts" },
    press("ask", busy ? "Asking…" : "Ask the 27B", null, "pri",
      () => send("/api/tier3/card", { do: "ask", pi }), !p.card || busy || !data.can))));
  if (run) {
    const end = run.model_end || data.now;
    const secs = run.model_start ? Math.round(end - run.model_start) : 0;
    items.push(part("run", [run.status, run.stage, secs, run.stream_output, run.error], () => h("div", {},
      h("p", { class: "mut" }, busy ? `${run.stage} · ${secs} s` : `Answered in ${secs} s`),
      run.stream_output ? h("pre", {}, run.stream_output) : null,
      run.error ? h("p", { class: "bad" }, run.error) : null)));
    if (run.status === "done") {
      items.push(part("said", [run.summary, run.rejected], () => h("div", {},
        h("p", {}, run.summary ? run.summary.diagnosis : ""),
        run.rejected.map((r) => h("p", { class: "bad" }, `No rule: ${r.reason}`)))));
    }
    for (const it of run.items) {
      items.push(part(it.id, [it.status, armed && armed.key, data.can_decide], () => h("div", {},
        h("p", {}, ruleWords(it.rule)),
        h("p", { class: it.verification.passed ? "good" : "bad", title: "Replayed on the recordings above" },
          it.verification.badge),
        it.status === "pending" ? h("div", { class: "acts" },
          press(`ok${it.id}`, "Approve rule", "Press again", "pri",
            () => send("/api/tier3/decide", { run: run.id, item: it.id, approve: true }, "Rule is live."), !data.can_decide),
          press(`no${it.id}`, "Reject", null, "",
            () => send("/api/tier3/decide", { run: run.id, item: it.id, approve: false }), !data.can_decide))
          : h("p", { class: "mut" }, `${it.status}${it.by ? ` by ${it.by}` : ""}`))));
    }
  }
  keyed($("ask"), items);
}

function ruleWords(rule) {
  const c = rule.when_all[rule.when_all.length - 1];
  return `Call a person when the ${rule.window_s} s median spool current is ${c.op === ">" ? "over" : "under"} ${c.value} mA.`;
}

function drawRules(p) {
  const items = p.rules.map((r) => part(r.id, [r, armed && armed.key], () => h("div", { class: "acts" },
    h("span", {}, ruleWords(r)),
    press(`rm${r.id}`, "Remove", "Press again", "sm", () => send("/api/core/rules/remove", { id: r.id }), !data.can_decide))));
  if (!p.rules.length) items.push(part("none", [], () => h("p", { class: "mut" }, "No rule yet.")));
  const c = p.catch;
  if (c) {
    items.push(part("catch", [c], () => h("p", { class: "catch" },
      `Caught at ${clock(c.ts)}: ${Math.round(c.ma)} mA, ${c.after_s} s after it crossed ${c.value} mA. No model call.`)));
  }
  keyed($("rules"), items);
}

function draw() {
  if (!data || held()) return;
  const p = data.pis[pi];
  drawLive(p); drawSteps(p); drawAsk(p); drawRules(p);
}

async function load() {
  const got = await post("/api/tier3/card", { do: "view" });
  if (!got.ok) { $("warn").hidden = false; $("warn").textContent = "Offline"; return; }
  data = got;
  if (!pi) {
    const names = Object.keys(data.pis);
    pi = names.find((n) => data.pis[n].live.state === "running") || localStorage.getItem("card-pi") || names[0];
    $("pi").replaceChildren(...names.map((n) => h("option", { value: n }, n)));
    $("pi").value = pi;
  }
  draw();
}

$("pi").addEventListener("change", () => { pi = $("pi").value; localStorage.setItem("card-pi", pi); armed = null; draw(); });
$("stop").addEventListener("click", () => send("/api/core/request", { pi, action: "stop" }, `Stop sent to ${pi}.`));
(async function loop() { await load(); setTimeout(loop, 1000); })();
