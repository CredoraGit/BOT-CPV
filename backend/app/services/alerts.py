"""Emails IT when an API stops cases: one email per outage, with case numbers only."""

import logging
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock, heartbeat
from app.core.settings import get_settings
from app.models import Alert, Case, CaseEvent, CaseStatus, Process
from app.workflow.recovery import API_NAMES, REASONS, FailedApi, failed_at

log = logging.getLogger(__name__)

# First waits a little, so the email can say how many cases are affected.
COLLECT = timedelta(minutes=2)
# An outage is over when nothing went wrong for this long.
QUIET = timedelta(hours=1)
TRY_AGAIN = timedelta(minutes=5)
REMIND = timedelta(hours=24)
BACKUP = "BACKUP"
NUMBERS_SHOWN = 20
SMTP_TIMEOUT = 15


def check(db: Session) -> None:
    """Called regularly by the worker."""
    # Another worker may be doing this at the same moment.
    if not db.scalar(select(func.pg_try_advisory_xact_lock(2, 0))):
        db.rollback()
        return
    alerts = [*(_update(db, api) for api in FailedApi), _update_backup(db)]
    due = [alert.id for alert in alerts if alert and _is_due(alert)]
    db.commit()
    for alert_id in due:
        _send_alert(db, alert_id)


def _update(db: Session, api: FailedApi) -> Alert | None:
    """Opens, continues or closes the alert of one API."""
    now = clock.now()
    first, last = db.execute(
        select(func.min(CaseEvent.occurred_at), func.max(CaseEvent.occurred_at)).where(
            CaseEvent.to_status == CaseStatus.TECH_ERROR,
            CaseEvent.from_status != CaseStatus.TECH_ERROR,
            CaseEvent.reason.startswith(f"{api}_", autoescape=True),
            CaseEvent.occurred_at > now - QUIET,
        )
    ).one()
    return _open_or_close(db, api, first, last)


def _update_backup(db: Session) -> Alert | None:
    now = clock.now() if heartbeat.backup_is_late(db) else None
    return _open_or_close(db, BACKUP, now, now)


def _open_or_close(
    db: Session, api: str, first: datetime | None, last: datetime | None
) -> Alert | None:
    """Without times there is no problem (any more)."""
    alert = db.scalar(select(Alert).where(Alert.api == api, Alert.resolved_at.is_(None)))
    if last is None:
        if alert is not None:
            alert.resolved_at = clock.now()
        return None
    if alert is None:
        alert = Alert(api=api, first_seen=first, last_seen=last)
        db.add(alert)
    alert.last_seen = last
    # Gives a new alert its id.
    db.flush()
    return alert


def _is_due(alert: Alert) -> bool:
    now = clock.now()
    if alert.tried_at is not None and now - alert.tried_at < TRY_AGAIN:
        return False
    if alert.sent_at is not None:
        return now - alert.sent_at >= REMIND
    return now - alert.first_seen >= COLLECT


def _send_alert(db: Session, alert_id: int) -> None:
    alert = db.get_one(Alert, alert_id)
    backup = alert.api == BACKUP
    message = _backup_message(db) if backup else _message(db, FailedApi(alert.api))
    if message is None:
        # All cases were restarted in the meantime.
        db.rollback()
        return
    alert.tried_at = clock.now()
    # No database transaction stays open while waiting for the mail server.
    db.commit()
    if not get_settings().alerts_ready:
        log.warning("Alert about %s not sent: SMTP settings are missing in .env", alert.api)
        db.rollback()
        return
    try:
        send(*message)
    except (OSError, smtplib.SMTPException) as error:
        log.error("Alert about %s not sent (%s)", alert.api, type(error).__name__)
        db.rollback()
        return
    alert.sent_at = clock.now()
    db.commit()


def _message(db: Session, api: FailedApi) -> tuple[str, str] | None:
    failed = (Case.status == CaseStatus.TECH_ERROR) & failed_at(api)
    rows = db.execute(
        select(Process.name, Case.failure_reason, func.count())
        .join(Case, Case.process_id == Process.id)
        .where(failed)
        .group_by(Process.name, Case.failure_reason)
        .order_by(Process.name, Case.failure_reason)
    ).all()
    total = sum(row[2] for row in rows)
    if not total:
        return None
    newest = db.scalars(select(Case).where(failed).order_by(Case.id.desc()).limit(NUMBERS_SHOWN))
    numbers = ", ".join(case.number for case in newest)
    more = f" and {total - NUMBERS_SHOWN} more" if total > NUMBERS_SHOWN else ""
    lines = [f"- {name}: {REASONS.get(reason, reason)} ({n})" for name, reason, n in rows]
    cases = "1 case has" if total == 1 else f"{total} cases have"
    text = "\n".join(
        [
            f"{cases} stopped at the step: {API_NAMES[api]}.",
            "",
            *lines,
            "",
            f"Cases: {numbers}{more}",
            "",
            "These cases do not continue by themselves. When the problem is solved, an Admin can "
            "re-initiate them: sign in, open CPV Master and click Tech errors.",
            "",
            "You get one email per outage, and a reminder after 24 hours if it continues.",
        ]
    )
    return f"[Credora CPV] {API_NAMES[api]}: {cases} stopped", text


def _backup_message(db: Session) -> tuple[str, str]:
    last = heartbeat.last_backup(db)
    when = f"{last.astimezone(clock.GST):%d %b %Y %H:%M}" if last else "never"
    text = f"""The nightly backup of the CPV platform did not work.
The last good backup: {when}.

Without backups, all cases are lost when the server breaks. To see why it failed, run on the server:

docker compose logs backup
docker compose exec backup python -m app.backup now"""
    return "[Credora CPV] No backup was made", text


def send(subject: str, text: str) -> None:
    """Raises OSError or SMTPException when the mail server does not accept it."""
    settings = get_settings()
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from
    message["To"] = ", ".join(settings.alert_addresses)
    message.set_content(text)
    tls = ssl.create_default_context()
    if settings.smtp_security == "tls":
        server = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT, context=tls
        )
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT)
    with server:
        if settings.smtp_security == "starttls":
            server.starttls(context=tls)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        server.send_message(message)
