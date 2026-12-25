from celery import shared_task

from .services import manage_open_positions, run_automatic_trading


@shared_task
def manage_trading_cycle():
    positions = manage_open_positions()
    automatic = run_automatic_trading()
    return {"positions": positions, "automatic": automatic}
