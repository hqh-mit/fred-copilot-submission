import unittest

from sim import fiber_cooling as fc


class FiberCoolingTest(unittest.TestCase):
    def test_fan_shortens_freeze_length(self):
        v = fc.take_up_mm_s(31)
        still = fc.freeze(0.35, v, 0)
        fan = fc.freeze(0.35, v, 2)
        self.assertLess(fan["mm"], still["mm"] / 2)

    def test_freeze_distance_set_by_throughput_not_radius(self):
        # Same plastic per second through a thin and a thick fiber: freeze time differs a lot, distance little.
        q = 2.37  # mm3/s
        thin, thick = (fc.freeze(d, q / (3.14159 / 4 * d * d), 0) for d in (0.35, 1.0))
        self.assertGreater(thick["t"] / thin["t"], 3)
        self.assertLess(abs(thick["mm"] - thin["mm"]) / thin["mm"], 0.6)

    def test_thin_fiber_is_one_temperature_in_still_air(self):
        self.assertLess(fc.freeze(0.35, fc.take_up_mm_s(31), 0)["biot"], 0.1)


if __name__ == "__main__":
    unittest.main()
