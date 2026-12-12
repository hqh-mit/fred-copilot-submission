/* What a FrED's lights are saying, in words: the status button on its touchscreen page and the page it opens.
   Both come from the same reading, so the button always matches the lights and a passed fault stays readable. */
import { h } from "./util.js";

// Events worth reading back (fred-core's and the hub's Tier 2 ones); starts, stops and switches are left out.
const FAULTS = new Set(["trip", "trip_cleared", "spool_warning", "alert_seen", "link_lost", "link_back", "error",
  "rejected", "camera_lost", "camera_back", "tier2_stop", "tier2_call", "tier2_action"]);
const SHOWN = 4;

export const faultEvents = (cp) => ((cp && cp.events) || []).filter((e) => FAULTS.has(e.kind)).slice(0, SHOWN);

/** -> { tone: "r" | "a" | "v" | "ok", short, why, dismiss? } */
export function readStatus(cp, st, ledMode) {
  const t = cp.telemetry || {};
  if (!cp.telemetry || cp.stale) {
    return { tone: "r", short: "Offline", why: "No fresh reading from this FrED's controller." };
  }
  if (st === "tripped") {
    return { tone: "r", short: "Tripped",
      why: `${t.trip || "Latched"}. Heater and motors are off. Press Clear trip once it has cooled.` };
  }
  if (t.spool_warning && !t.spool_seen) {
    return { tone: "a", short: "Spool 0 rpm", dismiss: true,
      why: "The spool is driven but its encoder reads 0 rpm. If the spool is turning, check the encoder and its wire." };
  }
  if (ledMode === "fault_red_flash") {
    const a = cp.tier2_last_action;
    return { tone: "r", short: "Alert", why: a && (a.action === "stop" || a.action === "hold_call")
      ? `Tier 2 acted on this FrED: ${a.action}.`
      : "host-pi's 27B diagnosis names this FrED (see the Tier 3 tab). The lights clear within a minute." };
  }
  if (ledMode === "tier2_intervened") return { tone: "a", short: "Tier 2 adjusted", why: "Tier 2 just changed a setting." };
  if (ledMode === "tier3_thinking") return { tone: "v", short: "27B reading", why: "The 27B on host-pi is diagnosing." };
  if (ledMode === "heating") {
    return { tone: "a", short: "Heating", why: "The heater is on and still more than 3 °C below its target. Not a fault." };
  }
  if (ledMode === "running_drift") {
    return { tone: "a", short: "Diameter drift", why: "The fibre is more than 0.03 mm away from the target diameter." };
  }
  const quiet = st === "running" && t.spool_warning;
  return { tone: "ok", short: quiet ? "OK · no spool rpm" : "OK",
    why: quiet ? "The spool warning was dismissed. Spool speed is still not being measured." : "Nothing is wrong." };
}

export function statusButton(s, onOpen, open) {
  return h("button", {
    class: `hb kctrl-status ${s.tone}${open ? " open" : ""}`, type: "button", "aria-pressed": String(Boolean(open)),
    title: s.why, on: { click: onOpen },
  }, h("b", null, s.short), h("span", null, open ? "Close" : "Read ›"));
}

const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });

/** The left column of the FrED page while the status is open. */
export function statusColumn(s, cp, { live, busy, onDismiss, onBack }) {
  const t = cp.telemetry || {};
  const past = faultEvents(cp);
  return [
    h("div", { class: `kctrl-alert ${s.tone} kstat-now` }, h("b", null, s.short), h("span", null, s.why)),
    h("div", { class: "kstat-bar" },
      h("button", { class: "hb", type: "button", on: { click: onBack } }, "← Settings"),
      s.dismiss ? h("button", { class: "hb warnbtn", type: "button", disabled: !live || busy || null, on: { click: onDismiss } },
        "It's fine") : h("span", { class: "kstat-mode" }, `Mode: ${t.mode || "?"}`)),
    h("div", { class: "kstat-past" }, ...(past.length
      ? past.map((e) => h("p", null, h("span", { class: "num" }, clock(e.ts)), h("span", null, e.detail || e.kind)))
      : [h("p", null, h("span", null, "No faults since host-pi's dashboard last started."))])),
  ];
}
