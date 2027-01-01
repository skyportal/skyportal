"""Multiple logins (including multiple accounts on the same provider) on /api/internal/profile."""

import uuid

import sqlalchemy as sa

from baselayer.app.psa import TornadoStorage
from skyportal.models import DBSession
from skyportal.tests import api


def test_profile_lists_and_deletes_multiple_same_provider_logins(view_only_token, user):
    Login = TornadoStorage.user
    uid_gmail = f"sub-gmail-{uuid.uuid4().hex[:8]}"
    uid_umn = f"sub-umn-{uuid.uuid4().hex[:8]}"
    email_gmail = f"user-{uuid.uuid4().hex[:6]}@gmail.com"
    email_umn = f"user-{uuid.uuid4().hex[:6]}@umn.edu"

    try:
        login_gmail = Login(
            user_id=user.id,
            provider="google-oauth2",
            uid=uid_gmail,
            extra_data={"email": email_gmail, "access_token": "secret-1"},
        )
        login_umn = Login(
            user_id=user.id,
            provider="google-oauth2",
            uid=uid_umn,
            extra_data={"email": email_umn, "access_token": "secret-2"},
        )
        DBSession().add_all([login_gmail, login_umn])
        DBSession().commit()
        gmail_id, umn_id = login_gmail.id, login_umn.id

        status, data = api("GET", "internal/profile", token=view_only_token)
        assert status == 200
        logins = data["data"]["logins"]
        assert logins == [
            {"id": gmail_id, "provider": "google-oauth2", "account": email_gmail},
            {"id": umn_id, "provider": "google-oauth2", "account": email_umn},
        ]
        # Tokens stored in extra_data must never be exposed on the profile response.
        assert all("access_token" not in item for item in logins)

        status, data = api(
            "DELETE", f"internal/profile/logins/{umn_id}", token=view_only_token
        )
        assert status == 200

        status, data = api("GET", "internal/profile", token=view_only_token)
        assert status == 200
        assert data["data"]["logins"] == [
            {"id": gmail_id, "provider": "google-oauth2", "account": email_gmail}
        ]

        # The last remaining login cannot be removed.
        status, data = api(
            "DELETE", f"internal/profile/logins/{gmail_id}", token=view_only_token
        )
        assert status == 400
        assert "only login" in data["message"]
    finally:
        DBSession().execute(sa.delete(Login).where(Login.user_id == user.id))
        DBSession().commit()
