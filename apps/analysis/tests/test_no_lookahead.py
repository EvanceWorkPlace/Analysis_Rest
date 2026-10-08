"""
The most important test in the project.

For several cut-off bars T we compute everything from data that ends at T (including
higher timeframes re-aggregated from that truncated data) and require that every bar
<= T receives EXACTLY the same features, scores and decisions as when computed from the
full history. If any value ever depended on a future bar, this fails.
"""
import unittest
import numpy as np
import pandas as pd

from apps.analysis.config import SignalConfig
from apps.analysis.features import build_features, clean_candles, resample_ohlc
from apps.analysis.signals import evaluate
from .helpers import synthetic_candles


def evaluated(base, tfs=("1h", "4h", "1d")):
    base = clean_candles(base)
    htf = {tf: resample_ohlc(base, tf) for tf in tfs}
    cfg = SignalConfig()
    return evaluate(build_features(base, "USD/ZAR", "15m", htf, cfg), "USD/ZAR", cfg)


class NoLookaheadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full_raw = synthetic_candles(n=9000, seed=11)
        cls.full = evaluated(cls.full_raw)

    def _compare(self, cut):
        part = evaluated(self.full_raw.iloc[:cut])
        shared = part.index
        a, b = self.full.loc[shared], part
        for col in a.columns:
            numeric = pd.api.types.is_numeric_dtype(a[col]) and not pd.api.types.is_bool_dtype(a[col])
            if not numeric:
                self.assertTrue((a[col].to_numpy() == b[col].to_numpy()).all(), f"{col} differs (cut={cut})")
            else:
                x, y = a[col].to_numpy(float), b[col].to_numpy(float)
                same = np.isclose(x, y, equal_nan=True, rtol=1e-9, atol=1e-12)
                if not same.all():
                    self.fail(f"{col} depends on future data (cut={cut}, "
                              f"first diff at {shared[np.flatnonzero(~same)[0]]})")

    def test_truncation_does_not_change_past_decisions(self):
        for cut in (3000, 5217, 7001, 8500):
            with self.subTest(cut=cut):
                self._compare(cut)

    def test_htf_bar_is_only_visible_after_it_closes(self):
        base = clean_candles(self.full_raw)
        h4 = resample_ohlc(base, "4h")
        f = build_features(base, "USD/ZAR", "15m", {"4h": h4, "1h": resample_ohlc(base, "1h"),
                                                    "1d": resample_ohlc(base, "1d")})
        # Change the LAST price of one complete 4h bucket drastically: bars that close before that
        # bucket closes must be unaffected.
        bucket_open = h4.index[400]
        bucket_close = bucket_open + pd.Timedelta(hours=4)
        tampered = base.copy()
        in_bucket = (tampered.index >= bucket_open) & (tampered.index < bucket_close)
        tampered.loc[in_bucket, ["close", "high"]] *= 1.25
        tampered.loc[in_bucket, "open"] *= 1.25
        tampered.loc[in_bucket, "low"] *= 1.25
        h4t = resample_ohlc(tampered, "4h")
        ft = build_features(tampered, "USD/ZAR", "15m", {"4h": h4t})
        before = f.index + pd.Timedelta(minutes=15) <= bucket_close      # bars closing by bucket close
        before &= f.index < bucket_open                                   # and not inside the tampered bucket
        a, b = f.loc[before, "htf_4h"].to_numpy(float), ft.loc[before, "htf_4h"].to_numpy(float)
        self.assertTrue(np.allclose(a, b, equal_nan=True))


if __name__ == "__main__":
    unittest.main()
