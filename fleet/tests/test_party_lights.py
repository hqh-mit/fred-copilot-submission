"""Party Mode light sticks: the colour beat, a Stop-safe start and end, and the hub's message."""
import json
import re
import threading
import unittest
from pathlib import Path

from fleet import common as C
from fleet.agent import party_lights as L
from fleet.core import status_leds
from fleet.hub.party import Party

STATIC = Path(__file__).resolve().parents[1] / "hub" / "static"


class FakeProc:
    def __init__(self, args):
        self.args, self.code, self.terminated, self.killed = args, None, False, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True            # still alive until the test says so

    def kill(self):
        self.killed, self.code = True, -9

    def wait(self, *a, **k):
        raise AssertionError("the agent must never wait for the light process")


class AgentSide(unittest.TestCase):
    def setUp(self):
        self.procs, self.now = [], 100.0
        self.lights = L.PartyLights(popen=lambda a: self.procs.append(FakeProc(a)) or self.procs[-1],
                                    clock=lambda: self.now)

    def test_starts_on_the_hubs_count_and_ends_without_waiting(self):
        self.lights.message({"party": True, "at": 3.0})
        self.assertEqual(self.procs[0].args[-1], "97.000")
        self.now = 110.0
        self.lights.message({"party": True, "at": 13.0})          # same count: leave it running
        self.assertEqual(len(self.procs), 1)
        self.lights.message({"party": False, "at": None})
        self.assertTrue(self.procs[0].terminated)
        self.lights.message({"party": True, "at": 0.0})           # on again before it has gone
        self.assertTrue(self.procs[0].killed)
        self.assertEqual(len(self.procs), 2)

    def test_bad_messages_and_a_failed_start_never_raise(self):
        for msg in (None, [], "on", {"party": "yes"}, {"party": True, "at": "soon"}):
            self.lights.message(msg)
        self.assertEqual(self.procs, [])

        def boom(_):
            raise OSError("no python")
        L.PartyLights(popen=boom).message({"party": True})


class Stick(unittest.TestCase):
    def test_same_colour_on_all_pixels_then_off(self):
        backend, stop, clock = status_leds.NullLedBackend(), threading.Event(), [10.6]

        def core():
            return False

        def wait(_):                                       # look at the stick before it goes dark
            self.assertEqual(backend.last_frame, [L.PALETTE[1]] * status_leds.LED_COUNT)
            stop.set()
        stop.wait = wait
        L.show(backend, stop, 10.0, core=core, clock=lambda: clock[0])
        self.assertEqual(backend.frames_shown, 1)
        self.assertEqual(backend.last_frame, [(0, 0, 0)] * status_leds.LED_COUNT)

    def test_lets_go_when_fred_core_runs(self):
        backend = status_leds.NullLedBackend()
        L.show(backend, threading.Event(), 0.0, core=lambda: True, clock=lambda: 1.0)
        self.assertEqual(backend.frames_shown, 0)

    def test_screen_and_sticks_use_the_same_beat_and_colours(self):
        js, css = (STATIC / "party.js").read_text(), (STATIC / "party.css").read_text()
        self.assertEqual(float(re.search(r"BEAT_S = ([\d.]+);", js).group(1)), L.BEAT_S)
        hexes = ", ".join('"#%02x%02x%02x"' % c for c in L.PALETTE)
        self.assertIn(f"COLOURS = [{hexes}]", js)
        for c in L.PALETTE:
            self.assertIn("--beat: %d, %d, %d;" % c, css)


class HubSide(unittest.TestCase):
    def test_every_fred_is_told_and_gets_the_count(self):
        class Hub(Party):
            def __init__(self):
                self.sent = []
                self.publish = lambda t, p: self.sent.append((t, json.loads(p)))
        h = Hub()
        self.assertIsNone(h.party_t())
        self.assertGreaterEqual(h.set_party(True)["t"], 0.0)
        self.assertEqual([t for t, _ in h.sent], [C.topic(pi, "lights") for pi in C.FRED_MACHINES])
        self.assertTrue(all(m["party"] and m["at"] >= 0 for _, m in h.sent))
        h.sent.clear()
        h.party_mode = False                                      # what Stop all does
        self.assertEqual([m for _, m in h.sent], [{"party": False, "at": None}] * len(C.FRED_MACHINES))


if __name__ == "__main__":
    unittest.main()
