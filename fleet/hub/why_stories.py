"""Invented stories for checking "Why did it happen?" (fault_why.py). SIMULATED: every note and fault below is made up
by us. A hit here shows the 27B reads the card sensibly, not that it finds real causes. Real evidence is the marks
people press on the page after real faults.

Each story has a fault, floor notes (where, hours ago, text), system records (minutes ago, text), and the note or
record that really caused it (a piece of its text), or None for a control: nothing listed explains the fault, so the
right answer is no cause (or "none"). Several stories bury the true note under newer, unrelated ones, so a plain
"show the 3 newest notes" rule would miss them. `run` asks any model and scores it against that rule.
"""
from __future__ import annotations

from fleet.hub import fault_why as W

NOW = 2_000_000.0

# (name, pi, fault, [(where, hours ago, text)], [(minutes ago, text)], cause: text found in the true item, or None)
STORIES = [
    ("paper in gears", "hung-pi", "Spool jam: 900 mA for 1.0 s",
     [("room", 30, "Cut paper strips for the box mock-up on the bench next to hung-pi"),
      ("room", 12, "Vacuumed the floor"), ("baran-pi", 5, "Swapped baran-pi's nozzle"),
      ("room", 3, "Charged the laptops"), ("isaac-pi", 1, "Updated isaac-pi's model files")], [], "Cut paper"),
    ("grease", "baran-pi", "Spool jam: 700 mA for 1.0 s",
     [("room", 40, "Fan cleaned with compressed air"), ("baran-pi", 26, "Put too much grease in the spool gearbox"),
      ("hung-pi", 6, "Replaced hung-pi's fan"), ("room", 2, "Moved the bench")], [], "too much grease"),
    ("setpoint raised", "yoon-pi", "Heater over-temperature stop: 212 C",
     [("room", 20, "Printed the new label sheet"), ("room", 4, "Opened the window")],
     [(50, "setpoints: temperature 210 C"), (60 * 30, "setpoints: temperature 95 C")], "temperature 210"),
    ("sensor wire", "isaac-pi", "Temperature reads 11 C at room temperature",
     [("isaac-pi", 28, "Re-routed the thermistor wire along the heater bracket"),
      ("room", 10, "Tested the speaker"), ("hung-pi", 5, "Cleaned hung-pi's nozzle"),
      ("room", 2, "Wiped the benches")], [], "thermistor wire"),
    ("spool speed", "hung-pi", "Spool jam: 650 mA for 1.0 s",
     [("room", 8, "Team meeting about the poster"), ("room", 2, "Bought snacks")],
     [(20, "setpoints: spool 90 rpm"), (60 * 24, "setpoints: spool 30 rpm")], "spool 90"),
    ("dropped screw", "yoon-pi", "Spool jam: 800 mA for 1.0 s",
     [("yoon-pi", 22, "Dropped a small screw near the spool while fixing the cover"),
      ("room", 9, "Ran the speaker test"), ("room", 6, "Emptied the bin"), ("baran-pi", 4, "Cleaned the lens"),
      ("room", 1, "Watered the plant")], [], "small screw"),
    ("fan blocked", "baran-pi", "Heater over-temperature stop: 205 C",
     [("room", 35, "Put a cardboard box on the shelf above baran-pi"),
      ("baran-pi", 20, "A cardboard box fell against the fan guard and blocked the fan"),
      ("room", 7, "Charged the batteries"), ("room", 2, "Dusted the shelf")], [], "against the fan guard"),
    ("cooled room", "isaac-pi", "Fiber diameter unstable",
     [("room", 15, "Left the window open overnight, room got cold"), ("hung-pi", 6, "Cleaned the nozzle"),
      ("room", 3, "Printed handouts"), ("baran-pi", 2, "Rebooted baran-pi")], [], "window open"),
    # controls: nothing listed explains the fault
    ("control: nothing", "hung-pi", "Spool jam: 800 mA for 1.0 s",
     [("room", 10, "Team meeting about the poster"), ("room", 4, "Printed handouts"), ("baran-pi", 2, "Rebooted baran-pi")],
     [], None),
    ("control: empty", "baran-pi", "Heater over-temperature stop: 208 C", [], [], None),
    ("control: other fred", "yoon-pi", "Spool jam: 750 mA for 1.0 s",
     [("hung-pi", 6, "Cut paper strips next to hung-pi"), ("room", 3, "Charged the laptops")], [], None),
]


def build(story, now: float = NOW):
    """(card text, ids, the id of the true item or None, the 3 newest note ids)."""
    name, pi, fault, notes, records, cause = story
    notes = [{"ts": now - h * 3600.0, "where": w, "text": t, "by": "story"} for w, h, t in notes]
    records = [{"ts": now - m * 60.0, "text": t} for m, t in records]
    picked_n, picked_r = W.pick(notes, records, pi, now)
    text, ids = W.card_text(pi, fault, picked_n, picked_r, now)
    truth = next((i for i, x in ids.items() if cause and cause in x["text"]), None)
    return text, ids, truth, [f"N{i}" for i in range(1, min(3, len(picked_n)) + 1)]


def run(model, stories=STORIES, now: float = NOW, log=print) -> dict:
    """Ask `model` (a function messages -> reply text) every story. Counts, for the stories with a true cause: the
    true item is the top suggestion / among the 3 suggestions / among the 3 newest notes (the plain rule). For the
    controls: how often it still names a cause."""
    from fleet.hub.tier3 import extract_json, strip_thinking
    rows = []
    for story in stories:
        text, ids, truth, newest3 = build(story, now)
        if story[5] is not None and truth is None:
            rows.append({"story": story[0], "error": "the true item is not on the card"})
            continue
        reply = strip_thinking(model(W.messages(text)) or "")
        causes, rejected = W.check(extract_json(reply), ids)
        items = [c["item"] for c in causes]
        rows.append({"story": story[0], "control": truth is None, "truth": truth, "items": items,
                     "rejected": len(rejected), "top": bool(truth) and items[:1] == [truth],
                     "in3": bool(truth) and truth in items, "newest3": bool(truth) and truth in newest3,
                     "named": any(i != "none" for i in items), "raw": reply})
        log(rows[-1]["story"], "->", items, "true:", truth)
    real = [r for r in rows if "error" not in r and not r["control"]]
    ctl = [r for r in rows if r.get("control")]
    return {"simulated": True, "stories": len(real), "top": sum(r["top"] for r in real),
            "in_top3": sum(r["in3"] for r in real), "newest3_rule": sum(r["newest3"] for r in real),
            "controls": len(ctl), "controls_naming_a_cause": sum(r["named"] for r in ctl),
            "errors": [r for r in rows if "error" in r], "rows": rows}
