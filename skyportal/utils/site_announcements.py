import html
import time
import uuid
from datetime import timedelta

import sqlalchemy as sa

from baselayer.app.models import session_context_id
from baselayer.log import make_log

from ..models import DBSession, SiteAnnouncement, SiteAnnouncementEmail
from .app import get_app_base_url
from .email import button, send_email
from .naive_datetime import utcnow_naive

log = make_log("site_announcements")
RETRY_DELAYS = (60, 300)


def email_configured(cfg):
    service = cfg.get("email_service")
    if service == "smtp":
        return all(
            cfg.get(key) for key in ("smtp.from_email", "smtp.host", "smtp.port")
        )
    if service == "sendgrid":
        return bool(cfg.get("twilio.from_email") and cfg.get("twilio.sendgrid_api_key"))
    return False


def deliver_next_announcement_email(cfg):
    with DBSession() as session:
        result = session.execute(
            sa.select(SiteAnnouncementEmail, SiteAnnouncement)
            .join(SiteAnnouncement)
            .where(
                SiteAnnouncementEmail.sent_at.is_(None),
                SiteAnnouncementEmail.failed_at.is_(None),
                SiteAnnouncementEmail.next_attempt_at <= utcnow_naive(),
            )
            .order_by(SiteAnnouncementEmail.next_attempt_at, SiteAnnouncementEmail.id)
            .limit(1)
            .with_for_update(of=SiteAnnouncementEmail, skip_locked=True)
        ).first()
        if result is None:
            return False

        delivery, announcement = result
        delivery.attempts += 1
        try:
            message = html.escape(announcement.message).replace("\n", "<br>")
            send_email(
                recipients=[delivery.recipient],
                subject=f"{cfg['app.title']} – {announcement.title}",
                body=f"<p>{message}</p>"
                + button(
                    f"{get_app_base_url()}/announcements#announcement-{announcement.id}",
                    "View announcement",
                ),
                timeout=30,
            )
        except Exception as exc:
            log(f"Announcement email {delivery.id} failed ({type(exc).__name__})")
            if delivery.attempts > len(RETRY_DELAYS):
                delivery.failed_at = utcnow_naive()
            else:
                delivery.next_attempt_at = utcnow_naive() + timedelta(
                    seconds=RETRY_DELAYS[delivery.attempts - 1]
                )
        else:
            delivery.sent_at = utcnow_naive()
        session.commit()
    return True


def run_announcement_email_worker(cfg):
    session_context_id.set(uuid.uuid4().hex)
    while True:
        try:
            if email_configured(cfg) and deliver_next_announcement_email(cfg):
                continue
        except Exception as exc:
            log(f"Could not process announcement emails ({type(exc).__name__})")
        time.sleep(5)
