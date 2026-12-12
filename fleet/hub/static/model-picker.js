// The model buttons on the Advisor tab: which model the four FrED Pis are running, and switching it (two presses).
// Data: state.tier3.models (fleet/hub/model_switch.py). "Answering" is what the model servers say, not what was asked.
import { h, post, toast } from "./util.js";

const CONFIRM_MS = 5000;

// "27B", "9B" or "4B": the size of the model on the Pis now (or being loaded). Before any switch they run 27B.
export const modelName = (models) =>
  String((models && ((models.job && models.job.mode) || models.answering || models.chosen)) || "27b")
    .toUpperCase().replace(/B1$/, "B");

export function modelPicker(refresh) {
  const buttons = new Map();       // mode id -> button
  const status = h("span", { class: "t3-modelstate", "aria-live": "polite" });
  const row = h("div", { class: "t3-models", role: "group", "aria-label": "Model" },
    h("span", { class: "lbl" }, "Model"));
  let armed = null, timer = null, sending = false, seen = null, running = false, now = null;
  // While a switch runs: a timer (counts every second, from the hub's clock) and a bar that fills toward how long this
  // model took last time. With no earlier switch to compare, the bar just sweeps.
  const timeEl = h("span", { class: "num t3-loadtime" });
  const bar = h("progress", { class: "t3-loadbar", max: 100, hidden: true, "aria-label": "Model switch progress" });
  let hubNow = null, localAt = 0, ticking = null;
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

  function paintTimer() {
    const job = now && now.job;
    if (!job || hubNow == null) return;
    const e = Math.max(0, hubNow - job.started + (Date.now() - localAt) / 1000), u = job.usual_s;
    const over = Boolean(u) && e > u;
    timeEl.textContent = (u ? `${clock(e)} / ~${clock(u)}` : clock(e)) + (over ? " · longer than usual" : "");
    timeEl.title = u ? "Time so far / how long this model took last time." : "Time so far. No earlier switch to this model to compare with.";
    bar.hidden = false;
    bar.classList.toggle("over", over);
    if (u) bar.value = Math.min(100, Math.round((100 * e) / u)); else bar.removeAttribute("value");
  }

  function disarm() { clearTimeout(timer); armed = null; }

  async function press(id) {
    if (armed !== id) {
      disarm();
      armed = id;
      timer = setTimeout(() => { armed = null; draw(); }, CONFIRM_MS);
      draw();
      return;
    }
    disarm();
    sending = true; draw();
    const r = await post("/api/model/switch", { mode: id });
    sending = false;
    if (!r.ok) toast(r.error || "Could not switch the model.");
    draw();
    refresh();
  }

  function draw() {
    const m = now;
    row.hidden = !m;
    if (!m) return;
    if (!buttons.size) {
      for (const x of m.modes) {
        const b = h("button", { class: "hb t3-mode", type: "button", on: { click: () => press(x.id) } }, x.label);
        buttons.set(x.id, b);
        row.append(b);
      }
      row.append(status, bar);
    }
    const job = m.job;
    if (!job) { bar.hidden = true; clearInterval(ticking); ticking = null; }
    for (const x of m.modes) {
      const b = buttons.get(x.id);
      const on = !job && m.answering === x.id;
      const ask = armed === x.id && !job;
      b.textContent = ask ? `Switch to ${x.label}?` : x.label;
      b.classList.toggle("warnbtn", ask);
      b.setAttribute("aria-pressed", String(on));
      b.disabled = sending || !!job || running || !m.can;
      b.title = !m.can ? "Operators and admins can change the model."
        : running ? "Wait for the advisor to finish."
        : `${x.hint} The coding agent only runs on the 27B. Press twice.`;
    }
    if (job) {
      const label = (m.modes.find((x) => x.id === job.mode) || {}).label || job.mode;
      status.replaceChildren(h("span", { class: "spin" }), ` ${label} · ${job.step} · `, timeEl,
        job.of ? ` · ${job.ready || 0} of ${job.of} ready` : "");
      status.title = `Asked by ${job.by}. The old model is off while the new one loads.`;
      paintTimer();
      if (!ticking) ticking = setInterval(paintTimer, 1000);
    } else if (m.error) {
      status.replaceChildren(h("span", { class: "word red" }, "Switch failed"));
      status.title = m.error;
    } else if (!m.answering && !running) {
      status.replaceChildren(h("span", { class: "word grey" }, "No answer"));
      status.title = "No model server is answering: off, still loading, or busy with a long request.";
    } else if (m.answering === "4b") {
      status.replaceChildren(`${m.copies} of 4`);
      status.title = "Pis whose own copy of the model answered at the last check.";
    } else {
      status.replaceChildren();
      status.title = "";
    }
  }

  return {
    el: row,
    // hubSeconds: the hub's clock (state.now), which the timer counts from
    update(models, advisorRunning, hubSeconds) {
      now = models; running = advisorRunning;
      if (hubSeconds != null) { hubNow = hubSeconds; localAt = Date.now(); }
      const error = models && models.error;
      if (seen !== null && error && error !== seen) toast(error);   // say a new failure once, not on every reload
      if (models) seen = error || "";
      draw();
    },
  };
}
