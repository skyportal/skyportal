from email.errors import HeaderParseError
from email.headerregistry import Address
from uuid import UUID

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.dialects.postgresql import insert

from baselayer.app.access import auth_or_token, permissions

from ...models import SiteAnnouncement, SiteAnnouncementEmail, User
from ...utils.naive_datetime import utcnow_naive
from ...utils.site_announcements import email_configured
from ..base import BaseHandler


class AnnouncementBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    request_id: UUID
    title: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=6000)

    @field_validator("title")
    @classmethod
    def single_line_title(cls, value):
        if len(value.splitlines()) != 1:
            raise ValueError("Title must be a single line")
        return value


def announcement_recipients(addresses):
    recipients = {}
    for address in addresses:
        try:
            recipient = Address(addr_spec=address.strip())
        except (ValueError, HeaderParseError):
            continue
        recipients.setdefault(recipient.addr_spec.casefold(), recipient.addr_spec)
    return recipients.values()


class SiteAnnouncementHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        if self.is_anonymous_user:
            return self.error("Sign in to view announcements.", status=403)
        is_admin = "System admin" in self.current_user.permissions
        async with self.AsyncSession() as session:
            announcements = (
                await session.scalars(
                    SiteAnnouncement.select(session.user_or_token)
                    .order_by(SiteAnnouncement.id.desc())
                    .limit(50)
                )
            ).all()
            items = [
                {
                    "id": announcement.id,
                    "title": announcement.title,
                    "message": announcement.message,
                    "created_at": announcement.created_at.isoformat() + "Z",
                }
                for announcement in announcements
            ]
            if is_admin and items:
                delivery = SiteAnnouncementEmail
                rows = await session.execute(
                    sa.select(
                        delivery.announcement_id,
                        sa.func.count().filter(delivery.sent_at.is_not(None)),
                        sa.func.count().filter(delivery.failed_at.is_not(None)),
                        sa.func.count().filter(
                            delivery.sent_at.is_(None), delivery.failed_at.is_(None)
                        ),
                    )
                    .where(delivery.announcement_id.in_([item["id"] for item in items]))
                    .group_by(delivery.announcement_id)
                )
                counts = {row[0]: row[1:] for row in rows}
                for item in items:
                    sent, failed, pending = counts.get(item["id"], (0, 0, 0))
                    item["email"] = {"sent": sent, "failed": failed, "pending": pending}
            return self.success(data=items)

    @permissions(["System admin"])
    async def post(self, *, body: AnnouncementBody = None):
        body = self.parse_body(AnnouncementBody)
        if any(ord(char) < 32 and char not in "\r\n\t" for char in body.message):
            return self.error(
                "Message contains an unsupported control character.", status=400
            )
        if any(ord(char) < 32 or ord(char) == 127 for char in body.title):
            return self.error(
                "Title contains an unsupported control character.", status=400
            )
        author_id = self.associated_user_object.id
        async with self.AsyncSession() as session:
            announcement_id = await session.scalar(
                insert(SiteAnnouncement)
                .values(
                    request_id=body.request_id,
                    author_id=author_id,
                    title=body.title,
                    message=body.message,
                )
                .on_conflict_do_nothing(index_elements=[SiteAnnouncement.request_id])
                .returning(SiteAnnouncement.id)
            )
            if announcement_id is None:
                existing = await session.scalar(
                    sa.select(SiteAnnouncement).where(
                        SiteAnnouncement.request_id == body.request_id
                    )
                )
                if (existing.author_id, existing.title, existing.message) != (
                    author_id,
                    body.title,
                    body.message,
                ):
                    return self.error(
                        "This announcement request was already used.", status=409
                    )
                return self.success(data={"id": existing.id})

            if not email_configured(self.cfg):
                return self.error(
                    "Configure SMTP or SendGrid before publishing announcements.",
                    status=503,
                )
            addresses = await session.scalars(
                sa.select(User.contact_email).where(
                    User.contact_email.is_not(None),
                    User.is_bot.is_(False),
                    User.username
                    != (self.cfg.get("app.anonymous_user") or "anonymous"),
                    sa.or_(
                        User.expiration_date.is_(None),
                        User.expiration_date > utcnow_naive(),
                    ),
                )
            )
            recipients = announcement_recipients(addresses)
            if recipients:
                await session.execute(
                    sa.insert(SiteAnnouncementEmail),
                    [
                        {"announcement_id": announcement_id, "recipient": recipient}
                        for recipient in recipients
                    ],
                )
            await session.commit()

        self.push_all(action="skyportal/REFRESH_SITE_ANNOUNCEMENTS")
        return self.success(data={"id": announcement_id})
