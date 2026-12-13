from datetime import timedelta
from uuid import uuid4

import sqlalchemy as sa

from skyportal.models import DBSession, SiteAnnouncement, SiteAnnouncementEmail
from skyportal.tests import api
from skyportal.tests.fixtures import UserFactory
from skyportal.utils.naive_datetime import utcnow_naive


def test_site_announcement_access_and_delivery_queue(
    super_admin_token, view_only_token, group_admin_token
):
    endpoint = "site_announcements"
    announcement = {
        "request_id": str(uuid4()),
        "title": "Scheduled maintenance",
        "message": "The site will be read-only.\nPlease save your work.",
    }
    status, _ = api("GET", endpoint)
    assert status == 401
    for token in (view_only_token, group_admin_token):
        status, _ = api("POST", endpoint, data=announcement, token=token)
        assert status == 403

    status, _ = api(
        "POST",
        endpoint,
        data={**announcement, "title": "two\nlines"},
        token=super_admin_token,
    )
    assert status == 400

    address = f"{uuid4().hex}@example.invalid"
    recipients = [
        UserFactory(contact_email=address),
        UserFactory(contact_email=address.upper()),
        UserFactory(contact_email=f"bot-{address}", is_bot=True),
        UserFactory(
            contact_email=f"expired-{address}",
            expiration_date=utcnow_naive() - timedelta(days=1),
        ),
    ]
    announcement_id = None
    try:
        status, response = api(
            "POST", endpoint, data=announcement, token=super_admin_token
        )
        assert status == 200, response
        announcement_id = response["data"]["id"]

        status, response = api(
            "POST", endpoint, data=announcement, token=super_admin_token
        )
        assert status == 200, response
        assert response["data"]["id"] == announcement_id
        status, _ = api(
            "POST",
            endpoint,
            data={**announcement, "message": "Different message"},
            token=super_admin_token,
        )
        assert status == 409

        queued = DBSession.scalars(
            sa.select(SiteAnnouncementEmail.recipient).where(
                SiteAnnouncementEmail.announcement_id == announcement_id
            )
        ).all()
        assert [email.casefold() for email in queued].count(address) == 1
        assert f"bot-{address}" not in queued
        assert f"expired-{address}" not in queued

        for token in (view_only_token, super_admin_token):
            status, response = api("GET", endpoint, token=token)
            assert status == 200, response
            item = next(
                item for item in response["data"] if item["id"] == announcement_id
            )
            assert item["title"] == announcement["title"]
            assert item["message"] == announcement["message"]
            if token == super_admin_token:
                assert sum(item["email"].values()) == len(queued)
            else:
                assert "email" not in item
    finally:
        if announcement_id is not None:
            DBSession.execute(
                sa.delete(SiteAnnouncement).where(
                    SiteAnnouncement.id == announcement_id
                )
            )
            DBSession.commit()
        for user in recipients:
            UserFactory.teardown(user.id)
