import logging

import pandas as pd

from ..providers.twelvedata import get_provider
from .repository import latest_timestamp, save_candles

log = logging.getLogger(__name__)


def ingest_pair(pair: str, timeframe: str, outputsize: int = 500, provider=None) -> int:
    """Fetch from the provider and store only NEW closed candles. Returns rows added."""
    provider = provider or get_provider(pair)
    df = provider.fetch(pair, timeframe, outputsize=outputsize)
    last = latest_timestamp(pair, timeframe)
    if last is not None:
        df = df[df.index > pd.Timestamp(last)]
    added = save_candles(pair, timeframe, df, source=provider.name) if len(df) else 0
    log.info("ingest %s %s: +%d", pair, timeframe, added)
    return added
