import base64
import zlib
from urllib.parse import unquote_to_bytes

import sqlalchemy as sa
from skyportal_py_models.teams import (
    TeamPostBody,
    TeamPostResponse,
    TeamPutBody,
    TeamPutResponse,
)
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions
from baselayer.log import make_log

from ...models import Group, GroupUser, Team
from ..base import BaseHandler

log = make_log("api/team")

# Scalar fields a client may set on a Team.
EDITABLE_FIELDS = [
    "name",
    "nickname",
    "description",
    "primary_color",
    "secondary_color",
    "logo_url",
    "background_url",
    "features",
]

IMAGE_FIELDS = {"logo_url": "logo", "background_url": "background"}


def image_url(team, field):
    value = getattr(team, field)
    if value and value.startswith("data:image/"):
        version = zlib.crc32(value.encode())
        return f"/api/teams/{team.id}/{IMAGE_FIELDS[field]}?v={version:x}"
    return value


def team_to_dict(team, include_users=True):
    """Serialize a Team plus its groups and (deduplicated) member roster.

    Membership is derived: a user belongs to the team iff they are a member
    of one of its groups.
    """
    out = team.to_dict()
    for field in IMAGE_FIELDS:
        out[field] = image_url(team, field)
    out["groups"] = [
        {"id": g.id, "name": g.name, "nickname": g.nickname} for g in team.groups
    ]
    # Derived membership count: distinct users across the team's groups. Cheap —
    # the group_users are already eager-loaded, so this adds no query.
    out["num_members"] = len({gu.user_id for g in team.groups for gu in g.group_users})
    if include_users:
        users = {}
        for g in team.groups:
            for gu in g.group_users:
                if gu.user_id not in users:
                    users[gu.user_id] = {
                        "id": gu.user.id,
                        "username": gu.user.username,
                        "first_name": gu.user.first_name,
                        "last_name": gu.user.last_name,
                    }
        out["users"] = list(users.values())
    return out


async def non_admin_group_ids(session, group_ids):
    admin_ids = await session.scalars(
        Group.select(session.user_or_token, mode="update", columns=[Group.id]).where(
            Group.id.in_(group_ids)
        )
    )
    return sorted(set(group_ids) - set(admin_ids.all()))


class TeamHandler(BaseHandler):
    @auth_or_token
    async def get(self, team_id: int | None = None):
        """
        ---
        single:
          summary: Get a team
          description: Retrieve a team, its groups, and its derived member roster
          tags:
            - teams
          responses:
            200:
              content:
                application/json:
                  schema: Success
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get all accessible teams
          description: Retrieve all teams the current user can access
          tags:
            - teams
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
        roster_loader = (
            selectinload(Team.groups)
            .selectinload(Group.group_users)
            .selectinload(GroupUser.user)
        )
        # The list needs only member counts, so it skips loading User objects
        # (group_users alone carry the user_id we count).
        count_loader = selectinload(Team.groups).selectinload(Group.group_users)
        async with self.AsyncSession() as session:
            if team_id is not None:
                try:
                    team_id = int(team_id)
                except (TypeError, ValueError):
                    return self.error(f"Invalid team_id: {team_id}")
                team = await session.scalar(
                    Team.select(session.user_or_token)
                    .options(roster_loader)
                    .where(Team.id == team_id)
                )
                if team is None:
                    return self.error(f"Cannot find Team with id {team_id}")
                return self.success(data=team_to_dict(team))

            teams_result = await session.scalars(
                Team.select(session.user_or_token)
                .options(count_loader)
                .order_by(Team.name)
            )
            teams = teams_result.unique().all()
            return self.success(
                data={"teams": [team_to_dict(t, include_users=False) for t in teams]}
            )

    @permissions(["Manage teams"])
    async def post(self, *, body: TeamPostBody = None) -> TeamPostResponse:
        """
        ---
        summary: Create a new team
        description: |
          Create a team from a set of existing groups. The current user must be
          an admin of each group added to the team.
        tags:
          - teams
        """
        body = self.parse_body(TeamPostBody)
        name = body.name
        if name.strip() == "":
            return self.error("Missing required parameter: `name`")

        group_ids = body.group_ids

        async with self.AsyncSession() as session:
            existing = await session.scalar(
                Team.select(session.user_or_token).where(Team.name == name)
            )
            if existing is not None:
                return self.error(f"Team with name {name} already exists.")

            groups = []
            if group_ids:
                groups_result = await session.scalars(
                    Group.select(session.user_or_token).where(Group.id.in_(group_ids))
                )
                groups = list(groups_result.unique().all())
                found_ids = {g.id for g in groups}
                missing = set(group_ids) - found_ids
                if missing:
                    return self.error(
                        f"Cannot access group(s): {sorted(missing)}", status=403
                    )
                not_admin = await non_admin_group_ids(session, group_ids)
                if not_admin:
                    return self.error(
                        f"Only admins of group(s) {not_admin} can add them to a team.",
                        status=403,
                    )

            team = Team(
                name=name,
                nickname=body.nickname or None,
                description=body.description or None,
                primary_color=body.primary_color or None,
                secondary_color=body.secondary_color or None,
                logo_url=body.logo_url or None,
                background_url=body.background_url or None,
                features=body.features or [],
                groups=groups,
            )
            session.add(team)
            # commit enforces the model access control (admin of the team's groups)
            await session.commit()
            self.push_all(action="skyportal/FETCH_TEAMS")
            return self.success(data={"id": team.id})

    @permissions(["Manage teams"])
    async def put(self, team_id: int, *, body: TeamPutBody = None) -> TeamPutResponse:
        """
        ---
        summary: Update a team
        description: |
          Update a team's fields and/or its set of groups. When `group_ids` is
          provided it replaces the team's groups; the user must be an admin of
          each group added or removed.
        tags:
          - teams
        """
        body = self.parse_body(TeamPutBody)
        try:
            team_id = int(team_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid team_id: {team_id}")

        async with self.AsyncSession() as session:
            team = await session.scalar(
                Team.select(session.user_or_token, mode="update")
                .options(selectinload(Team.groups))
                .where(Team.id == team_id)
            )
            if team is None:
                return self.error(f"Cannot find Team with id {team_id}", status=403)

            for field in EDITABLE_FIELDS:
                if field in body.model_fields_set:
                    value = getattr(body, field)
                    if field == "name" and (value is None or not value.strip()):
                        return self.error("`name` cannot be empty")
                    if field == "features":
                        value = value or []
                    if field in IMAGE_FIELDS and (value or "").startswith(
                        f"/api/teams/{team_id}/"
                    ):
                        continue
                    setattr(team, field, value)

            if "group_ids" in body.model_fields_set:
                group_ids = body.group_ids or []
                groups = []
                if group_ids:
                    groups_result = await session.scalars(
                        Group.select(session.user_or_token).where(
                            Group.id.in_(group_ids)
                        )
                    )
                    groups = list(groups_result.unique().all())
                    missing = set(group_ids) - {g.id for g in groups}
                    if missing:
                        return self.error(
                            f"Cannot access group(s): {sorted(missing)}", status=403
                        )
                changed_ids = {g.id for g in groups} ^ {g.id for g in team.groups}
                not_admin = await non_admin_group_ids(session, changed_ids)
                if not_admin:
                    return self.error(
                        f"Only admins of group(s) {not_admin} can add or remove them from a team.",
                        status=403,
                    )
                team.groups = groups

            await session.commit()
            self.push_all(action="skyportal/FETCH_TEAMS")
            return self.success(data={"id": team.id})

    @permissions(["Manage teams"])
    async def delete(self, team_id: int):
        """
        ---
        summary: Delete a team
        description: Delete a team (does not affect its groups or their data)
        tags:
          - teams
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        try:
            team_id = int(team_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid team_id: {team_id}")
        async with self.AsyncSession() as session:
            team = await session.scalar(
                Team.select(session.user_or_token, mode="delete").where(
                    Team.id == team_id
                )
            )
            if team is None:
                return self.error(f"Cannot find Team with id {team_id}", status=403)
            await session.delete(team)
            await session.commit()
            self.push_all(action="skyportal/FETCH_TEAMS")
            return self.success()


class TeamImageHandler(BaseHandler):
    @auth_or_token
    async def get(self, team_id: int, image: str):
        """
        ---
        summary: Get a team image
        description: Serve a logo or background image uploaded to a team
        tags:
          - teams
        responses:
          200:
            content:
              image/*:
                schema:
                  type: string
                  format: binary
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            value = await session.scalar(
                Team.select(
                    session.user_or_token, columns=[getattr(Team, f"{image}_url")]
                ).where(Team.id == int(team_id))
            )
        if not value or not value.startswith("data:image/"):
            return self.error(f"Team {team_id} has no uploaded {image}")
        header, _, data = value.partition(",")
        self.set_header("Content-Type", header[5:].split(";")[0])
        self.set_header("Content-Security-Policy", "sandbox")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Cache-Control", "private, max-age=31536000, immutable")
        self.finish(
            base64.b64decode(data)
            if header.endswith(";base64")
            else unquote_to_bytes(data)
        )
