# Audit of the original repository and what changed

## Found (original code)
* ~316 files, about half empty. The project could not start: `INSTALLED_APPS` named four apps that did not exist
  (`authentication`, `news`, `validation`, `dashboard`); root URL was `path('/', ...)`; Celery loaded a non-existent `config.settings`;
  `STORAGES` and `STATICFILES_STORAGE` were both set (an error in Django 5.1+); channel layer hard-wired to Redis; `DEBUG` defaulted to True.
* Imports did not resolve (`from market_data...` vs `apps.market_data`), code fragments were pasted into `__init__.py` files, two competing candle models existed.
* **Violations of the brief:** the opportunities API returned hard-coded fake results; the ML dataset builder filled indicators with constants
  (`ema20=0, rsi=50`); pattern "confidence" values were invented (94, 90); the model files were empty/225-byte stubs.
* **Look-ahead risks:** BOS compared the current (possibly forming) bar; Twelve Data timestamps were parsed as naive local time; the forming candle was stored.
* No authentication on any endpoint; `db.sqlite3` (with a user and a session) and `.pyc` files were committed.

## Done
* Replaced the scattered logic with one coherent, dependency-light engine in `apps/analysis` (kept the original ideas: agent weights, MTF weights,
  sessions, ATR risk plan, session performance) and thin Django apps around it: `market_data`, `signals`, `backtesting`, `validation`, `ml_engine`, `ai_agent`, `dashboard`.
* Removed: `apps/{agents,market,indicator,patterns,smart_money,decision,predictions,ml}`, the committed DB, bytecode, empty stubs, the fake frontend data,
  and the WebSocket/Redis requirement (the dashboard polls; the data is bar-based so push adds nothing).
* Not implemented (stated honestly): a news/economic-calendar feed (no data source was supplied; the explanation says news is not covered)
  and order execution (out of scope by design).
