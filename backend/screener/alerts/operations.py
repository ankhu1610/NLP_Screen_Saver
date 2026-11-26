import smtplib
from datetime import UTC, datetime, time
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from screener.core.state import State
from screener.db import models as m
from screener.db.session import Database, one


def inspect_operations(db: Database, state: State) -> list[str]:
    """Send one operator notice per incident window when an operator mailbox is configured."""
    cfg = db.cfg
    current = datetime.now(ZoneInfo("Asia/Kolkata"))
    prefix = current.strftime("%Y-%m")
    messages: dict[str, str] = {}
    with db.app.connect() as conn:
        totals = conn.execute(
            select(
                func.sum(m.llm_calls.c.input_tokens),
                func.sum(m.llm_calls.c.cached_tokens),
                func.sum(m.llm_calls.c.output_tokens),
            ).where(
                m.llm_calls.c.created_at
                >= current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                .astimezone(UTC)
                .isoformat(timespec="seconds")
            )
        ).one()
        total_input, cached, output = [float(v or 0) for v in totals]
        cost = (
            (total_input - cached) * cfg.llm_input_usd_per_million
            + cached * cfg.llm_cached_usd_per_million
            + output * cfg.llm_output_usd_per_million
        ) / 1e6
        if cfg.llm_monthly_budget_usd > 0 and cost >= 0.8 * cfg.llm_monthly_budget_usd:
            messages["budget-" + prefix] = (
                f"Estimated parser spending is USD {cost:.2f} this month (budget USD {cfg.llm_monthly_budget_usd:.2f})."
            )
        run = one(conn, select(m.etl_runs).order_by(m.etl_runs.c.finished_at.desc()).limit(1))
        if run and run["status"] in {"blocked", "failed"}:
            messages["run-" + run["id"]] = (
                "The " + run["job"] + " ETL run finished with status " + run["status"] + "."
            )
        day = conn.scalar(select(func.max(m.snapshot.c.price_as_of)))
        if cfg.data_source == "live" and day and current.weekday() < 5:
            close = datetime.combine(
                datetime.fromisoformat(day).date(), time(15, 30), tzinfo=current.tzinfo
            )
            if (current - close).total_seconds() > 30 * 3600:
                messages["stale-" + current.date().isoformat()] = (
                    "The latest live snapshot is dated " + day + "."
                )
    if cfg.operator_email and cfg.smtp_host:
        for key, body in messages.items():
            if state.get("ops:" + key):
                continue
            mail = EmailMessage()
            mail["Subject"] = "NL Screener service notice"
            mail["From"], mail["To"] = cfg.mail_from, cfg.operator_email
            mail.set_content(body + "\n" + cfg.public_base_url + "/data-health")
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=5) as smtp:
                if cfg.smtp_starttls:
                    smtp.starttls()
                if cfg.smtp_user and cfg.smtp_password:
                    smtp.login(cfg.smtp_user, cfg.smtp_password.get_secret_value())
                smtp.send_message(mail)
            state.set("ops:" + key, True, 35 * 86400)
    return list(messages.values())
