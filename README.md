# Forex Decision Desk (AI-assisted Forex analysis, Django)

Decision-support for analysing 25 currency pairs (USD/ZAR, EUR/ZAR, GBP/ZAR and majors/crosses) from real
candles: candlestick patterns, indicators, market structure (BOS / CHoCH / sweeps / FVG / order blocks),
multi-timeframe context, ranked BUY / SELL / WAIT with entry, stop, target, R:R, confidence and duration,
a backtester, a TP/FP/TN/FN validation dashboard, an optional ML filter and an AI explanation panel.
Times are **Africa/Johannesburg (SAST)**; money is **ZAR**.

**It is not a trading bot and it never places orders. Nothing here guarantees profit.**

## Quick start
```bash
bash scripts/setup.sh                 # venv, deps, makemigrations, migrate, tests
python manage.py createsuperuser
python manage.py runserver            # http://127.0.0.1:8000  (DEBUG=True in .env for local use)
```
Recommended order of work (the dashboard shows empty states, never fake data, until you do this):
```bash
# 1. Load REAL data - either an API key (TWELVE_DATA_API_KEY in .env) ...
python manage.py ingest_candles --pairs USD/ZAR,EUR/USD --timeframes 15m,1h,4h,1d --outputsize 5000
# ... or a CSV export (time,open,high,low,close[,volume]) from your broker/Dukascopy/etc.
python manage.py import_candles_csv usdzar_15m.csv --pair USD/ZAR --timeframe 15m --tz UTC
python manage.py resample_candles --pair USD/ZAR --source 15m --targets 1h,4h,1d   # if you only have 15m
# 2. Measure the rules on history BEFORE trusting them (also in the dashboard: Backtest / Validation tabs)
python manage.py run_backtest --pair USD/ZAR --timeframe 15m --spread-pips 25      # use YOUR broker's spread
# 3. Optional ML filter (only used if it passes out-of-sample checks)
python manage.py train_model --pairs USD/ZAR,EUR/USD --timeframe 15m
# 4. Live: scan the latest closed candles, then later score what happened
python manage.py scan_market --timeframe 15m
python manage.py resolve_signals
```
Scheduling: run `ingest_candles`, `scan_market` and `resolve_signals` from cron, or start Celery
(`celery -A restforex worker -B`; schedule is in `settings.CELERY_BEAT_SCHEDULE`). Set `SCAN_TIMEFRAME` to the timeframe you ingest.

## How the decision is made
1. **Features** (`apps/analysis`): EMA 20/50/200, RSI, MACD, ATR, Bollinger, ADX; patterns (hammer, shooting star,
   engulfing, morning/evening star, doji); swing structure with BOS/CHoCH, liquidity sweeps, fair value gaps, order blocks.
2. **Multi-timeframe**: higher-timeframe direction (1d .30, 4h .25, 1h .25, 15m .15) merged so a base bar only sees higher bars that had *closed*.
3. **Score**: weighted agreement of six components -> `rule_score` 0-100 (an *agreement measure, not a probability*).
4. **Gates** force WAIT: market closed/rollover, dead or wild volatility, higher timeframes opposing, spread too large vs stop,
   target blocked by structure, stale data, or the ML filter rejecting the setup.
5. **Plan**: stop beyond last swing bounded to 1.2-3 ATR; target = 2 x risk; entry reference = next bar open.
6. **Confidence**: the calibrated ML probability *if an approved model exists*; otherwise the confluence score, labelled as uncalibrated.
7. **Duration**: median bars-held of past backtested trades (>= 30 needed); otherwise "unknown" plus the hard maximum hold.
8. **Explanation**: deterministic text by default. If `LLM_PROVIDER=openai|anthropic` it is rephrased by an LLM from the structured evidence only; output is schema-validated and falls back to the template. The LLM cannot change the decision or the levels.

## Validation definitions
Predicted positive = BUY/SELL. **TP**: planned trade hit target before stop. **FP**: hit stop first or timed out.
**FN**: engine said WAIT but a long or short would have reached target. **TN**: WAIT and neither would have.
Closed-market, warm-up and not-yet-resolved bars are excluded. Precision is compared with the **break-even precision** for the reward:risk used.
The *Live forward test* panel scores stored signals against candles that arrived after them, which is the only unbiased check.

## Integrity rules enforced in code (and tested)
* No look-ahead: swings are usable only after confirmation; higher-timeframe bars only after they close; `tests/test_no_lookahead.py`
  recomputes everything on truncated data and requires identical results for all earlier bars (and fails if a leak is injected).
* Backtests enter at the next open, pay spread, assume the stop first when both levels are touched, allow one trade at a time, exclude unresolved trades.
* ML: chronological split with purge gap, threshold and calibration fitted on validation only, test touched once, explicit approval gate; noise data is rejected in tests. Model files are SHA-256-verified before loading.
* No placeholder data anywhere: missing data -> empty state or an error.

## API (all require login; JSON; throttled)
`GET /api/market-data/{pairs,candles,quality}/` · `GET /api/signals/{opportunities,chart,status}/` · `POST /api/signals/scan/` ·
`GET /api/signals/<id>/` · `GET /api/ai/signals/<id>/explanation/` · `GET|POST /api/backtests/`, `GET /api/backtests/<id>/` ·
`POST /api/validation/run/`, `GET /api/validation/{latest,forward}/` · `GET /api/ml/models/`

## Security
Session auth + CSRF on all writes; DEBUG off by default; `DJANGO_SECRET_KEY` required in production; HTTPS/HSTS/secure cookies when DEBUG is off;
CORS closed by default; input whitelists and bounds on every parameter; per-route throttles; secrets only via environment; API/LLM text rendered with `textContent`.
**Rotate any credentials** associated with the old repo: it contained a committed `db.sqlite3` with a user account and session.

## Tests
```bash
python -m unittest discover -s apps/analysis/tests -t .    # 63 pure-Python tests, no Django needed
python manage.py test apps                                  # Django/API tests
node apps/dashboard/tests_js/format.test.js                 # SAST/ZAR formatting
python scripts/static_check.py                              # import/model-field/URL wiring check
```
# Analysis_Rest
