/* Virtual 8-LED Adafruit 1426 NeoPixel Strip mirror for Fleet, FrED, and Kiosk views.
   Mirrors fleet/core/status_leds.py priority & visual patterns in pure CSS. */
import { h } from "./util.js";

export const LED_META = {
  fault_red_flash:   { label: "Fault / Alert",      pattern: "Bright red strobe",             tone: "r" },
  tier2_intervened:  { label: "Tier 2 Adjusted",    pattern: "Amber double-flash",            tone: "a" },
  tier3_thinking:    { label: "27B Diagnosing",     pattern: "Violet/cyan scanner sweep",     tone: "v" },
  armed_wait_button: { label: "Armed",              pattern: "Violet inward chase",           tone: "v" },
  heating:           { label: "Heating",            pattern: "Orange rising bar",             tone: "a" },
  running_drift:     { label: "Extruding · Drift",  pattern: "Amber back-and-forth sweep",    tone: "a" },
  running_in_spec:   { label: "Extruding · In Spec", pattern: "Emerald steady + cyan glide",  tone: "ok" },
  party:             { label: "Party Mode",         pattern: "Four colours, in step with the screen",      tone: "p" },
  idle_ready:        { label: "Idle · Ready",       pattern: "Dim cyan center heartbeat",     tone: "" },
};

export function ledMeta(mode) {
  return LED_META[mode] || LED_META.idle_ready;
}

export function ledStrip(mode, opts = {}) {
  const m = LED_META[mode] ? mode : "idle_ready";
  const info = LED_META[m];
  const compact = Boolean(opts.compact);
  const dots = [];
  for (let i = 0; i < 8; i++) {
    dots.push(h("span", { class: "led-dot" }));
  }
  return h("div", {
    class: `ledbar${compact ? " compact" : ""}${compact && m === "idle_ready" ? " quiet" : ""}${info.tone ? " tone-" + info.tone : ""}`,
    "data-led-mode": m,
    title: `8-LED NeoPixel (GPIO18): ${info.label} — ${info.pattern}`,
    role: "status",
    "aria-label": `Status LEDs: ${info.label}`,
  },
    h("span", { class: "led-dots", "aria-hidden": "true" }, ...dots),
    h("span", { class: "led-lbl" }, info.label),
  );
}
