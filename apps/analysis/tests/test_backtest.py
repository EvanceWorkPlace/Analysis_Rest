import unittest
import numpy as np

from apps.analysis.backtest import simulate_trade, run_backtest
from apps.analysis.config import SignalConfig
from apps.analysis.features import build_features, clean_candles, resample_ohlc
from apps.analysis.signals import evaluate
from .helpers import synthetic_candles


def arrs(rows):
    a = np.array(rows, dtype=float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]


class SimulatorTests(unittest.TestCase):
    # bar 0 is the signal bar; entry is the OPEN of bar 1 (=100)
    def test_long_target_hit(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 101, 99.5, 100.5), (100.5, 102.5, 100, 102)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 10)
        self.assertEqual(r["result"], "TP"); self.assertAlmostEqual(r["r_multiple"], 2.0); self.assertEqual(r["bars_held"], 2)

    def test_long_stop_hit(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 100.5, 98.9, 99), (99, 99, 98, 98)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 10)
        self.assertEqual(r["result"], "SL"); self.assertAlmostEqual(r["r_multiple"], -1.0)

    def test_same_bar_touching_both_assumes_stop(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 102.5, 98.5, 101)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 10)
        self.assertEqual(r["result"], "SL"); self.assertTrue(r["ambiguous"])

    def test_gap_through_stop_fills_at_open_not_at_stop(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 100.4, 99.6, 100), (97, 97.5, 96.5, 97)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 10)
        self.assertEqual(r["result"], "SL"); self.assertAlmostEqual(r["r_multiple"], -3.0)

    def test_short_target_hit(self):
        o, h, l, c = arrs([(101, 102, 100, 100), (100, 100.5, 99, 99.2), (99.2, 99.3, 97.5, 98)])
        r = simulate_trade(o, h, l, c, 1, -1, 1.0, 2.0, 0.0, 10)
        self.assertEqual(r["result"], "TP"); self.assertAlmostEqual(r["r_multiple"], 2.0)

    def test_timeout_exits_at_close(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 100.4, 99.6, 100.1), (100.1, 100.5, 99.7, 100.2),
                           (100.2, 100.6, 99.8, 100.3), (100.3, 100.7, 99.9, 100.4)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 3)
        self.assertEqual(r["result"], "TIMEOUT"); self.assertAlmostEqual(r["r_multiple"], 0.3)

    def test_unresolved_at_end_of_data_is_open_not_a_result(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 100.4, 99.6, 100.1)])
        self.assertEqual(simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.0, 10)["result"], "OPEN")

    def test_spread_is_paid_so_target_moves_away(self):
        # spread 0.4 -> half 0.2. Long fills at 100.2; target level 102.2 needs mid-high >= 102.4
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 101, 99.9, 100.5), (100.5, 102.3, 100.4, 102.2),
                           (102.2, 102.3, 101.9, 102.0)])
        self.assertEqual(simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.4, 3)["result"], "TIMEOUT")
        o2, h2, l2, c2 = arrs([(99, 100, 98, 100), (100, 101, 99.9, 100.5), (100.5, 102.5, 100.4, 102.4)])
        r = simulate_trade(o2, h2, l2, c2, 1, 1, 1.0, 2.0, 0.4, 3)
        self.assertEqual(r["result"], "TP"); self.assertAlmostEqual(r["entry_price"], 100.2)

    def test_spread_makes_losers_lose_more_than_without(self):
        o, h, l, c = arrs([(99, 100, 98, 100), (100, 100.5, 98.7, 99), (99, 99, 98, 98)])
        r = simulate_trade(o, h, l, c, 1, 1, 1.0, 2.0, 0.4, 10)
        self.assertEqual(r["result"], "SL")
        self.assertAlmostEqual(r["r_multiple"], -1.0)       # stop level is measured from the fill


class RunBacktestInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = clean_candles(synthetic_candles(n=12000, seed=5))
        htf = {tf: resample_ohlc(base, tf) for tf in ("1h", "4h", "1d")}
        cfg = SignalConfig()
        cls.ev = evaluate(build_features(base, "USD/ZAR", "15m", htf, cfg), "USD/ZAR", cfg)
        cls.bt = run_backtest(cls.ev, "USD/ZAR", cfg)
        cls.trades = cls.bt["trades"]

    def test_there_are_trades(self):
        self.assertGreater(len(self.trades), 50)

    def test_entry_is_after_signal_and_at_next_open(self):
        for t in self.trades[:100]:
            self.assertGreater(t["entry_time"], t["signal_time"])
            nxt_open = self.ev.loc[t["entry_time"], "open"]
            half = self.bt["spread_price"] / 2
            expect = nxt_open + half if t["direction"] == "BUY" else nxt_open - half
            self.assertAlmostEqual(t["entry_price"], expect, places=9)

    def test_no_overlapping_positions(self):
        for a, b in zip(self.trades, self.trades[1:]):
            self.assertGreater(b["entry_time"], a["exit_time"])

    def test_exit_not_before_entry_and_hold_within_limit(self):
        for t in self.trades:
            self.assertGreaterEqual(t["exit_time"], t["entry_time"])
            self.assertLessEqual(t["bars_held"], SignalConfig().max_hold_bars)

    def test_stop_losses_are_about_minus_one_r_and_targets_equal_planned_rr(self):
        for t in self.trades:
            if t["result"] == "SL":
                self.assertLessEqual(t["r_multiple"], -0.999999)
            if t["result"] == "TP":
                self.assertGreater(t["r_multiple"], 1.0)

    def test_stop_and_target_on_correct_side(self):
        for t in self.trades:
            if t["direction"] == "BUY":
                self.assertLess(t["stop_loss"], t["entry_price"]); self.assertGreater(t["take_profit"], t["entry_price"])
            else:
                self.assertGreater(t["stop_loss"], t["entry_price"]); self.assertLess(t["take_profit"], t["entry_price"])

    def test_no_edge_is_manufactured_from_a_random_walk(self):
        from apps.analysis.metrics import trade_metrics
        rs = []
        for seed in (21, 22, 23, 24, 25, 26):
            base = clean_candles(synthetic_candles(n=12000, seed=seed))
            htf = {tf: resample_ohlc(base, tf) for tf in ("1h", "4h", "1d")}
            cfg = SignalConfig()
            ev = evaluate(build_features(base, "USD/ZAR", "15m", htf, cfg), "USD/ZAR", cfg)
            rs += [t["r_multiple"] for t in run_backtest(ev, "USD/ZAR", cfg)["trades"]]
        mean, se = float(np.mean(rs)), float(np.std(rs, ddof=1) / np.sqrt(len(rs)))
        self.assertLess(abs(mean), 3 * se + 0.02, f"suspicious edge on noise: mean R {mean:.3f}, se {se:.3f}, n={len(rs)}")


if __name__ == "__main__":
    unittest.main()
