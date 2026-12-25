# Forex Decision Desk (AI-assisted Forex analysis, Django)

Decision-support for analysing 25 currency pairs (USD/ZAR, EUR/ZAR, GBP/ZAR and majors/crosses) from real
candles: candlestick patterns, indicators, market structure (BOS / CHoCH / sweeps / FVG / order blocks),
multi-timeframe context, ranked BUY / SELL / WAIT with entry, stop, target, R:R, confidence and duration,
a backtester, a TP/FP/TN/FN validation dashboard, an optional ML filter and an AI explanation panel.
Times are **Africa/Johannesburg (SAST)**; money is **ZAR**.

The dashboard remains decision-support by default. Optional Deriv execution is disabled and emergency-stopped by default; live trading requires a separately verified account and explicit authorization. Nothing here guarantees profit, and automated trading can lose the full stake.

## Quick start
```bash
bash scripts/setup.sh                 # venv, deps, makemigrations, migrate, tests
python manage.py createsuperuser
python manage.py runserver            # http://127.0.0.1:8000  (DEBUG=True in .env for local use)
```
Recommended order of work (the dashboard shows empty states, never fake data, until you do this):
```bash
# 1. Load REAL data - either an API key (TWELVE_DATA_API_KEY in .env) ...
python manage.py ingest_candles --pairs USD/ZAR,XAU/USD,EUR/USD --timeframes 15m,1h,4h,1d --outputsize 5000
# Set DERIV_APP_ID in .env to the App ID shown in Deriv's developer dashboard (not an API token).
# DERIV_API_KEY is a separate server-side token; it is never sent to the browser.
# The dashboard groups Forex, metals, VIX, Volatility, Boom/Crash, Jump, Step and other derived markets.
python manage.py ingest_candles --pairs R_10,R_25,R_50,R_75,R_100,1HZ10V,1HZ25V,1HZ50V,1HZ75V,1HZ100V,USTEC --timeframes 15m,1h --outputsize 500
# ... or a CSV export (time,open,high,low,close[,volume]) from your broker/Dukascopy/etc.
python manage.py import_candles_csv usdzar_15m.csv --pair USD/ZAR --timeframe 15m --tz UTC
python manage.py resample_candles --pair USD/ZAR --source 15m --targets 1h,4h,1d   # if you only have 15m
# 2. Measure the rules on history BEFORE trusting them (also in the dashboard: Backtest / Validation tabs)
python manage.py run_backtest --pair USD/ZAR --timeframe 15m --spread-pips 25      # use YOUR broker's spread
# 3. Optional ML filter (only used if it passes out-of-sample checks)
python manage.py train_model --pairs USD/ZAR,EUR/USD --timeframe 15m
# 4. Live: dashboard scans fetch missing candles from the configured provider; at least 400 closed bars are needed.
# The selected chart refreshes its latest closed candle every minute while the dashboard is open.
python manage.py scan_market --timeframe 15m
python manage.py resolve_signals
```

For Deriv execution, set `DERIV_APP_ID` and a private `DERIV_TOKEN_ENCRYPTION_KEY` in `.env`. Generate the encryption key once with:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Keep the key stable and backed up; losing or changing it makes stored tokens unreadable. Sign in to the dashboard, open **Trading**, and connect a Deriv API token with only the required permissions. The system starts in Manual mode, disabled, emergency-stopped, and demo-only. Semi-automatic orders require per-trade approval. Fully automatic execution requires explicit enablement and the emergency stop to be cleared. Live trading additionally requires a verified real-account token and the exact `I AUTHORIZE LIVE TRADING` confirmation. A running Celery worker/beat (or equivalent scheduler invoking `apps.trading.tasks.manage_trading_cycle`) is required for automatic scans and open-contract monitoring.

Trading controls include account balance, maximum stake, risk percentage, per-contract stop/take-profit amounts, daily loss/profit limits, Deriv symbols, signal timeframe, contract direction/duration, confidence threshold, hourly frequency, concurrent positions, SAST schedule, and optional per-user LLM/approved ML selections. The LLM only rephrases evidence; it does not decide or alter trades. Daily P/L limits include monitored open P/L and stop new entries when reached. These controls are not a guarantee against price gaps, execution delays, provider outages, or losses.
Scheduling: run `ingest_candles`, `scan_market` and `resolve_signals` from cron, or start Celery
(`celery -A restforex worker -B`; schedule is in `settings.CELERY_BEAT_SCHEDULE`). Set `SCAN_TIMEFRAME` to the timeframe you ingest.
The market picker uses a built-in grouped list immediately and refreshes Deriv's active-symbol catalogue when `DERIV_APP_ID` matches the App ID format shown in the Deriv developer dashboard. `DERIV_API_KEY` is used only by the backend for authenticated Deriv requests. The VIX entry is routed through the configured non-Deriv market-data provider; availability depends on that provider and its subscription.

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
8. **Explanation**: deterministic text by default. If `LLM_PROVIDER=openai|anthropic|google` and the matching API key is configured, it is rephrased by an LLM from the structured evidence only; output is schema-validated and falls back to the template. The LLM cannot change the decision or the levels.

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
`POST /api/validation/run/`, `GET /api/validation/{latest,forward}/` · `GET /api/ml/models/` ·
`GET|PATCH /api/trading/profile/`, `POST|DELETE /api/trading/credential/`, `POST /api/trading/{authorize-live,emergency-stop,recommend}/`, and authenticated order/position/audit endpoints.

## Security
Session auth + CSRF on all writes; Deriv tokens are Fernet-encrypted at rest using `DERIV_TOKEN_ENCRYPTION_KEY` and never returned to the frontend; per-user order isolation, live authorization, an emergency stop, idempotency keys, and sanitized audit events; DEBUG off by default; `DJANGO_SECRET_KEY` required in production; HTTPS/HSTS/secure cookies when DEBUG is off;
CORS closed by default; input whitelists and bounds on every parameter; per-route throttles; secrets only via environment; API/LLM text rendered with `textContent`.
**Rotate any credentials** associated with the old repo: it contained a committed `db.sqlite3` with a user account and session.

## Tests
```bash
python -m unittest discover -s apps/analysis/tests -t .    # 63 pure-Python tests, no Django needed
python manage.py test apps                                  # Django/API and trading tests
node apps/dashboard/tests_js/format.test.js                 # SAST/ZAR formatting
python scripts/static_check.py                              # import/model-field/URL wiring check
```
# Analysis_Rest
