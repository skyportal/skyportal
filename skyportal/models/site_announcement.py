__all__ = ["SiteAnnouncement", "SiteAnnouncementEmail"]

import sqlalchemy as sa

from baselayer.app.models import Base, restricted


class SiteAnnouncement(Base):
    """A message published by a site administrator."""

    __tablename__ = "site_announcements"
    create = update = delete = restricted

    request_id = sa.Column(sa.Uuid(), nullable=False, unique=True)
    author_id = sa.Column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    title = sa.Column(sa.String(160), nullable=False)
    message = sa.Column(sa.Text(), nullable=False)


class SiteAnnouncementEmail(Base):
    """A durable delivery record for one announcement recipient."""

    __tablename__ = "site_announcement_emails"
    create = read = update = delete = restricted

    announcement_id = sa.Column(
        sa.ForeignKey("site_announcements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient = sa.Column(sa.String(), nullable=False)
    attempts = sa.Column(sa.Integer(), nullable=False, server_default="0")
    next_attempt_at = sa.Column(
        sa.DateTime(), nullable=False, server_default=sa.text("timezone('UTC', now())")
    )
    sent_at = sa.Column(sa.DateTime())
    failed_at = sa.Column(sa.DateTime())

    __table_args__ = (
        sa.Index(
            "ix_site_announcement_emails_pending",
            "next_attempt_at",
            "id",
            postgresql_where=sa.text("sent_at IS NULL AND failed_at IS NULL"),
        ),
    )
