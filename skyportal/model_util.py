import threading
import time
from datetime import UTC, datetime

import sqlalchemy as sa

from baselayer.app.auth_backends import default_auth_backend
from baselayer.app.env import load_env
from baselayer.app.psa import TornadoStorage
from baselayer.log import make_log
from skyportal import __version__
from skyportal.enum_types import sqla_enum_types
from skyportal.facility_apis import LISTENERS
from skyportal.models import (
    ACL,
    DBSession,
    Deployment,
    Feedback,
    Group,
    Role,
    Token,
    User,
)
from skyportal.utils.gitlog import deployed_pr_urls, load_gitlog
from skyportal.utils.notifications import post_notification

log = make_log("model_util")

DEPLOYMENT_LOCK_ID = 5_318_127

SYNC_BOT_ROLE_NAME = "Sync bot"

all_acl_ids = [
    "Become user",
    "Comment",
    "Annotate",
    "Manage users",
    "Endorse users",
    "Manage sources",
    "Manage photometry",
    "Manage groups",
    "Manage teams",
    "Manage sharing services",
    "Manage shifts",
    "Manage instruments",
    "Manage allocations",
    "Manage observing runs",
    "Manage telescopes",
    "Manage Analysis Services",
    "Manage Recurring APIs",
    "Manage observation plans",
    "Manage GCNs",
    "Upload data",
    "Run Analyses",
    "System admin",
    "Sync peers",
    "Post taxonomy",
    "Delete taxonomy",
    "Delete bulk photometry",
    "Classify",
] + [c.get_acl_id() for c in LISTENERS]


role_acls = {
    "Super admin": all_acl_ids,
    "Group admin": [
        "Annotate",
        "Comment",
        "Manage shifts",
        "Manage sources",
        "Manage teams",
        "Manage Analysis Services",
        "Manage Recurring APIs",
        "Manage GCNs",
        "Upload data",
        "Run Analyses",
        "Post taxonomy",
        "Manage users",
        "Endorse users",
        "Classify",
        "Manage observing runs",
    ],
    "Full user": [
        "Annotate",
        "Comment",
        "Upload data",
        "Classify",
        "Run Analyses",
        "Manage observing runs",
        "Endorse users",
    ],
    SYNC_BOT_ROLE_NAME: [
        "Upload data",
        "Comment",
        "Classify",
        "Manage photometry",
        "Manage instruments",
        "Manage telescopes",
    ],
    "View only": [],
}

env, cfg = load_env()


def add_user(username, roles=[], auth=False, first_name=None, last_name=None):
    with DBSession() as session:
        user = session.scalars(sa.select(User).where(User.username == username)).first()

        if user is None:
            user = User(username=username, first_name=first_name, last_name=last_name)
            if auth:
                TornadoStorage.user.create_social_auth(
                    user, user.username, default_auth_backend()
                )

        for rolename in roles:
            role = session.scalars(sa.select(Role).where(Role.id == rolename)).first()
            if role not in user.roles:
                user.roles.append(role)

        session.add(user)
        session.flush()

        # Add user to sitewide public group
        public_group_name = cfg["misc.public_group_name"]
        if public_group_name:
            public_group = session.scalars(
                sa.select(Group).where(Group.name == public_group_name)
            ).first()
            if public_group is None:
                public_group = Group(name=public_group_name)
                session.add(public_group)
                session.flush()

            # Only add user to group if not already a member
            if public_group not in user.groups:
                user.groups.append(public_group)
        session.commit()

    return DBSession().scalars(sa.select(User).where(User.username == username)).first()


def visible_enum_types(session):
    """Names of the enum types this connection can reach unqualified.

    `pg_type_is_visible` applies the same search_path resolution `ALTER TYPE`
    does, so a name missing here is one that would raise UndefinedObject.
    """
    return set(
        session.scalars(
            sa.text(
                "SELECT typname FROM pg_type "
                "WHERE typtype = 'e' AND pg_type_is_visible(oid)"
            )
        )
    )


def refresh_enums():
    with DBSession() as session:
        # A type only exists once the schema has been created; skip the rest
        # rather than failing the app's startup on a half-built database.
        existing = visible_enum_types(session)
        missing = [t.name for t in sqla_enum_types if t.name not in existing]
        if missing:
            log(f"skipping enum refresh for missing types: {', '.join(missing)}")
        for type in sqla_enum_types:
            if type.name not in existing:
                continue
            for key in type.enums:
                session.execute(
                    sa.text(f"ALTER TYPE {type.name} ADD VALUE IF NOT EXISTS '{key}'")
                )
        session.commit()


def make_super_user(username):
    """Initializes a super user with full permissions."""
    setup_permissions()  # make sure permissions already exist
    add_user(username, roles=["Super admin"], auth=True)


def provision_token():
    """Provision an initial administrative token."""
    admin = add_user(
        "provisioned_admin",
        roles=["Super admin"],
        first_name="provisioned",
        last_name="admin",
    )
    if not (admin.preferences or {}).get("notifications"):
        off = {"active": False, "in_app": {"active": False}, "email": {"active": False}}
        admin.preferences = {
            **(admin.preferences or {}),
            "notifications": dict.fromkeys(
                ["user_application", "group_admission_request", "data_access_request"],
                off,
            ),
        }
        DBSession().add(admin)
        DBSession().commit()
    token_name = "Initial admin token"

    token = (
        DBSession()
        .scalars(
            sa.select(Token).where(Token.created_by == admin, Token.name == token_name)
        )
        .first()
    )

    if token is None:
        token_id = create_token(all_acl_ids, user_id=admin.id, name=token_name)
        token = DBSession().get(Token, token_id)

    return token


def provision_public_group():
    """If public group name is set in the config file, create it."""
    env, cfg = load_env()
    public_group_name = cfg["misc.public_group_name"]
    pg = (
        DBSession()
        .scalars(sa.select(Group).where(Group.name == public_group_name))
        .first()
    )

    if pg is None:
        DBSession().add(Group(name=public_group_name))
        DBSession().commit()


def setup_permissions():
    """Create default ACLs/Roles needed by application.

    If a given ACL or Role already exists, it will be skipped."""
    all_acls = [DBSession().get(ACL, a) or ACL(id=a) for a in all_acl_ids]
    DBSession().add_all(all_acls)
    DBSession().commit()

    for r, acl_ids in role_acls.items():
        role = DBSession().get(Role, r)
        if role is None:
            role = Role(id=r)
        role.acls = [DBSession().get(ACL, a) for a in acl_ids]
        DBSession().add(role)
    DBSession().commit()

    provision_anonymous_user()
    provision_skybot()


def provision_anonymous_user():
    """Create the anonymous read-only user when ``app.anonymous_access`` is set.

    The account uses the "View only" role (no write ACLs) and is added to the
    public group, so unauthenticated visitors get read-only access to public
    data (see ``BaseHandler.get_current_user``). No-op when the flag is off."""
    if not cfg.get("app.anonymous_access", False):
        return
    username = cfg.get("app.anonymous_user") or "anonymous"
    add_user(username, roles=["View only"])


def provision_skybot():
    """Create the ``skybot`` bot user when autonomous analysis triage is enabled.

    It authors the triage assistant runs (their tools execute with the query
    owner's permissions) and is a "Full user" in the public group; add it to the
    groups a task notifies. No-op when the feature is off."""
    triage = (cfg.get("app.assistant") or {}).get("analysis_triage") or {}
    if not triage.get("enabled"):
        return
    user = add_user("skybot", roles=["Full user"], first_name="Sky", last_name="Bot")
    if not user.is_bot:
        user.is_bot = True
        DBSession().add(user)
        DBSession().commit()


def record_deployment():
    """Record the running version if new, and notify users subscribed to deployments."""
    gitlog = load_gitlog()
    commit = gitlog[0] if gitlog else None
    with DBSession() as session:
        # instances sharing a database can start at the same time
        session.execute(sa.select(sa.func.pg_advisory_xact_lock(DEPLOYMENT_LOCK_ID)))
        latest = session.scalar(
            sa.select(Deployment).order_by(Deployment.created_at.desc()).limit(1)
        )
        if (
            latest is not None
            and latest.version == __version__
            and (latest.commit or {}).get("sha", "")[:7]
            == (commit or {}).get("sha", "")[:7]
        ):
            session.rollback()
            return
        deployment = Deployment(version=__version__, commit=commit)
        session.add(deployment)
        session.commit()
        deployment_id = deployment.id

        # a failure here must not lose the deployment record
        try:
            feedback_ids = resolve_deployed_feedback(session, gitlog)
            session.commit()
        except Exception as e:
            session.rollback()
            feedback_ids = []
            log(f"Could not resolve the deployed feedback: {e}")

    log(f"Recorded deployment of SkyPortal {__version__}")
    threading.Thread(
        target=notify_deployment, args=(deployment_id, feedback_ids), daemon=True
    ).start()


def resolve_deployed_feedback(session, gitlog):
    """Resolve the feedback whose linked pull requests are now all deployed; return their IDs."""
    deployed = deployed_pr_urls(gitlog)
    messages = session.scalars(
        sa.select(Feedback).where(
            Feedback.deployed_at.is_(None), sa.func.cardinality(Feedback.pr_urls) > 0
        )
    ).all()
    now = datetime.now(UTC).replace(tzinfo=None)
    resolved = []
    for message in messages:
        if set(message.pr_urls) <= deployed:
            message.resolved = True
            message.deployed_at = now
            resolved.append(message.id)
    return resolved


def notify_deployment(deployment_id, feedback_ids=(), attempts=10, delay=30):
    pending = [{"target_class_name": "Deployment", "target_id": deployment_id}] + [
        {"target_class_name": "Feedback", "target_id": id, "deployed": True}
        for id in feedback_ids
    ]
    for _ in range(attempts):
        pending = [body for body in pending if not post_notification(body, timeout=30)]
        if not pending:
            return
        time.sleep(delay)


def create_token(ACLs, user_id, name):
    t = Token(permissions=ACLs, name=name)
    u = DBSession().get(User, user_id)
    u.tokens.append(t)
    t.created_by = u
    DBSession().add(u)
    DBSession().add(t)
    DBSession().commit()
    return t.id


def delete_token(token_id):
    t = DBSession().get(Token, token_id)
    if t is not None:
        DBSession().delete(t)
        DBSession().commit()
