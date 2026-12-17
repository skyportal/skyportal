import sqlalchemy as sa
from marshmallow.exceptions import ValidationError
from skyportal_py_models.groups import (
    GroupGetQuery,
    GroupPostBody,
    GroupPostResponse,
    GroupPutBody,
    GroupStreamPostBody,
    GroupStreamPostResponse,
    GroupUserPatchBody,
    GroupUserPostBody,
    GroupUserPostResponse,
    GroupUsersFromGroupsPostBody,
    ObjGroupsGetQuery,
)
from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from baselayer.app.access import AccessError, auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.models import RoleACL, UserACL, UserRole

from ...models import (
    Filter,
    Group,
    GroupStream,
    GroupUser,
    Obj,
    Source,
    Stream,
    StreamUser,
    Token,
    User,
    UserNotification,
    system_admin_user_ids,
)
from ..base import BaseHandler
from .group_sync_link import (
    grant_stream_to_sync_bots,
    group_sync_link_teardowns,
    revoke_stream_from_sync_bots,
    sync_bot_ids,
    tear_down_sync_links,
)

_, cfg = load_env()


async def has_admin_access_for_group(user, group_id, session):
    """Async variant of has_admin_access_for_group. Looks up the user's
    permission set via an explicit query (instead of touching the lazy
    ``user.permissions`` property) so it works under an async session.
    """
    groupuser = await session.scalar(
        GroupUser.select(user).where(
            GroupUser.group_id == group_id, GroupUser.user_id == user.id
        )
    )
    if groupuser is not None and groupuser.admin:
        return True
    direct = sa.select(UserACL.acl_id).where(UserACL.user_id == user.id)
    via_role = (
        sa.select(RoleACL.acl_id)
        .join(UserRole, UserRole.role_id == RoleACL.role_id)
        .where(UserRole.user_id == user.id)
    )
    combined = sa.union(direct, via_role).subquery()
    sysadmin_like = await session.scalar(
        sa.select(sa.func.count())
        .select_from(combined)
        .where(combined.c.acl_id.in_({"System admin", "Manage groups", "Manage users"}))
    )
    return bool(sysadmin_like)


async def _user_is_system_admin(user_id, session):
    direct = sa.select(UserACL.acl_id).where(UserACL.user_id == user_id)
    via_role = (
        sa.select(RoleACL.acl_id)
        .join(UserRole, UserRole.role_id == RoleACL.role_id)
        .where(UserRole.user_id == user_id)
    )
    combined = sa.union(direct, via_role).subquery()
    count = await session.scalar(
        sa.select(sa.func.count())
        .select_from(combined)
        .where(combined.c.acl_id == "System admin")
    )
    return bool(count)


class GroupHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: int | None = None, *, query: GroupGetQuery = None):
        """
        ---
        single:
          summary: Get a group
          description: Retrieve a group
          tags:
            - groups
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
                            allOf:
                              - $ref: '#/components/schemas/Group'
                              - type: object
                                properties:
                                  users:
                                    type: array
                                    items:
                                      $ref: '#/components/schemas/User'
                                    description: List of group users
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get all groups
          description: Retrieve all groups
          tags:
            - groups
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
                              user_groups:
                                type: array
                                items:
                                  $ref: '#/components/schemas/Group'
                                description: List of groups current user is a member of.
                              user_accessible_groups:
                                type: array
                                items:
                                  $ref: '#/components/schemas/Group'
                                description: |
                                  List of groups current user can access, not including
                                  single user groups.
                              all_groups:
                                type: array
                                items:
                                  $ref: '#/components/schemas/Group'
                                description: |
                                  List of all groups, optionally including single user
                                  groups if query parameter `includeSingleUserGroups` is
                                  `true`.
            400:
              content:
                application/json:
                  schema: Error
        """
        query = self.parse_query(GroupGetQuery)
        if query.canSaveOnly and not (
            self.current_user.is_system_admin
            or "Upload data" in self.current_user.permissions
        ):
            return self.error(
                "Saving sources requires Upload data permission.", status=403
            )

        if group_id is not None:
            try:
                group_id = int(group_id)
            except (TypeError, ValueError):
                return self.error(f"Invalid group_id: {group_id}")
        async with self.AsyncSession() as session:
            if group_id is not None:
                group = await session.scalar(
                    Group.select(session.user_or_token)
                    .options(
                        selectinload(Group.group_users).selectinload(GroupUser.user),
                        selectinload(Group.streams),
                    )
                    .where(Group.id == group_id)
                )
                if group is None:
                    return self.error(f"Cannot find Group with id {group_id}")

                # Do not include User.groups to avoid circular reference
                users = (
                    [
                        {
                            "id": gu.user.id,
                            "username": gu.user.username,
                            "first_name": gu.user.first_name,
                            "last_name": gu.user.last_name,
                            "is_bot": gu.user.is_bot,
                            "admin": gu.admin,
                            "can_save": gu.can_save,
                            "can_share_photometry": gu.can_share_photometry,
                        }
                        for gu in group.group_users
                    ]
                    if query.includeGroupUsers
                    else None
                )

                # Any user can read a group, and relationship loads skip the
                # Stream and Filter read policies, so expose only stream names
                # and the filters the requester can read.
                streams = [{"id": s.id, "name": s.name} for s in group.streams]
                filters = (
                    (
                        await session.scalars(
                            Filter.select(session.user_or_token).where(
                                Filter.group_id == group_id
                            )
                        )
                    )
                    .unique()
                    .all()
                )

                group = group.to_dict()
                group.pop("group_users", None)

                if users is not None:
                    group["users"] = users

                group["streams"] = streams
                group["filters"] = filters

                return self.success(data=group)

            if query.name is not None:
                result = await session.scalars(
                    Group.select(session.user_or_token).where(Group.name == query.name)
                )
                return self.success(data=result.unique().all())

            user_id = self.associated_user_object.id

            # user_groups = groups the user is a direct member of
            user_groups_stmt = (
                sa.select(Group)
                .join(GroupUser, GroupUser.group_id == Group.id)
                .where(GroupUser.user_id == user_id)
            )
            user_groups_result = await session.scalars(user_groups_stmt)
            user_groups = sorted(
                user_groups_result.unique().all(), key=lambda g: g.name.lower()
            )

            # Save options follow the caller's token permissions, including for admins.
            is_sysadmin = (
                self.current_user.is_system_admin
                if query.canSaveOnly
                else await _user_is_system_admin(user_id, session)
            )
            accessible_stmt = sa.select(Group)
            if not is_sysadmin:
                accessible_stmt = accessible_stmt.join(
                    GroupUser, GroupUser.group_id == Group.id
                ).where(GroupUser.user_id == user_id)
                if query.canSaveOnly:
                    accessible_stmt = accessible_stmt.where(
                        GroupUser.can_save.is_(True)
                    )
            if not (query.canSaveOnly and query.includeSingleUserGroups):
                accessible_stmt = accessible_stmt.where(
                    Group.single_user_group.is_(False)
                )
            elif is_sysadmin:
                accessible_stmt = accessible_stmt.where(
                    sa.or_(
                        Group.single_user_group.is_(False),
                        Group.id.in_(
                            sa.select(GroupUser.group_id).where(
                                GroupUser.user_id == user_id
                            )
                        ),
                    )
                )
            accessible_result = await session.scalars(accessible_stmt)
            user_accessible_groups = sorted(
                accessible_result.unique().all(), key=lambda g: g.name.lower()
            )

            all_groups_query = Group.select(session.user_or_token).options(
                selectinload(Group.streams)
            )
            if not query.includeSingleUserGroups:
                all_groups_query = all_groups_query.where(
                    Group.single_user_group.is_(False)
                )
            all_groups_result = await session.scalars(all_groups_query)
            all_groups = []
            for group in sorted(
                all_groups_result.unique().all(), key=lambda g: g.name.lower()
            ):
                group_streams = [{"id": s.id, "name": s.name} for s in group.streams]
                group = group.to_dict()
                group["streams"] = group_streams
                all_groups.append(group)

            return self.success(
                data={
                    "user_groups": user_groups,
                    "user_accessible_groups": user_accessible_groups,
                    "all_groups": all_groups,
                }
            )

    @permissions(["Upload data"])
    async def post(self, *, body: GroupPostBody = None) -> GroupPostResponse:
        """
        ---
        summary: Create a new group
        description: Create a new group
        tags:
          - groups
        """
        body = self.parse_body(GroupPostBody)
        if body.name is None or body.name.strip() == "":
            return self.error("Missing required parameter: `name`")

        group_admin_ids = body.group_admins or []

        async with self.AsyncSession() as session:
            group_admins_result = await session.scalars(
                User.select(self.current_user).where(User.id.in_(group_admin_ids))
            )
            group_admins = list(group_admins_result.unique().all())
            current_user_id = self.associated_user_object.id
            if current_user_id not in [u.id for u in group_admins] and not isinstance(
                self.current_user, Token
            ):
                group_admins.append(self.associated_user_object)

            existing_group = await session.scalar(
                Group.select(session.user_or_token).where(Group.name == body.name)
            )
            if existing_group is not None:
                return self.error(
                    f"Group with name {body.name} already exists. Please select a new one."
                )

            g = Group(
                name=body.name,
                nickname=body.nickname or None,
                description=body.description or None,
                auto_accept_requests=body.auto_accept_requests or False,
            )

            session.add(g)
            await session.flush()  # populate g.id

            for user in group_admins:
                # Avoid cascade conflict by linking via foreign key, not by
                # attaching the detached user instance.
                session.add(GroupUser(group_id=g.id, user_id=user.id, admin=True))

            await session.commit()
            return self.success(data={"id": g.id})

    @permissions(["Upload data"])
    async def put(self, group_id: int, *, body: GroupPutBody = None):
        """
        ---
        summary: Update a group
        description: Update a group
        tags:
          - groups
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
        body = self.parse_body(GroupPutBody)

        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id: {group_id}")
        data = body.model_dump(exclude_unset=True)
        data["id"] = group_id

        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token, mode="update").where(
                    Group.id == group_id
                )
            )
            if group is None:
                return self.error(f"Cannot find Group with id {group_id}")
            schema = Group.__schema__()

            try:
                schema.load(data)
            except ValidationError as e:
                return self.error(
                    f"Invalid/missing parameters: {e.normalized_messages()}"
                )

            for k in data:
                setattr(group, k, data[k])

            await session.commit()
            return self.success(action="skyportal/FETCH_GROUPS")

    @permissions(["Upload data"])
    async def delete(self, group_id: int):
        """
        ---
        summary: Delete a group
        description: Delete a group
        tags:
          - groups
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id: {group_id}")
        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token, mode="delete").where(
                    Group.id == group_id
                )
            )
            if group is None:
                return self.error(
                    f"Cannot find Group with id {group_id}",
                    status=403,
                )

            sync_links = await group_sync_link_teardowns(session, group_id)
            await session.delete(group)
            await session.commit()
            await tear_down_sync_links(sync_links)
            self.push_all(
                action="skyportal/REFRESH_GROUP", payload={"group_id": int(group_id)}
            )
            return self.success()


class GroupUserHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, group_id: int, *ignored_args, body: GroupUserPostBody = None
    ) -> GroupUserPostResponse:
        """
        ---
        summary: Add a group user
        description: Add a group user
        tags:
          - groups
          - users
        """
        body = self.parse_body(GroupUserPostBody)

        user_id = body.userID
        if user_id is None:
            return self.error("userID parameter must be specified")

        admin = body.admin
        can_save = body.canSave
        can_share_photometry = body.canSharePhotometry
        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id: {group_id}")

        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token, mode="update").where(
                    Group.id == group_id
                )
            )
            if group is None:
                return self.error(f"Group with ID {group_id} not accessible")
            if group.single_user_group:
                return self.error(
                    f"Cannot add users to group {group_id}. It is a single user group."
                )

            user = await session.scalar(
                User.select(session.user_or_token).where(User.id == user_id)
            )
            if user is None:
                return self.error(f"User with ID {user_id} not accessible")

            # Validate the user has access to every stream of the group via SQL
            # (avoid lazy `group.streams`/`user.streams`, whose access-controlled
            # load raises AccessError for a requester lacking read access to a
            # stream — same pattern as GroupStreamHandler.post below).
            missing_stream_id = await session.scalar(
                sa.select(GroupStream.stream_id)
                .where(
                    GroupStream.group_id == group_id,
                    ~sa.exists().where(
                        sa.and_(
                            StreamUser.user_id == user_id,
                            StreamUser.stream_id == GroupStream.stream_id,
                        )
                    ),
                )
                .limit(1)
            )
            if missing_stream_id is not None:
                return self.error(
                    f"User with ID {user_id} ({user.username}) does not have "
                    f"stream access with ID {missing_stream_id}. Please contact "
                    f"a super-admin to grant access.",
                    status=403,
                )

            gu = await session.scalar(
                GroupUser.select(session.user_or_token)
                .where(GroupUser.group_id == group_id)
                .where(GroupUser.user_id == user_id)
            )
            if gu is not None:
                return self.error(
                    f"User {user_id} is already a member of group {group_id}."
                )

            session.add(
                GroupUser(
                    group_id=group_id,
                    user_id=user_id,
                    admin=admin,
                    can_save=can_save,
                    can_share_photometry=can_share_photometry,
                )
            )
            session.add(
                UserNotification(
                    user_id=user.id,
                    text=f"You've been added to group *{group.name}*",
                    url=f"/group/{group.id}",
                )
            )
            await session.commit()
            self.flow.push(user.id, "skyportal/FETCH_NOTIFICATIONS", {})

            self.push_all(
                action="skyportal/REFRESH_GROUP", payload={"group_id": group_id}
            )
            return self.success(
                data={"group_id": group_id, "user_id": user_id, "admin": admin}
            )

    @permissions(["Upload data"])
    async def patch(
        self, group_id: int, *ignored_args, body: GroupUserPatchBody = None
    ):
        """
        ---
        summary: Update a group user
        description: Update a group user's admin or save access status
        tags:
          - groups
          - users
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(GroupUserPatchBody)
        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error("Invalid group ID")

        user_id = body.userID
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return self.error("Invalid userID parameter")

        async with self.AsyncSession() as session:
            groupuser = await session.scalar(
                GroupUser.select(session.user_or_token, mode="update")
                .where(GroupUser.group_id == group_id)
                .where(GroupUser.user_id == user_id)
            )

            if groupuser is None:
                return self.error(
                    f"User {user_id} is not a member of group {group_id}."
                )

            if (
                body.admin is None
                and body.canSave is None
                and body.canSharePhotometry is None
            ):
                return self.error(
                    "Missing required parameter: at least one of `admin`, `canSave` or `canSharePhotometry`"
                )
            admin = body.admin if body.admin is not None else groupuser.admin
            can_save = body.canSave if body.canSave is not None else groupuser.can_save
            can_share_photometry = (
                body.canSharePhotometry
                if body.canSharePhotometry is not None
                else groupuser.can_share_photometry
            )
            groupuser.admin = admin
            groupuser.can_save = can_save
            groupuser.can_share_photometry = can_share_photometry
            await session.commit()
            return self.success()

    @auth_or_token
    async def delete(self, group_id: int, user_id: int):
        """
        ---
        summary: Delete a group user
        description: Delete a group user
        tags:
          - groups
          - users
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            user_id = int(user_id)
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id/user_id: {group_id}/{user_id}")

        async with self.AsyncSession() as session:
            # FIXME: GroupUser.delete's access control excludes single-user
            # groups, but the async verify path doesn't enforce it yet
            # (CustomUserAccessControl.select_accessible_rows projects columns
            # out of subquery scope in baselayer). Enforce explicitly here
            # until the baselayer select_accessible_rows fix lands.
            group = await session.scalar(
                Group.select(session.user_or_token).where(Group.id == group_id)
            )
            if group is not None and group.single_user_group:
                return self.error(
                    "Cannot remove a user from their single user group.", status=403
                )

            gu = await session.scalar(
                GroupUser.select(session.user_or_token, mode="delete")
                .where(GroupUser.group_id == group_id)
                .where(GroupUser.user_id == user_id)
            )
            if gu is None:
                return self.error("GroupUser does not exist.", status=403)

            await session.delete(gu)
            try:
                await session.commit()
            except AccessError as e:
                return self.error(f"Insufficient group permissions: {e}.", status=403)

            self.flow.push(user_id, "skyportal/FETCH_GROUPS")
            self.flow.push(user_id, "skyportal/FETCH_SOURCES")
            self.push_all(
                action="skyportal/REFRESH_GROUP", payload={"group_id": int(group_id)}
            )
            return self.success()


class GroupUsersFromOtherGroupsHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, group_id: int, *ignored_args, body: GroupUsersFromGroupsPostBody = None
    ):
        """
        ---
        summary: Add users from other group(s)
        description: Add users from other group(s) to specified group
        tags:
          - groups
          - users
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(GroupUsersFromGroupsPostBody)
        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error("Invalid group_id parameter: must be an integer")

        from_group_ids = body.fromGroupIDs
        if from_group_ids is None:
            return self.error("Missing required parameter: fromGroupIDs")

        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(self.current_user).where(Group.id == group_id)
            )
            if group is None:
                return self.error("Cannot access group with given ID.")

            from_groups_result = await session.scalars(
                Group.select(self.current_user).where(Group.id.in_(from_group_ids))
            )
            from_groups = from_groups_result.unique().all()
            if set(from_group_ids) != {g.id for g in from_groups}:
                return self.error(
                    "Cannot access one or more groups with given by fromGroupIDs."
                )

            # Fetch user IDs in the from-groups via SQL (don't use lazy
            # `from_group.users`).
            user_ids_result = await session.scalars(
                sa.select(GroupUser.user_id)
                .where(GroupUser.group_id.in_(from_group_ids))
                .distinct()
            )
            user_ids = set(user_ids_result.all())

            for user_id in user_ids:
                gu = await session.scalar(
                    sa.select(GroupUser)
                    .where(GroupUser.group_id == group_id)
                    .where(GroupUser.user_id == user_id)
                )
                if gu is None:
                    session.add(
                        GroupUser(group_id=group_id, user_id=user_id, admin=False)
                    )
                    session.add(
                        UserNotification(
                            user_id=user_id,
                            text=f"You've been added to group *{group.name}*",
                            url=f"/group/{group.id}",
                        )
                    )

            await session.commit()

        self.push_all(action="skyportal/REFRESH_GROUP", payload={"group_id": group_id})
        for user_id in user_ids:
            self.flow.push(user_id, "skyportal/FETCH_NOTIFICATIONS", {})
        return self.success()


class GroupStreamHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, group_id: int, *ignored_args, body: GroupStreamPostBody = None
    ) -> GroupStreamPostResponse:
        """
        ---
        summary: Add alert stream to group
        description: Add alert stream access to group
        tags:
          - groups
          - streams
        """
        body = self.parse_body(GroupStreamPostBody)
        try:
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id: {group_id}")
        stream_id = body.stream_id
        try:
            stream_id = int(stream_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid stream_id: {stream_id}")

        async with self.AsyncSession() as session:
            group = await session.scalar(
                Group.select(session.user_or_token, mode="update").where(
                    Group.id == group_id
                )
            )
            if group is None:
                return self.error(f"Group with ID {group_id} not accessible")
            if group.single_user_group:
                return self.error(
                    f"Cannot add users to group {group_id}. It is a single user group."
                )

            # Group sync: the group's sync bots are members too. Give them the
            # stream first so the check below does not block the addition.
            await grant_stream_to_sync_bots(session, group_id, stream_id)

            # Validate every group member has access to the stream via SQL
            # (avoid lazy `group.users`/`user.streams`).
            missing_usernames = (
                await session.scalars(
                    sa.select(User.username)
                    .join(GroupUser, GroupUser.user_id == User.id)
                    .where(
                        GroupUser.group_id == group_id,
                        GroupUser.user_id.not_in(system_admin_user_ids()),
                        # Sync bots on non-filters links don't get streams by
                        # design; excluding them here keeps a comments-only link
                        # from blocking stream additions for the group.
                        GroupUser.user_id.not_in(sync_bot_ids(group_id)),
                        ~sa.exists().where(
                            sa.and_(
                                StreamUser.user_id == GroupUser.user_id,
                                StreamUser.stream_id == stream_id,
                            )
                        ),
                    )
                    .order_by(User.username)
                )
            ).all()
            if missing_usernames:
                stream_name = await session.scalar(
                    sa.select(Stream.name).where(Stream.id == stream_id)
                )
                return self.error(
                    f"Not all users have access to stream {stream_name or stream_id}: "
                    f"{', '.join(missing_usernames)}",
                    status=403,
                )

            gs = await session.scalar(
                GroupStream.select(session.user_or_token).where(
                    GroupStream.group_id == group_id,
                    GroupStream.stream_id == stream_id,
                )
            )
            if gs is None:
                session.add(GroupStream(group_id=group_id, stream_id=stream_id))
            else:
                return self.error(
                    "Specified stream is already associated with this group."
                )
            await session.commit()

            self.push_all(
                action="skyportal/REFRESH_GROUP", payload={"group_id": group_id}
            )
            return self.success(data={"group_id": group_id, "stream_id": stream_id})

    @permissions(["Upload data"])
    async def delete(self, group_id: int, stream_id: int):
        """
        ---
        summary: Delete alert stream from group
        description: Delete an alert stream from group
        tags:
          - groups
          - streams
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        try:
            group_id = int(group_id)
            stream_id = int(stream_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid group_id/stream_id: {group_id}/{stream_id}")

        async with self.AsyncSession() as session:
            # FIXME: GroupStream.delete excludes streams still operated on by a
            # group filter, but the async verify path doesn't enforce that
            # CustomUserAccessControl predicate yet (out-of-scope columns in
            # baselayer select_accessible_rows). Enforce explicitly until the
            # baselayer fix lands.
            actively_filtered = await session.scalar(
                Filter.select(session.user_or_token)
                .where(Filter.group_id == group_id)
                .where(Filter.stream_id == stream_id)
            )
            if actively_filtered is not None:
                return self.error(f"No stream IDs with ID {stream_id} accessible")

            groupstreams_result = await session.scalars(
                GroupStream.select(session.user_or_token, mode="delete")
                .where(GroupStream.group_id == group_id)
                .where(GroupStream.stream_id == stream_id)
            )
            groupstreams = groupstreams_result.all()
            if len(groupstreams) == 0:
                return self.error(f"No stream IDs with ID {stream_id} accessible")
            for gs in groupstreams:
                await session.delete(gs)

            await revoke_stream_from_sync_bots(session, group_id, stream_id)
            await session.commit()
            self.push_all(
                action="skyportal/REFRESH_GROUP", payload={"group_id": group_id}
            )
            return self.success()


class ObjGroupsHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, *, query: ObjGroupsGetQuery = None):
        """
        ---
        summary: Get an object's groups
        description: Retrieve basic info on Groups that an Obj is saved to
        tags:
          - groups
          - sources
        responses:
          200:
            content:
              application/json:
                schema: ArrayOfGroups
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(ObjGroupsGetQuery)
        async with self.AsyncSession() as session:
            accessor = session.user_or_token
            source_id = await session.scalar(
                Obj.select(accessor, columns=[Obj.id]).where(Obj.id == obj_id)
            )
            if source_id is None:
                return self.error("Source not found", status=404)

            stmt = Group.select(accessor)
            if query.activeOnly:
                active_saves = Source.select(accessor, columns=[Source.group_id]).where(
                    Source.obj_id == source_id, Source.active.is_(True)
                )
                stmt = stmt.where(Group.id.in_(active_saves))
            else:
                stmt = (
                    stmt.join(Source)
                    .where(Source.obj_id == source_id)
                    .where(or_(Source.requested.is_(True), Source.active.is_(True)))
                )
            result = await session.scalars(stmt)
            return self.success(
                data=[group.to_dict() for group in result.unique().all()]
            )
