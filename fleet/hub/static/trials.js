// Blind paper trials: host-pi says what to set up, the person records it, the 27B is asked afterwards.
// Starting a FrED and switching the spool stay on the host-pi screen. This page can only stop.
import { h, post, toast, keyed, held } from "/static/util.js";

const $ = (id) => document.getElementById(id);
let data = null, armed = null;      // armed: the button waiting for its second press

function press(key, text, again, cls, run, off) {
  const on = armed && armed.key === key && Date.now() < armed.until;
  return h("button", { type: "button", class: `hb ${on ? "warnbtn" : cls}`, disabled: off, on: { click: () => {
    if (again && !on) { armed = { key, until: Date.now() + 4000 }; setTimeout(draw, 4100); draw(); return; }
    armed = null; run();
  } } }, on ? again : text);
}
async function send(what, good) {
  const r = await post("/api/tier3/card", { do: `trial_${what}`, pi: $("pi").value });
  if (!r.ok) toast(r.error || "That didn't work.");
  else if (good) toast(good, true);
  await load();
}
const part = (key, sig, build) => ({ key, sig: JSON.stringify(sig), build });
const here = () => data.pis[$("pi").value];

function drawLive() {
  const l = here().live;
  $("warn").hidden = !(l.stale || data.simulated);
  $("warn").textContent = l.stale ? "Stale" : "Simulated";
  const ma = l.stale || l.spool_ma == null ? "no reading" : `${Math.round(l.spool_ma)} mA`;
  keyed($("live"), [part("live", [l, ma], () => h("div", {},
    h("b", { title: "From the INA219 current sensor on this FrED" }, ma), "  ",
    h("span", { class: "mut" }, `${l.state || "?"} · spool ${l.spool_pct ?? "?"} % · heater ${l.heater_pct ?? "?"} %`)))]);
}

function drawNext() {
  const t = data.trials, n = t.next, items = [];
  if (n) {
    const name = `${t.pi} · ${n.normal ? `Normal recording ${n.normal} of ${n.of}` : `Trial ${n.trial} of ${n.of}`}`;
    items.push(part("say", [n], () => h("div", {},
      h("p", { class: "mut" }, name),
      h("p", { class: `order${n.paper ? " in" : ""}` }, n.paper ? "PAPER IN" : "NO PAPER"),
      h("p", { class: "mut" }, "Spool off, set the paper, spool on, wait 23 s, then record. Heater off."))));
  } else if (t.session) items.push(part("all", [], () => h("p", {}, "All trials are recorded. Switch the spool off.")));
  items.push(part("acts", [n, t.session, data.can], () => h("div", { class: "acts" },
    n ? press("rec", "Record", null, "pri", () => send("record", "Recorded."), !data.can) : null,
    t.session ? press("redo", "Redo last", "Press again", "", () => send("redo"), !data.can) : null,
    press("new", "New test", t.session ? "Press again" : null, t.session ? "" : "pri", () => send("new"), !data.can))));
  keyed($("next"), items);
}

const verdict = (v) => (v == null ? "no answer" : v ? "fault" : "normal");
const tally = (name, s) => h("p", {}, h("b", {}, name), ` caught ${s.caught} of ${s.paper} · false alarms ${s.false_alarms}`
  + ` of ${s.clean}${s.no_answer ? ` · no answer ${s.no_answer}` : ""}`);

function drawScore() {
  const t = data.trials, items = [];
  if (!t.session) { keyed($("score"), [part("none", [], () => h("p", { class: "mut" }, "No test yet."))]); return; }
  const run = t.asking && data.run && data.run.status === "running" ? data.run : null;
  items.push(part("ask", [t.asking, t.waiting, data.can], () => h("div", { class: "acts" },
    t.asking ? press("quit", "Stop asking", null, "", () => send("quit"), !data.can)
      : press("ask", `Ask the 27B (${t.waiting} waiting)`, null, "pri", () => send("ask"), !t.waiting || !data.can),
    h("span", { class: "mut" }, t.asking ? "Asking…" : "The motor can be off while it answers."))));
  if (run) items.push(part("run", [run.stage], () => h("p", { class: "mut" }, run.stage)));
  if (t.problem) items.push(part("problem", [t.problem], () => h("p", { class: "bad" }, t.problem)));
  items.push(part("tally", [t.score, t.redone], () => h("div", {},
    tally("27B:", t.score.model), tally("Plain threshold:", t.score.threshold),
    t.redone ? h("p", { class: "mut" }, `Redone: ${t.redone}`) : null)));
  items.push(part("rows", [t.rows, t.normals], () => h("table", {},
    h("thead", {}, h("tr", {}, ["#", "Paper", "mA", "Threshold", "27B", "Its cause", "Tools"].map((c) => h("th", {}, c)))),
    h("tbody", {}, t.rows.map((r) => h("tr", {},
      h("td", {}, r.n), h("td", {}, r.paper ? "in" : "no"), h("td", {}, Math.round(r.ma)),
      h("td", {}, verdict(r.differs)), h("td", {}, r.model ? verdict(r.model.anomaly) : "–"),
      h("td", {}, r.model ? r.model.cause : ""), h("td", {}, r.model ? r.model.tools.join(", ") : "")))))));
  keyed($("score"), items);
}

function draw() {
  if (!data || held()) return;
  drawLive(); drawNext(); drawScore();
}

async function load() {
  const got = await post("/api/tier3/card", { do: "view" });
  if (!got.ok) { $("warn").hidden = false; $("warn").textContent = "Offline"; return; }
  const first = !data;
  data = got;
  if (first) {
    $("pi").replaceChildren(...Object.keys(data.pis).map((n) => h("option", { value: n }, n)));
    $("pi").value = data.trials.pi || localStorage.getItem("card-pi") || Object.keys(data.pis)[0];
  }
  draw();
}

$("pi").addEventListener("change", () => { localStorage.setItem("card-pi", $("pi").value); armed = null; draw(); });
$("stop").addEventListener("click", async () => {
  const pi = $("pi").value;
  const r = await post("/api/core/request", { pi, action: "stop" });
  toast(r.ok ? `Stop sent to ${pi}.` : r.error || "That didn't work.", r.ok);
});
(async function loop() { await load(); setTimeout(loop, 1000); })();
