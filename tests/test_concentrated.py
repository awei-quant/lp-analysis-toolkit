import unittest
from lptk.models.concentrated import ConcentratedPool, TickRange


class TestTickRange(unittest.TestCase):
    def test_contains(self):
        r = TickRange(-100, 100)
        self.assertTrue(r.contains_tick(0))
        self.assertTrue(r.contains_tick(-100))
        self.assertFalse(r.contains_tick(100))
        self.assertFalse(r.contains_tick(200))

    def test_width(self):
        r = TickRange(-100, 100)
        self.assertEqual(r.width, 200)

    def test_price_range(self):
        r = TickRange(0, 1000)
        lo, hi = r.price_range()
        self.assertAlmostEqual(lo, 1.0, places=4)
        self.assertGreater(hi, 1.0)


class TestConcentratedPool(unittest.TestCase):
    def test_add_position(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pos = pool.add_position(-120, 120, 1000.0)
        self.assertGreater(pos.token0_amount, 0)
        self.assertGreater(pos.token1_amount, 0)
        self.assertTrue(pos.in_range)

    def test_out_of_range_position(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pos = pool.add_position(120, 240, 1000.0)
        self.assertFalse(pos.in_range)

    def test_active_liquidity(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pool.add_position(-120, 120, 500.0)
        pool.add_position(-60, 60, 300.0)
        pool.add_position(120, 240, 200.0)
        self.assertAlmostEqual(pool.active_liquidity, 800.0)

    def test_swap_changes_tick(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pool.add_position(-600, 600, 10000.0)
        initial_tick = pool.current_tick
        pool.simulate_swap(100.0, zero_for_one=True)
        self.assertNotEqual(pool.current_tick, initial_tick)

    def test_fees_distributed(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pool.add_position(-120, 120, 1000.0)
        pool.simulate_swap(1000.0, zero_for_one=True)
        fees = pool.total_fees_earned()
        self.assertGreater(fees["token0"], 0)

    def test_volume_summary(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pool.add_position(-120, 120, 1000.0)
        pool.simulate_swap(100.0, zero_for_one=True)
        pool.simulate_swap(50.0, zero_for_one=False)
        summary = pool.volume_summary()
        self.assertEqual(summary["trades"], 2)

    def test_liquidity_distribution(self):
        pool = ConcentratedPool(current_tick=0, fee_bps=30, tick_spacing=60)
        pool.add_position(-120, 120, 1000.0)
        dist = pool.liquidity_distribution(-300, 300, step=1)
        self.assertGreater(len(dist), 0)


if __name__ == "__main__":
    unittest.main()
