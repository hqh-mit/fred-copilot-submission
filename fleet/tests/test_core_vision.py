"""Tests for fleet/core/vision.py on synthetic frames. No camera needed.

Skipped as a whole when numpy or OpenCV isn't installed (the module itself still imports without them).
"""
import math
import unittest

from fleet.core import vision as V

try:
    import cv2
    import numpy as np
    HAVE_CV = True
except ImportError:
    HAVE_CV = False

TOL_PX = 2.0
W, H = 640, 480


def band_frame(width_px, tilt_deg=0.0, vertical=False, noise=0.0, bright=True, seed=0):
    """A 640x480 BGR frame with a straight band (the fibre) of perpendicular width width_px through the centre.

    vertical=False: band runs left-right; True: top-bottom. tilt_deg rotates it about the centre.
    """
    bg, fg = (20, 210) if bright else (210, 20)
    img = np.full((H, W), bg, np.uint8)
    angle = math.radians(tilt_deg + (90.0 if vertical else 0.0))
    dx, dy = math.cos(angle), math.sin(angle)          # along the band
    nx, ny = -dy, dx                                    # across the band
    cx, cy, half, far = W / 2, H / 2, width_px / 2, 2000
    corners = [(cx + s * far * dx + t * half * nx, cy + s * far * dy + t * half * ny)
               for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    pts = np.array([[round(x * 16), round(y * 16)] for x, y in corners], np.int32)  # 4 fractional bits
    cv2.fillPoly(img, [pts], int(fg), lineType=cv2.LINE_8, shift=4)   # hard edges, no anti-aliasing
    if noise:
        rng = np.random.default_rng(seed)
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


def drawn_width(frame, tilt_deg=0.0, vertical=False):
    """The band's real width in the drawn pixels: fill pixels counted across the centre, times cos(tilt).

    fillPoly includes boundary pixels, so this can be 1 px more than the width asked for."""
    gray = frame[:, :, 0] if frame.ndim == 3 else frame
    line = gray[H // 2, :] if vertical else gray[:, W // 2]
    fill = line[W // 2] if vertical else line[H // 2]
    return int(np.count_nonzero(line == fill)) * math.cos(math.radians(tilt_deg))


def case(width_px, tilt_deg=0.0, vertical=False, **kw):
    """(frame, true width in px). The truth is counted from the same band drawn without noise, because the
    polygon fill includes its boundary pixels and so draws up to about 2 px wider than asked."""
    clean = band_frame(width_px, tilt_deg, vertical)
    truth = drawn_width(clean, tilt_deg, vertical)
    assert abs(truth - width_px) <= 2.5, (truth, width_px)
    return band_frame(width_px, tilt_deg, vertical, **kw), truth


@unittest.skipUnless(HAVE_CV, "numpy and OpenCV not installed")
class MeasureTests(unittest.TestCase):
    def check(self, frame, width_px, settings=None):
        s = settings or V.VisionSettings()
        r = V.measure_diameter(frame, s)
        self.assertIsNone(r.reason, r)
        self.assertIsNotNone(r.px)
        self.assertLessEqual(abs(r.px - width_px), TOL_PX, r)
        self.assertAlmostEqual(r.mm, r.px * s.mm_per_px, places=9)
        self.assertGreaterEqual(r.edges_found, 2)
        return r

    def test_horizontal_widths(self):
        for w in (20, 45, 70, 100):
            with self.subTest(width=w):
                self.check(*case(w))

    def test_vertical_band_like_stock(self):
        # Stock measures across x, i.e. a fibre running top to bottom in the image.
        for w in (30, 45, 80):
            with self.subTest(width=w):
                self.check(*case(w, vertical=True))

    def test_slight_tilts(self):
        for tilt in (-3.0, -1.5, 1.0, 2.5):
            for vertical in (False, True):
                with self.subTest(tilt=tilt, vertical=vertical):
                    self.check(*case(45, tilt, vertical))

    def test_noise(self):
        for seed in range(3):
            with self.subTest(seed=seed):
                self.check(*case(45, 1.0, noise=20.0, seed=seed))

    def test_matches_stock_on_straight_vertical_fibre(self):
        # Stock get_fiber_diameter_in_pixels, copied, run on the same Hough lines as our pipeline.
        frame, _ = case(45, vertical=True)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)[H // 4:3 * H // 4, :]
        k = np.ones((5, 5), np.uint8)
        gray = cv2.GaussianBlur(cv2.dilate(cv2.erode(gray, k, iterations=2), k, iterations=2), (5, 5), 0)
        _, binary = cv2.threshold(gray, 100, 255, cv2.THRESH_BINARY)
        lines = cv2.HoughLinesP(cv2.Canny(binary, 100, 250, apertureSize=3), 1, np.pi / 180, 30,
                                minLineLength=30, maxLineGap=100)
        lmin, lmax, rmin, rmax = 10 ** 9, 0, 10 ** 9, 0
        for x0, _, x1, _ in lines.reshape(-1, 4):
            lmin, lmax = min(lmin, x0, x1), max(lmax, min(x0, x1))
            rmin, rmax = min(rmin, max(x0, x1)), max(rmax, x0, x1)
        stock_px = ((lmax - lmin) + (rmax - rmin)) / 2
        self.assertLessEqual(abs(V.measure_diameter(frame).px - stock_px), 0.5)

    def test_dark_fibre_on_bright_background(self):
        self.check(*case(45, bright=False))

    def test_grey_input(self):
        frame, truth = case(45)
        self.check(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), truth)

    def test_mm_uses_calibration(self):
        r = self.check(*case(50), V.VisionSettings(mm_per_px=0.01))
        self.assertAlmostEqual(r.mm, r.px * 0.01)

    def test_uncalibrated_gives_px_only(self):
        r = V.measure_diameter(band_frame(50), V.VisionSettings(mm_per_px=0))
        self.assertIsNone(r.mm)
        self.assertIsNotNone(r.px)
        self.assertTrue(r.reason)

    def test_empty_frame(self):
        r = V.measure_diameter(np.full((H, W, 3), 20, np.uint8))
        self.assertIsNone(r.mm)
        self.assertEqual(r.edges_found, 0)
        self.assertTrue(r.reason)

    def test_single_edge(self):
        img = np.full((H, W), 20, np.uint8)
        img[H // 2:, :] = 210          # one step edge: half dark, half bright
        r = V.measure_diameter(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR))
        self.assertIsNone(r.mm)
        self.assertTrue(r.reason)

    def test_bad_inputs_never_raise(self):
        for bad in (None, b"junk", np.zeros((0, 0, 3), np.uint8), np.zeros((4, 4, 7), np.uint8), "frame"):
            with self.subTest(bad=type(bad).__name__):
                r = V.measure_diameter(bad)
                self.assertIsNone(r.mm)
                self.assertTrue(r.reason)

    def test_bad_settings_never_raise(self):
        r = V.measure_diameter(band_frame(45), V.VisionSettings(canny_lower="x"))
        self.assertIsNone(r.mm)
        self.assertTrue(r.reason)


@unittest.skipUnless(HAVE_CV, "numpy and OpenCV not installed")
class JpegTests(unittest.TestCase):
    def test_round_trip_still_measures(self):
        for quality in (70, 40):
            with self.subTest(quality=quality):
                frame, truth = case(45, 1.5, noise=10.0)
                data = V.encode_jpeg(frame, quality)
                self.assertTrue(data.startswith(b"\xff\xd8"))
                back = V.decode_jpeg(data)
                self.assertEqual(back.shape, frame.shape)
                r = V.measure_diameter(back)
                self.assertIsNone(r.reason, r)
                self.assertLessEqual(abs(r.px - truth), TOL_PX)

    def test_bad_data(self):
        self.assertIsNone(V.decode_jpeg(b"not a jpeg"))
        self.assertIsNone(V.decode_jpeg(b""))
        self.assertEqual(V.encode_jpeg(None), b"")


@unittest.skipUnless(HAVE_CV, "numpy and OpenCV not installed")
class CameraTests(unittest.TestCase):
    def test_missing_device(self):
        t = [100.0]
        cam = V.Camera(device=99, clock=lambda: t[0])
        self.assertFalse(cam.ok)
        self.assertIsNone(cam.grab())
        self.assertFalse(cam.ok)
        self.assertTrue(cam.reason)
        self.assertIsNone(cam.grab())     # within the retry wait: no new open attempt, still None
        t[0] += 5.0
        self.assertIsNone(cam.grab())
        cam.close()
        self.assertFalse(cam.ok)


class AveragerTests(unittest.TestCase):
    """Pure Python: runs even without OpenCV."""

    def test_rolling_mean(self):
        a = V.DiameterAverager(n=3)
        self.assertIsNone(a.mean)
        self.assertEqual(a.add(0.30), 0.30)
        self.assertAlmostEqual(a.add(0.40), 0.35)
        self.assertAlmostEqual(a.add(None), 0.35)       # a failed reading doesn't count
        self.assertAlmostEqual(a.add(0.50), 0.45)       # 0.30 dropped out of the window
        self.assertAlmostEqual(a.add(float("nan")), 0.50)   # window: None, 0.50, nan
        self.assertAlmostEqual(a.add(None), 0.50)           # window: 0.50, nan, None
        self.assertIsNone(a.add(None))                      # window: nan, None, None -> nothing valid
        a.add(0.33)
        a.clear()
        self.assertIsNone(a.mean)


class ImportTests(unittest.TestCase):
    def test_stock_defaults(self):
        s = V.VisionSettings()
        self.assertEqual((s.erode, s.dilate, s.gaussian, s.binary), (True, True, True, True))
        self.assertEqual((s.canny_lower, s.canny_upper, s.hough_threshold), (100, 250, 30))
        self.assertEqual((s.min_line_length, s.max_line_gap), (30, 100))
        self.assertEqual(s.mm_per_px, 0.00782324)

    def test_module_imports_and_never_raises(self):
        # Works with or without OpenCV: either a measurement failure reason or a real result, never an exception.
        r = V.measure_diameter(None)
        self.assertIsNone(r.mm)
        self.assertTrue(r.reason)


if __name__ == "__main__":
    unittest.main()
