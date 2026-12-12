"""Words for the voice bridge (fleet/hub/voice.py): numbers, ages, status answers from live data, change cards and
the fleet agent's checks. Pure functions: no hub, no locks, no network; everything they need is passed in.

Replies are one short sentence in spoken words ("40 percent", "95 degrees") and say where a number comes from. Card
titles use symbols ("Fan · isaac-pi · 30 → 40 %"). Details are hover text.
Status words follow the page: util.js reading() for the thermistor and machineState() for a machine's state.
"""
from __future__ import annotations

import math
import re
import time

from fleet.voice import contract as VC

TITLES = {"stop": "Stop", "stop_all": "STOP ALL", "photo": "Photo", "checks": "Checks", "start": "Start",
          "cancel": "Cancel start", "status": "Status", "tier2_on": "Tier 2 ON", "tier2_off": "Tier 2 OFF",
          "clear_trip": "Clear trip", "ask_tier3": "Advisor",
          "direction": "Extruder direction"}
WHAT_OF = {"temp_c": "temperature", "fan_pct": "fan", "spool_pct": "spool", "extruder_rpm": "extruder",
           "target_diam_mm": "diameter"}
CORE_WHATS = ("fan", "spool", "extruder", "diameter", "trip")     # only fred-core knows these
AGENT_WORDS = {"offline": "offline", "stale": "stale", "unknown": "no data", None: "no data"}
QUESTION_WORDS = ("what", "whats", "why", "how", "when", "where", "who", "which", "is", "are", "can", "could",
                  "should", "does", "do", "did", "will", "would", "explain", "tell")
SYMBOLS = (("°C", " degrees"), ("%", " percent"), ("→", " to "), ("·", ","), ("−", "minus "))
NO_CORE = "fred-core has sent the hub no telemetry."


# ------------------------------------------------------------------ small words
def fmt(v, decimals):
    """A number as shown and spoken: the setting's decimals, more only when they would hide the real value."""
    s = f"{v:.{decimals}f}"
    return s if abs(float(s) - v) < 1e-9 else f"{v:g}"


def ago(age):
    """Spoken age, like util.js ago()."""
    if age is None:
        return "never"
    if age < 5:
        return "just now"
    for limit, size, word in ((90, 1, "second"), (5400, 60, "minute"), (172800, 3600, "hour"), (math.inf, 86400, "day")):
        if age < limit:
            n = round(age / size)
            return f"{n} {word}{'' if n == 1 else 's'} ago"


def hms(ts):
    return time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "unknown time"


def norm(text):
    """Lower case, anything but letters and digits as one space (enough to match contract.MACHINE_ALIASES)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text).lower()).split())


def cap(s):
    return s[:1].upper() + s[1:]


def lc(s):
    """An error from elsewhere, fit to follow a colon: first letter small (unless a name like SPI), full stop."""
    s = str(s or "").strip() or "no answer"
    if len(s) > 1 and s[0].isupper() and not s[1].isupper():
        s = s[0].lower() + s[1:]
    return s if s[-1] in ".!?" else s + "."


def join(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def clean_heard(text):
    """whisper's own marks out ([BLANK_AUDIO], (silence), *music*); "" if no real word is left."""
    text = " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*", " ", str(text or "")).split())
    return text if re.search(r"[A-Za-z0-9]", text) else ""


def speakable(text):
    """A reply as Piper should read it: symbols as words, at most MAX_SPEAK_CHARS, cut at a sentence if one fits."""
    for sym, word in SYMBOLS:
        text = text.replace(sym, word)
    text = " ".join(text.split())
    if len(text) > VC.MAX_SPEAK_CHARS:
        cut = text[:VC.MAX_SPEAK_CHARS]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = cut[:end + 1] if end > 40 else cut.rsplit(" ", 1)[0] + "."
    return text


def is_question(text):
    t = text.strip()
    return t.endswith("?") or (norm(t).split() or [""])[0] in QUESTION_WORDS


def title(intent, where):
    """Card title for a command: "Photo · hung-pi", or "Fan · which FrED?" while it waits for a machine."""
    s = VC.SETTINGS.get(intent.setting) if intent.action in ("set", "nudge", "off", "on") else None
    if s and intent.action in ("off", "on"):
        return f"{s.short} {intent.action} · {where or 'which FrED?'}"
    return f"{s.short if s else TITLES.get(intent.action, cap(intent.action))} · {where or 'which FrED?'}"


def check_words(r):
    """The agent's bring-up checks (fred_agent.do_checks) -> (problems in a few spoken words, detail)."""
    adc = r.get("adc") if isinstance(r.get("adc"), dict) else {}
    th, lvl, c = r.get("throttled") or {}, r.get("presence_button_level", 1), adc.get("temp_c")
    therm = "not read" if not adc or adc.get("error") else "open or shorted" if c is None else f"{c:.0f} degrees"
    found = [w for bad, w in ((r.get("spi") is False, "no SPI"), (r.get("camera") is False, "no camera"),
                              (lvl != 1, "start button pressed or shorted" if lvl == 0 else "can't read the start button"),
                              (adc and (adc.get("error") or c is None or not 15 <= c <= 35), f"thermistor {therm}"),
                              (th.get("undervolt_now"), "low voltage now"),
                              (th.get("softtemp_now") or th.get("throttled_now"), "hot and slowed now")) if bad]
    i2c = r.get("i2c")
    return found, (f"Fleet agent checks: SPI {r.get('spi')}, camera {r.get('camera')}, I²C "
                   f"{'not installed' if i2c is None else ', '.join(i2c) or 'nothing'}, thermistor {therm}, "
                   f"start button level {lvl}, CPU {r.get('cpu_c')} °C.")


# ------------------------------------------------------------------ fleet agent replies (Hub.act, Hub.stop_all)
def agent_result(pi, action, r, at):
    """A turn's end fields from the fleet agent's reply to stop, snapshot or checks: its own reply decides."""
    r = r or {}
    ok, err = bool(r.get("ok")), r.get("error") or "No answer."
    res = {pi: {"ok": ok, "state": "stopped" if ok and action == "stop" else None, "error": None if ok else err}}
    if not ok:
        reply = {"stop": f"{pi}: stop not confirmed. Use the 12 volt switch.",
                 "snapshot": f"No photo from {pi}: {lc(err)}", "checks": f"Checks on {pi} failed: {lc(err)}"}[action]
        return {"state": "failed", "reply": reply, "detail": f"Fleet agent: {err}", "results": res}
    if action == "checks":
        found, detail = check_words(r.get("result") or {})
        return {"state": "done", "results": res, "detail": detail,
                "reply": f"Checks on {pi}: {', '.join(found) + '.' if found else 'all fine.'}"}
    if action == "stop":
        return {"state": "done", "reply": f"{pi} stopped.", "results": res,
                "detail": f"Fleet agent on {pi}, {at}: outputs off, pins held low."}
    return {"state": "done", "reply": f"Photo taken on {pi}: see the Fleet tab.", "results": res,
            "detail": f"Camera on {pi}, through its fleet agent, {at}."}


def stop_all_result(r):
    """A turn's end fields from Hub.stop_all's {pi: reply}: done only if every FrED confirmed."""
    res = {pi: {"ok": bool((r.get(pi) or {}).get("ok")), "state": None,
                "error": (r.get(pi) or {}).get("error") or "No answer."} for pi in VC.MACHINES}
    good, bad = [pi for pi in res if res[pi]["ok"]], [pi for pi in res if not res[pi]["ok"]]
    for pi in good:
        res[pi].update(state="stopped", error=None)
    reply = (f"Stopped all {len(good)} FrEDs." if not bad else f"Stopped {join(good) if good else 'none'}; "
             f"not confirmed: {join(bad)}. Use the 12 volt switch on those.")
    return {"state": "failed" if bad else "done", "reply": reply, "results": res,
            "detail": "Fleet agents: " + "; ".join(f"{pi} {x['error'] or 'off'}" for pi, x in res.items())}


# ------------------------------------------------------------------ change cards (set, nudge, undo)
def readback(intent, plan, every):
    """Why a change waits for a yes or Send even with Voice control on ("" = it needn't). plan: (pi, key, old, new)."""
    if intent.source == "unsure":
        return "Read back: not sure it was heard right."
    if every and VC.READBACK_ALL:
        return "Read back: it changes all FrEDs."
    if intent.source == "needle":
        return "Read back: proposed by Needle."
    for _, key, old, new in plan:
        s, jump = VC.SETTINGS[key], VC.READBACK_JUMP.get(key)
        if key == "temp_c" and new - old > VC.READBACK_HEATER_UP_C + 1e-9:
            return f"Read back: heater up more than {VC.READBACK_HEATER_UP_C:g} °C."
        if jump is not None and abs(new - old) > jump + 1e-9:
            return f"Read back: {s.name} changes by more than {fmt(jump, s.decimals)} {s.unit}."
    return ""


def change_title(s, plan, where, intent=None):
    """Card title, e.g. "Fan · isaac-pi · 30 → 40 %"."""
    olds, news = {x[2] for x in plan}, {x[3] for x in plan}
    if len(olds) == 1 and len(news) == 1:
        return f"{s.short} · {where} · {fmt(olds.pop(), s.decimals)} → {fmt(news.pop(), s.decimals)} {s.unit}"
    if len(news) == 1:
        return f"{s.short} · {where} · → {fmt(news.pop(), s.decimals)} {s.unit}"
    if intent is not None and intent.action == "nudge":
        return f"{s.short} · {where} · {'+' if intent.value > 0 else '−'}{fmt(abs(intent.value), s.decimals)} {s.unit}"
    return f"{s.short} · {where} · back"


def ask_words(question, control):
    """A waiting card's line. "Say confirm" comes first: the screen's bar cuts the end off."""
    return f"Say {VC.SAY_CONFIRM}, or press Send: {question}." if control else f"{question}: press Send."


def change_words(s, plan, where, intent, note=""):
    """The change read back in words, e.g. "Fan on isaac-pi from 30 to 40 percent". note: "the most it goes"."""
    name = cap(s.name)
    if len(plan) == 1:
        pi, _, old, new = plan[0]
        return (f"{name} on {pi} from {fmt(old, s.decimals)} to {fmt(new, s.decimals)} {s.say_unit}"
                + (f" ({note})" if note else ""))
    if intent.action == "set":
        return f"{name} on {where} to {fmt(intent.value, s.decimals)} {s.say_unit}"
    way = "up" if intent.value > 0 else "down"
    return f"{name} on {where} {way} by {fmt(abs(intent.value), s.decimals)} {s.say_unit}"


def applied_words(s, plan, results, unconf, errors, back, note=""):
    """The reply once a change was sent: confirmed, not confirmed, or not sent. results: {pi: {"ok", "state"}}.
    note: why the value stopped short, e.g. "the most it goes" (a nudge that reached a limit)."""
    name, good = cap(s.name), [x[0] for x in plan if results[x[0]]["ok"]]
    if len(plan) == 1:
        pi, _, _, new = plan[0]
        if not good:
            return f"Sent to {pi}, not confirmed." if unconf else f"Not sent: {lc(errors[pi])}"
        val = f"{'back to ' if back else ''}{fmt(new, s.decimals)} {s.say_unit}{', ' + note if note else ''}"
        state = results[pi]["state"]
        if state == "running":
            return f"{name} on {pi} {'' if back else 'set to '}{val}."
        if state == "tripped":
            return f"Saved: {s.name} on {pi} is {val}; {pi} is tripped, so it stays off."
        part = {"fan_pct": "fan", "spool_pct": "spool", "extruder_rpm": "extruder"}.get(s.key)
        when = f"the {part} is switched on" if part else f"{pi} starts"             # only Start's heater comes on
        return f"Saved: {s.name} on {pi} is {val}; it applies when {when}."         # idle or armed: outputs off
    news = {x[3] for x in plan}
    if len(good) == len(plan) and len(news) == 1:
        return f"{name} {'back' if back else 'set'} to {fmt(news.pop(), s.decimals)} {s.say_unit} on {join(good)}."
    parts = [f"done on {join(good)}" if good else "", f"not confirmed on {join(unconf)}" if unconf else "",
             f"failed on {join(errors)}" if errors else ""]
    return f"{name}: " + "; ".join(p for p in parts if p) + "."


# ------------------------------------------------------------------ status answers (live data, no model)
# a = Hub.view()["pis"][pi] (the fleet agent: status, age_s, telemetry); c = CoreBridge.view()["pis"][pi] (fred-core:
# telemetry, age_s, stale). `now` is the hub clock, for the times in the details.
def status_one(pi, what, a, c, now):
    """One FrED -> (reply, detail): fred-core while its telemetry is fresh, else the fleet agent."""
    tel, age = c.get("telemetry") or {}, c.get("age_s")
    fresh, temp = bool(tel) and not c.get("stale"), tel.get("temp_c")
    src, det = f"fred-core, {'' if fresh else 'stale, '}{ago(age)}", f"fred-core telemetry, {hms(now - (age or 0))}."
    if what in CORE_WHATS:
        return (f"{reading(pi, what, tel)} ({src}).", det) if tel else (f"No contact with fred-core on {pi}.", NO_CORE)
    if fresh and what == "temperature" and temp is not None:
        off = ", heater off" if tel.get("state") == "running" and (tel.get("parts") or {}).get("heater") is False else ""
        return f"{pi} is at {temp:.0f} degrees{off} ({src}).", det
    if fresh and what in ("state", "all"):
        return f"{pi} is {core_words(tel)} ({src}).", det
    if what == "temperature":
        r = thermistor(pi, a, now)
        if r or temp is not None:
            return r or (f"{pi}: last reading {temp:.0f} degrees ({src}).", det)
    return agent_state(pi, a, now)


def status_fleet(what, agents, cores):
    """All four FrEDs -> (reply, detail)."""
    ms = VC.MACHINES
    known = [pi for pi in ms if (cores.get(pi) or {}).get("telemetry")]
    if what in CORE_WHATS:
        if not known:
            return "No contact with fred-core on any FrED.", NO_CORE
        said = [reading(pi, what, cores[pi]["telemetry"]) for pi in known
                if what != "trip" or cores[pi]["telemetry"].get("trip")]
        silent = [pi for pi in ms if pi not in known]
        more = f"; no contact with fred-core on {join(silent)}" if silent else ""
        return ("; ".join(said) if said else f"No trips on {join(known)}") + more + ".", "fred-core telemetry."
    online = [pi for pi in ms if (agents.get(pi) or {}).get("status") == "online"]
    head = f"{len(online)} of {len(ms)} FrEDs online"
    if what == "online":
        rest = "".join(f"; {pi} {agent_word(agents.get(pi) or {})}" for pi in ms if pi not in online)
        return f"{head}{rest}.", "Fleet agent telemetry: online means data in the last 10 s."
    return (f"{head}: " + "; ".join(short(pi, agents.get(pi) or {}, cores.get(pi) or {}) for pi in ms) + ".",
            "fred-core where it reports, else the fleet agent (it reads the thermistor while idle).")


def core_words(tel):
    st, temp = tel.get("state"), tel.get("temp_c")
    if st == "tripped":
        return f"tripped: {lc(tel.get('trip') or 'latched')[:-1]}"
    word = {"armed": "armed, waiting for the second Start press"}.get(st, st or "unknown")
    parts = tel.get("parts")
    if st == "running" and parts:
        on = [p for p in ("heater", "fan", "spool", "extruder") if parts.get(p)]
        word += f" with the {join(on)} on" if on else " with every part off"
    return word + (f" at {temp:.0f} degrees" if temp is not None else "")


def reading(pi, what, tel):
    """_reading(), with which way the extruder is set to turn."""
    said, flipped = _reading(pi, what, tel), tel.get("extruder_flipped")
    if what != "extruder" or flipped is None:
        return said
    return f"{said}, direction {'flipped' if flipped else 'normal'}"


def _reading(pi, what, tel):
    """fan, spool, extruder, diameter or trip of one FrED from fred-core's telemetry (no source words)."""
    sp, st = tel.get("setpoints") or {}, tel.get("state")
    if what == "trip":
        return f"{pi} is tripped: {lc(tel['trip'])[:-1]}" if tel.get("trip") else f"{pi} is not tripped"
    if what == "diameter":
        mm, aim = tel.get("diameter_mm"), sp.get("target_diam_mm")
        aim = "no target" if aim is None else f"target {aim:.2f} millimetres"
        return f"No diameter reading on {pi}; {aim}" if mm is None else f"Diameter on {pi} is {mm:.2f} mm, {aim}"
    s = VC.SETTINGS[{"fan": "fan_pct", "spool": "spool_pct", "extruder": "extruder_rpm"}[what]]
    out, aim = tel.get(s.key), sp.get(s.key)
    if st == "running" and (tel.get("parts") or {}).get(what) is False:
        level = "" if aim is None else f", level {fmt(aim, s.decimals)} {s.say_unit}"
        return f"{cap(s.name)} on {pi} is switched off{level}"
    if st == "running" and out is not None:
        return f"{cap(s.name)} on {pi} is at {fmt(out, s.decimals)} {s.say_unit}"
    aim = "not set" if aim is None else f"set to {fmt(aim, s.decimals)} {s.say_unit}"
    return f"{cap(s.name)} on {pi} is {aim}, off while {st or 'not running'}"


def thermistor(pi, a, now):
    """The fleet agent's thermistor reading, worded like util.js reading() -> (reply, detail), or None."""
    st, tel = a.get("status"), a.get("telemetry") or {}
    adc = tel.get("adc") or {}
    c = adc.get("temp_c")
    if st in ("online", "stale") and not tel.get("app_running") and c is None and tel.get("adc_note"):
        # Say why there is no number, e.g. the agent's ADC read failed (seen live on 4 Dec: too many open files).
        note = str(tel["adc_note"])
        return (f"{pi} has no temperature reading: the fleet agent can't read the thermistor right now.",
                f"Fleet agent: {note[:160]}")
    if st not in ("online", "stale") or tel.get("app_running") or c is None:
        return None
    odd = "" if 15 <= c <= 35 else ", not room temperature: check the thermistor wires"
    when = "idle" if st == "online" else f"stale, {ago(a.get('age_s'))}"
    return (f"{pi} reads {c:.0f} degrees at the thermistor{odd} (fleet agent, {when}).",
            f"Fleet agent telemetry, {hms(now - (a.get('age_s') or 0))}: {c:.1f} °C at {adc.get('volts')} V. "
            "Idle: the heater is off, so it should read room temperature.")


def agent_word(a):
    """util.js machineState() in words, from the fleet agent."""
    tel = a.get("telemetry") or {}
    if a.get("status") != "online":
        return AGENT_WORDS.get(a.get("status"), "no data")
    if (tel.get("arm") or {}).get("state") == "armed":
        return "armed, waiting for the start button"
    return "running the FrED app" if tel.get("app_running") else "online and idle"


def agent_state(pi, a, now):
    word, age = agent_word(a), a.get("age_s")
    det = "No fleet agent telemetry yet." if age is None else f"Fleet agent telemetry, {hms(now - age)}."
    if word in ("no data", "offline", "stale"):
        return {"no data": f"{pi} has sent no data.", "offline": f"{pi} is offline.",
                "stale": f"{pi} is stale: last data {ago(age)}."}[word], det
    return f"{pi} is {word} (fleet agent).", det


def short(pi, a, c):
    """A few words for one FrED in a fleet answer."""
    if c.get("telemetry") and not c.get("stale"):
        return f"{pi} {core_words(c['telemetry'])}"
    word, temp = agent_word(a), ((a.get("telemetry") or {}).get("adc") or {}).get("temp_c")
    if word != "online and idle" or temp is None:
        return f"{pi} {word}"
    return f"{pi} idle at {temp:.0f} degrees" + ("" if 15 <= temp <= 35 else ", check the thermistor")
