"""Tests for the hub's voice bridge (fleet/hub/voice.py, fleet/hub/voice_words.py). A real Hub, a real fred-core on
FakeHardware (isaac-pi) and a real fleet agent on fake Pi hardware for every FrED, wired in memory with a fake clock
(the Rig from test_core_bridge). The grammar is a fake (a table of lines), jobs run inline, and every wait advances
the fake machine instead of sleeping. Speech uses the real WAV check from fleet/voice/speech.py, never the network."""
import io
import json
import unittest
import wave

from fleet import common as C
from fleet.agent.fred_agent import Agent
from fleet.core import api
from fleet.hub import dictate as D
from unittest import mock

from fleet.hub import lookup as L
from fleet.hub.voice import VoiceBridge
from fleet.tests.test_core_bridge import OP, PI, VIEWER, Rig
from fleet.tests.test_fleet import FakeHW
from fleet.voice import contract as VC
from fleet.voice import grammar
from fleet.voice.contract import Intent, Parse

KIOSK = {"user": "host-pi screen", "login": None, "role": "kiosk"}
OTHER = {"user": "Baran", "login": "b@x", "role": "operator"}


def I(action, machine=None, setting=None, value=None, what=None):     # noqa: E743
    return Intent(action=action, machine=machine, setting=setting, value=value, what=what)


LINES = {   # what the fake grammar understands
    "fan 40": I("set", PI, "fan_pct", 40.0), "fan 50": I("set", PI, "fan_pct", 50.0),
    "fan 120": I("set", PI, "fan_pct", 120.0),
    "fan 40 there": I("set", None, "fan_pct", 40.0), "fan 40 all": I("set", VC.ALL, "fan_pct", 40.0),
    "fan 40 baran": I("set", "baran-pi", "fan_pct", 40.0), "more fan": I("nudge", PI, "fan_pct", 5.0),
    "slower": I("nudge", PI, "spool_pct", -5.0), "heater 140": I("set", PI, "temp_c", 140.0),
    "heater 70": I("set", PI, "temp_c", 70.0), "fan off": I("off", PI, "fan_pct"),
    "fan on please": I("on", PI, "fan_pct"), "what is the fan": I("status", PI, "fan_pct", what="fan"), "heater 200": I("set", PI, "temp_c", 200.0),
    "stop": I("stop_all"), "stop it": I("stop"), "stop isaac": I("stop", PI), "photo": I("photo", PI),
    "checks": I("checks", PI), "start isaac": I("start", PI), "cancel isaac": I("cancel", PI),
    "start": I("start"), "ok": I("yes"), "heater on isaac": I("on", PI, "temp_c"),
    "temperature isaac": I("status", PI, what="temperature"), "temperature hung": I("status", "hung-pi", what="temperature"),
    "isaac fan": I("status", PI, "fan_pct", what="fan"), "status": I("status"), "online": I("status", what="online"),
    "yes": I("yes"), "no": I("no"), "undo": I("undo"), "again": I("repeat"), "quiet": I("quiet"), "help": I("help"),
    "tier2 on isaac": I("tier2_on", PI), "tier2 off all": I("tier2_off", VC.ALL),
    "clear trip isaac": I("clear_trip", PI),
    "flip isaac extruder": I("direction", PI, "extruder_rpm"),
    "isaac extruder normal": I("direction", PI, "extruder_rpm", 0.0),
    "isaac extruder in reverse": I("direction", PI, "extruder_rpm", what="first"),
    "ask 27b": I("ask_tier3", what="why did hung-pi drift"),
}


def parse(text):
    it = LINES.get(text)
    return Parse(it, None, text) if it else Parse(None, "No setting named.", text)


def wav(seconds=1.0, rate=16000, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(seconds * rate) * channels)
    return buf.getvalue()


class VRig(Rig):
    """The core Rig, plus a real fleet agent on every FrED answering Stop, photo and checks at once."""

    def __init__(self, **kw):
        self.agents = {}
        super().__init__(**kw)
        for pi in C.FRED_MACHINES:
            self.agents[pi] = Agent(pi, FakeHW(), self._agent_pub(pi), is_machine=True, clock=self.clock)

    def _agent_pub(self, pi):
        def pub(kind, payload, retain=False):
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.hub.on_mqtt(C.topic(pi, kind), data)
        return pub

    def hub_publish(self, topic, payload):
        super().hub_publish(topic, payload)
        parts = topic.split("/")
        if len(parts) == 3 and parts[2] == "cmd" and not self.deaf:
            msg = json.loads(payload)
            if parts[1] == self.pi:
                self.core.on_agent_cmd(msg)          # STOP and STOP ALL stop fred-core too, as on a real Pi
            self.agents[parts[1]].handle(msg)

    def agent_telemetry(self):
        for pi, ag in self.agents.items():
            self.hub.on_mqtt(C.topic(pi, "telemetry"), json.dumps(ag.telemetry()).encode())

    def sleep(self, seconds):
        """The bridge's sleep: like run(), but telemetry and heartbeat keep their 2 Hz rhythm over many short calls
        (run(0.1) alone never reaches its fifth tick)."""
        for _ in range(int(round(seconds / api.CONTROL_PERIOD_S))):
            self.ticks = getattr(self, "ticks", 0) + 1
            self.clock.t += api.CONTROL_PERIOD_S
            self.hw.advance(api.CONTROL_PERIOD_S)
            self.core.tick()
            if self.ticks % 5 == 0:
                self.core_publish("telemetry", self.core.telemetry())
                self.hub.core.beat()


class Base(unittest.TestCase):
    def setUp(self):
        self.r = VRig()
        self.addCleanup(self.r.hub.db.close)
        self.r.run(1)                                # first contact: the hub learns isaac-pi's settings
        self.health_calls, self.model_calls = [], []
        self.services = {"stt": True, "tts": True, "model": False}
        self.heard = "fan 40"
        self.v = VoiceBridge(self.r.hub, stt=lambda w: self.heard, tts=lambda text: b"RIFF" + text.encode(),
                             model=self.ask, health=self.health, parse=parse, executor=lambda fn: fn(),
                             sleep=self.r.sleep)
        self.r.hub.voice = self.v

    def health(self):
        self.health_calls.append(1)
        return dict(self.services)

    def ask(self, messages):
        self.model_calls.append(messages)
        return "A FrED draws fibre from melted plastic."

    def say(self, text, me=OP, via="text", target=None):
        out = self.v.say(me, text, via, target)
        self.assertTrue(out["ok"], out)
        return out["turn"]

    def switch(self, name="control", on=True, me=OP):
        self.assertTrue(self.v.switch(me, name, on)["ok"])

    def running(self, fan=True):
        """isaac-pi's fred-core started with two presses on the host-pi screen, then (as most tests need) Fan On."""
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "start")["ok"])
        self.r.run(1.0)
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "confirm")["ok"])
        if fan:
            self.assertTrue(self.r.hub.core.request(KIOSK, PI, "fan_on")["ok"])
        self.r.run(0.5)
        self.assertEqual(self.r.core.state, "running")

    def turn(self, tid, me=OP):
        return next(t for t in self.v.turns(me, 0)["turns"] if t["id"] == tid)

    def voice_audit(self):
        return [a for a in self.r.hub.audit(50) if a["action"] == "voice"]


class Changes(Base):
    def test_control_off_card_waits_for_send_then_fred_core_confirms(self):
        self.running()
        t = self.say("fan 40")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.assertEqual(t["summary"], "Fan · isaac-pi · 30 → 40 %")
        self.assertIn("press Send", t["reply"])
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)            # nothing moved
        out = self.v.answer(OP, t["id"], "send")
        t = out["turn"]
        self.assertEqual((t["state"], t["reply"]), ("done", "Fan on isaac-pi set to 40 percent."))
        self.assertEqual(t["results"][PI], {"ok": True, "state": "running", "error": None})
        self.assertEqual(self.r.core.setpoints["fan_pct"], 40.0)
        self.assertGreaterEqual(self.r.core.seq, self.r.setpoints_sent()[0]["seq"])
        self.assertAlmostEqual(t["undo_until"], self.r.clock.t + VC.UNDO_S, delta=0.01)
        self.assertIn("fred-core telemetry", t["detail"])
        self.assertFalse(self.v.answer(OP, t["id"], "send")["ok"])          # a second Send sends nothing
        a = self.voice_audit()[0]
        self.assertEqual((a["ok"], a["pi"]), (1, PI))
        self.assertIn('text: "fan 40" -> Fan · isaac-pi · 30 → 40 % (done, Send pressed)', a["detail"])

    def test_control_on_runs_at_once(self):
        self.running()
        self.switch()
        t = self.say("fan 40")
        self.assertEqual((t["state"], t["reply"]), ("done", "Fan on isaac-pi set to 40 percent."))
        self.assertFalse(t["speak"])                                        # typed: never spoken
        self.assertTrue(self.say("fan 50", via="voice")["speak"])

    def test_a_level_for_a_switched_off_part_says_so(self):
        self.running(fan=False)
        self.switch()
        self.assertEqual(self.say("fan 40")["reply"],
                         "Fan on isaac-pi set to 40 percent. The fan is switched off on isaac-pi.")

    def test_part_off_acts_at_once_without_voice_control_and_keeps_the_level(self):
        self.running()
        t = self.say("fan off")
        self.assertEqual((t["state"], t["reply"]), ("done", "Fan off on isaac-pi."))
        self.r.run(1.0)
        self.assertFalse(self.r.core.parts["fan"])
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)
        self.assertEqual(self.say("what is the fan")["reply"],
                         "Fan on isaac-pi is switched off, level 30 percent (fred-core, just now).")

    def test_on_is_never_by_voice(self):
        self.running(fan=False)
        self.switch()
        t = self.say("fan on please")
        self.assertEqual((t["state"], t["reply"]),
                         ("refused", "For isaac-pi, use the host-pi screen: press the button, or Talk."))
        self.assertFalse(self.r.core.parts["fan"])

    def test_idle_machine_is_saved_for_the_next_start(self):
        self.switch()
        t = self.say("fan 40")
        self.assertEqual(t["state"], "done")
        self.assertEqual(t["reply"], "Saved: fan on isaac-pi is 40 percent; it applies when the fan is switched on.")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 40.0)

    def test_big_heater_jump_reads_back_even_with_control_on(self):
        self.running()
        self.switch()
        t = self.say("heater 140")                                          # 95 -> 140: up more than 20
        self.assertEqual(t["state"], "needs_confirm")
        self.assertIn("Say confirm, or press Send", t["reply"])
        self.assertTrue(t["detail"].startswith("Read back: heater up"))
        y = self.say("yes", via="voice")
        self.assertEqual((y["kind"], y["state"], y["reply"]), ("control", "done", "Sending."))
        card = self.turn(t["id"])
        self.assertEqual((card["state"], card["speak"]), ("done", True))
        self.assertEqual(self.r.core.setpoints["temp_c"], 140.0)
        self.assertEqual(self.say("heater 70")["state"], "done")           # going down: no read-back
        self.assertEqual(self.say("fan 40 all")["state"], "needs_confirm")  # all FrEDs: always read back

    def test_spoken_yes_never_sends_a_card_made_with_control_off(self):
        t = self.say("fan 40", via="voice")
        y = self.say("yes", via="voice")
        self.assertEqual((y["state"], y["reply"]), ("refused", "Voice control is off: press Send."))
        self.switch()                                                       # on now, but the card was made off
        self.assertEqual(self.say("yes", via="voice")["state"], "refused")
        self.assertEqual(self.turn(t["id"])["state"], "needs_confirm")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)
        self.assertEqual(self.v.answer(OP, t["id"], "send")["turn"]["state"], "done")

    def test_no_cancels_the_waiting_card(self):
        t = self.say("fan 40")
        n = self.say("no")
        self.assertEqual((n["state"], n["reply"]), ("done", "Cancelled."))
        self.assertEqual(self.turn(t["id"])["state"], "cancelled")
        self.assertFalse(self.v.answer(OP, t["id"], "send")["ok"])
        self.assertEqual(self.r.setpoints_sent()[-1]["fan_pct"], 30.0)

    def test_any_stop_cancels_the_waiting_card(self):
        self.switch()
        for how in (lambda: self.say("stop", via="voice"), lambda: self.say("stop isaac"),
                    lambda: self.r.hub.stop_all(OTHER), lambda: self.r.hub.act(KIOSK, PI, "stop"),
                    lambda: self.r.hub.core.request(OP, PI, "stop")):
            card = self.say("heater 140")                                   # 95 -> 140: waits for a yes
            how()
            self.assertEqual(self.turn(card["id"])["state"], "cancelled")
            self.assertEqual(self.say("yes", via="voice")["reply"], "Nothing is waiting for confirm.")
            self.assertFalse(self.v.answer(OP, card["id"], "send")["ok"])
        self.assertEqual(self.r.core.setpoints["temp_c"], 95.0)
        asked = self.say("fan 40 there")                                    # "Which FrED?" goes too
        self.say("stop")
        self.assertEqual(self.turn(asked["id"])["state"], "cancelled")

    def test_a_newer_command_replaces_the_waiting_card(self):
        self.switch()
        first = self.say("heater 140")
        other = self.say("fan 40 all")                                      # another setting: both keep waiting
        self.assertEqual(self.turn(first["id"])["state"], "needs_confirm")
        self.switch(me=OTHER)
        self.say("heater 70", me=OTHER)                                     # anyone's newer heater command
        self.assertEqual(self.turn(first["id"])["state"], "cancelled")
        self.assertEqual(self.turn(other["id"])["state"], "needs_confirm")
        self.say("yes", via="voice")                                        # sends the fan card only
        self.assertEqual((self.r.core.setpoints["temp_c"], self.r.core.setpoints["fan_pct"]), (70.0, 40.0))
        self.assertEqual(self.say("yes", via="voice")["reply"], "Nothing is waiting for confirm.")

    def test_set_out_of_range_is_refused_with_the_range(self):
        self.switch()
        self.r.sent.clear()
        t = self.say("fan 120")
        self.assertEqual((t["state"], t["reply"]), ("refused", "Out of range: fan is 0 to 100 percent."))
        self.assertEqual(self.say("heater 200")["reply"], "Out of range: heater temperature is 65 to 150 degrees.")
        self.assertEqual([m for m in self.r.setpoints_sent() if m["user"] != "hub"], [])

    def test_nudge_stops_at_the_limit_and_says_so(self):
        self.running()
        self.switch()
        self.r.sent.clear()
        t = self.say("slower")                                              # spool already 0
        self.assertEqual((t["state"], t["reply"]), ("done", "Spool on isaac-pi is already at 0 percent, the lowest."))
        self.assertEqual([m for m in self.r.setpoints_sent() if m["user"] != "hub"], [])
        self.assertTrue(self.r.hub.core.set_setpoints(OP, PI, {"fan_pct": 98})["ok"])   # from the FrED tab
        t = self.say("more fan")
        self.assertEqual(t["reply"], "Fan on isaac-pi set to 100 percent, the most it goes.")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 100.0)

    def test_nudge_starts_from_the_hubs_desired_value(self):
        self.running()
        self.switch()
        self.assertTrue(self.r.hub.core.set_setpoints(OP, PI, {"fan_pct": 50})["ok"])   # from the FrED tab
        t = self.say("more fan")
        self.assertEqual((t["summary"], t["reply"]), ("Fan · isaac-pi · 50 → 55 %", "Fan on isaac-pi set to 55 percent."))

    def test_no_contact_with_fred_core_fails(self):
        self.switch()
        t = self.say("fan 40 baran")
        self.assertEqual((t["state"], t["reply"]), ("failed", "No contact with fred-core on baran-pi."))

    def test_viewer_may_not_change_settings(self):
        t = self.say("fan 40", me=VIEWER)
        self.assertEqual((t["state"], t["reply"]), ("refused", "Your role (viewer) may not change settings."))
        self.assertEqual(self.voice_audit()[0]["ok"], 0)

    def test_undo_within_10_s_and_refused_after(self):
        self.running()
        self.switch()
        t = self.say("fan 40")
        u = self.v.undo(OP, t["id"])["turn"]
        self.assertEqual((u["state"], u["reply"]), ("done", "Fan on isaac-pi back to 30 percent."))
        self.assertEqual(u["summary"], "Undo · Fan · isaac-pi · 40 → 30 %")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)
        self.assertIsNone(self.turn(t["id"])["undo_until"])
        self.assertFalse(self.v.undo(OP, t["id"])["ok"])                    # one undo per change
        t2 = self.say("fan 50")
        self.r.clock.t += VC.UNDO_S + 1
        self.assertEqual(self.v.undo(OP, t2["id"]), {"ok": False, "error": "Too late: Undo lasts 10 s."})
        self.assertEqual(self.say("undo")["state"], "refused")
        self.assertEqual(self.r.hub.core.view()["pis"][PI]["desired"]["fan_pct"], 50.0)

    def test_spoken_undo_needs_control_on(self):
        self.running()
        t = self.say("fan 40")
        self.v.answer(OP, t["id"], "send")
        u = self.say("undo", via="voice")
        self.assertEqual((u["state"], u["reply"]), ("refused", "Voice control is off: press Undo."))
        self.switch()
        self.assertEqual(self.say("undo", via="voice")["state"], "done")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)

    def test_which_fred_then_a_machine(self):
        t = self.say("fan 40 there")                                        # no machine said, no target
        self.assertEqual((t["state"], t["needs"], t["reply"]), ("needs_machine", "machine", "Which FrED?"))
        self.assertEqual(t["choices"], list(VC.MACHINES))
        t = self.v.answer(OP, t["id"], PI)["turn"]
        self.assertEqual((t["state"], t["machines"]), ("needs_confirm", [PI]))
        t2 = self.say("fan 40 there")
        self.say("isaac pi", via="voice")                                   # the name alone answers it too
        self.assertEqual(self.turn(t2["id"])["state"], "needs_confirm")
        self.assertEqual(self.say("fan 40 there", target=PI)["state"], "needs_confirm")   # the page's target

    def test_card_expires_after_60_s(self):
        t = self.say("fan 40")
        self.r.clock.t += VC.CONFIRM_WAIT_S + 1
        self.assertEqual(self.turn(t["id"])["state"], "expired")
        out = self.v.answer(OP, t["id"], "send")
        self.assertEqual(out["error"], "Nothing to send: this card is expired.")
        self.assertIn("(expired)", self.voice_audit()[0]["detail"])


class Actions(Base):
    def test_stop_works_for_every_role(self):
        self.running()
        t = self.say("stop isaac", me=VIEWER)
        self.assertEqual((t["state"], t["reply"]), ("done", "isaac-pi stopped."))
        self.assertEqual(self.r.core.state, "idle")
        t = self.say("stop", me=KIOSK)
        self.assertEqual((t["state"], t["reply"]), ("done", "Stopped all 4 FrEDs."))
        self.assertEqual(set(t["results"]), set(VC.MACHINES))
        self.assertEqual(self.say("stop it", me=VIEWER)["summary"], "STOP ALL · all FrEDs")   # aimed at nothing
        self.assertEqual(self.say("stop it", me=VIEWER, target=PI)["summary"], "Stop · isaac-pi")

    def test_stop_not_confirmed_points_to_the_12_volt_switch(self):
        self.r.agents[PI].hw.pins_low = lambda pins: list(pins)            # pins never go low
        t = self.say("stop isaac")
        self.assertEqual((t["state"], t["reply"]), ("failed", "isaac-pi: stop not confirmed. Use the 12 volt switch."))
        t = self.say("stop")
        self.assertEqual((t["state"], t["reply"]), ("failed", "Stopped hung-pi, baran-pi and yoon-pi; not confirmed: "
                                                              "isaac-pi. Use the 12 volt switch on those."))

    def test_photo_for_everyone_checks_for_operators(self):
        t = self.say("photo", me=VIEWER)
        self.assertEqual((t["state"], t["reply"]), ("done", "Photo taken on isaac-pi: see the Fleet tab."))
        self.assertIsNotNone(self.r.hub.snapshot(PI)[0])
        self.assertEqual(self.say("checks", me=VIEWER)["state"], "refused")
        t = self.say("checks")
        self.assertEqual(t["state"], "done")
        self.assertTrue(t["reply"].startswith("Checks on isaac-pi: "))
        self.assertIn("Fleet agent checks", t["detail"])

    def test_without_hands_free_voice_never_starts(self):
        self.assertEqual(self.say("start isaac", me=VIEWER)["reply"], "Your role (viewer) may not start a FrED.")
        for me in (OP, KIOSK):
            t = self.say("start isaac", me=me, via="voice")
            self.assertEqual((t["state"], t["reply"]),
                             ("refused", "For isaac-pi, use the host-pi screen: press the button, or Talk."))
        self.assertEqual(self.r.core.state, "idle")

    def test_cancel_only_when_armed(self):
        self.assertEqual(self.say("cancel isaac")["reply"], "isaac-pi isn't waiting for a start.")
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "start")["ok"])
        self.r.run(0.5)
        t = self.say("cancel isaac")
        self.assertEqual((t["state"], t["reply"]), ("done", "Start on isaac-pi cancelled."))


class Answers(Base):
    def test_status_from_live_data_without_the_model(self):
        self.r.agent_telemetry()
        t = self.say("temperature isaac")
        self.assertEqual((t["kind"], t["state"]), ("status", "answered"))
        self.assertRegex(t["reply"], r"^isaac-pi is at \d+ degrees \(fred-core, just now\)\.$")
        c = C.thermistor_c(1.62)
        self.assertEqual(self.say("temperature hung")["reply"],
                         f"hung-pi reads {c:.0f} degrees at the thermistor (fleet agent, idle).")
        self.assertEqual(self.say("isaac fan")["reply"],
                         "Fan on isaac-pi is set to 30 percent, off while idle (fred-core, just now).")
        self.assertTrue(self.say("status")["reply"].startswith(
            f"4 of 4 FrEDs online: hung-pi idle at {c:.0f} degrees; isaac-pi idle at "))
        self.assertEqual(self.say("online")["reply"], "4 of 4 FrEDs online.")
        self.r.clock.t += 20                                                # agents and core go quiet
        self.assertEqual(self.say("online")["reply"],
                         "0 of 4 FrEDs online; hung-pi stale; isaac-pi stale; baran-pi stale; yoon-pi stale.")
        self.assertEqual(self.model_calls, [])
        self.assertEqual(self.voice_audit(), [])                            # questions move nothing: no audit

    def test_unknown_text_with_the_model_down(self):
        t = self.say("sing me a song")
        self.assertEqual((t["kind"], t["state"], t["reply"]), ("unknown", "answered", "I didn't get that."))
        self.assertEqual(t["examples"], list(VC.EXAMPLES))
        self.assertIn("Model offline", t["detail"])
        self.assertEqual(self.model_calls, [])

    def test_typed_question_goes_to_the_model_while_it_is_up(self):
        self.services["model"] = True
        self.v.refresh()
        t = self.say("why is the fibre thin")
        self.assertEqual((t["kind"], t["state"]), ("chat", "answered"))
        self.assertEqual((t["reply"], t["detail"]), ("A FrED draws fibre from melted plastic.",
                                                     "language model on the FrED Pis"))
        system = self.model_calls[0][0]["content"]
        self.assertIn("Fleet now:", system)
        self.assertIn("cannot control machines", system)
        self.assertEqual(self.say("sing me a song", via="voice")["kind"], "unknown")   # spoken, not a question
        self.assertEqual(len(self.model_calls), 1)

    def test_chat_may_look_up_a_log_then_answers(self):
        replies = iter(['{"tool": "history", "args": {"pi": "isaac-pi", "minutes": 30}}', "isaac-pi stayed warm."])
        self.ask = lambda messages: (self.model_calls.append(messages), next(replies))[1]
        self.v.model = self.ask
        self.services["model"] = True
        self.v.refresh()
        t = self.say("how warm was isaac-pi lately")
        self.assertEqual((t["state"], t["reply"]), ("answered", "isaac-pi stayed warm."))
        self.assertIn("looked up: history isaac-pi", t["detail"])
        self.assertIn("Result of history", self.model_calls[1][-1]["content"])
        self.assertIn("ONLY one JSON line", self.model_calls[0][0]["content"])

    def test_a_4b_is_asked_why_like_the_27b(self):
        class Small:
            def answering(self):
                return "4b1"

        self.services["model"] = True
        self.v.refresh()
        self.v.hub.models = Small()
        t = self.say("why is the fibre thin")
        self.assertEqual(len(self.model_calls), 1)
        self.assertNotIn("Needs 27B", t["reply"])
        self.assertNotIn("no diagnosis", self.model_calls[0][0]["content"])

    @mock.patch.object(L, "LOOKUP_ONLY", True)
    def test_a_small_model_is_not_asked_why(self):
        class Small:
            def answering(self):
                return "9b"

        self.services["model"] = True
        self.v.refresh()
        self.v.hub.models = Small()
        t = self.say("why is the fibre thin")
        self.assertEqual((t["state"], self.model_calls), ("answered", []))
        self.assertIn("Needs 27B", t["reply"])
        self.say("what is a fred")
        self.assertIn("no diagnosis", self.model_calls[0][0]["content"])

    def test_quiet_repeat_and_help(self):
        h = self.say("help")
        self.assertEqual(h["examples"], list(VC.EXAMPLES))
        q = self.say("quiet", via="voice")
        self.assertEqual((q["state"], q["reply"], q["speak"]), ("done", "", False))
        self.say("temperature isaac")
        a = self.say("again")
        self.assertEqual(a["reply"], self.v.turns(OP, 0)["turns"][-2]["reply"])


class Speech(Base):
    def test_audio_is_heard_then_said(self):
        out = self.v.audio(OP, wav(1.0), PI)
        self.assertEqual((out["ok"], out["heard"]), (True, "fan 40"))
        self.assertEqual((out["turn"]["via"], out["turn"]["speak"], out["turn"]["state"]),
                         ("voice", True, "needs_confirm"))
        self.assertEqual(self.v.busy, 0)

    def test_silence_and_bad_audio(self):
        self.heard = "[BLANK_AUDIO]"
        self.assertEqual(self.v.audio(OP, wav(1.0), None), {"ok": False, "error": "I didn't hear anything."})
        self.assertFalse(self.v.audio(OP, b"not a wav", None)["ok"])
        self.assertEqual(self.v.audio(OP, wav(1.0, rate=8000), None)["error"],
                         "The recording must be 16 kHz mono 16-bit WAV.")
        self.assertEqual(self.v.audio(OP, wav(16.0), None)["error"], "Too long: keep it under 15 s.")
        self.assertEqual(self.v.turns(OP, 0)["turns"], [])

    def test_dictation_returns_words_and_runs_nothing(self):
        out = self.v.audio(OP, wav(1.0), None, dictate=True)        # "fan 40" as a command would change the fan
        self.assertEqual(out, {"ok": True, "heard": "fan 40"})
        self.assertEqual(self.v.turns(OP, 0)["turns"], [])

    def test_a_stop_said_while_dictating_still_stops(self):
        self.heard = "stop"
        out = self.v.audio(OP, wav(1.0), None, dictate=True)
        self.assertEqual((out["ok"], out["turn"]["via"]), (True, "voice"))
        self.assertTrue(out["turn"]["summary"].lower().startswith("stop"), out["turn"])

    def test_which_dictated_lines_are_a_stop(self):
        real = grammar.parse
        for line in ("stop", "Stop!", "stop stop stop stop stop", "stop hung pi now please", "wait stop the motor",
                     "emergency stop, something is burning on the bench"):
            self.assertTrue(D.spoken_stop(real, line), line)
        for line in ("compare all four and tell me whether to stop the run", "should we stop printing on baran",
                     "why did the spool motor stop", "How do I stop the diameter drifting?", "compare all four FrEDs"):
            self.assertFalse(D.spoken_stop(real, line), line)

    def test_speak_returns_wav_bytes(self):
        t = self.say("help")
        out = self.v.speak(OP, t["id"])
        self.assertEqual(out, b"RIFF" + t["reply"].encode())
        self.assertEqual(self.v.speak(OTHER, t["id"]), {"ok": False, "error": "That card is gone."})
        q = self.say("quiet")
        self.assertEqual(self.v.speak(OP, q["id"]), {"ok": False, "error": "Nothing to say."})


class Store(Base):
    def test_view_never_calls_health(self):
        self.r.hub.view(OP)
        self.assertEqual(self.v.view(OP), {"switches": {"control": False},
                                           "services": {"stt": False, "tts": False, "model": False}, "busy": False})
        self.assertEqual(self.health_calls, [])
        self.v.refresh()
        self.assertEqual(self.v.view(OP)["services"], {"stt": True, "tts": True, "model": False})
        self.say("sing me a song")
        self.assertEqual(len(self.health_calls), 1)

    def test_switch_is_refused_for_viewer_and_turns_itself_off(self):
        out = self.v.switch(VIEWER, "control", True)
        self.assertEqual(out["error"], "Your role (viewer) may not turn on Voice control.")
        self.assertFalse(out["switches"]["control"])
        self.assertTrue(self.v.switch(VIEWER, "control", False)["ok"])     # anyone may turn one off
        self.assertFalse(self.v.switch(OP, "turbo", True)["ok"])
        self.switch()
        self.r.clock.t += VC.SWITCH_IDLE_OFF_S - 100
        self.say("help")                                                    # a command restarts the idle time
        self.r.clock.t += 200
        self.assertTrue(self.v.view(OP)["switches"]["control"])
        self.r.clock.t += VC.SWITCH_IDLE_OFF_S
        self.assertFalse(self.v.view(OP)["switches"]["control"])
        self.assertIn("off after 30 min", self.r.hub.audit(1)[0]["detail"])
        self.assertFalse(self.v.view(OTHER)["switches"]["control"])         # switches are per person

    def test_turns_since_and_per_person(self):
        t1 = self.say("help")
        now = self.v.turns(OP, 0)["now"]
        t2 = self.say("fan 40")
        self.assertEqual([t["id"] for t in self.v.turns(OP, now)["turns"]], [t2["id"]])
        now = self.v.turns(OP, now)["now"]
        self.v.answer(OP, t2["id"], "cancel")                               # same clock: still seen as newer
        self.assertEqual([t["state"] for t in self.v.turns(OP, now)["turns"]], ["cancelled"])
        self.assertEqual([t["id"] for t in self.v.turns(OP, "junk")["turns"]], [t1["id"], t2["id"]])
        self.assertEqual(self.v.turns(OTHER, 0)["turns"], [])
        self.assertEqual(self.v.answer(OTHER, t2["id"], "send"), {"ok": False, "error": "That card is gone."})
        for i in range(VC.TURNS_KEEP + 5):
            self.say("help")
        self.assertEqual(len(self.v.turns(OP, 0)["turns"]), VC.TURNS_KEEP)

    def test_bad_input(self):
        self.assertFalse(self.v.say(OP, "", "text", None)["ok"])
        self.assertFalse(self.v.say(OP, None, "text", None)["ok"])
        self.assertFalse(self.v.say(OP, "x" * (VC.MAX_TEXT_CHARS + 1), "text", None)["ok"])
        self.assertEqual(self.say("fan 40", via="shout", target="client-pi")["via"], "text")
        self.assertFalse(self.v.answer(OP, None, "send")["ok"])
        self.assertFalse(self.v.undo(OP, 42)["ok"])



class KioskAndNewIntents(Base):
    def test_kiosk_can_change_setpoint_via_send_and_undo(self):
        self.running()
        t = self.say("fan 40", me=KIOSK, via="voice")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.assertIn("press Send", t["reply"])
        # Spoken yes is still refused while Voice control is off
        self.assertEqual(self.say("yes", me=KIOSK, via="voice")["state"], "refused")
        # Tapping Send on host-pi touchscreen executes and confirms from telemetry
        out = self.v.answer(KIOSK, t["id"], "send")
        self.assertTrue(out["ok"], out)
        done = self.turn(t["id"], me=KIOSK)
        self.assertEqual((done["state"], done["reply"]), ("done", "Fan on isaac-pi set to 40 percent."))
        self.assertEqual(self.r.core.setpoints["fan_pct"], 40.0)
        # Undo also works for kiosk
        u = self.v.undo(KIOSK, t["id"])["turn"]
        self.assertEqual(u["state"], "done")
        self.assertEqual(self.r.core.setpoints["fan_pct"], 30.0)
        # Viewer remains strictly refused
        self.assertEqual(self.say("fan 40", me=VIEWER)["state"], "refused")

    def test_tier2_voice_toggle_for_op_and_kiosk(self):
        # Kiosk with control OFF -> needs_confirm -> Send toggles Tier 2
        t = self.say("tier2 on isaac", me=KIOSK, via="voice")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.v.answer(KIOSK, t["id"], "send")
        done = self.turn(t["id"], me=KIOSK)
        self.assertEqual((done["state"], done["reply"]), ("done", "Tier 2 enabled on isaac-pi."))
        self.assertTrue(self.r.hub.core.view()["pis"][PI]["tier2_enabled"])
        # Operator with control ON toggles one Pi immediately, asks confirm for all FrEDs
        self.switch()
        t2 = self.say("tier2 on isaac")
        self.assertEqual(t2["state"], "done")
        t_all = self.say("tier2 off all")
        self.assertEqual((t_all["state"], t_all["needs"]), ("needs_confirm", "confirm"))
        self.say("yes")
        self.assertEqual(self.turn(t_all["id"])["state"], "done")
        self.assertFalse(self.r.hub.core.view()["pis"][PI]["tier2_enabled"])
        # Viewer is refused
        self.assertEqual(self.say("tier2 on isaac", me=VIEWER)["state"], "refused")

    def test_clear_trip_always_confirms_and_unlatches(self):
        # Idle machine -> answers immediately without prompting
        self.assertEqual(self.say("clear trip isaac")["reply"], "isaac-pi is not tripped.")
        # Trip the machine, then clear via kiosk Send
        self.r.core.guard.trip = "overtemp"
        self.r.core.state = "tripped"
        self.r.run(0.6)
        t = self.say("clear trip isaac", me=KIOSK, via="voice")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.v.answer(KIOSK, t["id"], "send")
        done = self.turn(t["id"], me=KIOSK)
        self.assertEqual((done["state"], done["reply"]), ("done", "Trip cleared on isaac-pi."))
        self.assertEqual(self.r.core.state, "idle")
        # Even with control ON, clear_trip asks confirmation
        self.r.core.guard.trip = "overtemp"
        self.r.core.state = "tripped"
        self.r.run(0.6)
        self.switch()
        t2 = self.say("clear trip isaac")
        self.assertEqual((t2["state"], t2["needs"]), ("needs_confirm", "confirm"))
        self.assertIn("Say confirm, or press Send", t2["reply"])
        self.say("yes")
        self.assertEqual(self.turn(t2["id"])["state"], "done")
        self.assertEqual(self.r.core.state, "idle")
        # Viewer is refused
        self.assertEqual(self.say("clear trip isaac", me=VIEWER)["state"], "refused")

    def flipped(self):
        self.r.run(0.6)
        return self.r.hub.core.view()["pis"][PI]["telemetry"]["extruder_flipped"]

    def test_direction_always_asks_then_flips_and_back(self):
        self.switch()                                # even with Voice control on it asks first
        t = self.say("flip isaac extruder")
        self.assertEqual((t["state"], t["needs"]), ("needs_confirm", "confirm"))
        self.assertIn("Say confirm, or press Send", t["reply"])
        self.assertFalse(self.flipped())
        self.say("yes")
        self.assertEqual(self.turn(t["id"])["reply"], "The extruder direction on isaac-pi is now flipped.")
        self.assertTrue(self.flipped())
        t2 = self.say("isaac extruder normal", me=KIOSK, via="voice")
        self.v.answer(KIOSK, t2["id"], "send")
        self.assertEqual(self.turn(t2["id"], me=KIOSK)["state"], "done")
        self.assertFalse(self.flipped())
        self.assertIn("already normal", self.say("isaac extruder normal")["reply"])

    def test_direction_refused_while_on_with_a_run_request_and_for_viewers(self):
        self.assertEqual(self.say("flip isaac extruder", me=VIEWER)["state"], "refused")
        t = self.say("isaac extruder in reverse")
        self.assertEqual(t["state"], "refused")
        self.assertIn("flip the extruder on isaac-pi", t["reply"])
        self.running()
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "extruder_on")["ok"])
        self.r.run(0.6)
        t2 = self.say("flip isaac extruder")
        self.assertEqual((t2["state"], t2["reply"]), ("refused", "Switch the extruder off on isaac-pi first."))
        self.assertFalse(self.flipped())

    def test_direction_confirmed_after_the_extruder_came_on_is_not_applied(self):
        t = self.say("flip isaac extruder", me=KIOSK, via="voice")
        self.running()
        self.assertTrue(self.r.hub.core.request(KIOSK, PI, "extruder_on")["ok"])
        self.r.run(0.6)
        self.v.answer(KIOSK, t["id"], "send")
        done = self.turn(t["id"], me=KIOSK)
        self.assertEqual(done["state"], "failed")
        self.assertIn("switch the extruder off", done["reply"].lower())
        self.assertFalse(self.flipped())

    def test_ask_tier3_starts_advisor_for_op_and_refuses_kiosk_viewer(self):
        seen = []

        class FakeT3:
            def start(self, me, note=""):
                seen.append((me["role"], note))
                return {"ok": True, "id": "run123"} if len(seen) == 1 else {"ok": False, "error": "Tier 3 is already running."}

        self.r.hub.tier3 = FakeT3()
        self.assertEqual(self.say("ask 27b", me=VIEWER)["state"], "refused")
        self.assertEqual(self.say("ask 27b", me=KIOSK)["state"], "refused")
        t = self.say("ask 27b")
        self.assertEqual(t["state"], "done")
        self.assertIn("Advisor started", t["reply"])
        self.assertEqual(seen, [("operator", "why did hung-pi drift")])
        t2 = self.say("ask 27b")
        self.assertEqual((t2["state"], t2["reply"]), ("failed", "Tier 3 is already running."))


if __name__ == "__main__":
    unittest.main()
