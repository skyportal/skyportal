import datetime
import uuid

import pytest
import sqlalchemy as sa

from skyportal.handlers.api.internal.profile import _login_account
from skyportal.models import DBSession, GroupUser, Invitation, StreamUser, User
from skyportal.onboarding import (
    cfg,
    create_user,
    get_username,
    resolve_user,
    save_login_details,
    setup_invited_user_permissions,
    user_details,
)
from skyportal.tests import api, assert_api
from skyportal.tests.fixtures import InvitationFactory
from skyportal.utils.naive_datetime import utcnow_naive


class FakeStorageUser:
    """The slice of PSA's user storage that onboarding touches."""

    def __init__(self):
        self.changed_users = []
        # (provider, uid) -> association, as UserSocialAuth would hold them
        self.social_auths = {}

    def get_social_auth(self, provider, uid):
        # Keyed as stored, so a re-keyed association is not found under its new
        # uid — the app runs its session without autoflush, and a query there
        # likewise does not see one.
        return self.social_auths.get((provider, uid))

    def get_username(self, user):
        return user.username

    def changed(self, user):
        self.changed_users.append(user)


class FakeStorage:
    def __init__(self):
        self.user = FakeStorageUser()


class FakeStrategy:
    def __init__(self, session_values=None, settings=None):
        self.storage = FakeStorage()
        self.session_values = session_values or {}
        self.settings = settings or {}
        self.created_users = []

    def session_get(self, name, default=None):
        return self.session_values.get(name, default)

    def setting(self, name, default=None, backend=None):
        return self.settings.get(name, default)

    def create_user(self, **kwargs):
        user = User(**kwargs)
        DBSession().add(user)
        DBSession().flush()
        self.created_users.append(user)
        return user


class FakeBackend:
    def __init__(self, settings=None, name="google-oauth2"):
        self.settings = settings or {}
        self.name = name

    def setting(self, name, default=None):
        return self.settings.get(name, default)


@pytest.fixture()
def invitations_enabled():
    previous = cfg["invitations"]["enabled"]
    cfg["invitations"]["enabled"] = True
    yield
    cfg["invitations"]["enabled"] = previous


@pytest.fixture()
def invitations_disabled():
    previous = cfg["invitations"]["enabled"]
    cfg["invitations"]["enabled"] = False
    yield
    cfg["invitations"]["enabled"] = previous


@pytest.fixture()
def pipeline_invitation(user):
    previous = cfg["invitations"].get("disable_emailing", False)
    cfg["invitations"]["disable_emailing"] = True
    invitation = InvitationFactory(invited_by=user)
    DBSession().commit()
    yield invitation
    InvitationFactory.teardown(invitation)
    cfg["invitations"]["disable_emailing"] = previous


@pytest.fixture()
def cleanup_users():
    created = []
    yield created
    for user in created:
        obj = DBSession().get(User, user.id) if user.id is not None else None
        if obj is not None:
            DBSession().delete(obj)
    DBSession().commit()


def details_for(username, email=None):
    return {
        "username": username,
        "email": email or f"{username}@example.com",
        "first_name": "Ada",
        "last_name": "Lovelace",
    }


def test_create_user_returns_existing_user_by_oauth_uid(invitations_disabled, user):
    user.oauth_uid = f"uid-{uuid.uuid4().hex[:8]}"
    DBSession().commit()

    result = create_user(
        FakeStrategy(), details_for(user.username), FakeBackend(), user.oauth_uid
    )

    assert result["is_new"] is False
    assert result["user"].id == user.id


def test_create_user_requires_invite_token_when_invitations_enabled(
    invitations_enabled,
):
    with pytest.raises(Exception, match="Missing invite token"):
        create_user(
            FakeStrategy(),
            details_for(f"invitee{uuid.uuid4().hex[:8]}"),
            FakeBackend(),
            f"uid-{uuid.uuid4().hex[:8]}",
        )


def test_create_user_rejects_unknown_invite_token(invitations_enabled):
    strategy = FakeStrategy(session_values={"invite_token": uuid.uuid4().hex})
    with pytest.raises(Exception, match="Invalid invite token"):
        create_user(
            strategy,
            details_for(f"invitee{uuid.uuid4().hex[:8]}"),
            FakeBackend(),
            f"uid-{uuid.uuid4().hex[:8]}",
        )


def test_create_user_rejects_used_invitation(invitations_enabled, pipeline_invitation):
    pipeline_invitation.used = True
    DBSession().commit()

    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    with pytest.raises(Exception, match="already been used"):
        create_user(
            strategy,
            details_for(f"invitee{uuid.uuid4().hex[:8]}"),
            FakeBackend(),
            f"uid-{uuid.uuid4().hex[:8]}",
        )


def test_create_user_rejects_expired_invitation(
    invitations_enabled, pipeline_invitation
):
    n_days = int(cfg["invitations.days_until_expiry"])
    pipeline_invitation.created_at = datetime.datetime.now() - datetime.timedelta(
        days=n_days + 1
    )
    DBSession().commit()

    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    with pytest.raises(Exception, match="expired"):
        create_user(
            strategy,
            details_for(f"invitee{uuid.uuid4().hex[:8]}"),
            FakeBackend(),
            f"uid-{uuid.uuid4().hex[:8]}",
        )


def test_create_user_rejects_taken_username(
    invitations_enabled, pipeline_invitation, user
):
    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    with pytest.raises(Exception, match="Username already in use"):
        create_user(
            strategy,
            details_for(user.username),
            FakeBackend(),
            f"uid-{uuid.uuid4().hex[:8]}",
        )


def test_create_user_accepts_valid_invitation(
    invitations_enabled, pipeline_invitation, cleanup_users
):
    username = f"invitee{uuid.uuid4().hex[:8]}"
    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})

    result = create_user(
        strategy, details_for(username), FakeBackend(), f"uid-{uuid.uuid4().hex[:8]}"
    )
    cleanup_users.append(result["user"])

    assert result["is_new"] is True
    assert result["user"].username == username
    assert pipeline_invitation.role in result["user"].roles


def test_get_username_uses_full_email_when_configured(user):
    strategy = FakeStrategy(settings={"USERNAME_IS_FULL_EMAIL": True})
    details = details_for(f"nobody{uuid.uuid4().hex[:8]}")

    result = get_username(
        strategy, details, FakeBackend(), f"uid-{uuid.uuid4().hex[:8]}"
    )

    assert result["username"] == details["email"]


def test_get_username_builds_from_first_and_last_name():
    strategy = FakeStrategy()
    details = details_for(f"nobody{uuid.uuid4().hex[:8]}")

    result = get_username(
        strategy, details, FakeBackend(), f"uid-{uuid.uuid4().hex[:8]}"
    )

    assert result["username"] == "alovelace" or result["username"].startswith(
        "alovelace"
    )


def test_get_username_returns_existing_username(user):
    user.oauth_uid = f"uid-{uuid.uuid4().hex[:8]}"
    DBSession().commit()

    result = get_username(
        FakeStrategy(), details_for("ignored"), FakeBackend(), user.oauth_uid
    )

    assert result["username"] == user.username


def test_setup_invited_user_permissions_grants_groups_and_streams(
    invitations_enabled,
    user,
    public_group,
    public_stream,
    pipeline_invitation,
    cleanup_users,
):
    invitee = User(
        username=f"invitee{uuid.uuid4().hex[:8]}",
        oauth_uid=f"uid-{uuid.uuid4().hex[:8]}",
    )
    DBSession().add(invitee)
    DBSession().commit()
    cleanup_users.append(invitee)

    pipeline_invitation.groups = [public_group]
    pipeline_invitation.streams = [public_stream]
    pipeline_invitation.admin_for_groups = [False]
    pipeline_invitation.can_save_to_groups = [True]
    pipeline_invitation.can_share_photometry_for_groups = [False]
    DBSession().commit()

    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    setup_invited_user_permissions(strategy, invitee.oauth_uid, {}, invitee)
    DBSession().commit()

    group_ids = set(
        DBSession().scalars(
            sa.select(GroupUser.group_id).where(GroupUser.user_id == invitee.id)
        )
    )
    stream_ids = set(
        DBSession().scalars(
            sa.select(StreamUser.stream_id).where(StreamUser.user_id == invitee.id)
        )
    )
    assert public_group.id in group_ids
    assert public_stream.id in stream_ids
    assert pipeline_invitation.used is True


def test_setup_invited_user_permissions_matches_flags_to_groups(
    invitations_enabled,
    manage_users_token,
    public_group,
    public_group2,
    public_stream,
    cleanup_users,
):
    # Group ids in descending order, so the caller's order is not the order
    # the invitation's groups load in.
    high, low = sorted([public_group, public_group2], key=lambda g: g.id, reverse=True)
    status, data = api(
        "POST",
        "invitations",
        data={
            "userEmail": str(uuid.uuid4()),
            "streamIDs": [public_stream.id],
            "groupIDs": [high.id, low.id],
            "groupAdmin": [True, False],
            "canSave": [False, True],
        },
        token=manage_users_token,
    )
    assert_api(status, data)
    invitation = DBSession().scalar(
        sa.select(Invitation).where(Invitation.id == data["data"]["id"])
    )
    # Flags are stored in group id order, low then high
    assert invitation.admin_for_groups == [False, True]
    assert invitation.can_save_to_groups == [True, False]

    invitee = User(
        username=f"invitee{uuid.uuid4().hex[:8]}",
        oauth_uid=f"uid-{uuid.uuid4().hex[:8]}",
    )
    DBSession().add(invitee)
    DBSession().commit()
    cleanup_users.append(invitee)

    strategy = FakeStrategy(session_values={"invite_token": invitation.token})
    setup_invited_user_permissions(strategy, invitee.oauth_uid, {}, invitee)
    DBSession().commit()

    memberships = {
        group_user.group_id: group_user
        for group_user in DBSession().scalars(
            sa.select(GroupUser).where(GroupUser.user_id == invitee.id)
        )
    }
    assert memberships[high.id].admin is True
    assert memberships[high.id].can_save is False
    assert memberships[low.id].admin is False
    assert memberships[low.id].can_save is True


def test_setup_invited_user_permissions_is_idempotent_for_existing_members(
    invitations_enabled,
    user,
    public_group,
    public_stream,
    pipeline_invitation,
    cleanup_users,
):
    invitee = User(
        username=f"invitee{uuid.uuid4().hex[:8]}",
        oauth_uid=f"uid-{uuid.uuid4().hex[:8]}",
    )
    DBSession().add(invitee)
    DBSession().commit()
    cleanup_users.append(invitee)

    DBSession().add(GroupUser(user_id=invitee.id, group_id=public_group.id))
    DBSession().add(StreamUser(user_id=invitee.id, stream_id=public_stream.id))
    DBSession().commit()

    pipeline_invitation.groups = [public_group]
    pipeline_invitation.streams = [public_stream]
    pipeline_invitation.admin_for_groups = [False]
    pipeline_invitation.can_save_to_groups = [True]
    pipeline_invitation.can_share_photometry_for_groups = [False]
    DBSession().commit()

    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    setup_invited_user_permissions(strategy, invitee.oauth_uid, {}, invitee)
    DBSession().commit()

    group_rows = DBSession().scalars(
        sa.select(GroupUser.id).where(
            GroupUser.user_id == invitee.id, GroupUser.group_id == public_group.id
        )
    )
    stream_rows = DBSession().scalars(
        sa.select(StreamUser.id).where(
            StreamUser.user_id == invitee.id, StreamUser.stream_id == public_stream.id
        )
    )
    assert len(list(group_rows)) == 1
    assert len(list(stream_rows)) == 1
    assert pipeline_invitation.used is True


def test_setup_invited_user_permissions_rejects_expired_invitation(
    invitations_enabled,
    user,
    public_group,
    public_stream,
    pipeline_invitation,
    cleanup_users,
):
    invitee = User(
        username=f"invitee{uuid.uuid4().hex[:8]}",
        oauth_uid=f"uid-{uuid.uuid4().hex[:8]}",
    )
    DBSession().add(invitee)
    DBSession().commit()
    cleanup_users.append(invitee)

    n_days = int(cfg["invitations.days_until_expiry"])
    pipeline_invitation.groups = [public_group]
    pipeline_invitation.streams = [public_stream]
    pipeline_invitation.admin_for_groups = [True]
    pipeline_invitation.can_save_to_groups = [True]
    pipeline_invitation.can_share_photometry_for_groups = [False]
    pipeline_invitation.created_at = utcnow_naive() - datetime.timedelta(
        days=n_days + 1
    )
    DBSession().commit()

    # An existing account skips create_user's checks and lands here directly.
    strategy = FakeStrategy(session_values={"invite_token": pipeline_invitation.token})
    with pytest.raises(Exception, match="expired"):
        setup_invited_user_permissions(strategy, invitee.oauth_uid, {}, invitee)

    group_ids = set(
        DBSession().scalars(
            sa.select(GroupUser.group_id).where(GroupUser.user_id == invitee.id)
        )
    )
    assert public_group.id not in group_ids
    assert pipeline_invitation.used is False


def test_user_details_skips_users_that_already_have_details(user):
    strategy = FakeStrategy()
    user.contact_email = "already@example.com"
    DBSession().commit()

    user_details(
        strategy,
        {"first_name": "Changed"},
        FakeBackend(),
        user.oauth_uid,
        user=user,
    )

    assert strategy.storage.user.changed_users == []


def test_user_details_does_not_overwrite_protected_fields(user, cleanup_users):
    blank = User(
        username=f"blank{uuid.uuid4().hex[:8]}", oauth_uid=f"uid-{uuid.uuid4().hex[:8]}"
    )
    DBSession().add(blank)
    DBSession().commit()
    cleanup_users.append(blank)

    original_username = blank.username
    strategy = FakeStrategy()
    user_details(
        strategy,
        {"username": "hijacked", "first_name": "Ada"},
        FakeBackend(),
        blank.oauth_uid,
        user=blank,
    )

    assert blank.username == original_username
    assert blank.first_name == "Ada"


class FakeSocialAuth:
    """A stored (provider, uid) -> user association."""

    def __init__(self, provider, uid, user, extra_data=None):
        self.provider, self.uid, self.user = provider, uid, user
        self.extra_data = extra_data
        self.save_count = 0

    def set_extra_data(self, extra_data=None):
        if extra_data and self.extra_data != extra_data:
            if self.extra_data and not isinstance(self.extra_data, str):
                self.extra_data.update(extra_data)
            else:
                self.extra_data = dict(extra_data)
            self.save_count += 1


def test_resolve_user_joins_on_provider_and_subject(user):
    strategy = FakeStrategy()
    backend = FakeBackend(name="orcid")
    subject = f"sub-{uuid.uuid4().hex[:8]}"
    strategy.storage.user.social_auths[("orcid", subject)] = FakeSocialAuth(
        "orcid", subject, user
    )

    resolved, social = resolve_user(strategy, backend, subject, details_for("ignored"))

    assert resolved.id == user.id
    assert social is strategy.storage.user.social_auths[("orcid", subject)]


def test_resolve_user_ignores_another_providers_association(user):
    strategy = FakeStrategy()
    subject = f"sub-{uuid.uuid4().hex[:8]}"
    strategy.storage.user.social_auths[("orcid", subject)] = FakeSocialAuth(
        "orcid", subject, user
    )

    # Same subject string, different provider: not the same identity.
    resolved, social = resolve_user(
        strategy, FakeBackend(name="github"), subject, details_for("ignored")
    )
    assert (resolved, social) == (None, None)


def test_resolve_user_rekeys_a_legacy_email_association(user):
    strategy = FakeStrategy()
    details = details_for(f"legacy{uuid.uuid4().hex[:8]}")
    association = FakeSocialAuth("google-oauth2", details["email"], user)
    strategy.storage.user.social_auths[("google-oauth2", details["email"])] = (
        association
    )
    subject = f"sub-{uuid.uuid4().hex[:8]}"

    resolved, social = resolve_user(strategy, FakeBackend(), subject, details)

    assert resolved.id == user.id
    assert association.uid == subject  # re-keyed in place, not duplicated
    assert user.oauth_uid == subject
    # Handed back rather than looked up again: the re-key is not yet flushed.
    assert social is association


def test_create_user_hands_back_the_association_it_matched(invitations_disabled, user):
    """Otherwise associate_user creates a second one and collides on (provider,
    uid) — which is what a legacy sign-in did after subject-keyed uids landed."""
    strategy = FakeStrategy()
    details = details_for(f"legacy{uuid.uuid4().hex[:8]}")
    association = FakeSocialAuth("google-oauth2", details["email"], user)
    strategy.storage.user.social_auths[("google-oauth2", details["email"])] = (
        association
    )
    subject = f"sub-{uuid.uuid4().hex[:8]}"

    result = create_user(strategy, details, FakeBackend(), subject)

    assert result["is_new"] is False
    assert result["user"].id == user.id
    assert result["social"] is association


def test_resolve_user_will_not_link_an_unverified_email(user):
    user.contact_email = f"verified{uuid.uuid4().hex[:8]}@example.com"
    DBSession().commit()
    details = details_for("someone", email=user.contact_email)

    # A provider that neither asserts email_verified nor is trusted
    resolved, _ = resolve_user(
        FakeStrategy(),
        FakeBackend(name="untrusted-provider"),
        f"sub-{uuid.uuid4().hex[:8]}",
        details,
        response={},
    )
    assert resolved is None


def test_resolve_user_links_a_provider_verified_email(user):
    user.contact_email = f"verified{uuid.uuid4().hex[:8]}@example.com"
    DBSession().commit()
    details = details_for("someone", email=user.contact_email)

    resolved, _ = resolve_user(
        FakeStrategy(),
        FakeBackend(name="orcid"),
        f"sub-{uuid.uuid4().hex[:8]}",
        details,
        response={"email_verified": True},
    )
    assert resolved.id == user.id


def test_create_user_links_a_new_login_to_the_signed_in_user(
    invitations_enabled, user, user2
):
    user2.contact_email = f"other{uuid.uuid4().hex[:8]}@example.com"
    DBSession().commit()

    result = create_user(
        FakeStrategy(),
        details_for("ignored", email=user2.contact_email),
        FakeBackend(name="orcid"),
        f"sub-{uuid.uuid4().hex[:8]}",
        user=user,
        response={"email_verified": True},
    )

    assert result["is_new"] is False
    assert result["user"].id == user.id


def test_create_user_refuses_a_login_of_another_account(
    invitations_enabled, user, user2
):
    strategy = FakeStrategy()
    details = details_for(f"legacy{uuid.uuid4().hex[:8]}")
    strategy.storage.user.social_auths[("google-oauth2", details["email"])] = (
        FakeSocialAuth("google-oauth2", details["email"], user2)
    )

    with pytest.raises(Exception, match="already linked to another account"):
        create_user(
            strategy,
            details,
            FakeBackend(),
            f"sub-{uuid.uuid4().hex[:8]}",
            user=user,
        )


def test_create_user_links_a_second_account_on_the_same_provider(
    invitations_enabled, user, user2
):
    strategy = FakeStrategy()
    first_sub = f"sub-gmail-{uuid.uuid4().hex[:8]}"
    second_sub = f"sub-umn-{uuid.uuid4().hex[:8]}"
    strategy.storage.user.social_auths[("google-oauth2", first_sub)] = FakeSocialAuth(
        "google-oauth2", first_sub, user, extra_data={"email": "alice@gmail.com"}
    )
    user2.contact_email = f"alice{uuid.uuid4().hex[:8]}@umn.edu"
    DBSession().commit()

    second_details = details_for("alice", email=user2.contact_email)
    username_result = get_username(
        strategy,
        second_details,
        FakeBackend(name="google-oauth2"),
        second_sub,
        user=user,
        response={"email_verified": True},
    )
    assert username_result["username"] == user.username

    result = create_user(
        strategy,
        second_details,
        FakeBackend(name="google-oauth2"),
        second_sub,
        user=user,
        response={"email_verified": True},
    )
    assert result["is_new"] is False
    assert result["user"].id == user.id
    assert "social" not in result


def test_save_login_details_records_email_and_preserves_extra_data(user):
    social = FakeSocialAuth(
        "google-oauth2",
        "sub-123",
        user,
        extra_data={"access_token": "secret-token"},
    )
    save_login_details(
        FakeStrategy(),
        {"email": "alice@umn.edu", "username": "alice"},
        FakeBackend(),
        social=social,
    )

    assert social.extra_data == {
        "access_token": "secret-token",
        "email": "alice@umn.edu",
        "username": "alice",
    }
    assert social.save_count == 1

    # Re-running with the same details does not trigger a redundant write.
    save_login_details(
        FakeStrategy(),
        {"email": "alice@umn.edu", "username": "alice"},
        FakeBackend(),
        social=social,
    )
    assert social.save_count == 1

    # Updating the email writes the new value.
    save_login_details(
        FakeStrategy(),
        {"email": "alice.new@umn.edu", "username": "alice"},
        FakeBackend(),
        social=social,
    )
    assert social.extra_data["email"] == "alice.new@umn.edu"
    assert social.save_count == 2


def test_save_login_details_ignores_missing_social():
    save_login_details(
        FakeStrategy(),
        {"email": "alice@umn.edu"},
        FakeBackend(),
        social=None,
    )


def test_login_account_prefers_email_and_hides_opaque_uids():
    assert (
        _login_account("10987654321", {"email": "alice@umn.edu", "username": "alice"})
        == "alice@umn.edu"
    )
    assert _login_account("10987654321", {"username": "octocat"}) == "octocat"
    assert _login_account("alice@gmail.com", None) == "alice@gmail.com"
    assert _login_account("10987654321", {"access_token": "secret"}) is None
