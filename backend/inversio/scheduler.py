"""Planificador: accions dl-dv a les 16:00 (Europe/Madrid), cripto cada 4 h, stops cada 15 min,
foto del patrimoni cada hora, conciliació amb els brokers cada dia a les 23:30 i autoavaluació
setmanal dissabte a les 10:00."""

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from inversio.engine import Engine
from inversio.reconcile import reconcile
from inversio.review import WeeklyReviewer

log = logging.getLogger(__name__)


def _safe(fn, name: str):  # type: ignore[no-untyped-def]
    def wrapper() -> None:
        try:
            fn()
        except Exception:
            log.exception("Error a la tasca planificada %s", name)

    return wrapper


def build_scheduler(
    engine: Engine, timezone: str = "Europe/Madrid", reviewer: WeeklyReviewer | None = None
) -> BackgroundScheduler:
    sched = BackgroundScheduler(timezone=timezone, job_defaults={"coalesce": True, "max_instances": 1})
    sched.add_job(
        _safe(lambda: engine.run_cycle("stock"), "cicle_accions"),
        CronTrigger(day_of_week="mon-fri", hour=16, minute=0, timezone=timezone),
        id="stock_cycle",
    )
    sched.add_job(
        _safe(lambda: engine.run_cycle("crypto"), "cicle_cripto"),
        IntervalTrigger(hours=4, timezone=timezone),
        id="crypto_cycle",
    )
    sched.add_job(_safe(engine.check_stops, "stops"), IntervalTrigger(minutes=15), id="stops")
    sched.add_job(
        _safe(engine.snapshot, "foto_patrimoni"),
        CronTrigger(minute=0, timezone=timezone),
        id="equity_snapshot",
    )
    sched.add_job(
        _safe(lambda: reconcile(engine), "conciliacio"),
        CronTrigger(hour=23, minute=30, timezone=timezone),
        id="reconcile",
    )
    if reviewer is not None:
        sched.add_job(
            _safe(reviewer.run, "autoavaluacio"),
            CronTrigger(day_of_week="sat", hour=10, minute=0, timezone=timezone),
            id="weekly_review",
        )
    return sched
