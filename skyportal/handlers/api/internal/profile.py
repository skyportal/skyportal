from copy import deepcopy

import phonenumbers
import sqlalchemy as sa
from email_validator import EmailNotValidError, validate_email
from phonenumbers.phonenumberutil import NumberParseException
from skyportal_py_models.profile import ProfilePatchBody
from slugify import slugify
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token
from baselayer.app.config import recursive_update
from baselayer.app.psa import TornadoStorage

from ....models import (
    Group,
    GroupUser,
    SharingServiceCoauthor,
    SharingServiceGroup,
    SharingServiceGroupAutoPublisher,
    Token,
    User,
)
from ....utils.assistant import SERVICE_TOKEN_PREFIX
from ...base import BaseHandler


def _login_account(uid, extra_data):
    """Human-readable identifier for a linked login (email, username, or
    legacy email-keyed uid), without exposing tokens in extra_data."""
    if isinstance(extra_data, dict):
        for key in ("email", "username"):
            value = extra_data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    if isinstance(uid, str) and "@" in uid:
        return uid
    return None


class ProfileHandler(BaseHandler):
    terms_of_service_exempt = ("GET",)

    @auth_or_token
    async def get(self, user_id: int | None = None):
        """
        ---
        description: Retrieve a user profile. Only an admin may name another user.
        responses:
          200:
            content:
              application/json:
                schema:
                  allOf:
                    - $ref: '#/components/schemas/Success'
                    - type: object
                      properties:
                        data:
                          type: object
                          properties:
                            username:
                              type: string
                            first_name:
                              type: string
                            last_name:
                              type: string
                            contact_email:
                              type: string
                            contact_phone:
                              type: string
                            gravatar_url:
                              type: string
                            acls:
                              type: array
                              items:
                                type: string
                            permissions:
                              type: array
                              items:
                                type: string
                            roles:
                              type: array
                              items:
                                type: string
                            tokens:
                              type: array
                              items:
                                type: object
                                properties:
                                  id:
                                    type: string
                                  name:
                                    type: string
                                  acls:
                                    type: array
                                    items:
                                      type: string
                                  created_at:
                                    type: string
                            preferences:
                              type: object
        """
        own_profile = user_id is None or int(user_id) == self.associated_user_object.id
        async with self.AsyncSession() as session:
            options = [
                selectinload(User.acls),
                selectinload(User.roles),
                selectinload(User.group_admission_requests),
                selectinload(User.streams),
            ]
            if own_profile:
                options.append(selectinload(User.tokens).selectinload(Token.acls))
            # A token id is the bearer secret, so another user's profile is read
            # under the same rule that governs editing it, and without tokens.
            statement = User.select(
                session.user_or_token, mode="read" if own_profile else "update"
            ).options(*options)
            if own_profile:
                statement = statement.where(
                    User.username == self.associated_user_object.username
                )
            else:
                statement = statement.where(User.id == int(user_id))
            user = await session.scalar(statement)
            if user is None:
                return self.error(f"Cannot find User with ID: {user_id}")
            user_roles = sorted(role.id for role in user.roles)
            user_acls = sorted(acl.id for acl in user.acls)
            user_permissions = sorted(user.permissions)
            user_tokens = (
                [
                    {
                        "id": token.id,
                        "name": token.name,
                        "acls": sorted(acl.id for acl in token.acls),
                        "created_at": token.created_at,
                    }
                    for token in user.tokens
                    if not token.name.startswith(SERVICE_TOKEN_PREFIX)
                ]
                if own_profile
                else []
            )
            user_info = user.to_dict(private=True)
            user_info["roles"] = user_roles
            user_info["permissions"] = user_permissions
            user_info["acls"] = user_acls
            user_info["tokens"] = user_tokens
            if own_profile:
                logins = await session.execute(
                    sa.select(
                        TornadoStorage.user.id,
                        TornadoStorage.user.provider,
                        TornadoStorage.user.uid,
                        TornadoStorage.user.extra_data,
                    )
                    .where(TornadoStorage.user.user_id == user.id)
                    .order_by(TornadoStorage.user.id)
                )
                user_info["logins"] = [
                    {
                        "id": login_id,
                        "provider": provider,
                        "account": _login_account(uid, extra_data),
                    }
                    for login_id, provider, uid, extra_data in logins
                ]
            user_info["gravatar_url"] = user.gravatar_url or None
            user_info["preferences"] = user.preferences or {}
            user_info["groupAdmissionRequests"] = user.group_admission_requests
            user_info["streams"] = user.streams
            user_info["isGroupAdmin"] = bool(
                await session.scalar(
                    sa.select(
                        sa.exists().where(
                            GroupUser.user_id == user.id,
                            GroupUser.admin.is_(True),
                            GroupUser.group_id == Group.id,
                            Group.single_user_group.is_(False),
                        )
                    )
                )
            )
            # flag the read-only anonymous account so the frontend can hide account UI
            user_info["is_anonymous"] = bool(
                self.cfg["app.anonymous_access"]
            ) and user.username == (self.cfg["app.anonymous_user"] or "anonymous")
            return self.success(data=user_info)

    @auth_or_token
    async def patch(self, user_id: int | None = None, *, body: ProfilePatchBody = None):
        """
        ---
        description: Update user preferences
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(ProfilePatchBody)

        async with self.AsyncSession() as session:
            user_id = (
                self.associated_user_object.id if user_id is None else int(user_id)
            )
            user = await session.scalar(
                User.select(session.user_or_token, mode="update").where(
                    User.id == user_id
                )
            )
            if user is None:
                return self.error(f"Cannot find User with ID: {user_id}")

            if body.username is not None and body.username != user.username:
                username = body.username.strip()
                if len(username) < 5:
                    return self.error("Username must be at least five characters long.")
                user.username = username
                single_user_group_id = await session.scalar(
                    sa.select(Group.id)
                    .join(GroupUser, GroupUser.group_id == Group.id)
                    .where(
                        Group.single_user_group.is_(True),
                        GroupUser.user_id == user.id,
                    )
                )
                if single_user_group_id is not None:
                    await session.execute(
                        sa.update(Group)
                        .where(Group.id == single_user_group_id)
                        .values(name=slugify(username))
                    )

            if body.first_name is not None:
                user.first_name = body.first_name

            if body.last_name is not None:
                user.last_name = body.last_name

            if body.affiliations is not None:
                user.affiliations = body.affiliations

            if body.bio is not None:
                bio = body.bio.strip()

                # the bio is not empty, verify that it is valid
                if len(bio) > 0:
                    if len(bio) < 10:
                        return self.error("Bio must be at least 10 characters long.")
                    if len(bio) > 1000:
                        return self.error("Bio must be less than 1000 characters long.")

                    # capitalize the first letter of the bio
                    bio = bio[0].upper() + bio[1:]

                    # if it doesn't end in a period, exclamation point, or question mark, add a period
                    if bio[-1] not in [".", "!", "?"]:
                        bio += "."

                user.bio = bio

            if body.is_bot is not None:
                user.is_bot = body.is_bot

            if user.is_bot:
                # check that the bio is set and is between 10 and 1000 characters if the user is a bot
                if user.bio is None or len(user.bio) < 10 or len(user.bio) > 1000:
                    return self.error(
                        "Bot users must have a bio between 10 and 1000 characters long."
                    )

                # check that the user isn't in any groups that have auto-publish enabled but do not allow bots to be auto-publishers
                groups_result = await session.scalars(
                    SharingServiceGroup.select(session.user_or_token).where(
                        SharingServiceGroup.group_id.in_(user.accessible_group_ids),
                        sa.or_(
                            SharingServiceGroup.auto_share_to_tns.is_(True),
                            SharingServiceGroup.auto_share_classifications_to_tns.is_(
                                True
                            ),
                            SharingServiceGroup.auto_share_to_hermes.is_(True),
                            SharingServiceGroup.auto_share_to_trove.is_(True),
                        ),
                        SharingServiceGroup.auto_sharing_allow_bots.is_(False),
                    )
                )
                for group in groups_result.all():
                    auto_publisher = await session.scalar(
                        sa.select(SharingServiceGroupAutoPublisher).where(
                            SharingServiceGroupAutoPublisher.sharing_service_group_id
                            == group.id,
                            SharingServiceGroupAutoPublisher.group_user_id.in_(
                                sa.select(GroupUser.id).where(
                                    GroupUser.user_id == user.id,
                                    GroupUser.group_id == group.group_id,
                                )
                            ),
                        )
                    )
                    if auto_publisher:
                        return self.error(
                            "User is an auto-publisher of a group that does not allow bots to be auto-publishers. Please remove the auto-publisher status first, or allow bot auto-publishing."
                        )
                # check that the user isn't a coauthor of any bot, in which case they can't be a bot
                bot_coauthors = await session.scalar(
                    SharingServiceCoauthor.select(session.user_or_token).where(
                        SharingServiceCoauthor.user_id == user.id
                    )
                )
                if bot_coauthors:
                    return self.error(
                        "User is a coauthor of a sharing service and cannot be flagged as a bot."
                    )

            if body.contact_phone is not None:
                phone = body.contact_phone
                if phone != "":
                    try:
                        if not phonenumbers.is_possible_number(
                            phonenumbers.parse(phone, "US")
                        ):
                            return self.error("Phone number given is not valid")
                    except NumberParseException:
                        return self.error("Could not parse input as a phone number")
                    user.contact_phone = phone
                else:
                    user.contact_phone = None

            if body.contact_email is not None:
                email = body.contact_email
                if email != "":
                    try:
                        emailinfo = validate_email(email, check_deliverability=False)
                    except EmailNotValidError as e:
                        return self.error(
                            f"Email does not appear to be valid: {str(e)}"
                        )
                    user.contact_email = emailinfo.normalized
                else:
                    user.contact_email = None

            preferences = body.preferences or {}
            # Do not save blank fields (empty strings)
            for k, v in preferences.items():
                if isinstance(v, dict):
                    preferences[k] = {key: val for key, val in v.items() if val != ""}
            telegram = preferences.pop("telegram_integration", None)
            deployments = preferences.get("notifications", {}).get("deployments", {})
            if deployments.get("active") is True and "in_app" not in deployments:
                deployments["in_app"] = {"active": True}
            user_prefs = deepcopy(
                await session.scalar(
                    sa.select(User.preferences)
                    .where(User.id == user_id)
                    .with_for_update()
                )
            )
            if not user_prefs:
                user_prefs = preferences
            else:
                if "classificationShortcuts" in preferences:
                    user_prefs["classificationShortcuts"] = preferences[
                        "classificationShortcuts"
                    ]
                if "photometryButtons" in preferences:
                    user_prefs["photometryButtons"] = preferences["photometryButtons"]
                if "spectroscopyButtons" in preferences:
                    user_prefs["spectroscopyButtons"] = preferences[
                        "spectroscopyButtons"
                    ]
                if "quickSaveButtons" in preferences:
                    user_prefs["quickSaveButtons"] = preferences["quickSaveButtons"]
                gcn_event_properties = (
                    preferences.get("notifications", {})
                    .get("gcn_events", {})
                    .get("properties", None)
                )
                if gcn_event_properties is not None:
                    # Replaced rather than merged, so a removed property is gone.
                    user_prefs.setdefault("notifications", {}).setdefault(
                        "gcn_events", {}
                    )["properties"] = gcn_event_properties
                user_prefs = recursive_update(user_prefs, preferences)
            if (telegram or {}).get("active") is False:
                user_prefs.pop("telegram_integration", None)
            user.preferences = user_prefs

            try:
                await session.commit()
            except IntegrityError as e:
                if "duplicate key value violates unique constraint" in str(e):
                    return self.error(
                        "Username already exists. Please try another username."
                    )
                raise
            if "newsFeed" in preferences or "newsFeedSignals" in preferences:
                self.push(action="skyportal/FETCH_NEWSFEED")
            if "topSources" in preferences:
                self.push(action="skyportal/FETCH_TOP_SOURCES")
            if "topContributors" in preferences or "topSavers" in preferences:
                self.push(action="skyportal/FETCH_TOP_CONTRIBUTORS")
            if "recentGcnEvents" in preferences:
                self.push(action="skyportal/FETCH_RECENT_GCNEVENTS")
            if "recentSources" in preferences:
                self.push(action="skyportal/FETCH_RECENT_SOURCES")
            if "sourceCounts" in preferences:
                self.push(action="skyportal/FETCH_SOURCE_COUNTS")
            if user_id != self.associated_user_object.id:
                self.flow.push(user_id, "skyportal/FETCH_USER_PROFILE", {})
            return self.success(action="skyportal/FETCH_USER_PROFILE")


class ProfileLoginHandler(BaseHandler):
    @auth_or_token
    async def delete(self, login_id: int):
        """
        ---
        description: Remove a login from your account. The last one cannot be removed.
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        Login = TornadoStorage.user
        async with self.AsyncSession() as session:
            user = await session.get(User, self.associated_user_object.id)
            logins = (
                await session.scalars(
                    sa.select(Login).where(Login.user_id == user.id).order_by(Login.id)
                )
            ).all()
            login = next((item for item in logins if item.id == int(login_id)), None)
            if login is None:
                return self.error(f"Cannot find login with ID {login_id}")
            if len(logins) == 1:
                return self.error("You cannot remove your only login.")

            remaining = next(item for item in logins if item.id != login.id)
            if user.oauth_uid == login.uid:
                user.oauth_uid = None
            if self.get_secure_cookie("user_oauth_uid") == login.uid.encode():
                self.set_secure_cookie("user_oauth_uid", remaining.uid)
            await session.execute(sa.delete(Login).where(Login.id == login.id))
            await session.commit()
            return self.success(action="skyportal/FETCH_USER_PROFILE")
