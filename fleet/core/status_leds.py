"""Status LED state machine and NeoPixel driver for FrED machines.

Drives the Adafruit 1426 8-LED RGB NeoPixel Stick on GPIO18 (pin 12, PWM0)
wired per docs/WIRING.md (5V <- pin 2, GND <- pin 14, DIN <- GPIO18).

Safety & FMEA rules:
- FMEA E6 ("Off must never mean safe"): healthy idle shows a dim cyan center
  heartbeat; all-dark always indicates unpowered hardware or a stopped daemon.
- Bright RED strobe overrides EVERY other pattern (including Party Mode) on any
  trip, spool stall, link loss, or Tier 3 fault diagnosis.
- Hardware / library errors are strictly isolated: LED failures never raise into
  fred-core's 5 Hz temperature control loop.
"""
from __future__ import annotations

import colorsys
import logging
import math
import os
import threading
import time
from typing import Protocol

log = logging.getLogger("fred-core.leds")

LED_COUNT = 8
LED_PIN = 18
DEFAULT_BRIGHTNESS = 96
DEFAULT_FPS = 15.0

VALID_HINTS = frozenset({"fault", "diagnosed", "alert", "tier2_action", "tier3_thinking", "party"})

LED_MODES: dict[str, dict] = {
    "fault_red_flash": {
        "label": "Fault / Alert",
        "pattern": "Bright red strobe",
        "color": "#ff2b3a",
        "priority": 1,
    },
    "tier2_intervened": {
        "label": "Tier 2 Adjusted",
        "pattern": "Amber double-flash",
        "color": "#ffa81a",
        "priority": 2,
    },
    "tier3_thinking": {
        "label": "27B Diagnosing",
        "pattern": "Violet/cyan back-and-forth scan",
        "color": "#b47aff",
        "priority": 3,
    },
    "armed_wait_button": {
        "label": "Armed · Press Button",
        "pattern": "Violet inward chase",
        "color": "#c06eff",
        "priority": 4,
    },
    "heating": {
        "label": "Heating",
        "pattern": "Warm orange rising bar",
        "color": "#ff7a1a",
        "priority": 5,
    },
    "running_drift": {
        "label": "Extruding · Drift",
        "pattern": "Amber back-and-forth sweep",
        "color": "#ffbe26",
        "priority": 6,
    },
    "running_in_spec": {
        "label": "Extruding · In Spec",
        "pattern": "Emerald steady + cyan glide",
        "color": "#28df8c",
        "priority": 7,
    },
    "party": {
        "label": "Party Mode",
        "pattern": "Rainbow wave (idle only)",
        "color": "#ff54c8",
        "priority": 8,
    },
    "idle_ready": {
        "label": "Idle · Ready",
        "pattern": "Dim cyan center heartbeat",
        "color": "#24bfd4",
        "priority": 9,
    },
}


def choose_led_mode(
    state: str | None,
    *,
    trip: str | None = None,
    spool_warning: bool = False,
    link_lost: bool = False,
    temp_c: float | None = None,
    setpoint_c: float | None = None,
    diam_mm: float | None = None,
    target_diam_mm: float | None = None,
    hint: str | None = None,
    party: bool = False,
) -> str:
    """Resolve the active LED mode using strict safety priority."""
    st = str(state or "idle").lower()
    h = hint if hint in VALID_HINTS else None

    # 1. Fault / trip / diagnosed alert ALWAYS wins (overrides everything, incl. Party Mode).
    if st == "tripped" or bool(trip) or bool(spool_warning) or bool(link_lost) or h in ("fault", "diagnosed", "alert"):
        return "fault_red_flash"

    # 2. Tier 2 autonomous intervention (short-lived amber double-flash).
    if h == "tier2_action":
        return "tier2_intervened"

    # 3. Tier 3 27B cluster streaming / diagnosing.
    if h == "tier3_thinking":
        return "tier3_thinking"

    # 4. Armed and waiting for physical GPIO23 start button press.
    if st == "armed":
        return "armed_wait_button"

    # 5-7. Production running states.
    if st == "running":
        if (
            isinstance(temp_c, (int, float))
            and isinstance(setpoint_c, (int, float))
            and math.isfinite(temp_c)
            and math.isfinite(setpoint_c)
            and temp_c < setpoint_c - 3.0
        ):
            return "heating"
        if (
            isinstance(diam_mm, (int, float))
            and isinstance(target_diam_mm, (int, float))
            and math.isfinite(diam_mm)
            and math.isfinite(target_diam_mm)
            and abs(diam_mm - target_diam_mm) > 0.03
        ):
            return "running_drift"
        return "running_in_spec"

    # 8. Idle-only Party Mode (strictly gated by idle + zero faults above).
    if st == "idle" and (party or h == "party"):
        return "party"

    # 9. Healthy idle: dim cyan heartbeat (FMEA E6: off never means safe).
    return "idle_ready"


def heating_progress(temp_c: float | None, setpoint_c: float | None, ambient_c: float = 25.0) -> float:
    """Normalized 0..1 heating progress for the rising orange bar."""
    if not isinstance(temp_c, (int, float)) or not isinstance(setpoint_c, (int, float)):
        return 0.0
    span = max(1.0, float(setpoint_c) - ambient_c)
    return max(0.0, min(1.0, (float(temp_c) - ambient_c) / span))


def _clamp_rgb(r: float, g: float, b: float) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(round(r)))),
        max(0, min(255, int(round(g)))),
        max(0, min(255, int(round(b)))),
    )


def _triangle_pos(t_s: float, period_s: float, count: int) -> float:
    """Smooth back-and-forth position in [0, count - 1]."""
    if count <= 1:
        return 0.0
    phase = (t_s / max(0.05, period_s)) % 1.0
    u = phase * 2.0 if phase < 0.5 else 2.0 * (1.0 - phase)
    return u * (count - 1)


def render_frame(
    mode: str,
    t_s: float,
    *,
    progress: float = 0.0,
    count: int = LED_COUNT,
) -> list[tuple[int, int, int]]:
    """Return `count` RGB tuples for `mode` at time `t_s` (seconds)."""
    n = max(1, int(count))

    if mode == "fault_red_flash":
        # Unmistakable high-contrast red alternating strobe (4 Hz)
        phase = int(t_s * 6.0) % 4
        if phase in (0, 2):
            return [(255, 16, 20)] * n
        even = phase == 1
        return [(255, 22, 24) if (i % 2 == 0) == even else (45, 0, 2) for i in range(n)]

    if mode == "tier2_intervened":
        # Crisp amber double-flash every 1.0 s with amber edge anchors
        u = t_s % 1.0
        flash = (0.0 <= u < 0.14) or (0.24 <= u < 0.38)
        if flash:
            return [(255, 168, 12)] * n
        return [(110, 58, 0) if i in (0, n - 1) else (16, 8, 0) for i in range(n)]

    if mode == "tier3_thinking":
        # Violet/cyan Knight-Rider scanner sweeping back and forth
        pos = _triangle_pos(t_s, 1.35, n)
        out = []
        for i in range(n):
            d = abs(i - pos)
            glow = max(0.0, 1.0 - d / 2.2) ** 1.6
            # Blend bright cyan core with violet halo
            r = 12 + 150 * glow + 70 * (glow ** 2)
            g = 8 + 90 * glow + 150 * (glow ** 3)
            b = 26 + 225 * glow
            out.append(_clamp_rgb(r, g, b))
        return out

    if mode == "armed_wait_button":
        # Inward violet chase converging on the center LEDs
        half = (n - 1) / 2.0
        wave = (t_s * 2.2) % 1.0
        target_dist = (1.0 - wave) * half
        out = []
        for i in range(n):
            dist = abs(i - half)
            glow = max(0.0, 1.0 - abs(dist - target_dist) / 1.5)
            base = 0.18 + 0.12 * (0.5 + 0.5 * math.sin(t_s * 4.0))
            v = min(1.0, base + 0.82 * glow)
            out.append(_clamp_rgb(195 * v, 70 * v, 255 * v))
        return out

    if mode == "heating":
        # Warm orange rising progress bar with pulsing tip
        p = max(0.05, min(1.0, float(progress)))
        lit = p * n
        pulse = 0.55 + 0.45 * math.sin(t_s * 5.0)
        out = []
        for i in range(n):
            if i + 1 <= lit:
                out.append((255, 96, 12))
            elif i < lit:
                frac = max(0.25, lit - i) * pulse
                out.append(_clamp_rgb(255 * frac, 110 * frac, 14 * frac))
            else:
                out.append((22, 6, 0))
        return out

    if mode == "running_drift":
        # Amber back-and-forth sweep over warm amber floor
        pos = _triangle_pos(t_s, 1.5, n)
        out = []
        for i in range(n):
            glow = max(0.0, 1.0 - abs(i - pos) / 1.9) ** 1.5
            r = 55 + 200 * glow
            g = 28 + 152 * glow
            b = 0 + 18 * glow
            out.append(_clamp_rgb(r, g, b))
        return out

    if mode == "running_in_spec":
        # Steady emerald green with a calm bright cyan bead gliding back and forth
        pos = _triangle_pos(t_s, 2.8, n)
        breathe = 0.82 + 0.18 * math.sin(t_s * 2.1)
        out = []
        for i in range(n):
            bead = max(0.0, 1.0 - abs(i - pos) / 1.6) ** 2.0
            r = 12 * breathe + 110 * bead
            g = 155 * breathe + 100 * bead
            b = 72 * breathe + 175 * bead
            out.append(_clamp_rgb(r, g, b))
        return out

    if mode == "party":
        # Smooth HSV rainbow wave across the 8 LEDs
        out = []
        for i in range(n):
            hue = ((i / n) + t_s * 0.65) % 1.0
            r, g, b = colorsys.hsv_to_rgb(hue, 0.95, 1.0)
            out.append(_clamp_rgb(r * 255, g * 255, b * 255))
        return out

    # Default: idle_ready (dim cyan heartbeat on center LEDs; FMEA E6 never off)
    beat = 0.42 + 0.58 * (0.5 + 0.5 * math.sin(t_s * 1.8))
    mid_lo = (n - 1) // 2
    mid_hi = n // 2
    out = []
    for i in range(n):
        if i in (mid_lo, mid_hi):
            out.append(_clamp_rgb(10 * beat, 115 * beat, 138 * beat))
        else:
            out.append((2, 14, 18))
    return out


class LedBackend(Protocol):
    def show(self, pixels: list[tuple[int, int, int]]) -> None: ...
    def off(self) -> None: ...
    def close(self) -> None: ...


class NullLedBackend:
    """In-memory backend for tests and hosts without NeoPixel hardware."""

    def __init__(self) -> None:
        self.last_frame: list[tuple[int, int, int]] = []
        self.frames_shown = 0
        self.closed = False

    def show(self, pixels: list[tuple[int, int, int]]) -> None:
        self.last_frame = list(pixels)
        self.frames_shown += 1

    def off(self) -> None:
        self.last_frame = [(0, 0, 0)] * LED_COUNT

    def close(self) -> None:
        self.off()
        self.closed = True


class NeoPixelBackend:
    """Physical Adafruit 1426 8-LED NeoPixel Stick on GPIO18 via rpi_ws281x."""

    def __init__(self, pin: int = LED_PIN, count: int = LED_COUNT, brightness: int = DEFAULT_BRIGHTNESS) -> None:
        from rpi_ws281x import Color, PixelStrip  # type: ignore[import-not-found]

        self._Color = Color
        self._count = count
        self._strip = PixelStrip(count, pin, freq_hz=800000, dma=10, invert=False, brightness=brightness, channel=0)
        self._strip.begin()

    def show(self, pixels: list[tuple[int, int, int]]) -> None:
        for i in range(min(self._count, len(pixels))):
            r, g, b = pixels[i]
            self._strip.setPixelColor(i, self._Color(r, g, b))
        self._strip.show()

    def off(self) -> None:
        for i in range(self._count):
            self._strip.setPixelColor(i, self._Color(0, 0, 0))
        self._strip.show()

    def close(self) -> None:
        self.off()


class SysfsLedBackend:
    """Fallback using Pi onboard PWR (red) and ACT (green) LEDs if writable."""

    def __init__(self, base: str = "/sys/class/leds") -> None:
        self._red = os.path.join(base, "PWR", "brightness")
        self._green = os.path.join(base, "ACT", "brightness")
        if not (os.access(self._red, os.W_OK) or os.access(self._green, os.W_OK)):
            raise OSError("Pi onboard sysfs LEDs not writable")

    def _write(self, path: str, on: bool) -> None:
        if os.access(path, os.W_OK):
            with open(path, "w") as f:
                f.write("1" if on else "0")

    def show(self, pixels: list[tuple[int, int, int]]) -> None:
        if not pixels:
            return
        max_r = max(p[0] for p in pixels)
        max_g = max(p[1] for p in pixels)
        self._write(self._red, max_r > 140 and max_r > max_g * 1.4)
        self._write(self._green, max_g > 60)

    def off(self) -> None:
        self._write(self._red, False)
        self._write(self._green, False)

    def close(self) -> None:
        pass


def make_backend(pin: int = LED_PIN, count: int = LED_COUNT, brightness: int = DEFAULT_BRIGHTNESS) -> LedBackend:
    """Pick NeoPixel GPIO18 if available, else Pi sysfs LEDs, else NullLedBackend."""
    try:
        be = NeoPixelBackend(pin=pin, count=count, brightness=brightness)
        log.info("status LEDs: Adafruit 8-LED NeoPixel stick active on GPIO%d", pin)
        return be
    except Exception as exc:  # noqa: BLE001
        log.info("status LEDs: NeoPixel GPIO%d unavailable (%s); trying onboard LEDs", pin, exc)
    try:
        be = SysfsLedBackend()
        log.info("status LEDs: Pi onboard sysfs LED fallback active")
        return be
    except Exception:  # noqa: BLE001
        log.info("status LEDs: no hardware LED backend available; virtual telemetry mode only")
        return NullLedBackend()


class StatusLedController:
    """Non-blocking daemon thread rendering LED patterns at ~15 FPS."""

    def __init__(
        self,
        backend: LedBackend | None = None,
        *,
        fps: float = DEFAULT_FPS,
        count: int = LED_COUNT,
        clock=time.monotonic,
    ) -> None:
        self.backend: LedBackend = backend if backend is not None else NullLedBackend()
        self.fps = max(1.0, float(fps))
        self.count = count
        self.clock = clock
        self._lock = threading.Lock()
        self._mode = "idle_ready"
        self._progress = 0.0
        self._running = threading.Event()
        self._thread: threading.Thread | None = None
        self._t0 = clock()

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def update(self, mode: str, *, progress: float = 0.0) -> None:
        with self._lock:
            self._mode = mode if mode in LED_MODES else "idle_ready"
            self._progress = max(0.0, min(1.0, float(progress)))

    def step(self) -> list[tuple[int, int, int]]:
        with self._lock:
            mode, prog = self._mode, self._progress
        frame = render_frame(mode, max(0.0, self.clock() - self._t0), progress=prog, count=self.count)
        try:
            self.backend.show(frame)
        except Exception:  # noqa: BLE001  LED hardware must never crash fred-core
            log.debug("LED backend show() failed", exc_info=True)
        return frame

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._running.set()
        self._t0 = self.clock()
        self._thread = threading.Thread(target=self._loop, name="status-leds", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        dt = 1.0 / self.fps
        while self._running.is_set():
            self.step()
            time.sleep(dt)

    def stop(self) -> None:
        self._running.clear()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        try:
            self.backend.close()
        except Exception:  # noqa: BLE001
            pass
