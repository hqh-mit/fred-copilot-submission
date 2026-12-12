"""Speech to text while the person speaks: when a running guess is acted on (fleet/voice/stream_rules.py), the hub's
recordings in progress (fleet/hub/voice_stream.py) and the Vosk service (fleet/voice/stt_stream_server.py).
Fakes only: a scripted recogniser, a fake VoiceBridge. No Vosk, no microphone."""

import json
import struct
import threading
import unittest
import urllib.error
import urllib.request

from fleet.hub import voice_stream as vs
from fleet.voice import contract as C
from fleet.voice import grammar as G
from fleet.voice import stream_rules as R
from fleet.voice import stt_stream_server as srv

SID = "ab" * 8
LOUD = struct.pack("<1600h", *([6000, -6000] * 800))      # 0.1 s of loud sound
QUIET = bytes(3200)                                        # 0.1 s of silence


# ------------------------------------------------------------------------------------------------ the rules
class RulesTest(unittest.TestCase):
    def why(self, guess, quiet=0.0, final=False):
        d = R.decide(guess, quiet, final=final)
        return None if d is None else d.why

    def test_stop_all_acts_at_once(self):
        self.assertEqual(self.why("stop all"), "stop all")
        self.assertEqual(self.why("stop everything"), "stop all")

    def test_stop_machine_acts_when_the_name_is_heard(self):
        d = R.decide("stop isaac", 0.0)
        self.assertEqual(d.why, "stop machine")
        self.assertEqual(G.parse(d.text).intent.machine, "isaac-pi")

    def test_bare_stop_waits_for_a_short_quiet_then_is_stop_all(self):
        self.assertIsNone(self.why("stop"))                       # "stop isaac-pi" may still be coming
        self.assertIsNone(self.why("stop", R.QUIET_S - 0.05))
        d = R.decide("stop", R.QUIET_S)
        self.assertEqual(d.why, "stop + quiet")
        self.assertEqual(G.parse(d.text).intent.action, "stop_all")

    def test_other_commands_wait_for_the_quiet(self):
        self.assertIsNone(self.why("fan on isaac pi to forty percent"))
        self.assertEqual(self.why("fan on isaac pi to forty percent", R.QUIET_S), "command + quiet")

    def test_unfinished_or_doubtful_guesses_never_act_during_the_stream(self):
        for guess in ("lower the heater by",                  # ends on a word that needs more
                      "fan on isaac pi to [unk] percent",      # a word the recogniser didn't know
                      "spool one isaac pi to forty",           # "on" heard as "one": two numbers
                      "turn fan up lot on baran pi",           # "a lot" without its "a"
                      "blah blah"):                            # not a command
            self.assertIsNone(self.why(guess, 5.0), guess)

    def test_at_the_end_a_complete_command_is_used_without_waiting(self):
        self.assertEqual(self.why("fan on isaac pi to forty percent", 0.0, final=True), "end")
        self.assertIsNone(self.why("blah blah", 0.0, final=True))        # -> whisper

    def test_a_heater_sentence_may_end_on_hundred_once_the_person_stops(self):
        said = "set the heater on isaac pi to two hundred"
        self.assertIsNone(R.decide(said, R.QUIET_S))                 # "... and ten" may follow
        self.assertEqual(R.decide(said, 0.0, final=True).text, said)
        self.assertIsNone(R.decide("turn off yoon", 0.0))            # "... pie fan" may follow
        self.assertIsNotNone(R.decide("turn off yoon", 0.0, final=True))

    def test_sounds_like_table(self):
        self.assertEqual(R.map_heard("Extrude are  to five"), "extruder to five")
        self.assertEqual(R.map_heard("extrude to five"), "extruder to five")
        self.assertEqual(R.map_heard("extruder"), "extruder")            # already right: left alone

    def test_word_list_holds_only_words_the_grammar_reads(self):
        extra = set(R.WORDS) - R.grammar_words()
        self.assertEqual(extra, set(), f"in WORDS but not read by the grammar: {sorted(extra)}")

    def test_word_list_for_the_recogniser(self):
        words, missing = R.vosk_words(lambda w: w != "extruder")
        self.assertEqual(missing, ["extruder"])
        self.assertNotIn("extruder", words)
        self.assertIn("extrude", words)                                  # the heard form is listened for
        self.assertEqual(words[-1], R.UNK)


# ------------------------------------------------------------------------------------------------ the hub side
class FakeBridge:
    def __init__(self):
        self.said, self.audios = [], []

    def key(self, me):
        return me["name"]

    def say(self, me, text, source, target):
        self.said.append((me["name"], text, source, target))
        return {"ok": True, "turn": {"reply": "done"}}

    def audio(self, me, wav, target):
        self.audios.append((me["name"], len(wav), target))
        return {"ok": True, "heard": "whisper heard this", "turn": {"reply": "ok"}}


class FakeHub:
    def __init__(self):
        self.voice = FakeBridge()


class FakeClient:
    """Scripted Vosk: feed() gives the next guess of `script` (the last one repeats); flush()/end() give `final`."""

    def __init__(self, script=("",), final=None, fail=False):
        self.script, self.final, self.fail = list(script), final, fail
        self.calls = []

    def feed(self, sid, pcm):
        self.calls.append("feed")
        if self.fail:
            raise OSError("down")
        return self.script.pop(0) if len(self.script) > 1 else self.script[0]

    def _final(self, name):
        self.calls.append(name)
        if self.fail:
            raise OSError("down")
        return self.final if self.final is not None else self.script[0]

    def flush(self, sid):
        return self._final("flush")

    def end(self, sid):
        return self._final("end")

    def drop(self, sid):
        self.calls.append("drop")


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


ME = {"name": "hung", "role": "operator"}


class HubStreamTest(unittest.TestCase):
    def rig(self, **client):
        self.hub, self.client, self.clock = FakeHub(), FakeClient(**client), Clock()
        self.stream = vs.VoiceStream(self.hub, client=self.client, clock=self.clock)
        self.seq = 0

    def send(self, pcm=LOUD, sid=SID, me=ME, **kw):
        r = self.stream.piece(me, sid, self.seq, pcm, **kw)
        self.seq += 1
        return r

    def test_stop_all_acts_on_the_running_guess_without_waiting(self):
        self.rig(script=["", "stop", "stop all"])
        self.assertEqual(self.send()["state"], "listening")
        self.assertEqual(self.send()["state"], "listening")      # bare "stop", still loud: wait
        r = self.send()
        self.assertEqual((r["state"], r["by"], r["heard"]), ("done", "stream", "stop all"))
        self.assertEqual(self.hub.voice.said, [("hung", "stop all", "voice", None)])
        self.assertNotIn("flush", self.client.calls)             # no quiet was needed

    def test_stop_machine_acts_when_the_name_arrives(self):
        self.rig(script=["stop", "stop isaac"])
        self.send()
        r = self.send()
        self.assertEqual(r["heard"], "stop isaac")
        self.assertEqual(len(self.hub.voice.said), 1)

    def test_bare_stop_then_quiet_is_stop_all(self):
        self.rig(script=["stop"])
        self.send()
        for _ in range(3):
            self.assertEqual(self.send(QUIET)["state"], "listening")
        r = self.send(QUIET)                                      # 0.4 s of quiet
        self.assertEqual((r["state"], r["heard"]), ("done", "stop"))
        self.assertEqual(G.parse(self.hub.voice.said[0][1]).intent.action, "stop_all")

    def test_a_command_waits_for_the_quiet_and_uses_the_flushed_words(self):
        self.rig(script=["fan on isaac pi", "fan on isaac pi to"], final="fan on isaac pi to forty percent")
        self.send()
        self.send()
        self.assertEqual(self.hub.voice.said, [])
        for _ in range(3):
            self.send(QUIET)
        r = self.send(QUIET, target="baran-pi")
        self.assertEqual(r["heard"], "fan on isaac pi to forty percent")
        self.assertEqual(self.hub.voice.said, [("hung", "fan on isaac pi to forty percent", "voice", "baran-pi")])

    def test_steady_speech_from_the_first_moment_is_not_taken_for_quiet(self):
        """A recording that starts mid-speech has no quiet level yet: a complete guess must still wait."""
        self.rig(script=["fan on isaac pi to forty"], final="fan on isaac pi to forty")
        for _ in range(8):
            self.assertEqual(self.send()["state"], "listening")      # "five" may still be coming
        self.assertEqual(self.hub.voice.said, [])

    def test_sounds_like_is_applied_to_the_guess(self):
        self.rig(script=["extrude are to five"])
        self.assertEqual(self.send()["guess"], "extruder to five")

    def test_no_command_at_the_end_goes_to_whisper_with_the_whole_recording(self):
        self.rig(script=["[unk] [unk]"])
        for _ in range(5):
            self.send()
        r = self.send(end=True)
        self.assertEqual((r["state"], r["by"], r["heard"]), ("done", "whisper", "whisper heard this"))
        self.assertEqual(self.hub.voice.said, [])
        self.assertEqual(self.hub.voice.audios, [("hung", 44 + 6 * len(LOUD), None)])

    def test_service_down_falls_back_to_whisper_and_new_recordings_skip_it(self):
        self.rig(fail=True)
        r = self.send()
        self.assertEqual((r["state"], r["stream"]), ("listening", False))
        for _ in range(4):
            self.send()
        self.assertEqual(self.send(end=True)["by"], "whisper")
        self.assertEqual(self.client.calls.count("feed"), 1)      # asked once, then left alone
        self.seq = 0
        self.send(sid="cd" * 8)
        self.assertEqual(self.client.calls.count("feed"), 1)      # a new recording within DOWN_RETRY_S skips it
        self.clock.t += vs.DOWN_RETRY_S + 1
        self.seq = 0
        self.send(sid="ef" * 8)
        self.assertEqual(self.client.calls.count("feed"), 2)      # later it is tried again

    def test_a_piece_sent_twice_does_nothing_twice(self):
        self.rig(script=["stop all"])
        first = self.send()
        again = self.stream.piece(ME, SID, 0, LOUD)
        self.assertEqual(again, first)
        self.assertEqual(len(self.hub.voice.said), 1)

    def test_a_lost_piece_ends_the_recording_with_an_error(self):
        self.rig()
        self.send()
        r = self.stream.piece(ME, SID, 5, LOUD)
        self.assertFalse(r["ok"])
        self.assertNotIn(SID, self.stream.sessions)

    def test_cancel(self):
        self.rig(script=["fan on isaac pi to forty percent"])
        self.send()
        self.assertEqual(self.send(b"", cancel=True)["state"], "cancelled")
        self.assertEqual(self.hub.voice.said, [])
        self.assertIn("drop", self.client.calls)

    def test_someone_else_cannot_feed_my_recording(self):
        self.rig()
        self.send()
        r = self.stream.piece({"name": "isaac", "role": "operator"}, SID, 1, LOUD)
        self.assertFalse(r["ok"])
        self.assertEqual(self.hub.voice.said, [])

    def test_a_new_talk_press_drops_my_old_recording(self):
        self.rig()
        self.send()
        self.stream.piece(ME, "cd" * 8, 0, LOUD)
        self.assertEqual(list(self.stream.sessions), ["cd" * 8])

    def test_idle_recordings_are_dropped(self):
        self.rig()
        self.send()
        self.clock.t += vs.SESSION_IDLE_S + 1
        self.stream.piece({"name": "isaac", "role": "operator"}, "cd" * 8, 0, LOUD)
        self.assertNotIn(SID, self.stream.sessions)

    def test_bad_requests(self):
        self.rig()
        self.assertFalse(self.stream.piece(ME, "not hex!", 0, LOUD)["ok"])
        self.assertFalse(self.stream.piece(ME, SID, "x", LOUD)["ok"])
        self.assertFalse(self.stream.piece(ME, SID, 0, bytes(vs.MAX_PIECE_BYTES + 2))["ok"])
        self.assertFalse(self.stream.piece(ME, SID, 3, LOUD)["ok"])          # no such recording
        self.assertEqual(self.hub.voice.said, [])

    def test_the_recording_is_capped_like_a_whole_clip(self):
        self.rig(script=["[unk]"])
        big = LOUD * 20                                           # 2 s a piece
        r = None
        for _ in range(int(C.MAX_AUDIO_S // 2) + 1):
            r = self.send(big)
            if r["state"] == "done":
                break
        self.assertEqual((r["state"], r["by"]), ("done", "whisper"))
        self.assertLessEqual(self.hub.voice.audios[0][1], 44 + vs.MAX_BYTES)

    def test_text_goes_through_say_so_the_safety_rules_are_the_bridges(self):
        """The stream never acts itself: every acted guess is one VoiceBridge.say(me, text, "voice", target) call,
        the same entry a whisper result uses, so switches, roles and confirmations are decided there."""
        self.rig(script=["start hung pi"], final="start hung pi")
        self.send()
        for _ in range(4):
            self.send(QUIET)
        self.assertEqual(self.hub.voice.said, [("hung", "start hung pi", "voice", None)])


# ------------------------------------------------------------------------------------------------ the Vosk service
class FakeRecogniser:
    """Vosk's KaldiRecognizer, scripted: each AcceptWaveform() takes the next (fixed, text) step."""

    def __init__(self, steps):
        self.steps, self.now = list(steps), (False, "")

    def AcceptWaveform(self, pcm):
        if self.steps:
            self.now = self.steps.pop(0)
        return self.now[0]

    def Result(self):
        return json.dumps({"text": self.now[1]})

    def PartialResult(self):
        return json.dumps({"partial": self.now[1]})

    def FinalResult(self):
        return json.dumps({"text": "final words"})


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.made = 0

        def new():
            self.made += 1
            return FakeRecogniser([(False, "stop"), (True, "stop all"), (False, "fan")])

        self.server = srv.make_server(new, port=0, words=135, missing=("extruder",))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def post(self, path, body=b""):
        req = urllib.request.Request(self.url + path, data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_health(self):
        with urllib.request.urlopen(self.url + "/health", timeout=5) as r:
            h = json.loads(r.read())
        self.assertEqual((h["ok"], h["words"], h["missing"]), (True, 135, ["extruder"]))

    def test_running_guess_is_fixed_text_plus_the_partial(self):
        feed = f"/feed?sid={SID}"
        self.assertEqual(self.post(feed, QUIET)[1]["text"], "stop")
        self.assertEqual(self.post(feed, QUIET)[1]["text"], "stop all")          # fixed by Vosk's own end-of-speech
        self.assertEqual(self.post(feed, QUIET)[1]["text"], "stop all fan")      # fixed + new partial
        self.assertEqual(self.made, 1)

    def test_end_gives_the_final_text_and_forgets_the_session(self):
        self.post(f"/feed?sid={SID}", QUIET)
        self.assertEqual(self.post(f"/end?sid={SID}")[1]["text"], "final words")
        self.assertEqual(self.server.sessions, {})
        self.assertEqual(self.post(f"/end?sid={SID}")[1], {"ok": True, "text": ""})

    def test_flush_keeps_the_session(self):
        self.post(f"/feed?sid={SID}", QUIET)
        self.assertEqual(self.post(f"/flush?sid={SID}")[1]["text"], "final words")
        self.assertIn(SID, self.server.sessions)

    def test_drop(self):
        self.post(f"/feed?sid={SID}", QUIET)
        self.assertEqual(self.post(f"/drop?sid={SID}"), (200, {"ok": True}))
        self.assertEqual(self.server.sessions, {})

    def test_bad_input(self):
        self.assertEqual(self.post("/feed?sid=nope", QUIET)[0], 400)
        self.assertEqual(self.post(f"/feed?sid={SID}", b"abc")[0], 400)          # odd number of bytes
        self.assertEqual(self.post(f"/nothing?sid={SID}")[0], 404)

    def test_at_most_max_sessions(self):
        for i in range(srv.MAX_SESSIONS + 3):
            self.post(f"/feed?sid={i:016x}", QUIET)
        self.assertLessEqual(len(self.server.sessions), srv.MAX_SESSIONS)

    def test_only_a_loopback_address(self):
        with self.assertRaises(ValueError):
            srv.make_server(lambda: None, host="0.0.0.0", port=0)


if __name__ == "__main__":
    unittest.main()
