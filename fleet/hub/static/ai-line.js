// The AI strip at the top of both screens: what the model on the Pis is doing, from state.tier3. Each FrED's own
// strip shows its heater and motors, so there is no hardware strip up here. Beside it, only warnings no tile shows.
// Pressing the strip opens the Advisor.
import { h } from "./util.js";
import { modelName } from "./model-picker.js";

// -> { mode (dot pattern), tone, text, title }. `now` is the hub's clock in seconds.
export function aiState(state, now) {
  const t3 = (state && state.tier3) || {};
  const name = modelName(t3.models);
  const run = t3.latest;
  const m = t3.model || {};
  if (t3.models && t3.models.job) return { mode: "off", tone: "", text: "Switching model" };
  if (run && run.status === "running") {
    const s = Math.max(0, Math.round(now - run.started));
    const clock = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    const step = (run.trace || []).find((x) => x.status === "running");
    const doing = step && step.tool !== "cluster_infer"
      ? (/validate|replay/.test(step.tool) ? "checking" : "gathering")
      : run.tokens_out ? `answering · ${run.words || 0} words` : "reading";
    return { mode: "tier3_thinking", tone: "v", text: `${name} ${doing} · ${clock} · ${run.user}`,
      title: `${step ? step.label + ". " : ""}Asked by ${run.user}. The model sends nothing while it reads.`
        + (run.note ? ` Question: ${run.note}` : "") };
  }
  if (m.ok) return { mode: "idle_ready", tone: "", text: `${name} ready`, title: "Answered the last check (every 30 s)." };
  if (m.busy) {
    const test = (((state.queue || {}).running || [])[0] || {}).name;
    return { mode: "off", tone: "", text: test ? `${name} busy: ${test}` : `${name} busy elsewhere`,
      title: test ? `Not answering the check while this queued test runs: ${test}`
        : "It took the connection but did not reply: it is working on something this page is not waiting for." };
  }
  if (m.ok === false) return { mode: "off", tone: "", text: `${name} not answering`, title: "Off, loading, or unreachable." };
  return { mode: "off", tone: "", text: `${name} not checked` };
}

export function aiLine(onOpen) {
  // the dots are built once, so their motion never restarts
  const dots = h("span", { class: "led-dots", "aria-hidden": "true" },
    ...Array.from({ length: 8 }, () => h("span", { class: "led-dot" })));
  const text = h("span", { class: "sline-t" });
  const bar = h("button", { class: "ledbar sline", type: "button", "data-led-mode": "off", on: { click: onOpen } },
    h("b", { class: "sline-k" }, "AI"), dots, text);
  const note = h("span", { class: "sline-note", role: "status" });
  let noted = "", said = "";
  return {
    // The note goes after the strip, so a warning never pushes the strip's left edge around.
    el: h("div", { class: "slines" }, bar, note),
    // words: text or elements; empty hides it
    note(words) {
      const sig = words.map((w) => w.textContent ?? w).join("|");
      if (sig !== noted) { noted = sig; note.replaceChildren(...words); }
    },
    // state may be null (nothing heard from the hub yet): no strip then
    ai(state, now, extra = "") {
      bar.hidden = !state;
      if (!state) return;
      const a = aiState(state, now);
      const cls = "ledbar sline" + (a.tone ? " tone-" + a.tone : "");
      if (bar.className !== cls) bar.className = cls;
      if (bar.dataset.ledMode !== a.mode) bar.dataset.ledMode = a.mode;
      const title = (a.title ? a.title + " " : "") + "Press to open the Advisor.";
      if (bar.title !== title) bar.title = title;
      if (said !== a.text + extra) { said = a.text + extra; text.textContent = said; }
    },
  };
}
