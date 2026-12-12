"""Tests for fleet/hub/host_vision.py: diameter measurement on host-pi for FrED Pis running a model.

No broker, no threads unless a test says so. Fake publish and fake clocks. The tests that draw and measure a real
frame are skipped when numpy or OpenCV isn't installed (like test_core_vision.py); the rest run everywhere.
"""
import json
import logging
import threading
import unittest
from types import SimpleNamespace

from fleet import common as C
from fleet.core import api
from fleet.core.fred_core import Core
from fleet.core.hardware import FakeHardware
from fleet.hub import host_vision as HV

try:
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    HAVE_CV = True
except ImportError:
    HAVE_CV = False

PI = C.FRED_MACHINES[0]
OTHER = C.FRED_MACHINES[1]


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class Sent(list):
    def __call__(self, topic, payload):
        self.append((topic, json.loads(payload)))


def fake_decode(data):
    """b"bad" -> unreadable; anything else -> a stand-in frame that is just the bytes."""
    return None if data == b"bad" else data


def fake_measure(timer, cost_s=0.0):
    """Frame b"<number>" measures as that number of mm; b"none" -> no reading. Each call advances timer by cost_s."""
    def measure(frame, settings):
        timer.t += cost_s
        if frame == b"none":
            return SimpleNamespace(mm=None, px=None, edges_found=0, reason="no fibre found")
        if frame == b"boom":
            raise RuntimeError("boom")
        return SimpleNamespace(mm=float(frame.decode()), px=None, edges_found=2, reason=None)
    return measure


def make(pis=None, cost_s=0.0):
    clock, timer, sent = Clock(), Clock(0.0), Sent()
    hv = HV.HostVision(sent, clock=clock, timer=timer, pis=pis, decode=fake_decode,
                       measure=fake_measure(timer, cost_s))
    return hv, clock, timer, sent


def frame_topic(pi):
    return api.core_topic(pi, "frame")


class RoutingTests(unittest.TestCase):
    def test_default_pis_are_the_fred_machines(self):
        hv = HV.HostVision(lambda *a: None)
        self.assertEqual(set(hv.workers), set(C.FRED_MACHINES))
        self.assertNotIn(C.HUB, hv.workers)

    def test_measures_and_publishes_to_that_pis_diameter_topic(self):
        hv, clock, _, sent = make()
        self.assertTrue(hv.on_frame(frame_topic(PI), b"0.42"))
        msg = hv.workers[PI].process_one()
        self.assertEqual(msg, {"ts": 1000.0, "mm": 0.42})
        self.assertEqual(sent, [(api.core_topic(PI, "diameter"), {"ts": 1000.0, "mm": 0.42})])

    def test_unknown_pi_and_odd_topics_ignored(self):
        hv, _, _, sent = make()
        for topic in ("fred/stranger-pi/core/frame", f"fred/{C.HUB}/core/frame", f"fred/{PI}/core/telemetry",
                      f"fred/{PI}/frame", f"fred/{PI}/core/frame/x", "other/x/core/frame"):
            self.assertFalse(hv.on_frame(topic, b"0.4"), topic)
        for w in hv.workers.values():
            self.assertIsNone(w.process_one())
        self.assertEqual(sent, [])
        self.assertIn("ignored 6", hv.stats_line())

    def test_text_payload_ignored(self):
        hv, _, _, sent = make()
        self.assertFalse(hv.on_frame(frame_topic(PI), "0.4"))
        self.assertIsNone(hv.workers[PI].process_one())


class NewestFrameTests(unittest.TestCase):
    def test_newest_frame_wins_and_old_ones_are_dropped(self):
        hv, clock, _, sent = make()
        for i, mm in enumerate((b"0.30", b"0.31", b"0.32")):
            clock.t = 1000.0 + i
            hv.on_frame(frame_topic(PI), mm)
        w = hv.workers[PI]
        self.assertEqual(w.process_one(), {"ts": 1002.0, "mm": 0.32})
        self.assertIsNone(w.process_one())          # nothing queued behind it
        self.assertEqual(len(sent), 1)
        self.assertEqual(w.dropped, 2)

    def test_one_pi_does_not_hold_up_another(self):
        hv, _, _, sent = make()
        hv.on_frame(frame_topic(PI), b"0.30")
        hv.on_frame(frame_topic(OTHER), b"0.50")
        self.assertEqual(hv.workers[OTHER].process_one()["mm"], 0.50)
        self.assertEqual(hv.workers[PI].process_one()["mm"], 0.30)

    def test_threads_process_the_newest_frame(self):
        """With real worker threads: a frame submitted while one is being measured replaces older waiting ones."""
        hv, clock, _, sent = make()
        gate, started = threading.Event(), threading.Event()
        measure = hv.workers[PI].measure

        def slow(frame, settings):
            if frame == b"0.30":
                started.set()
                gate.wait(5)
            return measure(frame, settings)
        hv.workers[PI].measure = slow
        done = threading.Event()
        hv.workers[PI].publish = lambda t, p: (sent(t, p), done.set() if json.loads(p)["mm"] == 0.33 else None)
        hv.start()
        try:
            hv.on_frame(frame_topic(PI), b"0.30")
            self.assertTrue(started.wait(5))
            for mm in (b"0.31", b"0.32", b"0.33"):
                hv.on_frame(frame_topic(PI), mm)
            gate.set()
            self.assertTrue(done.wait(5))
        finally:
            hv.stop()
        self.assertEqual([m["mm"] for _, m in sent], [0.30, 0.33])


class BadFrameTests(unittest.TestCase):
    def test_bad_jpeg_gives_null_and_worker_carries_on(self):
        hv, _, _, sent = make()
        w = hv.workers[PI]
        hv.on_frame(frame_topic(PI), b"bad")
        self.assertEqual(w.process_one()["mm"], None)
        hv.on_frame(frame_topic(PI), b"boom")       # measure raises: still a null, not a crash
        self.assertEqual(w.process_one()["mm"], None)
        hv.on_frame(frame_topic(PI), b"none")
        self.assertEqual(w.process_one()["mm"], None)
        hv.on_frame(frame_topic(PI), b"0.40")
        self.assertEqual(w.process_one()["mm"], 0.40)
        self.assertEqual([m["mm"] for _, m in sent], [None, None, None, 0.40])

    def test_non_finite_reading_published_as_null(self):
        hv, _, _, sent = make()
        hv.on_frame(frame_topic(PI), b"nan")
        self.assertIsNone(hv.workers[PI].process_one()["mm"])
        hv.on_frame(frame_topic(PI), b"inf")
        self.assertIsNone(hv.workers[PI].process_one()["mm"])

    def test_publish_failure_does_not_raise(self):
        def broken(t, p):
            raise OSError("broker gone")
        w = HV.PiWorker(PI, broken, decode=fake_decode, measure=fake_measure(Clock()))
        w.submit(b"0.4", 1.0)
        self.assertEqual(w.process_one()["mm"], 0.4)

    @unittest.skipUnless(HAVE_CV, "numpy/OpenCV not installed")
    def test_real_decoder_on_garbage(self):
        sent = Sent()
        w = HV.PiWorker(PI, sent)
        for junk in (b"", b"\xff\xd8\xff garbage", b"not a jpeg at all" * 50):
            w.submit(junk, 5.0)
            self.assertEqual(w.process_one(), {"ts": 5.0, "mm": None})


class StatsTests(unittest.TestCase):
    def test_stats_line_reports_rate_drops_and_median(self):
        hv, clock, timer, sent = make(cost_s=0.040)
        for mm in (b"0.30", b"0.31"):
            hv.on_frame(frame_topic(PI), mm)            # one dropped
        hv.workers[PI].process_one()
        hv.on_frame(frame_topic(PI), b"none")
        hv.workers[PI].process_one()
        timer.t = 10.0
        line = hv.stats_line()
        self.assertIn(f"{PI} 0.2/s drop 1 med 40 ms max 40 ms none 1/2", line)
        self.assertNotIn(OTHER, line)
        self.assertIn("no frames", hv.stats_line())     # counters reset


class ContractTests(unittest.TestCase):
    """What host-vision publishes is what fred-core's on_diameter accepts."""

    def core_with(self, payload, mode="shared"):
        clock = Clock(500.0)
        core = Core(PI, FakeHardware(), lambda *a: None, clock=clock)
        core.mode = mode
        core.on_diameter(json.loads(payload))
        return core, clock

    def published(self, frame):
        raw = []
        w = HV.PiWorker(PI, lambda t, p: raw.append((t, p)), clock=Clock(), decode=fake_decode,
                        measure=fake_measure(Clock()))
        w.submit(frame, 1000.0)
        w.process_one()
        (topic, payload), = raw
        self.assertIsInstance(payload, str)
        return topic, payload

    def test_reading_reaches_core_as_host_diameter(self):
        topic, payload = self.published(b"0.41")
        self.assertEqual(topic, f"fred/{PI}/core/diameter")
        self.assertEqual(set(json.loads(payload)), {"ts", "mm"})
        core, clock = self.core_with(payload)
        self.assertEqual(core._diameter(clock()), (0.41, "host"))

    def test_null_reaches_core_as_unknown(self):
        _, payload = self.published(b"none")
        core, clock = self.core_with(payload)
        self.assertEqual(core._diameter(clock()), (None, None))


@unittest.skipUnless(HAVE_CV, "numpy/OpenCV not installed")
class RealFrameTests(unittest.TestCase):
    """A drawn fibre, sent as JPEG the way fred-core sends it, measures close to the drawn width."""

    def test_synthetic_frame(self):
        from fleet.core import vision as V
        from fleet.tests.test_core_vision import case
        for width_px in (20, 45, 80):
            frame, truth_px = case(width_px)
            jpg = V.encode_jpeg(frame)
            sent = Sent()
            w = HV.PiWorker(PI, sent)
            w.submit(jpg, 7.0)
            msg = w.process_one()
            self.assertEqual(msg["ts"], 7.0)
            self.assertIsNotNone(msg["mm"], width_px)
            self.assertAlmostEqual(msg["mm"], truth_px * V.STOCK_MM_PER_PX, delta=2.0 * V.STOCK_MM_PER_PX)
            # Same number fred-core would get measuring the same JPEG itself in normal mode (no smoothing).
            local = V.measure_diameter(V.decode_jpeg(jpg), V.VisionSettings()).mm
            self.assertAlmostEqual(msg["mm"], local, places=4)


if __name__ == "__main__":
    unittest.main()
