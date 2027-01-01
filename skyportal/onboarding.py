import datetime

import sqlalchemy as sa

from baselayer.app.auth_backends import backend_trusts_email, default_auth_backend
from baselayer.app.env import load_env
from skyportal.handlers.api import (
    set_default_acls,
    set_default_group,
    set_default_role,
)
from skyportal.utils.naive_datetime import utcnow_naive

from .models import (
    DBSession,
    Group,
    GroupUser,
    Invitation,
    StreamUser,
    User,
)

env, cfg = load_env()

USER_FIELDS = ["username", "email"]


def _email_is_verified(backend, details, response):
    """Whether the provider vouches for the address it just handed us.

    An unverified address must never attach a sign-in to an existing account:
    anyone who can claim `alice@example.org` at a sloppy provider would inherit
    Alice's groups and streams.
    """
    if response and response.get("email_verified") in (True, "true", "True"):
        return True
    return backend_trusts_email(backend.name)


def resolve_user(strategy, backend, uid, details, response=None, match_email=True):
    """Find the account this sign-in belongs to, and the association it came
    through; (None, None) when there is no account to sign in to.

    Joins on (provider, subject) — never on the email alone, which is not
    unique across providers and can be reassigned. Falls back to linking a
    provider-verified email to an existing account.
    """
    session = DBSession()
    storage = strategy.storage
    provider, email = backend.name, details.get("email")

    social = storage.user.get_social_auth(provider, uid)
    if social is not None:
        return social.user, social

    # Associations predating subject-keyed uids hold the email instead; re-key
    # them in place, so existing users are not handed brand-new accounts.
    if email:
        legacy = storage.user.get_social_auth(provider, email)
        if legacy is not None:
            legacy.uid = uid
            legacy.user.oauth_uid = uid
            return legacy.user, legacy

    if provider == default_auth_backend():
        # Users with no association carry only User.oauth_uid, which could only
        # have come from the single backend configured at the time — an email
        # for a provider that keyed on one, otherwise the subject itself.
        candidates = [value for value in (uid, email) if value]
        legacy_user = session.scalar(
            sa.select(User).where(User.oauth_uid.in_(candidates))
        )
        if legacy_user is not None:
            legacy_user.oauth_uid = uid
            return legacy_user, None

    if match_email and email and _email_is_verified(backend, details, response):
        return session.scalar(sa.select(User).where(User.contact_email == email)), None

    return None, None


def matched_user(user, social):
    """Pipeline result for a sign-in that landed on an existing account.

    The association goes back with it: `social_user` ran before the account was
    matched, and re-keying one is not visible to a fresh lookup until the
    session flushes, so `associate_user` would otherwise create a second
    association and collide on (provider, uid).
    """
    # An expired account authenticates fine and then fails every request, which
    # the user sees as being returned to the login screen with no explanation.
    # Refuse here instead, where the reason reaches the login error page.
    if user is not None and not user.is_active():
        expired_on = (
            user.expiration_date.strftime("%Y-%m-%d")
            if user.expiration_date is not None
            else "an earlier date"
        )
        raise Exception(
            f"Authentication Error: your account expired on {expired_on}. "
            "Ask an administrator to extend it."
        )

    result = {"is_new": False, "user": user}
    if social is not None:
        result["social"] = social
    return result


def check_invitation_not_expired(invitation):
    try:
        n_days = int(cfg["invitations.days_until_expiry"])
    except TypeError:
        raise TypeError(
            "Invalid invitation configuration value: invitations.days_until_expiry cannot be cast to int"
        )

    cutoff_datetime = utcnow_naive() - datetime.timedelta(days=n_days)
    if invitation.created_at < cutoff_datetime:
        raise Exception("Authentication Error: Invite token expired.")


def create_user(strategy, details, backend, uid, user=None, *args, **kwargs):
    invite_token = strategy.session_get("invite_token")
    session = DBSession()

    try:
        existing_user, existing_social = resolve_user(
            strategy,
            backend,
            uid,
            details,
            kwargs.get("response"),
            match_email=user is None,
        )
        if user is not None:
            if existing_user is not None and existing_user.id != user.id:
                raise Exception(
                    "Authentication Error: This login is already linked to another account."
                )
            return matched_user(user, existing_social)

        if cfg["invitations.enabled"]:
            if existing_user is None and invite_token is None:
                raise Exception(
                    "Authentication Error: Missing invite token. A valid invite token is required."
                )
            elif existing_user is not None:
                return matched_user(existing_user, existing_social)

            invitation = session.scalar(
                sa.select(Invitation).where(Invitation.token == invite_token)
            )

            if invitation is None:
                raise Exception(
                    "Authentication Error: Invalid invite token. A valid invite token is required."
                )

            check_invitation_not_expired(invitation)
            if invitation.used:
                raise Exception(
                    "Authentication Error: Invite token has already been used."
                )

            check_username = session.scalar(
                sa.select(User).where(User.username == details["username"])
            )
            if check_username is not None:
                raise Exception("Invalid invitation: Username already in use.")

            user = User(
                username=details["username"],
                contact_email=details["email"],
                first_name=details["first_name"],
                last_name=details["last_name"],
                oauth_uid=uid,
                expiration_date=invitation.user_expiration_date,
            )
            user.roles.append(invitation.role)
            session.add(user)
            session.flush()
            set_default_acls(user, session)
            session.commit()
            return {"is_new": True, "user": user}
        elif not cfg["invitations.enabled"]:
            if existing_user is not None:
                return matched_user(existing_user, existing_social)

            # No matching user exists; create a new user
            fields = {
                name: kwargs.get(name, details.get(name))
                for name in backend.setting("USER_FIELDS", USER_FIELDS)
            }
            user = strategy.create_user(**fields, oauth_uid=uid)
            set_default_role(user, session)
            set_default_acls(user, session)
            set_default_group(user, session)
            session.commit()
            return {"is_new": True, "user": user}
    except Exception as e:
        session.rollback()
        raise e


def get_unique_username(base_username):
    """Generate a unique username by appending a number if needed."""
    session = DBSession()
    existing = set(
        session.scalars(
            sa.select(User.username).where(
                sa.cast(User.username, sa.String).like(f"{base_username}%")
            )
        ).all()
    )
    if base_username not in existing:
        return base_username
    counter = 1
    while f"{base_username}{counter}" in existing:
        counter += 1
    return f"{base_username}{counter}"


def get_username(strategy, details, backend, uid, user=None, *args, **kwargs):
    if "username" not in backend.setting("USER_FIELDS", USER_FIELDS):
        raise Exception("PSA configuration error: `username` not properly captured.")
    storage = strategy.storage
    session = DBSession()

    existing_user, _ = resolve_user(
        strategy,
        backend,
        uid,
        details,
        kwargs.get("response"),
        match_email=user is None,
    )

    if not user and existing_user is None:
        email_as_username = strategy.setting("USERNAME_IS_FULL_EMAIL", False)
        if email_as_username and details.get("email"):
            username = details["email"]
        else:
            first_name = details.get("first_name", "")
            last_name = details.get("last_name", "")
            if first_name and last_name:
                base_username = (first_name[0] + last_name).lower()
                username = get_unique_username(base_username)
            else:
                username = details.get("username") or details.get("email")

    elif existing_user is not None:
        return {"username": existing_user.username}
    else:
        username = storage.user.get_username(user)
    return {"username": username}


def setup_invited_user_permissions(strategy, uid, details, user, *args, **kwargs):
    if not cfg["invitations.enabled"]:
        return

    session = DBSession()
    existing_user = user

    invite_token = strategy.session_get("invite_token")
    if invite_token is None and existing_user is None:
        raise Exception(
            "Authentication Error: Missing invite token. A valid invite token is required."
        )
    elif existing_user is not None and invite_token is None:
        return

    invitation = session.scalars(
        sa.select(Invitation).where(Invitation.token == invite_token)
    ).first()
    if invitation is None:
        raise Exception(
            "Authentication Error: Invalid invite token. A valid invite token is required."
        )

    # create_user returns early for existing accounts, so check expiry here too.
    check_invitation_not_expired(invitation)
    if invitation.used:
        raise Exception("Authentication Error: Invitation has already been used.")

    group_ids = [g.id for g in invitation.groups]
    stream_ids = [stream.id for stream in invitation.streams]

    if not all(
        stream in invitation.streams
        for group in invitation.groups
        for stream in group.streams
    ):
        raise Exception(
            "Authentication Error: User has not been granted sufficient stream access to be added to specified groups."
        )

    # Memberships the user already has: re-using an invitation for a group or
    # stream they are already in must not violate the uniqueness constraints.
    existing_stream_ids = set(
        session.scalars(
            sa.select(StreamUser.stream_id).where(StreamUser.user_id == user.id)
        )
    )
    existing_group_ids = set(
        session.scalars(
            sa.select(GroupUser.group_id).where(GroupUser.user_id == user.id)
        )
    )

    # Add user to specified streams
    for stream_id in stream_ids:
        if stream_id not in existing_stream_ids:
            session.add(StreamUser(stream_id=stream_id, user_id=user.id))

    # Add user to specified groups
    # strict: a short array would silently drop the trailing groups.
    for group_id, admin, can_save, can_share_photometry in zip(
        group_ids,
        invitation.admin_for_groups,
        invitation.can_save_to_groups,
        invitation.can_share_photometry_for_groups,
        strict=True,
    ):
        if group_id not in existing_group_ids:
            session.add(
                GroupUser(
                    user_id=user.id,
                    group_id=group_id,
                    admin=admin,
                    can_save=can_save,
                    can_share_photometry=can_share_photometry,
                )
            )

    # Add user to sitewide public group
    public_group = session.scalars(
        sa.select(Group).where(Group.name == cfg["misc"]["public_group_name"])
    ).first()

    if (
        public_group is not None
        and public_group not in invitation.groups
        and public_group.id not in existing_group_ids
    ):
        session.add(GroupUser(group_id=public_group.id, user_id=user.id))
        granted_stream_ids = existing_stream_ids | set(stream_ids)
        for stream in public_group.streams:
            if stream.id not in granted_stream_ids:
                session.add(StreamUser(stream_id=stream.id, user_id=user.id))

    invitation.used = True
    session.commit()


def save_login_details(strategy, details, backend, social=None, *args, **kwargs):
    """Store the provider-reported email (and username) on the social auth
    association so the profile page can distinguish multiple logins on the
    same provider."""
    if social is None or not details:
        return

    updates = {}
    for key in ("email", "username"):
        value = details.get(key)
        if isinstance(value, str) and value.strip():
            updates[key] = value.strip()

    if not updates:
        return

    current = social.extra_data if isinstance(social.extra_data, dict) else {}
    if any(current.get(key) != value for key, value in updates.items()):
        social.set_extra_data(updates)


def user_details(strategy, details, backend, uid, user=None, *args, **kwargs):
    """Update user details using data from provider."""
    if not user:
        return

    session = DBSession()
    existing_user = user

    if not (
        existing_user.contact_email is None
        and existing_user.first_name is None
        and existing_user.last_name is None
    ):
        return

    changed = False  # flag to track changes

    # Default protected user fields (username, id, pk and email) can be ignored
    # by setting the SOCIAL_AUTH_NO_DEFAULT_PROTECTED_USER_FIELDS to True
    if strategy.setting("NO_DEFAULT_PROTECTED_USER_FIELDS") is True:
        protected = ()
    else:
        protected = (
            "username",
            "id",
            "pk",
            "email",
            "password",
            "is_active",
            "is_staff",
            "is_superuser",
        )

    protected = protected + tuple(strategy.setting("PROTECTED_USER_FIELDS", []))

    # Update user model attributes with the new data sent by the current
    # provider. Update on some attributes is disabled by default, for
    # example username and id fields. It's also possible to disable update
    # on fields defined in SOCIAL_AUTH_PROTECTED_USER_FIELDS.
    field_mapping = strategy.setting("USER_FIELD_MAPPING", {}, backend)
    for name, value in details.items():
        # Convert to existing user field if mapping exists
        name = field_mapping.get(name, name)
        if value is None or not hasattr(user, name) or name in protected:
            continue

        current_value = getattr(user, name, None)
        if current_value == value:
            continue

        changed = True
        setattr(user, name, value)

    if changed:
        strategy.storage.user.changed(user)
