import json
import os
import tempfile
import unittest

import numpy as np
import pandas as pd

from apps.analysis import ml
from apps.analysis.backtest import label_outcomes
from apps.analysis.config import SignalConfig
from apps.analysis.explain import (build_evidence, parse_llm_json, template_explanation, SCHEMA_KEYS)
from apps.analysis.features import build_features, clean_candles, resample_ohlc
from apps.analysis.signals import evaluate, signal_for_bar
from .helpers import synthetic_candles


def planted_dataset(n=3000, seed=0, signal=True):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame(rng.normal(size=(n, len(ml.FEATURE_COLUMNS))), columns=ml.FEATURE_COLUMNS)
    logit = (1.6 * X[ml.FEATURE_COLUMNS[0]] - 0.4) if signal else np.full(n, -0.7)
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    X["y"] = y
    X["r"] = np.where(y == 1, 2.0, -1.0)
    X.index = pd.date_range("2024-01-01", periods=n, freq="2h", tz="UTC")
    return X


class MLTests(unittest.TestCase):
    def test_detects_a_real_planted_signal_and_approves(self):
        art, rep = ml.train(planted_dataset(signal=True), "15m", horizon_bars=48)
        self.assertIsNotNone(art)
        self.assertTrue(rep["approved"], rep["reasons"])
        self.assertGreater(rep["test"]["roc_auc"], 0.65)

    def test_rejects_pure_noise(self):
        art, rep = ml.train(planted_dataset(signal=False, seed=3), "15m", horizon_bars=48)
        self.assertFalse(rep["approved"])
        self.assertTrue(rep["reasons"])

    def test_refuses_to_train_on_too_little_data(self):
        art, rep = ml.train(planted_dataset(n=120), "15m", horizon_bars=48)
        self.assertIsNone(art); self.assertFalse(rep["approved"])

    def test_splits_are_chronological_and_purged(self):
        _, rep = ml.train(planted_dataset(), "15m", horizon_bars=48)
        s = rep["split"]
        self.assertLess(pd.Timestamp(s["train_end"]), pd.Timestamp(s["test_start"]) - pd.Timedelta(minutes=15 * 48) + pd.Timedelta(seconds=1))
        self.assertEqual(s["purge_minutes"], 720)

    def test_model_file_integrity_check(self):
        art, _ = ml.train(planted_dataset(), "15m", horizon_bars=48)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "m.joblib")
            sha = ml.dump_artifact(art, path)
            loaded = ml.load_artifact(path, sha)
            X = planted_dataset(n=50, seed=9).drop(columns=["y", "r"])
            self.assertTrue(np.allclose(ml.predict_proba(art, X), ml.predict_proba(loaded, X)))
            with open(path, "ab") as fh:
                fh.write(b"tamper")
            with self.assertRaises(ValueError):
                ml.load_artifact(path, sha)

    def test_dataset_from_engine_has_no_placeholder_values_and_known_columns(self):
        base = clean_candles(synthetic_candles(n=9000, seed=2))
        htf = {tf: resample_ohlc(base, tf) for tf in ("1h", "4h", "1d")}
        cfg = SignalConfig()
        ev = evaluate(build_features(base, "USD/ZAR", "15m", htf, cfg), "USD/ZAR", cfg)
        ds = ml.build_dataset(ev, label_outcomes(ev, "USD/ZAR", cfg))
        self.assertGreater(len(ds), 100)
        self.assertEqual(list(ds.columns[:-2]), ml.FEATURE_COLUMNS)
        self.assertTrue(set(ds["y"].unique()) <= {0, 1})
        # the live-scoring path must build the exact same columns
        i = int(np.flatnonzero(ev["direction"].to_numpy() != 0)[0])
        row = ml.features_for_row(ev, i, int(ev["direction"].iloc[i]))
        self.assertEqual(list(row.columns), ml.FEATURE_COLUMNS)
        a = row.iloc[0].to_numpy(float)
        b = ds.loc[ev.index[i], ml.FEATURE_COLUMNS].to_numpy(float) if ev.index[i] in ds.index else a
        self.assertTrue(np.allclose(a, b, equal_nan=True))


class ExplainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = clean_candles(synthetic_candles(n=9000, seed=4))
        htf = {tf: resample_ohlc(base, tf) for tf in ("1h", "4h", "1d")}
        cfg = SignalConfig()
        cls.ev = evaluate(build_features(base, "USD/ZAR", "15m", htf, cfg), "USD/ZAR", cfg)
        cls.cfg = cfg

    def _any(self, want_trade):
        d = self.ev["direction"].to_numpy()
        idx = np.flatnonzero(d != 0) if want_trade else np.flatnonzero((d == 0) & (self.ev["gate"].to_numpy() != "warmup"))
        return signal_for_bar(self.ev, int(idx[-1]), self.cfg)

    def test_template_has_every_schema_key_for_trade_and_wait(self):
        for want in (True, False):
            sig = self._any(want)
            out = template_explanation(sig)
            self.assertEqual(set(out), set(SCHEMA_KEYS))
            self.assertTrue(out["summary"])
            self.assertNotIn("guarantee profit", json.dumps(out).lower().replace("do not guarantee", ""))

    def test_trade_signal_levels_are_sane(self):
        s = self._any(True)
        if s["direction"] == "BUY":
            self.assertLess(s["stop_loss"], s["entry"]); self.assertGreater(s["take_profit"], s["entry"])
        else:
            self.assertGreater(s["stop_loss"], s["entry"]); self.assertLess(s["take_profit"], s["entry"])
        self.assertGreaterEqual(s["risk_reward"], self.cfg.min_rr)

    def test_signal_dict_is_json_serialisable_for_the_database(self):
        # Signals are stored in a Django JSONField: numpy ints/bools would raise TypeError there.
        for want in (True, False):
            sig = self._any(want)
            sig["ml"], sig["history"] = {"available": False}, {"available": False}
            json.dumps(sig, allow_nan=False)            # also forbids NaN/Infinity (invalid JSON)

    def test_template_says_no_ml_when_unavailable(self):
        out = template_explanation(self._any(True))
        self.assertTrue(any("machine-learning" in r for r in out["risks"]))

    def test_parse_accepts_valid_json_in_code_fence(self):
        good = {k: ("x" if t is str else ["a"]) for k, t in SCHEMA_KEYS.items()}
        parsed = parse_llm_json("```json\n" + json.dumps(good) + "\n```")
        self.assertEqual(parsed["summary"], "x")

    def test_parse_rejects_garbage_and_wrong_types(self):
        self.assertIsNone(parse_llm_json("I think BUY!"))
        bad = {k: ("x" if t is str else "not a list") for k, t in SCHEMA_KEYS.items()}
        self.assertIsNone(parse_llm_json(json.dumps(bad)))
        self.assertIsNone(parse_llm_json(""))

    def test_parse_truncates_oversized_fields(self):
        big = {k: ("y" * 5000 if t is str else ["z" * 5000] * 50) for k, t in SCHEMA_KEYS.items()}
        out = parse_llm_json(json.dumps(big))
        self.assertLessEqual(len(out["summary"]), 900); self.assertLessEqual(len(out["risks"]), 8)
        self.assertLessEqual(len(out["risks"][0]), 300)

    def test_evidence_marks_ml_unavailable_by_default(self):
        self.assertFalse(build_evidence(self._any(False))["ml"]["available"])


if __name__ == "__main__":
    unittest.main()
