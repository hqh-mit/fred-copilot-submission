"""Headless fibre-diameter vision for fred-core (no Qt).

A port of the stock pipeline in fred-device/fiber_camera.py: grey image, optional erode / dilate / Gaussian blur /
binary threshold, Canny edges, HoughLinesP line segments, then the pixel distance between the fibre's two edges
times a calibration factor (mm per pixel).

measure_diameter() is a pure function of the image, so it gives the same answer on a FrED Pi (straight from the
camera) and on host-pi (from a JPEG the Pi sent). It never raises: when it can't measure, mm is None and `reason`
says why in plain words.

numpy and cv2 are imported only when first needed, so this module imports on a machine without them.
"""
from __future__ import annotations

import collections
import math
import os
import time
from dataclasses import dataclass

# Stock calibration default (fred-device/user_interface.py, used when no calibration is stored).
STOCK_MM_PER_PX = 0.00782324

_libs_cache = None


def _libs():
    """Import cv2 and numpy on first use. Raises ImportError if either is missing."""
    global _libs_cache
    if _libs_cache is None:
        import cv2
        import numpy as np
        # fred-core is pinned to CPU core 0 so the LLM can use cores 1-3; stop OpenCV starting a thread per core.
        cv2.setNumThreads(1)
        _libs_cache = (cv2, np)
    return _libs_cache


@dataclass
class VisionSettings:
    """Same defaults as the stock app. The stock sliders for Canny and Hough had no effect (fiber_camera.py
    hard-codes 100/250/30); here they are real settings."""
    erode: bool = True
    dilate: bool = True
    gaussian: bool = True
    binary: bool = True
    binary_threshold: int = 100       # stock cv2.threshold level
    canny_lower: int = 100
    canny_upper: int = 250
    hough_threshold: int = 30
    min_line_length: int = 30
    max_line_gap: int = 100
    mm_per_px: float = STOCK_MM_PER_PX
    crop_middle: bool = True          # stock keeps only the middle half of the rows
    # Not in stock: used to turn line segments into edges robustly (see _edges_from_lines).
    max_angle_deg: float = 15.0       # segments further than this from the fibre direction are ignored
    edge_merge_px: float = 4.0        # segments closer than this across the fibre belong to the same edge
    min_width_px: float = 3.0         # two "edges" closer than this are really one edge


@dataclass
class DiameterResult:
    mm: float | None
    px: float | None
    edges_found: int                  # distinct parallel fibre edges found (a good reading has 2)
    reason: str | None = None         # plain words when mm is None


def measure_diameter(frame_bgr, settings: VisionSettings | None = None) -> DiameterResult:
    """Measure the fibre diameter in one BGR (or grey) frame. Never raises."""
    settings = settings or VisionSettings()
    try:
        cv2, np = _libs()
    except ImportError:
        return DiameterResult(None, None, 0, "OpenCV not installed")
    try:
        return _measure(cv2, np, frame_bgr, settings)
    except Exception as exc:   # a bad frame or setting must never stop the control loop
        return DiameterResult(None, None, 0, f"vision error: {exc}")


def _to_gray(cv2, np, frame):
    """BGR, BGRA or grey -> grey uint8, or None if it isn't an image."""
    if not isinstance(frame, np.ndarray) or frame.size == 0:
        return None
    if frame.dtype != np.uint8:
        frame = np.clip(frame, 0, 255).astype(np.uint8)
    if frame.ndim == 2:
        return frame
    if frame.ndim == 3 and frame.shape[2] == 1:
        return frame[:, :, 0]
    if frame.ndim == 3 and frame.shape[2] == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    return None


def _measure(cv2, np, frame, s: VisionSettings) -> DiameterResult:
    if frame is None:
        return DiameterResult(None, None, 0, "no frame")
    gray = _to_gray(cv2, np, frame)
    if gray is None:
        return DiameterResult(None, None, 0, "not an image")
    if s.crop_middle:
        h = gray.shape[0]
        gray = gray[h // 4:3 * h // 4, :]

    # Stock filter chain (fiber_camera.get_edges). Erode then dilate with the same kernel removes bright specks
    # smaller than the kernel without changing the width of the fibre.
    kernel = np.ones((5, 5), np.uint8)
    if s.erode:
        gray = cv2.erode(gray, kernel, iterations=2)
    if s.dilate:
        gray = cv2.dilate(gray, kernel, iterations=2)
    if s.gaussian:
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
    if s.binary:
        _, gray = cv2.threshold(gray, int(s.binary_threshold), 255, cv2.THRESH_BINARY)
    edges = cv2.Canny(gray, int(s.canny_lower), int(s.canny_upper), apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, int(s.hough_threshold),
                            minLineLength=int(s.min_line_length), maxLineGap=int(s.max_line_gap))
    if lines is None or len(lines) == 0:
        return DiameterResult(None, None, 0, "no fibre edges found")

    segments = [tuple(float(v) for v in line) for line in lines.reshape(-1, 4)]
    found, px = _edges_from_lines(segments, s)
    if px is None:
        return DiameterResult(None, None, found, "only one fibre edge found" if found == 1
                              else "no fibre edges found")
    if not (s.mm_per_px and s.mm_per_px > 0):
        return DiameterResult(None, px, found, "camera not calibrated")
    return DiameterResult(px * s.mm_per_px, px, found, None)


def _edges_from_lines(segments, s: VisionSettings):
    """Line segments (x0, y0, x1, y1) -> (number of edges found, width in px or None).

    Stock (get_fiber_diameter) takes the spread of the segments' x coordinates. That is right for one straight,
    vertical segment per edge, but it over-reads when an edge is split into several segments on a tilted fibre,
    and it reads 0 for a horizontal fibre. Here: find the fibre direction, measure each segment's position across
    the fibre, group segments into edges, and take the distance between the two strongest edges. For a straight,
    untilted fibre this gives about the same number as stock.
    """
    # Fibre direction: length-weighted mean of segment angles. Angles are doubled so 0 and 180 degrees agree.
    cx = cy = 0.0
    info = []
    for x0, y0, x1, y1 in segments:
        length = math.hypot(x1 - x0, y1 - y0)
        if length <= 0:
            continue
        angle = math.atan2(y1 - y0, x1 - x0)
        cx += length * math.cos(2 * angle)
        cy += length * math.sin(2 * angle)
        info.append((length, angle, (x0 + x1) / 2, (y0 + y1) / 2))
    if not info:
        return 0, None
    theta = math.atan2(cy, cx) / 2
    # Position across the fibre = distance of the segment's midpoint from a line through (0, 0) along the fibre.
    nx, ny = -math.sin(theta), math.cos(theta)
    limit = math.radians(s.max_angle_deg)
    across = []
    for length, angle, mx, my in info:
        diff = abs((angle - theta + math.pi / 2) % math.pi - math.pi / 2)
        if diff <= limit:
            across.append((mx * nx + my * ny, length))
    if not across:
        return 0, None
    across.sort()

    # Group neighbouring positions into edges; each edge's position is the length-weighted mean.
    groups = [[across[0]]]
    for pos, length in across[1:]:
        if pos - groups[-1][-1][0] > s.edge_merge_px:
            groups.append([])
        groups[-1].append((pos, length))
    edges = []
    for g in groups:
        weight = sum(length for _, length in g)
        edges.append((weight, sum(p * length for p, length in g) / weight))
    if len(edges) < 2:
        return len(edges), None
    # The two strongest edges are the fibre; shorter stray lines (dust, glare) are ignored.
    edges.sort(reverse=True)
    width = abs(edges[0][1] - edges[1][1])
    if width < s.min_width_px:
        return 1, None
    return len(edges), width


# ---------------------------------------------------------------- JPEG
def encode_jpeg(frame_bgr, quality: int = 70) -> bytes:
    """BGR frame -> JPEG bytes. Returns b"" if it can't encode (no OpenCV, bad frame)."""
    try:
        cv2, _ = _libs()
        ok, buf = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        return buf.tobytes() if ok else b""
    except Exception:
        return b""


def decode_jpeg(data: bytes):
    """JPEG bytes -> BGR frame, or None if the bytes aren't a readable image."""
    try:
        cv2, np = _libs()
        if not data:
            return None
        return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


# ---------------------------------------------------------------- camera
class Camera:
    """USB camera (/dev/video0 on the FrED), opened on the first grab().

    grab() returns a BGR frame, or None with the cause in .reason; it never raises. After a failure the camera is
    closed and re-opened on a later grab, no sooner than retry_s, so a replugged camera comes back by itself.
    Note: a read can block for up to OpenCV's V4L2 timeout (about 10 s) if the camera hangs, so call grab() from
    its own thread, not from the temperature loop.
    """

    def __init__(self, device: int | str = 0, width: int = 640, height: int = 480,
                 retry_s: float = 2.0, clock=time.monotonic):
        self.device = device
        self.width = width
        self.height = height
        self.retry_s = retry_s
        self.clock = clock
        self.ok = False
        self.reason: str | None = "not opened yet"
        self._cap = None
        self._next_open = 0.0

    def _path(self) -> str | None:
        if isinstance(self.device, int):
            return f"/dev/video{self.device}"
        return self.device if str(self.device).startswith("/dev/") else None

    def _fail(self, reason: str) -> None:
        self.ok = False
        self.reason = reason
        self._release()
        self._next_open = self.clock() + self.retry_s

    def load(self) -> None:
        """Load OpenCV and numpy now. On a Pi whose memory the model has filled this takes seconds and holds up every
        thread, so fred-core calls it before its watchdog starts counting. grab() reports a missing library."""
        try:
            _libs()
        except ImportError:
            pass

    def _release(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    def _open(self, cv2) -> bool:
        path = self._path()
        # Checking the device file first avoids OpenCV probing (and printing warnings) for a camera that isn't there.
        if path and os.name == "posix" and not os.path.exists(path):
            self._fail(f"no camera at {path}")
            return False
        cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2) if hasattr(cv2, "CAP_V4L2") else None
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            cap = cv2.VideoCapture(self.device)   # stock way, any backend
        if not cap.isOpened():
            cap.release()
            self._fail(f"camera {self.device} won't open")
            return False
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self._cap = cap
        return True

    def grab(self):
        """One BGR frame, or None (see .reason)."""
        try:
            cv2, _ = _libs()
        except ImportError:
            self.ok, self.reason = False, "OpenCV not installed"
            return None
        try:
            if self._cap is None:
                if self.clock() < self._next_open:
                    return None
                if not self._open(cv2):
                    return None
            ok, frame = self._cap.read()
            if not ok or frame is None:
                self._fail("camera read failed")
                return None
            self.ok, self.reason = True, None
            return frame
        except Exception as exc:
            self._fail(f"camera error: {exc}")
            return None

    def close(self) -> None:
        self._release()
        self.ok = False
        self.reason = "closed"


# ---------------------------------------------------------------- averaging
class DiameterAverager:
    """Rolling mean over the last n readings. Failed readings (None) take a slot but don't count, so the mean
    goes to None when there has been no valid reading in the last n."""

    def __init__(self, n: int = 10):
        self.n = max(1, int(n))
        self._values: collections.deque = collections.deque(maxlen=self.n)

    def add(self, mm: float | None) -> float | None:
        """Add one reading (mm or None) and return the new mean."""
        ok = mm is not None and isinstance(mm, (int, float)) and math.isfinite(mm)
        self._values.append(float(mm) if ok else None)
        return self.mean

    @property
    def mean(self) -> float | None:
        valid = [v for v in self._values if v is not None]
        return sum(valid) / len(valid) if valid else None

    def clear(self) -> None:
        self._values.clear()
