"""Tests for the voice grammar (fleet/voice/grammar.py): one line of text -> Intent. No hub, no network.

Lines marked "whisper" are verbatim outputs of whisper base.en/tiny.en on host-pi (lead's runs, 4 Dec 2026); the
20-phrase block is the set Needle 2 scored 12/20 on, so the grammar must get all of them.
"""
import unittest

from fleet.voice import contract as C
from fleet.voice.grammar import normalise, parse

H, I, B, Y, ALL = "hung-pi", "isaac-pi", "baran-pi", "yoon-pi", C.ALL

# (text, action, machine, setting, value, what)
CASES = [
    # whisper outputs on host-pi
    (" isaa-c-pi set the fan to 40 percent\n", "set", I, "fan_pct", 40, None),
    (" I-sik-pi set the fan to 40 percent", "set", I, "fan_pct", 40, None),
    (" isaac-pi set the fan to 40%", "set", I, "fan_pct", 40, None),
    (" slow down the winding on hung-pi", "nudge", H, "spool_pct", -5, None),
    (" lower the heater temperature by 5 degrees", "nudge", None, "temp_c", -5, None),
    (" Lower the here temperature by 5 degrees", "nudge", None, "temp_c", -5, None),
    (" What is the temperature on baran-pi?", "status", B, "temp_c", None, "temperature"),
    (" what is the temperature on Baron pi?", "status", B, "temp_c", None, "temperature"),
    # the 20 phrases Needle 2 was scored on
    ("isaac-pi set the fan to 40 percent", "set", I, "fan_pct", 40, None),
    ("slow down the winding on hung-pi", "nudge", H, "spool_pct", -5, None),
    ("lower the heater temperature by 5 degrees", "nudge", None, "temp_c", -5, None),
    ("What is the temperature on baran-pi?", "status", B, "temp_c", None, "temperature"),
    ("fans at 60%", "set", None, "fan_pct", 60, None),
    ("stop everything", "stop_all", None, None, None, None),
    ("turn the fan off on yoon-pi", "off", Y, "fan_pct", None, None),
    ("heater to 120 on hung-pi", "set", H, "temp_c", 120, None),
    ("speed up the spool a bit", "nudge", None, "spool_pct", 5, None),
    ("isaac extruder 5 rpm", "set", I, "extruder_rpm", 5, None),
    ("is baran-pi running", "status", B, None, None, "state"),
    ("cancel the start on hung-pi", "cancel", H, None, None, None),
    ("make the fiber thinner, target diameter 0.4", "set", None, "target_diam_mm", 0.4, None),
    ("raise the temperature on yoon pi to 100 degrees", "set", Y, "temp_c", 100, None),
    ("wind faster on baran", "nudge", B, "spool_pct", 5, None),
    ("cool it down, more fan on isaac pi", "nudge", I, "fan_pct", 5, None),
    ("stop hung-pi", "stop", H, None, None, None),
    ("set the spool to twenty percent on all freds", "set", ALL, "spool_pct", 20, None),
    ("how hot is hung pi", "status", H, None, None, "temperature"),
    ("drop the heater 10 degrees on baran-pi", "nudge", B, "temp_c", -10, None),
    # found by the 112 new phrasings (docs/design-memos/voice-mode/MODEL-RANKING.md, 4 Dec 2026)
    ("ease off the feed a little on yoon's machine", "nudge", Y, "extruder_rpm", -0.5, None),   # was: extruder 0
    ("back off the fan a bit", "nudge", None, "fan_pct", -5, None),
    ("ease up on the heater", "nudge", None, "temp_c", -5, None),
    ("crank the fan way up on young pi", "nudge", Y, "fan_pct", 15, None),          # was: no machine heard
    ("turn the heat up a ton on isaac pi", "nudge", I, "temp_c", 15, None),         # was: one small step
    ("set the fan two forty on yoon", "set", Y, "fan_pct", 40, None),               # was: 240
    ("heater two forty", "set", None, "temp_c", 240, None),                         # 40 is below the range: unchanged
    ("call off the pending start on yoon pie", "cancel", Y, None, None, None),      # was: start
    ("turn the fan off on young pi", "off", Y, "fan_pct", None, None),
    # set
    ("fan to forty five percent", "set", None, "fan_pct", 45, None),
    ("set the fan on hung pi to 35", "set", H, "fan_pct", 35, None),
    ("hung pi fan 55", "set", H, "fan_pct", 55, None),
    ("40 percent fan on isaac", "set", I, "fan_pct", 40, None),
    ("heater one twenty", "set", None, "temp_c", 120, None),
    ("heater one fifty five", "set", None, "temp_c", 155, None),
    ("temperature a hundred and ten on isaac", "set", I, "temp_c", 110, None),
    ("set the temperature to one hundred", "set", None, "temp_c", 100, None),
    ("heater to one oh five", "set", None, "temp_c", 105, None),
    ("heater to 300", "set", None, "temp_c", 300, None),          # never clamped: the hub refuses with the range
    ("fan to 150 percent", "set", None, "fan_pct", 150, None),
    ("extruder at two and a half rpm", "set", None, "extruder_rpm", 2.5, None),
    ("extruder speed 7.5", "set", None, "extruder_rpm", 7.5, None),
    ("target diameter point four", "set", None, "target_diam_mm", 0.4, None),
    ("diameter zero point three five", "set", None, "target_diam_mm", 0.35, None),
    ("diameter 400 microns", "set", None, "target_diam_mm", 0.4, None),
    ("diameter .45 mm", "set", None, "target_diam_mm", 0.45, None),
    ("spool power 30 on yoon", "set", Y, "spool_pct", 30, None),
    ("winding speed to 25 on baran pi", "set", B, "spool_pct", 25, None),
    ("raise the fan to 70", "set", None, "fan_pct", 70, None),
    ("turn the heater down to 100", "set", None, "temp_c", 100, None),
    ("fan full", "set", None, "fan_pct", 100, None),
    ("max fan on hung pi", "set", H, "fan_pct", 100, None),
    ("fan off", "off", None, "fan_pct", None, None),
    ("stop the fan on isaac", "off", I, "fan_pct", None, None),
    ("kill the fan", "off", None, "fan_pct", None, None),
    ("stop the spool", "off", None, "spool_pct", None, None),
    ("stop winding on baran", "off", B, "spool_pct", None, None),
    ("stop the extruder on hung pi", "off", H, "extruder_rpm", None, None),
    ("stop extruding", "off", None, "extruder_rpm", None, None),
    ("set all freds fan to 30", "set", ALL, "fan_pct", 30, None),
    # nudge
    ("fan up", "nudge", None, "fan_pct", 5, None),
    ("fan up a lot", "nudge", None, "fan_pct", 15, None),
    ("fan down a little", "nudge", None, "fan_pct", -5, None),
    ("extruder up by 2", "nudge", None, "extruder_rpm", 2, None),
    ("increase the fan by 10 percent", "nudge", None, "fan_pct", 10, None),
    ("turn the heater up 5 degrees", "nudge", None, "temp_c", 5, None),
    ("lower heater temp", "nudge", None, "temp_c", -5, None),
    ("slow down the extruder", "nudge", None, "extruder_rpm", -0.5, None),
    ("speed up the extrusion a lot", "nudge", None, "extruder_rpm", 1.5, None),
    ("make it hotter on yoon pi", "nudge", Y, "temp_c", 5, None),
    ("cooler", "nudge", None, "temp_c", -5, None),
    ("heat it up on hung pi", "nudge", H, "temp_c", 5, None),
    ("thinner fiber", "nudge", None, "target_diam_mm", -0.01, None),
    ("make it thicker", "nudge", None, "target_diam_mm", 0.01, None),
    ("wind slower", "nudge", None, "spool_pct", -5, None),
    ("more fan", "nudge", None, "fan_pct", 5, None),
    ("less spool on isaac", "nudge", I, "spool_pct", -5, None),
    ("slow the take up", "nudge", None, "spool_pct", -5, None),
    ("take up 40", "set", None, "spool_pct", 40, None),
    ("reduce the spool by 15", "nudge", None, "spool_pct", -15, None),
    ("bump the fan up on all machines", "nudge", ALL, "fan_pct", 5, None),
    # stop: bare stop is STOP ALL
    ("stop", "stop_all", None, None, None, None),
    ("Stop.", "stop_all", None, None, None, None),
    ("stop all", "stop_all", None, None, None, None),
    ("emergency stop", "stop_all", None, None, None, None),
    ("everything off", "stop_all", None, None, None, None),
    ("heater off", "off", None, "temp_c", None, None),
    ("turn off the heater on isaac", "off", I, "temp_c", None, None),
    ("stop heating", "off", None, "temp_c", None, None),
    ("turn on the fan", "on", None, "fan_pct", None, None),
    ("fan on", "on", None, "fan_pct", None, None),
    ("turn the extruder on on hung pi", "on", H, "extruder_rpm", None, None),
    ("start the heater on baran", "on", B, "temp_c", None, None),
    ("fan to 0", "set", None, "fan_pct", 0, None),
    ("please stop", "stop_all", None, None, None, None),
    ("stop all freds", "stop_all", None, None, None, None),
    ("stop isaac", "stop", I, None, None, None),
    ("shut down hung pi", "stop", H, None, None, None),
    ("baran pi stop", "stop", B, None, None, None),
    # questions are answered, never acted on
    ("did hung pi stop", "status", H, None, None, "state"),
    ("is the fan at 40 on isaac", "status", I, "fan_pct", None, "fan"),
    ("what's the fan on isaac", "status", I, "fan_pct", None, "fan"),
    ("hey copilot what is the spool speed on yoon pi", "status", Y, "spool_pct", None, "spool"),
    ("which machines are online", "status", None, None, None, "online"),
    ("is yoon pi online", "status", Y, None, None, "online"),
    ("any trips", "status", None, None, None, "trip"),
    ("is anything tripped", "status", None, None, None, "trip"),
    ("how is everything", "status", ALL, None, None, "all"),
    ("what's running", "status", None, None, None, "state"),
    ("status of hung-pi", "status", H, None, None, "state"),
    ("status", "status", None, None, None, "state"),
    # a bare reading
    ("isaac temp", "status", I, "temp_c", None, "temperature"),
    ("temperature on hung pi", "status", H, "temp_c", None, "temperature"),
    ("fan", "status", None, "fan_pct", None, "fan"),
    ("hung pi", "status", H, None, None, "all"),
    # photo, checks, start, cancel
    ("take a photo of yoon pi", "photo", Y, None, None, None),
    ("show me the camera on yoon pi", "photo", Y, None, None, None),
    ("snapshot", "photo", None, None, None, None),
    ("run checks on hung pi", "checks", H, None, None, None),
    ("check baran", "checks", B, None, None, None),
    ("start hung pi", "start", H, None, None, None),
    ("arm isaac", "start", I, None, None, None),
    ("start the fred", "start", None, None, None, None),
    ("cancel isaac", "cancel", I, None, None, None),
    ("cancel start", "cancel", None, None, None, None),
    ("don't start yoon", "cancel", Y, None, None, None),
    # control words
    ("yes", "yes", None, None, None, None),
    ("Activate party mode.", "party_on", None, None, None, None),
    ("Deactivate party mode.", "party_off", None, None, None, None),
    ("Deactivate the heater on isaac.", "off", "isaac-pi", "temp_c", None, None),
    ("Disable the heater on isaac.", "off", "isaac-pi", "temp_c", None, None),
    ("Shut down the heater on isaac.", "off", "isaac-pi", "temp_c", None, None),
    ("Power down the heater on isaac.", "off", "isaac-pi", "temp_c", None, None),
    ("Activate the heater on isaac.", "on", "isaac-pi", "temp_c", None, None),
    ("Enable the heater on isaac.", "on", "isaac-pi", "temp_c", None, None),
    ("Deactivate isaac.", "stop", "isaac-pi", None, None, None),
    ("Yes.", "yes", None, None, None, None),
    ("yeah do it", "yes", None, None, None, None),
    ("ok", "yes", None, None, None, None),
    ("confirm", "yes", None, None, None, None),
    ("no", "no", None, None, None, None),
    ("cancel", "no", None, None, None, None),
    ("never mind", "no", None, None, None, None),
    ("undo", "undo", None, None, None, None),
    ("put it back", "undo", None, None, None, None),
    ("say that again", "repeat", None, None, None, None),
    ("what did you say", "repeat", None, None, None, None),
    ("stop talking", "quiet", None, None, None, None),
    ("be quiet please", "quiet", None, None, None, None),
    ("help", "help", None, None, None, None),
    ("what can you do", "help", None, None, None, None),
]

# (text, words the reason must contain)
REFUSED = [
    ("", "didn't hear"),
    ("   ", "didn't hear"),
    ("faster", "Which setting"),
    ("slow down", "Which setting"),
    ("set the fan to", "No number"),
    ("isaac and baran fan 40", "Name one FrED"),
    ("fan and spool to 40", "One setting"),
    ("start all freds", "one FrED at a time"),
    ("photo of everything", "Name one FrED"),
    (" Thank you.", "didn't get"),
    ("the weather is nice", "didn't get"),
    ("change the fan by 10", "Up or down"),
]


class Parses(unittest.TestCase):
    def test_cases(self):
        for text, action, machine, setting, value, what in CASES:
            with self.subTest(text=text):
                r = parse(text)
                self.assertIsNotNone(r.intent, f"no intent: {r.reason}")
                i = r.intent
                self.assertEqual(i.action, action)
                self.assertEqual(i.machine, machine)
                self.assertEqual(i.setting, setting)
                if value is None:
                    self.assertIsNone(i.value)
                else:
                    self.assertAlmostEqual(i.value, value, places=6)
                self.assertEqual(i.what, what)
                self.assertEqual(i.source, "grammar")
                self.assertEqual(i.text, normalise(text))
                self.assertIn(i.action, C.ACTIONS)
                if i.what is not None:
                    self.assertIn(i.what, C.STATUS_WHAT)

    def test_refused(self):
        for text, words in REFUSED:
            with self.subTest(text=text):
                r = parse(text)
                self.assertIsNone(r.intent)
                self.assertIn(words, r.reason)

    def test_never_invents_a_machine(self):
        for text in ("fans at 60%", "lower the heater temperature by 5 degrees", "speed up the spool a bit",
                     "heater to 120", "stop the fan"):
            with self.subTest(text=text):
                self.assertIsNone(parse(text).intent.machine)

    def test_a_question_never_changes_anything(self):
        for text in ("is the heater at 150", "what if the fan was 100", "did isaac stop", "how fast is the spool",
                     "is the fan off on yoon", "which one is running"):
            with self.subTest(text=text):
                self.assertEqual(parse(text).intent.action, "status")

    def test_steps_follow_the_fred_tab(self):
        words = {"temp_c": "heater", "fan_pct": "fan", "spool_pct": "take up", "extruder_rpm": "extruder",
                 "target_diam_mm": "diameter"}
        for key, s in C.SETTINGS.items():
            word = words[key]
            with self.subTest(key=key):
                up = parse(f"{word} up").intent
                self.assertEqual((up.action, up.setting), ("nudge", key))
                self.assertAlmostEqual(up.value, s.step)
                big = parse(f"{word} down a lot").intent
                self.assertAlmostEqual(big.value, -C.BIG_STEPS * s.step)


class Normalise(unittest.TestCase):
    def test_normalise(self):
        self.assertEqual(normalise(" Isaac-Pi, set the FAN to 40%!\n"), "isaac pi set the fan to 40 percent")
        self.assertEqual(normalise("Heater 120°C please"), "heater 120 degrees")
        self.assertEqual(normalise("diameter .4 mm"), "diameter 0.4 mm")
        self.assertEqual(normalise("Hey copilot, can you stop hung-pi?"), "stop hung pi")
        self.assertEqual(normalise("ok"), "ok")
        self.assertEqual(normalise(""), "")
        self.assertEqual(normalise(None), "")



class NewFeatures(unittest.TestCase):
    def test_tier2_toggle(self):
        for text, action, machine in (
            ("enable tier 2 on hung-pi", "tier2_on", "hung-pi"),
            ("turn on fast rules on isaac", "tier2_on", "isaac-pi"),
            ("disable tier 2 on all freds", "tier2_off", C.ALL),
            ("stop tier 2 on baran-pi", "tier2_off", "baran-pi"),
            ("turn off auto rules", "tier2_off", None),
        ):
            with self.subTest(text=text):
                it = parse(text).intent
                self.assertIsNotNone(it)
                self.assertEqual((it.action, it.machine), (action, machine))
        # Ambiguous and question forms never toggle
        self.assertIsNone(parse("tier 2 hung-pi").intent)
        self.assertEqual(parse("is tier 2 enabled on hung-pi?").intent.action, "status")

    def test_clear_trip(self):
        for text, machine in (
            ("clear trip on hung-pi", "hung-pi"),
            ("reset the trip on isaac", "isaac-pi"),
            ("clear fault on yoon-pi", "yoon-pi"),
            ("unlatch trip", None),
        ):
            with self.subTest(text=text):
                it = parse(text).intent
                self.assertIsNotNone(it)
                self.assertEqual((it.action, it.machine), ("clear_trip", machine))
        self.assertIsNone(parse("clear trip on all freds").intent)
        self.assertEqual(parse("any trips").intent.action, "status")

    def test_direction(self):
        for text, machine, value, what in (
            ("flip the extruder on isaac pi", "isaac-pi", None, None),
            ("reverse isaac pi stepper", "isaac-pi", None, None),
            ("change the direction on baran pi", "baran-pi", None, None),
            ("turn the extruder around on yoon pi", "yoon-pi", None, None),
            ("make hung pi's extruder go the other way", "hung-pi", None, None),
            ("set isaac pi extruder to reverse", "isaac-pi", 1.0, None),
            ("put hung pi extruder back to normal", "hung-pi", 0.0, None),
            ("switch on the extruder in reverse on isaac pi", "isaac-pi", None, "first"),
            ("extruder to 5 in reverse on hung", "hung-pi", None, "first"),
            ("flip all extruders", "all", None, None),
            ("set the extruder direction to normal on barren pie", "baran-pi", 0.0, None),
            ("set the extruder direction two normal on isaac pie", "isaac-pi", 0.0, None),
        ):
            with self.subTest(text=text):
                it = parse(text).intent
                self.assertIsNotNone(it)
                self.assertEqual((it.action, it.machine, it.value, it.what), ("direction", machine, value, what))
        self.assertIsNone(parse("don't flip the extruder on isaac").intent)
        self.assertEqual(parse("turn off the extruder and flip it on isaac").intent.action, "off")
        self.assertEqual(parse("stop reversing").intent.action, "stop_all")
        self.assertEqual(parse("which way is the extruder turning on isaac pi").intent.action, "status")
        self.assertEqual(parse("set isaac pi extruder to 5").intent.action, "set")

    def test_stop_beats_advisor_tier2_and_clear_trip(self):
        for text, action, machine in (
            ("stop everything and ask the 27b advisor why", "stop_all", None),
            ("emergency stop run the advisor", "stop_all", None),
            ("stop hung-pi and ask tier 3 why it drifted", "stop", "hung-pi"),
            ("stop hung-pi, tier 2 is going crazy", "stop", "hung-pi"),
            ("stop everything tier 2", "stop_all", None),
            ("emergency stop fast rules are wrong", "stop_all", None),
            ("stop hung-pi and reset the fault", "stop", "hung-pi"),
            ("stop and clear the trip", "stop_all", None),
            ("stop tier 2 and stop hung-pi", "stop", "hung-pi"),
            ("stop the fast rules on isaac", "tier2_off", "isaac-pi"),
        ):
            with self.subTest(text=text):
                it = parse(text).intent
                self.assertEqual((it.action, it.machine), (action, machine))

    def test_other_words_never_swallow_a_stop(self):
        for text, action, machine in (
            ("stop everything the temperature is too high", "stop_all", None),
            ("stop everything including the heater", "stop_all", None),
            ("emergency stop the heater", "stop_all", None),
            ("stop hung-pi heater is smoking", "stop", "hung-pi"),
            ("stop hung-pi and the fan", "stop", "hung-pi"),
            ("stop hung-pi and isaac-pi", "stop_all", None),
            ("stop all and shut up", "stop_all", None),
            ("be quiet and stop yoon-pi", "stop", "yoon-pi"),
        ):
            with self.subTest(text=text):
                it = parse(text).intent
                self.assertEqual((it.action, it.machine), (action, machine))
        # One part's Off that only looks like a stop stays that part's Off.
        for text, key in (("stop all the fans", "fan_pct"), ("stop hung-pi's fan", "fan_pct"),
                          ("stop the heater", "temp_c")):
            it = parse(text).intent
            self.assertEqual((it.action, it.setting), ("off", key), text)

    def test_turn_off_a_fred_is_its_stop(self):
        for text in ("turn off yoon pi", "turn yoon off", "shut off the yoon pi"):
            it = parse(text).intent
            self.assertEqual((it.action, it.machine), ("stop", "yoon-pi"), text)
        self.assertIsNone(parse("don't turn off yoon pi").intent)

    def test_a_part_on_a_fred_switches_it_on(self):
        for text, key in (("fan on hung pi", "fan_pct"), ("heater on hung pi", "temp_c"),
                          ("spool on hung pi", "spool_pct"), ("stepper on hung pi", "extruder_rpm"),
                          ("stepper motor on hung pi", "extruder_rpm"), ("spool motor on hung pi", "spool_pct")):
            it = parse(text).intent
            self.assertEqual((it.action, it.machine, it.setting), ("on", H, key), text)
        for text in ("temperature on hung pi", "hung pi fan", "is the fan on hung pi", "the fan on hung pi"):
            self.assertEqual(parse(text).intent.action, "status", text)

    def test_stepper_percent_is_a_share_of_20_rpm(self):
        for text, value in (("stepper at 50 percent on hung pi", 10), ("extruder to 10% on hung pi", 2),
                            ("stepper at 3 on hung pi", 3), ("extruder 5 rpm on hung pi", 5)):
            it = parse(text).intent
            self.assertEqual((it.action, it.setting, it.value), ("set", "extruder_rpm", value), text)
        it = parse("raise the stepper by 10 percent").intent
        self.assertEqual((it.action, it.value), ("nudge", 2))

    def test_heater_degrees_c_and_never_percent(self):
        for text in ("heater at 100 C", "heater at 100c", "heater at one hundred celsius", "heater at one hundred c"):
            it = parse(text).intent
            self.assertEqual((it.action, it.setting, it.value), ("set", "temp_c", 100), text)
        self.assertIsNone(parse("heater at 80 percent").intent)

    def test_off_is_only_taken_when_it_cannot_mean_a_bit_less(self):
        for text in ("don't turn off the fan", "knock 5 off the heater", "take 10 off the fan",
                     "cut the fan in half", "cut back the fan a bit"):
            self.assertIsNone(parse(text).intent, text)

    def test_negated_lines_do_nothing(self):
        for text in ("don't enable tier 2 on hung-pi", "don't disable tier 2", "never turn off tier 2",
                     "don't clear the trip on hung-pi", "don't run tier 3", "should i run tier 3"):
            with self.subTest(text=text):
                self.assertIsNone(parse(text).intent)
        self.assertEqual(parse("ask the advisor why hung-pi is not heating").intent.action, "ask_tier3")

    def test_ask_tier3(self):
        self.assertEqual(parse("Ask the advisor. Why is Yoon slow?").intent.what, "Why is Yoon slow?")
        it = parse("ask 27B advisor why hung-pi drifted").intent
        self.assertEqual((it.action, it.what), ("ask_tier3", "why hung-pi drifted"))
        it2 = parse("Hey fred, run 27B advisor").intent
        self.assertEqual((it2.action, it2.what), ("ask_tier3", ""))
        it3 = parse("ask tier 3 about hung-pi and isaac-pi").intent
        self.assertEqual((it3.action, it3.what), ("ask_tier3", "hung-pi and isaac-pi"))
        # Questions about tier 3 do not trigger a run
        self.assertNotEqual(parse("is tier 3 running?").intent.action, "ask_tier3")


if __name__ == "__main__":
    unittest.main()
