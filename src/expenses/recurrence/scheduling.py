import logging
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from expenses.ai.assistant import prune_chats
from expenses.ai.service import (
    LLMAssistantService,
    retry_receipt_readings,
    run_nightly_receipt_jobs,
)
from expenses.core.app_logging import get_logger, log_event
from expenses.core.clock import utc_now
from expenses.core.config import get_settings
from expenses.db.models import LLMJob
from expenses.db.session import engine, session_scope
from expenses.services.auto_categorization import train_due_users
from expenses.services.market_data import run_market_daily_sync
from expenses.services.recurring_rules import RecurringRuleService

logger = get_logger("expenses.scheduler")


class SchedulerManager:
    def __init__(self) -> None:
        settings = get_settings()
        self.scheduler = BackgroundScheduler(timezone=settings.timezone)

    def _run_job(self, source: str = "manual") -> None:
        log_event(logger, logging.INFO, "scheduler_run_started", source=source)
        with session_scope() as session:
            service = RecurringRuleService(session)
            count = service.catch_up_all()
            log_event(
                logger,
                logging.INFO,
                "scheduler_run_completed",
                source=source,
                occurrences_posted=count,
            )

    def _run_llm_trace_prune(self) -> None:
        with session_scope() as session:
            user_ids = session.scalars(select(LLMJob.user_id).distinct()).all()
            cleared = 0
            for user_id in user_ids:
                cleared += LLMAssistantService(
                    session, user_id=user_id
                ).clear_old_traces()
            if cleared:
                log_event(
                    logger,
                    logging.INFO,
                    "llm_trace_clear_completed",
                    cleared_rows=cleared,
                )

    def _run_assistant_chat_prune(self) -> None:
        with session_scope() as session:
            deleted = prune_chats(session, utc_now())
            if deleted:
                log_event(
                    logger,
                    logging.INFO,
                    "assistant_chat_prune_completed",
                    deleted_chats=deleted,
                )

    def _refresh_query_statistics(self) -> None:
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA analysis_limit=400")
            connection.exec_driver_sql("ANALYZE")
        engine.dispose()

    def start(self) -> None:
        try:
            self._run_job("startup")
        except Exception:  # noqa: BLE001 - the scheduled runs retry it
            log_event(
                logger, logging.ERROR, "scheduler_startup_run_failed", exc_info=True
            )
        self.scheduler.add_job(
            retry_receipt_readings,
            args=[engine],
            kwargs={"interrupted": True},
            id="receipt_readings_resume",
            replace_existing=True,
        )
        self.scheduler.add_job(
            train_due_users,
            IntervalTrigger(hours=1),
            args=[engine],
            id="auto_categorization_training",
            replace_existing=True,
            next_run_time=datetime.now(self.scheduler.timezone),
            max_instances=1,
        )

        self.scheduler.add_job(
            run_market_daily_sync,
            OrTrigger(
                [
                    CronTrigger(
                        day_of_week="mon-fri",
                        hour=hour,
                        minute=minute,
                        timezone="Europe/Berlin",
                    )
                    for hour, minute in ((18, 5), (22, 35))
                ]
            ),
            args=[engine],
            id="market_daily_sync",
            replace_existing=True,
            next_run_time=datetime.now(self.scheduler.timezone),
            max_instances=1,
            misfire_grace_time=3600,
        )

        trigger = CronTrigger(hour=3, minute=15)
        self.scheduler.add_job(
            self._run_job,
            trigger,
            args=["daily_03:15"],
            id="recurring_daily",
            replace_existing=True,
            misfire_grace_time=3600,
        )

        trigger = CronTrigger(hour=4, minute=10)
        self.scheduler.add_job(
            self._run_llm_trace_prune,
            trigger,
            id="llm_trace_prune_daily",
            replace_existing=True,
            misfire_grace_time=3600,
        )

        trigger = CronTrigger(hour=4, minute=20)
        self.scheduler.add_job(
            self._run_assistant_chat_prune,
            trigger,
            id="assistant_chat_prune_daily",
            replace_existing=True,
            misfire_grace_time=3600,
        )

        trigger = CronTrigger(hour=4, minute=30)
        self.scheduler.add_job(
            run_nightly_receipt_jobs,
            trigger,
            args=[engine],
            id="receipt_nightly",
            replace_existing=True,
            misfire_grace_time=3600,
        )

        self.scheduler.add_job(
            self._refresh_query_statistics,
            CronTrigger(hour=4, minute=40),
            id="query_statistics_daily",
            replace_existing=True,
            next_run_time=datetime.now(self.scheduler.timezone),
            misfire_grace_time=3600,
        )

        trigger = IntervalTrigger(hours=1)
        self.scheduler.add_job(
            self._run_job,
            trigger,
            args=["hourly_safety_net"],
            id="recurring_hourly_safety",
            replace_existing=True,
            misfire_grace_time=300,
        )

        self.scheduler.start()
        log_event(
            logger,
            logging.INFO,
            "scheduler_started",
            daily_trigger="03:15",
            llm_trace_prune_trigger="04:10",
            assistant_chat_prune_trigger="04:20",
            receipt_nightly_trigger="04:30",
            query_statistics_trigger="04:40",
            market_daily_sync_trigger="mon-fri 18:05, 22:35 Europe/Berlin",
            safety_net_hours=1,
        )

    def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            log_event(logger, logging.INFO, "scheduler_stopped")
