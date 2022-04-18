import math
import unittest
from lptk.models.cpmm import ConstantProductPool, LPPosition


class TestConstantProductPool(unittest.TestCase):
    def setUp(self):
        self.pool = ConstantProductPool(1000, 3000000, fee_bps=30)

    def test_initial_price(self):
        self.assertAlmostEqual(self.pool.price, 3000.0, places=1)

    def test_k_invariant(self):
        k_before = self.pool.k
        self.pool.swap_0_to_1(10)
        k_after = self.pool.k
        # k increases slightly due to fees staying in pool
        self.assertGreaterEqual(k_after, k_before * 0.999)

    def test_swap_returns_positive(self):
        out = self.pool.swap_0_to_1(1)
        self.assertGreater(out, 0)

    def test_swap_zero(self):
        out = self.pool.swap_0_to_1(0)
        self.assertEqual(out, 0)

    def test_fees_accumulate(self):
        self.pool.swap_0_to_1(100)
        self.pool.swap_1_to_0(200000)
        fees = self.pool.accumulated_fees()
        self.assertGreater(fees["token0"], 0)
        self.assertGreater(fees["token1"], 0)

    def test_add_liquidity(self):
        pos = self.pool.add_liquidity(100, 300000)
        self.assertGreater(pos.liquidity, 0)
        self.assertAlmostEqual(pos.entry_price, 3000, places=-1)

    def test_price_impact_small_trade(self):
        impact = self.pool.price_impact(0.001)
        self.assertLess(impact, 0.001)

    def test_price_impact_large_trade(self):
        impact = self.pool.price_impact(100)
        self.assertGreater(impact, 0.01)


class TestImpermanentLoss(unittest.TestCase):
    def test_il_at_same_price(self):
        il = ConstantProductPool.il_from_price_ratio(1.0)
        self.assertAlmostEqual(il, 0.0, places=6)

    def test_il_at_2x(self):
        il = ConstantProductPool.il_from_price_ratio(2.0)
        self.assertAlmostEqual(il, -0.05719, places=4)

    def test_il_at_5x(self):
        il = ConstantProductPool.il_from_price_ratio(5.0)
        self.assertLess(il, -0.2)

    def test_il_symmetric(self):
        il_up = ConstantProductPool.il_from_price_ratio(2.0)
        il_down = ConstantProductPool.il_from_price_ratio(0.5)
        self.assertAlmostEqual(il_up, il_down, places=6)

    def test_il_table(self):
        table = ConstantProductPool.il_table()
        self.assertGreater(len(table), 5)
        for row in table:
            self.assertIn("price_ratio", row)
            self.assertIn("il_pct", row)


class TestLPPosition(unittest.TestCase):
    def test_entry_value(self):
        pos = LPPosition(
            token0_amount=1.0,
            token1_amount=3000.0,
            entry_price=3000.0,
            liquidity=100.0,
        )
        self.assertAlmostEqual(pos.entry_value_usd, 6000.0)

    def test_hodl_value(self):
        pos = LPPosition(
            token0_amount=1.0,
            token1_amount=3000.0,
            entry_price=3000.0,
            liquidity=100.0,
        )
        hodl = pos.hodl_value(4000.0)
        self.assertAlmostEqual(hodl, 7000.0)

    def test_il_negative(self):
        pos = LPPosition(
            token0_amount=1.0,
            token1_amount=3000.0,
            entry_price=3000.0,
            liquidity=100.0,
        )
        il = pos.impermanent_loss(6000.0)
        self.assertLess(il, 0)


if __name__ == "__main__":
    unittest.main()
