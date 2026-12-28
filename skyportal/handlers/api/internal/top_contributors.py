import datetime

import sqlalchemy as sa
from sqlalchemy import desc, func

from baselayer.app.access import auth_or_token

from ....models import Candidate, Classification, Source, User
from ....utils.data_access import (
    accessible_group_ids_async,
    team_scoped_group_ids,
)
from ....utils.naive_datetime import utcnow_naive
from ....utils.source_predictions import top_predictors
from ...base import BaseHandler

ALLOWED_MODES = ("savers", "classifiers", "predictors")

default_prefs = {
    "maxNumUsers": 100,
    "sinceDaysAgo": 7,
    "candidatesOnly": True,
    "mode": "savers",
}


class TopContributorsHandler(BaseHandler):
    @classmethod
    def _resolved_prefs(cls, current_user, user_options):
        user_prefs = getattr(current_user, "preferences", None) or {}
        # Read new `topContributors` preferences, falling back to legacy `topSavers`.
        legacy_prefs = user_prefs.get("topSavers") or {}
        new_prefs = user_prefs.get("topContributors") or {}
        merged = {**default_prefs, **legacy_prefs, **new_prefs, **user_options}
        if "maxNumUsers" not in user_options and "maxNumSavers" in user_options:
            merged["maxNumUsers"] = user_options["maxNumSavers"]
        elif (
            "maxNumUsers" not in new_prefs
            and "maxNumSavers" in legacy_prefs
            and "maxNumUsers" not in user_options
        ):
            merged["maxNumUsers"] = legacy_prefs["maxNumSavers"]
        return merged

    @classmethod
    async def get_top_source_savers(
        cls, current_user, session, user_options, team_group_ids=None
    ):
        prefs = cls._resolved_prefs(current_user, user_options)

        max_num_users = int(prefs["maxNumUsers"])
        since_days_ago = float(prefs["sinceDaysAgo"])
        cutoff_day = utcnow_naive() - datetime.timedelta(days=since_days_ago)
        stmt = Source.select(
            session.user_or_token,
            columns=[
                func.count(sa.distinct(Source.obj_id)).label("saves"),
                Source.saved_by_id,
            ],
        ).where(
            Source.saved_at >= cutoff_day,
            # the broker ingestion user, which auto-saves in its own name
            Source.saved_by_id != 1,
            Source.saved_by_id.not_in(sa.select(User.id).where(User.is_bot)),
            # Sharing with a group one is not in signs a row that the group may
            # never save; only rows that are active or were unsaved were saves.
            sa.or_(Source.active.is_(True), Source.unsaved_by_id.isnot(None)),
        )

        if prefs["candidatesOnly"]:
            stmt = stmt.where(
                sa.exists(
                    sa.select(Candidate.obj_id).where(Candidate.obj_id == Source.obj_id)
                )
            )

        if team_group_ids is not None:
            stmt = stmt.where(Source.group_id.in_(team_group_ids))

        stmt = (
            stmt.group_by(Source.saved_by_id)
            .order_by(desc("saves"))
            .limit(max_num_users)
        )

        result = await session.execute(stmt)
        return result.all()

    @classmethod
    async def get_top_classifiers(
        cls, current_user, session, user_options, team_group_ids=None
    ):
        prefs = cls._resolved_prefs(current_user, user_options)

        max_num_users = int(prefs["maxNumUsers"])
        since_days_ago = float(prefs["sinceDaysAgo"])
        cutoff_day = utcnow_naive() - datetime.timedelta(days=since_days_ago)
        stmt = Classification.select(
            session.user_or_token,
            columns=[
                func.count(sa.distinct(Classification.obj_id)).label("classifications"),
                Classification.author_id,
            ],
        ).where(
            Classification.created_at >= cutoff_day,
            Classification.ml.is_(False),
            sa.or_(
                Classification.probability.is_(None),
                Classification.probability > 0,
            ),
            Classification.author_id != 1,
            Classification.author_id.not_in(sa.select(User.id).where(User.is_bot)),
        )

        if team_group_ids is not None:
            stmt = stmt.where(
                Classification.obj_id.in_(
                    sa.select(Source.obj_id).where(
                        Source.group_id.in_(team_group_ids),
                        Source.active.is_(True),
                    )
                )
            )

        stmt = (
            stmt.group_by(Classification.author_id)
            .order_by(desc("classifications"))
            .limit(max_num_users)
        )

        result = await session.execute(stmt)
        return result.all()

    @auth_or_token
    async def get(self):
        """
        ---
        description: Retrieve top source savers/scanners or human classifiers
        tags:
          - sources
        parameters:
          - in: query
            name: maxNumUsers
            required: false
            schema:
              type: integer
          - in: query
            name: maxNumSavers
            required: false
            schema:
              type: integer
          - in: query
            name: sinceDaysAgo
            required: false
            schema:
              type: integer
          - in: query
            name: candidatesOnly
            required: false
            schema:
              type: boolean
          - in: query
            name: mode
            required: false
            schema:
              type: string
              enum: [savers, classifiers, predictors]
        responses:
          200:
            content:
              application/json:
                schema: ArrayOfUsers
          400:
            content:
              application/json:
                schema: Error
        """
        max_num_users = self.get_query_argument("maxNumUsers", None)
        max_num_savers = self.get_query_argument("maxNumSavers", None)
        since_days_ago = self.get_query_argument("sinceDaysAgo", None)
        candidates_only = self.get_query_argument("candidatesOnly", None)
        mode_arg = self.get_query_argument("mode", None)

        user_options = {}
        if max_num_users is not None:
            user_options["maxNumUsers"] = max_num_users
        elif max_num_savers is not None:
            user_options["maxNumSavers"] = max_num_savers
        if since_days_ago is not None:
            user_options["sinceDaysAgo"] = since_days_ago
        if candidates_only is not None:
            user_options["candidatesOnly"] = candidates_only
        if mode_arg is not None:
            if mode_arg not in ALLOWED_MODES:
                return self.error(f"mode must be one of {', '.join(ALLOWED_MODES)}.")
            user_options["mode"] = mode_arg

        resolved = TopContributorsHandler._resolved_prefs(
            self.current_user, user_options
        )
        mode = resolved.get("mode", "savers")
        if mode not in ALLOWED_MODES:
            mode = "savers"

        async with self.AsyncSession() as session:
            try:
                accessible = set(
                    await accessible_group_ids_async(session.user_or_token, session)
                )
                team_group_ids = await team_scoped_group_ids(
                    session,
                    self.current_user,
                    self.get_query_argument("teamID", None),
                    accessible,
                )
                if mode == "predictors":
                    predictor_rows = await top_predictors(
                        session,
                        session.user_or_token,
                        since_days_ago=float(resolved["sinceDaysAgo"]),
                        limit=int(resolved["maxNumUsers"]),
                        team_group_ids=team_group_ids,
                    )
                    users_result = await session.scalars(
                        User.select(session.user_or_token).where(
                            User.id.in_([uid for _, _, uid in predictor_rows])
                        )
                    )
                    users_by_id = {user.id: user for user in users_result.all()}
                    leaders = []
                    for rank, (wins, total_resolved, user_id) in enumerate(
                        predictor_rows
                    ):
                        s = users_by_id.get(user_id)
                        if s is None:
                            continue
                        leaders.append(
                            {
                                "rank": rank + 1,
                                "author": {
                                    **s.to_dict(),
                                    "gravatar_url": s.gravatar_url,
                                },
                                "count": wins,
                                "wins": wins,
                                "resolved": total_resolved,
                                "hit_rate": round(wins / total_resolved, 2)
                                if total_resolved
                                else 0.0,
                            }
                        )
                    return self.success(data=leaders)

                if mode == "classifiers":
                    query_results = await TopContributorsHandler.get_top_classifiers(
                        self.current_user,
                        session,
                        user_options,
                        team_group_ids=team_group_ids,
                    )
                else:
                    query_results = await TopContributorsHandler.get_top_source_savers(
                        self.current_user,
                        session,
                        user_options,
                        team_group_ids=team_group_ids,
                    )
                # One query for every contributor, rather than one each: this list
                # is up to maxNumUsers long, and each user pulls its roles, ACLs
                # and groups behind it.
                users_result = await session.scalars(
                    User.select(session.user_or_token).where(
                        User.id.in_([user_id for _, user_id in query_results])
                    )
                )
                users_by_id = {user.id: user for user in users_result.all()}

                leaders = []
                for rank, (count, user_id) in enumerate(query_results):
                    s = users_by_id.get(user_id)
                    # A user the requester cannot read is left out rather than
                    # failing the whole list.
                    if s is None:
                        continue
                    entry = {
                        "rank": rank + 1,
                        "author": {**s.to_dict(), "gravatar_url": s.gravatar_url},
                        "count": count,
                    }
                    if mode == "classifiers":
                        entry["classifications"] = count
                    else:
                        entry["saves"] = count
                    leaders.append(entry)

                return self.success(data=leaders)
            except Exception as e:
                return self.error(f"Failed to fetch top contributors: {e}")
