// Question and task panels on host-pi's screen (hub side: fleet/hub/ask.py). A question shows records from the
// team's learning log; no model writes anything there. A task goes to the 27B and its answer comes back here.
// Nothing here changes a machine, and the panel ends above the bar, so STOP ALL is never covered.
import { h } from "./util.js";

const LISTEN_MS = 30000;     // matches ask.py: a lone "question" or "task" waits this long
const FOLD_MS = 15000;       // a sent task folds to a strip by itself, so the machines show again
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const when = (d) => {
  const m = /^\d{4}-(\d\d)-(\d\d)/.exec(d || "");
  return m ? `${Number(m[2])} ${MONTHS[Number(m[1]) - 1]}` : "";
};

const CARD_MS = 12000;       // the words card closes by itself

// The words a person has to know (Hung, 8 Dec 2026): a command is just said; "question" and "task" go first. The card
// comes up when Talk is switched on, the strip stays on the machines overview for as long as Talk is on.
export function createWords() {
  const row = (word, said, does) => h("span", { class: "kwords-row" }, h("b", {}, word),
    h("span", {}, `“${said}”`, h("small", {}, does)));
  const card = h("button", { class: "kwords-card", type: "button", title: "Tap to close", hidden: true,
    on: { click: () => close() } },
  h("span", { class: "kwords-box" },
    h("span", { class: "kwords-top" }, "Just say a command: “start hung pi”"),
    row("Question", "Question, why is the fiber thin?", "Say the word first. Looks it up in our records."),
    row("Task", "Task, compare the last two runs", "Say the word first. Sends it to the 27B. Slow."),
    h("span", { class: "kwords-foot" }, "When it asks, say ", h("b", {}, "“confirm”"), ". ",
      h("b", {}, "“Stop”"), " stops everything, any time Talk is listening.")));
  const strip = h("div", { class: "kwords", hidden: true }, h("span", {}, "Say a command, or start with"),
    h("span", {}, h("b", {}, "Question"), " …"), h("span", {}, h("b", {}, "Task"), " …"), h("i", {}, "“Stop” stops all"));
  let timer = null;

  function close() {
    clearTimeout(timer);
    card.hidden = true;
  }

  function set(on) {
    close();
    strip.hidden = !on;
    if (!on) return;
    card.hidden = false;
    timer = setTimeout(close, CARD_MS);
  }

  return { card, strip, set, close };
}

// createAsk({ send(text), onMode("Question" | "Task" | null), onShow() })
//   -> { el, show(ask), first(ask, token), drop(token), fold(), quiet(), watch(state) -> the id of a task that has just finished, or null }
export function createAsk({ send, onMode, onShow }) {
  const el = h("section", { class: "kask", hidden: true, "aria-live": "polite", "aria-label": "Question or task" });
  let ask = null, record = null, folded = false, since = 0, timer = null, ticking = null, running = null;
  let held = null;             // what a first look is covering, to put back if it was wrong

  const btn = (text, click, cls = "") =>
    h("button", { class: `hb kask-btn${cls}`, type: "button", on: { click } }, text);

  function close() {
    ask = null;
    record = null;
    paint();
  }

  function fold() {
    if (!ask) return;
    if (ask.state === "listening") { close(); return; }
    folded = true;
    record = null;
    paint();
  }

  function elapsed() {
    const s = Math.max(0, Math.round((Date.now() - since) / 1000));
    return `27B working · ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function head(...buttons) {
    return h("div", { class: "kask-head" }, h("span", { class: "kask-kind" }, ask.kind),
      h("span", { class: "kask-q" }, ask.question || ""), ...buttons);
  }

  function cards() {
    return (ask.records || []).map((r) => h("button", { class: "kask-rec", type: "button", title: "Open this record",
      on: { click: () => { record = r; clearTimeout(timer); paint(); } } },
    h("b", {}, r.id), h("span", {}, r.claim), h("i", {}, `${r.method} · ${when(r.date)}`)));
  }

  function body() {
    if (record) {
      return [h("div", { class: "kask-head" }, h("span", { class: "kask-kind" }, record.id),
        h("span", { class: "kask-q" }, record.title), btn("Back", () => { record = null; paint(); })),
      h("div", { class: "kask-body" },
        h("p", { class: "kask-big" }, record.claim),
        h("p", { class: "kask-dim" }, [record.value, record.method, when(record.date)].filter(Boolean).join(" · ")),
        record.note ? h("p", {}, record.note) : null,
        record.why ? h("p", {}, record.why) : null)];
    }
    if (ask.state === "listening") {
      return [h("div", { class: "kask-wait" }, h("span", { class: "kask-kind" }, ask.kind),
        h("p", { class: "kask-big" }, ask.kind === "task" ? "What's the task?" : "Ask your question"),
        h("p", { class: "kask-dim" }, "“Stop” still stops. “No” goes back to commands."),
        btn("Cancel", close))];
    }
    const n = (ask.records || []).length;
    const line = ask.first ? "First look · checking your words…" : {
      cards: n ? `${n} record${n === 1 ? "" : "s"} from the learning log · tap to open` : "Nothing on record",
      working: "Sent to the 27B. Commands still work.",
      failed: ask.error,
      done: `From the 27B${ask.minutes ? ` · ${ask.minutes} min` : ""}` +
        (ask.suggestions ? ` · ${ask.suggestions} to approve on a laptop` : ""),
    }[ask.state];
    return [ask.unsaid ? h("p", { class: "kask-nudge" }, "Next time start with “Question”") : null,
      head(btn(ask.state === "working" ? "Hide" : "Close", ask.state === "working" ? fold : close)),
      h("div", { class: "kask-body" },
        ask.state === "done" ? h("p", { class: "kask-answer" }, ask.answer) : null,
        h("p", { class: `kask-dim${ask.state === "failed" ? " bad" : ""}` }, line),
        ...cards()),
      (ask.state === "cards" && !ask.first) || ask.state === "failed"
        ? h("div", { class: "kask-foot" }, btn("Send to 27B", () => send(ask.question), " kask-send")) : null];
  }

  function paint() {
    if (!ask || !ask.first) {   // a first look leaves the mode alone: whisper is still on that sentence
      onMode(ask && ask.state === "listening" ? (ask.kind === "task" ? "Task" : "Question") : null);
    }
    clearInterval(ticking);
    el.hidden = !ask;
    if (!ask) return;
    el.className = `kask${folded ? " strip" : ""}`;
    if (!folded) { el.replaceChildren(...body().filter(Boolean)); return; }
    const state = h("span", { class: "kask-time num" },
      ask.state === "working" ? elapsed() : ask.state === "done" ? "Answered" : "");
    if (ask.state === "working") ticking = setInterval(() => { state.textContent = elapsed(); }, 1000);
    el.replaceChildren(head(state,
      btn("Show", () => { folded = false; onShow(); paint(); }),     // a command card must not stay on top
      ...(ask.state === "working" ? [] : [btn("Close", close)])));
  }

  function show(next, started = Date.now()) {
    clearTimeout(timer);
    if (!next || next.state === "closed") { close(); return; }
    const open = ask && ask.first && next.state === "cards" ? record : null;    // a record opened on the first look
    // A finished answer keeps the records that were up while the 27B worked.
    if (ask && next.run && ask.run === next.run && !next.records) next = { ...next, records: ask.records };
    ask = next;
    record = open;
    folded = false;
    if (ask.state === "working") {
      running = ask.run;
      since = started;
      timer = setTimeout(fold, FOLD_MS);
    }
    if (ask.state === "listening") timer = setTimeout(close, LISTEN_MS);
    paint();
  }

  // Cards from the rough words, up until whisper's replace them (show) or turn out not to be a question (drop).
  function first(next, token) {
    if (!ask || !ask.first) held = ask && { ask, folded };
    clearTimeout(timer);
    ask = { ...next, first: token };
    record = null;
    folded = false;
    paint();
  }

  function drop(token) {
    if (!ask || ask.first !== token) return;
    const back = held;
    ask = null;
    if (!back) { close(); return; }
    show(back.ask, since);
    if (back.folded) fold();
  }

  function quiet() {           // Talk switched off: stop waiting for a sentence
    if (ask && (ask.state === "listening" || ask.first)) close();
  }

  function watch(state) {
    const run = state && state.tier3 && state.tier3.latest;
    if (!run || !Array.isArray(run.talk)) return null;
    if (run.status === "running") {
      if (running !== run.id) {          // sent before this page was loaded
        show({ kind: "task", state: "working", question: run.note, run: run.id, records: [] }, run.started * 1000);
        fold();
      }
      return null;
    }
    if (running !== run.id) return null;
    running = null;
    return run.id;
  }

  return { el, show, first, drop, fold, quiet, watch };
}
