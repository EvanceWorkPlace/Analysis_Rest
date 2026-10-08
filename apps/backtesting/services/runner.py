import pandas as pd
from django.conf import settings

from apps.analysis.backtest import CostModel, run_backtest
from apps.analysis.config import SignalConfig, assumed_spread_pips, pip_size
from apps.analysis.metrics import chunk_stability, equity_curve, trade_metrics
from apps.market_data.services.pipeline import build_evaluated
from ..models import BacktestRun, BacktestTrade

ALLOWED_PARAMS = {"entry_threshold", "target_rr", "min_rr", "max_hold_bars", "mtf_veto", "max_cost_to_risk"}


def make_config(params: dict) -> SignalConfig:
    cfg = SignalConfig()
    for k, v in params.items():
        if k in ALLOWED_PARAMS:
            setattr(cfg, k, type(getattr(cfg, k))(v))
    return cfg


def _by_session(trades):
    out = {}
    for s in sorted({t["session"] for t in trades}):
        out[s] = trade_metrics([t for t in trades if t["session"] == s])
    return out


def run_and_store(pair, timeframe, params=None, spread_pips=None, risk_zar=None, account_zar=None,
                  date_from=None, date_to=None, user=None, max_bars=30000) -> BacktestRun:
    params = params or {}
    cfg = make_config(params)
    risk_zar = risk_zar or settings.RISK_PER_TRADE_ZAR
    account_zar = account_zar or settings.ACCOUNT_SIZE_ZAR
    spread_pips = assumed_spread_pips(pair) if spread_pips is None else spread_pips
    ev = build_evaluated(pair, timeframe, cfg, max_bars=max_bars, since=date_from, until=date_to,
                         spread_pips=spread_pips)
    # indicator warm-up bars are excluded from trading by the 'warmup' gate
    costs = CostModel(spread_price=spread_pips * pip_size(pair), risk_per_trade_zar=risk_zar, account_zar=account_zar)
    res = run_backtest(ev, pair, cfg, costs)
    trades = res["trades"]
    run = BacktestRun.objects.create(
        user=user, pair=pair, timeframe=timeframe, date_from=date_from, date_to=date_to, bars=len(ev),
        params={k: v for k, v in params.items() if k in ALLOWED_PARAMS}, spread_pips=spread_pips,
        risk_per_trade_zar=risk_zar, account_zar=account_zar,
        metrics=trade_metrics(trades, risk_zar, account_zar), by_session=_by_session(trades),
        stability=chunk_stability(trades), equity=equity_curve(trades, risk_zar, account_zar),
        unresolved_trades=res["unresolved"])
    BacktestTrade.objects.bulk_create([
        BacktestTrade(run=run, direction=t["direction"], signal_time=t["signal_time"].to_pydatetime(),
                      entry_time=t["entry_time"].to_pydatetime(), exit_time=t["exit_time"].to_pydatetime(),
                      entry_price=t["entry_price"], stop_loss=t["stop_loss"], take_profit=t["take_profit"],
                      exit_price=t["exit_price"], result=t["result"], r_multiple=t["r_multiple"],
                      pnl_zar=t["pnl_zar"], bars_held=t["bars_held"], rule_score=t["rule_score"],
                      session=t["session"], ambiguous=t["ambiguous"]) for t in trades], batch_size=500)
    return run
