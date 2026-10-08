import unittest
import numpy as np
import pandas as pd
from apps.analysis import indicators as ind

# Worked Wilder RSI-14 example widely published by charting vendors.
CLOSES = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4766, 45.8434,
          46.0826, 45.8943, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116,
          46.2222, 45.6439, 46.2122, 46.2521, 45.7137, 46.4515, 45.7835, 45.3548, 44.0288,
          44.1783, 44.2181, 44.5672, 43.4205, 42.6628, 43.1314]


class IndicatorTests(unittest.TestCase):
    def test_rsi_matches_published_example(self):
        r = ind.rsi(pd.Series(CLOSES), 14).dropna().round(1).tolist()[:6]
        self.assertEqual(r, [70.5, 66.3, 66.6, 69.4, 66.4, 58.0])

    def test_rsi_first_value_index_and_bounds(self):
        r = ind.rsi(pd.Series(CLOSES), 14)
        self.assertTrue(r.iloc[:14].isna().all())
        self.assertTrue(r.dropna().between(0, 100).all())

    def test_rsi_all_gains_is_100(self):
        r = ind.rsi(pd.Series(np.arange(1.0, 40.0)), 14).dropna()
        self.assertTrue((r == 100).all())

    def test_ema_recursion(self):
        s = pd.Series([1.0, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        e = ind.ema(s, 3)
        alpha = 2 / 4
        manual = s.iloc[0]
        for x in s.iloc[1:3]:
            manual = alpha * x + (1 - alpha) * manual
        self.assertAlmostEqual(e.iloc[2], manual)
        self.assertTrue(e.iloc[:2].isna().all())

    def test_atr_constant_range(self):
        n = 40
        h = pd.Series(np.full(n, 11.0)); l = pd.Series(np.full(n, 10.0)); c = pd.Series(np.full(n, 10.5))
        self.assertAlmostEqual(ind.atr(h, l, c, 14).iloc[-1], 1.0)

    def test_true_range_uses_previous_close_gap(self):
        h = pd.Series([10.0, 15.0]); l = pd.Series([9.0, 14.0]); c = pd.Series([9.5, 14.5])
        self.assertAlmostEqual(ind.true_range(h, l, c).iloc[1], 5.5)  # |15 - 9.5|

    def test_bollinger_flat_series_has_zero_width(self):
        u, m, lo = ind.bollinger(pd.Series(np.full(30, 5.0)))
        self.assertAlmostEqual(u.iloc[-1], 5.0); self.assertAlmostEqual(lo.iloc[-1], 5.0)

    def test_macd_histogram_identity(self):
        c = pd.Series(np.random.default_rng(0).normal(0, 1, 120).cumsum() + 50)
        line, sig, hist = ind.macd(c)
        self.assertTrue(np.allclose((line - sig).dropna(), hist.dropna()))


if __name__ == "__main__":
    unittest.main()
