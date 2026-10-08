import unittest
import numpy as np
import pandas as pd
from apps.analysis.patterns import detect_patterns
from apps.analysis.structure import confirmed_swings, compute_structure


def frame(rows):
    idx = pd.date_range("2025-01-06", periods=len(rows), freq="15min", tz="UTC")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    df["atr"] = 1.0
    return df


class PatternTests(unittest.TestCase):
    def downtrend(self):
        return [(20 - i, 20.2 - i, 19.4 - i, 19.5 - i) for i in range(8)]   # steady decline

    def test_bullish_engulfing(self):
        rows = self.downtrend() + [(12.0, 12.1, 11.0, 11.2), (11.0, 12.8, 10.9, 12.6)]
        p = detect_patterns(frame(rows))
        self.assertEqual(p["pattern"].iloc[-1], "bullish_engulfing")
        self.assertEqual(p["pattern_dir"].iloc[-1], 1)

    def test_hammer_after_decline(self):
        rows = self.downtrend() + [(12.0, 12.1, 10.0, 12.05)]
        p = detect_patterns(frame(rows))
        self.assertEqual(p["pattern"].iloc[-1], "hammer")

    def test_hammer_shape_in_uptrend_is_not_a_hammer(self):
        up = [(10 + i, 10.6 + i, 9.9 + i, 10.5 + i) for i in range(8)]
        p = detect_patterns(frame(up + [(18.0, 18.1, 16.0, 18.05)]))
        self.assertNotEqual(p["pattern"].iloc[-1], "hammer")

    def test_shooting_star_after_rise(self):
        up = [(10 + i, 10.6 + i, 9.9 + i, 10.5 + i) for i in range(8)]
        p = detect_patterns(frame(up + [(18.0, 20.0, 17.95, 18.05)]))
        self.assertEqual(p["pattern"].iloc[-1], "shooting_star")

    def test_morning_star(self):
        rows = self.downtrend() + [(12.0, 12.1, 9.9, 10.0), (9.9, 10.1, 9.7, 9.95), (10.0, 12.2, 9.95, 12.0)]
        p = detect_patterns(frame(rows))
        self.assertEqual(p["pattern"].iloc[-1], "morning_star")

    def test_strength_is_bounded(self):
        p = detect_patterns(frame(self.downtrend() + [(12.0, 12.1, 11.0, 11.2), (11.0, 12.8, 10.9, 12.6)]))
        self.assertTrue(p["pattern_strength"].between(0, 1).all())


class StructureTests(unittest.TestCase):
    def test_swing_is_unavailable_until_confirmed(self):
        k = 3
        high = pd.Series([1, 2, 3, 4, 10, 4, 3, 2, 1, 1, 1, 1], dtype=float)  # swing high at index 4
        low = high - 0.5
        sw = confirmed_swings(high, low, k)
        self.assertTrue(sw["swing_high"].iloc[: 4 + k].isna().all())     # unknown through index 6
        self.assertEqual(sw["swing_high"].iloc[4 + k], 10.0)             # known at index 7 = i+k

    def test_bos_triggers_once_per_level(self):
        # range then breakout above prior swing high, staying above afterwards
        base = [10, 11, 12, 11, 10, 11, 12.5, 11, 10, 10.5, 11, 11.5, 12, 13, 14, 15, 15.5, 16]
        h = pd.Series(base, dtype=float) + 0.3
        l = pd.Series(base, dtype=float) - 0.3
        df = pd.DataFrame({"open": base, "high": h, "low": l, "close": base}, dtype=float)
        df["atr"] = 1.0
        df.index = pd.date_range("2025-01-06", periods=len(df), freq="15min", tz="UTC")
        st = compute_structure(df, k=2)
        self.assertGreaterEqual((st["bos"] + st["choch"]).abs().sum(), 1)
        # the same consumed level must not fire on consecutive bars
        events = (st["bos"] + st["choch"]).to_numpy()
        self.assertFalse(any(events[i] != 0 and events[i] == events[i - 1] for i in range(1, len(events))))

    def test_choch_requires_prior_opposite_trend(self):
        # down-trend then a break up -> CHoCH (not BOS)
        px = [20, 19, 18, 19, 17, 16, 17, 15, 14, 15, 16, 17.5, 19, 21]
        df = pd.DataFrame({"open": px, "high": np.array(px) + .3, "low": np.array(px) - .3, "close": px}, dtype=float)
        df["atr"] = 1.0
        df.index = pd.date_range("2025-01-06", periods=len(df), freq="15min", tz="UTC")
        st = compute_structure(df, k=2)
        self.assertEqual(st["trend"].iloc[-1], 1)
        self.assertTrue((st["choch"] == 1).any())


if __name__ == "__main__":
    unittest.main()
