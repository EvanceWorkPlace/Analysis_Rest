import math
import unittest
import numpy as np
import pandas as pd

from apps.analysis import metrics as M
from apps.analysis import sessions as S
from apps.analysis.validation import confusion_matrix_from_labels


def T(r, res=None, bars=3):
    res = res or ("TP" if r > 0 else "SL")
    ts = pd.Timestamp("2025-01-06", tz="UTC")
    return {"r_multiple": r, "result": res, "bars_held": bars, "entry_time": ts, "exit_time": ts, "ambiguous": False}


class MetricsTests(unittest.TestCase):
    def test_expectancy_profit_factor_drawdown(self):
        tr = [T(2), T(-1), T(-1), T(2), T(2), T(-1)]
        m = M.trade_metrics(tr, risk_zar=1000, account_zar=100_000)
        self.assertEqual(m["trades"], 6)
        self.assertAlmostEqual(m["expectancy_r"], 0.5)
        self.assertAlmostEqual(m["profit_factor"], 2.0)
        self.assertAlmostEqual(m["max_drawdown_r"], 2.0)       # peak 2R -> trough 0R
        self.assertEqual(m["total_zar"], 3000.0)
        self.assertAlmostEqual(m["breakeven_decided_win_rate"], 33.33, places=2)
        self.assertEqual(m["longest_losing_streak"], 2)

    def test_timeouts_are_reported_separately(self):
        m = M.trade_metrics([T(2), T(-1), T(0.3, "TIMEOUT"), T(-0.2, "TIMEOUT")])
        self.assertEqual(m["timeouts"], 2); self.assertEqual(m["timeout_rate"], 50.0)
        self.assertEqual(m["decided_win_rate"], 50.0)

    def test_empty(self):
        self.assertEqual(M.trade_metrics([])["trades"], 0)

    def test_bootstrap_ci_is_deterministic_and_brackets_mean(self):
        v = np.random.default_rng(0).normal(0.1, 1, 200)
        a, b = M.bootstrap_ci(v), M.bootstrap_ci(v)
        self.assertEqual(a, b); self.assertLess(a[0], v.mean()); self.assertGreater(a[1], v.mean())

    def test_confusion_metrics_known_values(self):
        c = M.confusion_metrics(tp=40, fp=10, tn=30, fn=20, breakeven_precision=0.33)
        self.assertAlmostEqual(c["precision"], 0.8); self.assertAlmostEqual(c["recall"], 0.6667, places=3)
        self.assertAlmostEqual(c["specificity"], 0.75); self.assertAlmostEqual(c["accuracy"], 0.7)
        expect = (40 * 30 - 10 * 20) / math.sqrt(50 * 60 * 40 * 50)
        self.assertAlmostEqual(c["mcc"], round(expect, 4))
        self.assertTrue(c["beats_breakeven"])

    def test_confusion_handles_zero_denominators(self):
        c = M.confusion_metrics(0, 0, 10, 0)
        self.assertIsNone(c["precision"]); self.assertIsNone(c["mcc"])

    def test_chunk_stability_needs_enough_trades(self):
        self.assertEqual(M.chunk_stability([T(1)] * 5), [])
        self.assertEqual(len(M.chunk_stability([T(1) if i % 2 else T(-1) for i in range(40)])), 4)


class ConfusionFromLabels(unittest.TestCase):
    def test_counts(self):
        idx = pd.date_range("2025-01-06", periods=8, freq="15min", tz="UTC")
        ev = pd.DataFrame({"direction": [1, 1, -1, -1, 0, 0, 0, 0],
                           "gate": [""] * 4 + ["weak_signal"] * 4}, index=idx)
        lab = pd.DataFrame({
            "long_outcome": [1, -1, -1, -1, 1, -1, -1, -1],
            "short_outcome": [-1, 1, 1, -1, -1, -1, 1, -1],
            "long_r": [2.0, -1, -1, -1, 2, -1, -1, -1], "short_r": [-1, 2.0, 2.0, -1, -1, -1, 2, -1]}, index=idx)
        c = confusion_matrix_from_labels(ev, lab)
        # BUY ok, BUY wrong, SELL ok, SELL wrong -> tp 2, fp 2.  WAITs: opportunity at 4 and 6 -> fn 2, tn 2
        self.assertEqual((c["tp"], c["fp"], c["fn"], c["tn"]), (2, 2, 2, 2))
        self.assertEqual(c["by_direction"]["BUY"]["true_positive"], 1)

    def test_closed_market_and_unresolved_bars_are_excluded(self):
        idx = pd.date_range("2025-01-06", periods=4, freq="15min", tz="UTC")
        ev = pd.DataFrame({"direction": [1, 1, 0, 0], "gate": ["", "market_closed", "weak_signal", "warmup"]}, index=idx)
        lab = pd.DataFrame({"long_outcome": [2, 1, -1, 1], "short_outcome": [2, -1, -1, 1],
                            "long_r": [np.nan, 2, -1, 2], "short_r": [np.nan, -1, -1, 2]}, index=idx)
        c = confusion_matrix_from_labels(ev, lab)
        self.assertEqual(c["total"], 1)               # only bar 2 is usable and resolved (TN)
        self.assertEqual(c["tn"], 1)


class SessionTests(unittest.TestCase):
    def test_sast_is_utc_plus_two(self):
        self.assertEqual(S.format_sast("2025-01-06 08:00:00+00:00", "%H:%M"), "10:00 SAST")
        self.assertEqual(S.to_sast(pd.Timestamp("2025-07-01 12:00", tz="UTC")).hour, 14)   # no DST in July either

    def test_market_hours(self):
        idx = pd.DatetimeIndex(["2025-01-10 21:45", "2025-01-10 22:00", "2025-01-11 12:00",
                                "2025-01-12 21:45", "2025-01-12 22:00", "2025-01-13 03:00"], tz="UTC")
        self.assertEqual(S.market_open_mask(idx).tolist(), [True, False, False, False, True, True])

    def test_deriv_synthetics_trade_through_weekend(self):
        idx = pd.DatetimeIndex(["2025-01-11 12:00", "2025-01-12 21:00"], tz="UTC")
        self.assertEqual(S.market_open_mask(idx, "R_75").tolist(), [True, True])
        self.assertEqual(S.session_labels(idx, "1HZ80V").tolist(), ["Synthetic 24/7", "Synthetic 24/7"])
        self.assertEqual(S.rollover_mask(idx, "R_10").tolist(), [False, False])

    def test_labels(self):
        idx = pd.DatetimeIndex(["2025-01-07 14:00", "2025-01-07 08:30", "2025-01-07 05:00",
                                "2025-01-07 19:00", "2025-01-11 10:00"], tz="UTC")
        self.assertEqual(S.session_labels(idx).tolist(),
                         ["London-New York", "Tokyo-London", "Tokyo", "New York", "Closed"])

    def test_windows_in_sast(self):
        self.assertEqual(S.session_windows_sast()["London"], ("10:00", "19:00"))

    def test_rollover(self):
        idx = pd.DatetimeIndex(["2025-01-07 21:30", "2025-01-07 22:30", "2025-01-07 12:00"], tz="UTC")
        self.assertEqual(S.rollover_mask(idx).tolist(), [True, True, False])


if __name__ == "__main__":
    unittest.main()
