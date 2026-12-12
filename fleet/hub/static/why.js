// Why did it happen? Floor notes, then the 27B suggests up to 3 possible causes of a fault from them.
// It only suggests: nothing here starts, stops or changes a FrED. A person marks which idea was right.
import { h, post, toast, day, keyed, held } from "/static/util.js";

const $ = (id) => document.getElementById(id);
const AGO = { 0: "Just now", 1: "1 h ago", 3: "3 h ago", 12: "12 h ago", 24: "Yesterday", 48: "2 days ago" };
let data = null, pi = null, armed = null;
const typed = { note: "", real: "", fault: {} };       // what a person has typed, kept across redraws

function press(key, text, again, cls, run, off) {
  const on = armed && armed.key === key && Date.now() < armed.until;
  return h("button", { type: "button", class: `hb ${on ? "warnbtn" : cls}`, disabled: off, on: { click: () => {
    if (again && !on) { armed = { key, until: Date.now() + 4000 }; setTimeout(draw, 4100); draw(); return; }
    armed = null; run();
  } } }, on ? again : text);
}
async function send(body, good) {
  const r = await post("/api/tier3/why", body);
  if (!r.ok) toast(r.error || "That didn't work.");
  else if (good) toast(good, true);
  await load();
  return r;
}
const part = (key, sig, build) => ({ key, sig: JSON.stringify(sig), build });
const input = (cls, value, ph, on, max) => h("input", { type: "text", class: cls, value, placeholder: ph, maxlength: max,
  "aria-label": ph, on: { input: (e) => on(e.target.value) } });

function drawAdd() {
  const where = h("select", { id: "where", "aria-label": "Where" }, ...data.wheres.map((w) => h("option", { value: w }, w)));
  const ago = h("select", { id: "ago", "aria-label": "When" }, ...data.ago.map((a) => h("option", { value: a }, AGO[a] || `${a} h ago`)));
  where.value = localStorage.getItem("why-where") || pi || "room";
  keyed($("add"), [part("add", [data.can], () => h("div", { class: "form" }, where, ago,
    input("note", typed.note, "e.g. cut paper for boxes next to hung-pi", (v) => { typed.note = v; }, 140),
    h("button", { type: "button", class: "hb pri", disabled: !data.can, on: { click: async () => {
      localStorage.setItem("why-where", where.value);
      const r = await send({ do: "note", where: where.value, ago: Number(ago.value), text: typed.note }, "Note saved.");
      if (r.ok) typed.note = "";
    } } }, "Add note")))]);
  const notes = data.notes.map((n) => part(`n${n.n}`, [n, data.can_remove, armed && armed.key], () => h("div", { class: "note" },
    h("span", { class: "where" }, n.where), h("span", { class: "when" }, `${day(n.ts)} · ${n.by}`), h("span", {}, n.text),
    data.can_remove ? press(`rm${n.n}`, "Remove", "Press again", "sm", () => send({ do: "remove", n: n.n }), false) : null)));
  if (!data.notes.length) notes.push(part("none", [], () => h("p", { class: "mut" }, "No notes in the last 3 days.")));
  keyed($("notes"), notes);
}

function drawAsk() {
  const p = data.pis[pi], run = data.run;
  const busy = run && run.status === "running";
  const sel = h("select", { id: "pi", "aria-label": "FrED" }, ...Object.keys(data.pis).map((n) => h("option", { value: n }, n)));
  sel.value = pi;
  sel.addEventListener("change", () => { pi = sel.value; localStorage.setItem("why-pi", pi); armed = null; draw(); });
  const fault = typed.fault[pi] !== undefined ? typed.fault[pi] : p.fault;
  keyed($("ask"), [
    part("form", [pi, fault, busy, data.can], () => h("div", { class: "form" }, sel,
      input("fault", fault, "What happened, e.g. Spool jam: 800 mA", (v) => { typed.fault[pi] = v; }, 160),
      press("ask", busy ? "Asking…" : "Ask the 27B", null, "pri",
        () => send({ do: "ask", pi, fault: typed.fault[pi] !== undefined ? typed.fault[pi] : p.fault }),
        busy || !data.can))),
    part("reads", [data.system, p.card], () => h("div", {},
      h("p", { class: "mut" }, "What the 27B is given: fixed instructions, then this card. It reads no logs."),
      h("pre", {}, data.system), h("pre", {}, p.card))),
  ]);
}

function drawAnswer() {
  const run = data.run, items = [];
  if (!run) items.push(part("none", [], () => h("p", { class: "mut" }, "Nothing asked yet.")));
  else {
    const end = run.model_end || data.now, secs = run.model_start ? Math.round(end - run.model_start) : 0;
    items.push(part("state", [run.status, secs, run.error], () => h("p", { class: "mut" },
      run.status === "running" ? `The 27B is reading the card for ${run.pi} · ${secs} s`
        : run.status === "done" ? `Answered in ${secs} s. These are ideas to check, not a diagnosis.` : "",
      run.error ? h("span", { class: "bad" }, run.error) : null)));
    if (run.status === "done") {
      run.causes.forEach((c, i) => items.push(part(`c${i}`, [c], () => h("div", { class: "cause" },
        h("b", {}, `${i + 1}. ${c.why}`),
        h("p", { class: "src" }, c.source ? `Because of: ${c.source}` : "Not tied to any listed note."),
        c.check ? h("p", { class: "chk" }, `Check: ${c.check}`) : null))));
      if (!run.causes.length) items.push(part("nocause", [], () => h("p", {}, "Nothing in the notes explains it.")));
      run.rejected.forEach((r, i) => items.push(part(`r${i}`, [r], () => h("p", { class: "bad" }, `Left out: ${r.reason}`))));
      items.push(part("mark", [run.id, run.marked, data.can, armed && armed.key], () => run.marked
        ? h("p", { class: "mut" }, `Marked by ${run.marked.by}: ${run.marked.pick === "none" ? "none of these" : `idea ${run.marked.pick}`}`
          + `${run.marked.real ? ` · really: ${run.marked.real}` : ""}`)
        : h("div", { class: "marks" }, h("span", { class: "mut" }, "Which was right?"),
          ...run.causes.map((_, i) => press(`m${i}`, `It was ${i + 1}`, null, "", () => mark(run, String(i + 1)), !data.can)),
          press("mn", "None of these", null, "", () => mark(run, "none"), !data.can),
          input("real", typed.real, "What it really was (optional)", (v) => { typed.real = v; }, 140))));
    }
  }
  keyed($("answer"), items);
}
async function mark(run, pick) {
  const r = await send({ do: "mark", run: run.id, pick, real: typed.real }, "Saved.");
  if (r.ok) typed.real = "";
}

function draw() {
  if (!data || held()) return;
  drawAdd(); drawAsk(); drawAnswer();
}

async function load() {
  const got = await post("/api/tier3/why", { do: "view" });
  if (!got.ok) { $("warn").hidden = false; $("warn").textContent = "Offline"; return; }
  data = got;
  $("warn").hidden = !data.simulated;
  $("warn").textContent = "Simulated";
  if (!pi) {
    const names = Object.keys(data.pis);
    pi = names.find((n) => data.pis[n].fault) || localStorage.getItem("why-pi") || names[0];
  }
  draw();
}
(async function loop() { await load(); setTimeout(loop, 2000); })();
