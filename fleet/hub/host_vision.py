"""host-vision: fibre-diameter measurement on host-pi for FrED Pis that are running a model.

In the model modes ("shared", "own", fleet/core/api.py) fred-core stops measuring the diameter itself and sends a
camera JPEG to fred/<pi>/core/frame about twice a second. This process measures each frame with the same code
fred-core uses locally (fleet/core/vision.py) and sends the answer back on fred/<pi>/core/diameter as
{"ts": <time host-pi received the frame>, "mm": <diameter or null>}.

It runs as its own service (deploy/fred-host-vision.service), not inside the hub, so OpenCV's memory and CPU stay
out of the dashboard process.

- One worker thread per FrED Pi, so a slow Pi's frames never delay another Pi's.
- Each worker keeps only the newest frame. If frames come faster than it can measure, older ones are dropped
  (counted), never queued.
- A bad JPEG or a frame with no fibre gives mm = null. Nothing here raises out of a worker.
- Smoothing: none, on purpose. fred-core in normal mode sends the raw per-frame reading (vision_step), so
  host-pi does the same and the two sources give comparable numbers.
- Every frame's processing time is logged at DEBUG; every FRED_VISION_LOG_S seconds an INFO line gives, per Pi,
  frames measured per second, dropped frames, the median and worst processing time, and the share of frames
  with no reading.

The MQTT wiring is only in main(). HostVision and PiWorker take a publish function and clocks, so tests drive
them without a broker or threads.
"""
from __future__ import annotations

import json
import logging
import math
import os
import signal
import statistics
import threading
import time

from fleet import common as C
from fleet.core import api
from fleet.core import vision as V

log = logging.getLogger("fred-host-vision")

LOG_PERIOD_S = 30.0


class PiWorker:
    """Measures one Pi's frames. submit() is called from the MQTT thread; process_one() from the worker thread
    (or straight from a test)."""

    def __init__(self, pi: str, publish, clock=time.time, timer=time.monotonic,
                 decode=V.decode_jpeg, measure=V.measure_diameter, settings: V.VisionSettings | None = None):
        self.pi = pi
        self.publish = publish            # publish(topic, json_text)
        self.clock = clock                # wall time for "ts"
        self.timer = timer                # monotonic time for processing durations
        self.decode = decode
        self.measure = measure
        self.settings = settings or V.VisionSettings()   # stock defaults, same as fred-core
        self.topic = api.core_topic(pi, "diameter")
        self._cond = threading.Condition()
        self._slot: tuple | None = None   # (jpeg bytes, receive time): the newest frame not yet measured
        self._stopping = False
        # Counters for the periodic log line; reset by take_stats().
        self.received = 0
        self.dropped = 0
        self.measured = 0
        self.no_reading = 0
        self.ms: list[float] = []

    # ------------------------------------------------------------ MQTT thread side
    def submit(self, data: bytes, rx_ts: float) -> None:
        """Keep this frame as the newest. A frame still waiting is replaced (and counted as dropped)."""
        with self._cond:
            if self._slot is not None:
                self.dropped += 1
            self._slot = (data, rx_ts)
            self.received += 1
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._stopping = True
            self._cond.notify()

    # ------------------------------------------------------------ worker side
    def take(self, timeout: float | None = 0.0):
        """Take the newest waiting frame, or None. timeout=None waits until a frame or stop()."""
        with self._cond:
            if self._slot is None and not self._stopping and timeout != 0.0:
                self._cond.wait_for(lambda: self._slot is not None or self._stopping, timeout)
            item, self._slot = self._slot, None
            return item

    def process_one(self, timeout: float | None = 0.0) -> dict | None:
        """Measure the newest waiting frame and publish the result. Returns the published message, or None if
        there was no frame. Never raises."""
        item = self.take(timeout)
        if item is None:
            return None
        data, rx_ts = item
        t0 = self.timer()
        mm, reason = None, None
        try:
            frame = self.decode(data)
            if frame is None:
                reason = "not a readable JPEG"
            else:
                result = self.measure(frame, self.settings)
                mm, reason = getattr(result, "mm", None), getattr(result, "reason", None)
        except Exception as exc:  # noqa: BLE001  decode/measure promise not to raise; be sure anyway
            reason = f"vision error: {exc}"
        if isinstance(mm, bool) or not isinstance(mm, (int, float)) or not math.isfinite(mm):
            mm = None
        ms = (self.timer() - t0) * 1000.0
        msg = {"ts": rx_ts, "mm": None if mm is None else round(float(mm), 5)}
        try:
            self.publish(self.topic, json.dumps(msg))
        except Exception:  # noqa: BLE001  a broker problem must not kill the worker
            log.exception("%s: publish failed", self.pi)
        with self._cond:
            self.measured += 1
            self.no_reading += mm is None
            self.ms.append(ms)
        log.debug("%s: %.1f ms, mm=%s%s", self.pi, ms, msg["mm"], f" ({reason})" if mm is None and reason else "")
        return msg

    def run(self) -> None:
        """Worker thread: measure frames until stop()."""
        while not self._stopping:
            try:
                self.process_one(timeout=1.0)
            except Exception:  # noqa: BLE001  process_one doesn't raise, but never let the thread die
                log.exception("%s: worker error", self.pi)

    def take_stats(self) -> dict:
        """Counters since the last call, then reset them."""
        with self._cond:
            s = {"received": self.received, "dropped": self.dropped, "measured": self.measured,
                 "no_reading": self.no_reading, "ms": self.ms}
            self.received = self.dropped = self.measured = self.no_reading = 0
            self.ms = []
        return s


class HostVision:
    """Routes fred/<pi>/core/frame messages to one PiWorker per FrED Pi."""

    def __init__(self, publish, clock=time.time, timer=time.monotonic, pis=None, **worker_kw):
        self.clock = clock
        self.timer = timer
        self.pis = tuple(C.FRED_MACHINES if pis is None else pis)
        self.workers = {pi: PiWorker(pi, publish, clock=clock, timer=timer, **worker_kw) for pi in self.pis}
        self.ignored = 0
        self._last_stats = timer()
        self._threads: list[threading.Thread] = []

    def on_frame(self, topic: str, payload: bytes) -> bool:
        """MQTT message on fred/<pi>/core/frame. Returns True if the frame was kept for measuring."""
        parts = topic.split("/")
        if len(parts) != 4 or parts[0] != "fred" or parts[2] != "core" or parts[3] != "frame":
            self.ignored += 1
            return False
        w = self.workers.get(parts[1])
        if w is None or not isinstance(payload, (bytes, bytearray)):
            self.ignored += 1
            return False
        w.submit(bytes(payload), self.clock())
        return True

    def start(self) -> None:
        for w in self.workers.values():
            t = threading.Thread(target=w.run, name=f"vision-{w.pi}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        for w in self.workers.values():
            w.stop()
        for t in self._threads:
            t.join(timeout=5)

    def stats_line(self) -> str:
        """One plain line for the log: per Pi, frames measured per second, dropped, median/max ms, no reading."""
        now = self.timer()
        span = max(now - self._last_stats, 1e-9)
        self._last_stats = now
        bits = []
        for pi, w in self.workers.items():
            s = w.take_stats()
            if not s["received"] and not s["measured"]:
                continue
            ms = s["ms"]
            med = statistics.median(ms) if ms else 0.0
            worst = max(ms) if ms else 0.0
            bits.append(f"{pi} {s['measured'] / span:.1f}/s drop {s['dropped']} "
                        f"med {med:.0f} ms max {worst:.0f} ms none {s['no_reading']}/{s['measured']}")
        if self.ignored:
            bits.append(f"ignored {self.ignored}")
            self.ignored = 0
        return f"vision over {span:.0f} s: " + ("; ".join(bits) if bits else "no frames")


def main() -> None:
    import paho.mqtt.client as mqtt

    level = os.environ.get("FRED_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO), format="%(asctime)s %(levelname)s %(message)s")
    log_period = float(os.environ.get("FRED_VISION_LOG_S", LOG_PERIOD_S))

    # Same broker login as the hub (its ACL allows readwrite on fred/#); a different client id so the broker
    # doesn't drop the hub's own connection.
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fred-host-vision")
    client.username_pw_set("hub", os.environ["FRED_MQTT_PASS"])
    # qos 0 both ways: a late diameter is worse than a lost one (fred-core marks it stale after 5 s anyway).
    hv = HostVision(publish=lambda t, p: client.publish(t, p, qos=0))

    client.on_connect = lambda c, *a: (log.info("connected to broker"), c.subscribe("fred/+/core/frame", qos=0))
    client.on_message = lambda c, u, m: hv.on_frame(m.topic, m.payload)
    client.reconnect_delay_set(1, 10)
    client.connect_async(os.environ.get("FRED_BROKER", "127.0.0.1"), 1883, keepalive=10)
    hv.start()
    client.loop_start()
    log.info("fred-host-vision up for %s", ", ".join(hv.pis))
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    try:
        while not stop.wait(log_period):
            log.info("%s", hv.stats_line())
    except KeyboardInterrupt:
        pass
    client.loop_stop()
    hv.stop()


if __name__ == "__main__":
    main()
