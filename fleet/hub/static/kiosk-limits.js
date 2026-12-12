/* One FrED's safety limits on host-pi's touchscreen: −/+ per limit, then two presses to save them to this FrED or
   to all four. Ranges mirror api.SAFETY; fred-core checks every value again and keeps them across restarts. */
import { h, post } from "./util.js";

const LIMITS = [
  { key: "cutoff_c", name: "Max temp", unit: "°C", step: 5, lo: 100, hi: 200,
    tip: "Over-temperature trip: when the average of the last 2 seconds of readings gets here, everything goes off." },
  { key: "sensor_reads", name: "Sensor fault", unit: "reads", step: 1, lo: 1, hi: 10,
    tip: "An unreadable temperature sensor this many times in a row trips. There are 10 readings a second." },
  { key: "no_rise_s", name: "No-rise wait", unit: "s", step: 30, lo: 30, hi: 300,
    tip: "Trips if the heater runs at half power or more this long without warming enough (a loose sensor)." },
  { key: "no_rise_c", name: "No-rise amount", unit: "°C", step: 1, lo: 2, hi: 15,
    tip: "How much the temperature must rise within that wait." },
  { key: "spool_jam_ma", name: "Jam current", unit: "mA", step: 25, big: 100, lo: 0, hi: 3000, off: true,
    tip: "Everything goes off if the spool motor draws this much for the jam time (not just after it starts). Off "
      + "until set: run the spool, read its current, then set a value well above it." },
  { key: "spool_jam_s", name: "Jam time", unit: "s", step: 0.5, lo: 0.5, hi: 10,
    tip: "How long the current must stay at the jam current or above. One dip below starts the count again." },
  { key: "link_s", name: "Hub timeout", unit: "s", step: 1, lo: 1, hi: 10,
    tip: "Shared and own modes only: with the hub silent this long, the outputs go off." },
];

export function createKioskLimits({ onSay, onRefresh }) {
  const drafts = {};    // pi -> { key: value } not saved yet
  const asking = {};    // pi -> "one" | "all": the first press has been made
  let busy = false;

  const reset = (pi) => { delete drafts[pi]; delete asking[pi]; };
  const sig = (pi) => [drafts[pi] || null, asking[pi] || null, busy];

  function nudge(pi, def, saved, dir) {
    const d = drafts[pi] || (drafts[pi] = {});
    const cur = def.key in d ? d[def.key] : saved;
    const size = def.big && cur >= (dir > 0 ? 200 : 201) ? def.big : def.step;     // bigger steps above 200
    const next = Math.min(def.hi, Math.max(def.lo, cur + dir * size));
    if (next === saved) delete d[def.key]; else d[def.key] = next;
    delete asking[pi];
    onRefresh();
  }

  async function save(pi, targets, limits) {
    busy = true;
    delete asking[pi];
    onRefresh();
    const replies = await Promise.all(targets.map((to) => post("/api/core/limits", { pi: to, limits })));
    busy = false;
    const failed = targets.filter((_, i) => !(replies[i] && replies[i].ok));
    if (!failed.length) {
      delete drafts[pi];
      onSay(targets.length > 1 ? `Limits saved on all ${targets.length} FrEDs.` : `${pi}: limits saved.`, "good");
    } else if (targets.length > 1) {
      onSay(`Limits saved on ${targets.length - failed.length} of ${targets.length}. Not on ${failed.join(", ")}.`, "r");
    } else {
      onSay(`${pi}: ${(replies[0] && replies[0].error) || "limits not saved"}`, "r");
    }
    onRefresh(true);
  }

  // The left column of the FrED's control sheet. `saved` is what fred-core on this Pi reports it is using.
  function column(pi, { saved, live, pis, onBack }) {
    const back = h("button", { class: "hb", type: "button", on: { click: () => { reset(pi); onBack(); } } }, "← Back");
    if (!saved || !live) {
      return [h("div", { class: "kctrl-empty" }, `No limits from fred-core on ${pi}.`),
        h("div", { class: "kctrl-sendbar klim-bar" }, back)];
    }
    const d = drafts[pi] || {};
    const value = (def) => (def.key in d ? d[def.key] : saved[def.key]);
    const known = LIMITS.filter((def) => def.key in saved);     // an older fred-core has fewer
    const rows = known.map((def) => {
      const v = value(def);
      const step = (dir) => h("button", {
        class: "hb kctrl-step", type: "button", "aria-label": `${def.name} ${dir > 0 ? "up" : "down"}`,
        disabled: busy || (dir > 0 ? v >= def.hi : v <= def.lo) || null,
        on: { click: () => nudge(pi, def, saved[def.key], dir) },
      }, dir > 0 ? "+" : "−");
      return h("div", { class: "kctrl-row klim" + (def.key in d ? " changed" : ""), title: def.tip },
        step(-1), h("span", { class: "klim-mid" }, h("span", { class: "kctrl-name" }, def.name),
          h("span", { class: "kctrl-val num" }, def.off && !v ? "Off" : `${v} ${def.unit}`)), step(1));
    });
    const press = (kind, label, targets, limits, disabled) => h("button", {
      class: `hb${asking[pi] === kind ? " warnbtn" : ""}`, type: "button", disabled: busy || disabled || null,
      title: kind === "all" ? "Give all four FrEDs the values shown here. Two presses." : "Two presses.",
      on: { click: () => {
        if (asking[pi] === kind) save(pi, targets, limits);
        else { asking[pi] = kind; onRefresh(); }
      } },
    }, busy ? "Saving…" : asking[pi] === kind ? "Press again" : label);
    return [h("div", { class: "klim-grid" }, ...rows), h("div", { class: "kctrl-sendbar klim-bar" }, back,
      press("one", `Save ${pi}`, [pi], { ...d }, !Object.keys(d).length),
      press("all", "Save all 4", pis, Object.fromEntries(known.map((def) => [def.key, value(def)])), false))];
  }

  return { column, reset, sig };
}
