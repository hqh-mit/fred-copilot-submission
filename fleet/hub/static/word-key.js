// The word key: the words a command can be made of, shown when the hub didn't get what was asked. On host-pi's screen
// it covers the tiles (the bottom bar with STOP ALL stays); on a laptop it sits inside the voice card.
// The words mirror fleet/voice/grammar.py; fleet/tests/test_voice_key.py checks that the on and off words work.
import { h } from "./util.js";

document.head.append(h("link", { rel: "stylesheet", href: "/static/word-key.css" }));

const ROWS = [
  ["Off", ["turn off", "stop", "switch off", "deactivate", "disable"], "at once"],
  ["On", ["turn on", "start", "switch on", "activate", "enable"], "asks confirm"],
  ["Change", ["set … to 40", "raise", "lower", "faster", "slower"], ""],
  ["Part", ["heater", "fan", "spool", "extruder"], ""],
  ["Which", ["hung", "isaac", "baran", "yoon", "all"], ""],
  ["Also", ["status", "confirm", "cancel", "undo", "help"], ""],
];
const SHOWN_MS = 20000;

// screen: false on a laptop, where voice can't switch anything on.
export function keyList(screen = true) {
  return h("div", { class: "wkey-list" },
    ROWS.map(([name, words, note]) => h("div", { class: "wkey-row" }, h("b", {}, name),
      h("span", { class: "wkey-words" }, words.map((w) => h("i", {}, w))),
      h("small", {}, name === "On" && !screen ? "host-pi only" : note))),
    h("div", { class: "wkey-eg" }, "Action + part + FrED: ", h("q", {}, "turn off the heater on isaac")));
}

export function needsKey(turn) {
  return Boolean(turn) && (turn.summary === "Help" || turn.reply === "I didn't get that."
    || (turn.summary === "Didn't catch that" && !String(turn.reply).startsWith("Say confirm")));
}

let panel = null, timer = 0;

export function hide() {
  clearTimeout(timer);
  if (panel) panel.remove();
  panel = null;
}

export function show(title, said = "") {
  hide();
  panel = h("section", { class: "wkey", "aria-label": "Words you can say" },
    h("div", { class: "wkey-head" }, h("h2", {}, title), h("em", {}, said),
      h("button", { class: "hb", type: "button", on: { click: hide } }, "Close")),
    keyList());
  document.body.append(panel);
  timer = setTimeout(hide, SHOWN_MS);
}

// Every answered voice turn on the screen: the key comes up for one that wasn't understood and goes for any other.
export function forTurn(turn) {
  if (!needsKey(turn)) return hide();
  if (turn.summary === "Help") return show("Words you can say");
  return show("Didn't catch that", turn.reply === "I didn't get that." ? `heard: "${turn.heard}"` : turn.reply);
}
