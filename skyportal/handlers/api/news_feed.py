from collections import defaultdict
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from skyportal_py_models.news_feed import (
    DEFAULT_NEWSFEED_ITEMS,
    MAX_NEWSFEED_ITEMS,
    NewsFeedGetQuery,
)
from sqlalchemy import desc, or_
from sqlalchemy.orm import load_only, selectinload

from baselayer.app.access import auth_or_token

from ...models import (
    Classification,
    Comment,
    Photometry,
    Source,
    Spectrum,
    User,
    basic_user_display_info,
)
from ...utils.data_access import team_scoped_group_ids
from ..base import BaseHandler

# The feed is recent activity, so it is read newest-first within a window the
# created_at index can answer directly; ordering everything a user can see
# costs about a second on a large instance. Widened only when a window comes
# up short, so a quiet group still fills its feed.
FEED_WINDOWS_DAYS = (30, 365, None)

# The account TNS retrieval and broker auto-saves run as.
SYSTEM_USER_ID = 1

AUTOMATIC_USER_IDS = sa.select(User.id).where(
    or_(User.id == SYSTEM_USER_ID, User.is_bot.is_(True))
)


class NewsFeedHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: NewsFeedGetQuery = None):
        """
        ---
        description: Retrieve summary of recent activity
        tags:
          - news_feed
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
                        type: array
                        items:
                          type: object
                          properties:
                            type:
                              type: string
                            time:
                              type: string
                            message:
                              type: string
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(NewsFeedGetQuery)

        preferences = getattr(self.current_user, "preferences", None) or {}
        n_items_query = query.numItems
        n_items_feed = preferences.get("newsFeed", {}).get("numItems", None)
        if n_items_feed is not None:
            try:
                n_items_feed = int(n_items_feed)
            except (TypeError, ValueError) as e:
                return self.error(f"Invalid newsFeed preference numItems: {e}")

        n_items_list = [n_items_query, n_items_feed]
        if all(v is None for v in n_items_list):
            n_items = DEFAULT_NEWSFEED_ITEMS
        else:
            n_items = max(x for x in n_items_list if x is not None)
        if not 0 <= n_items <= MAX_NEWSFEED_ITEMS:
            return self.error(f"numItems should be between 0 and {MAX_NEWSFEED_ITEMS}.")

        # Eager-load options per model. Every relationship traversed
        # after the query (e.g. `c.author`, `s.instrument`) needs
        # to be loaded explicitly under async; otherwise SQLAlchemy raises
        # MissingGreenlet when the iteration touches the attribute.
        loader_options = {
            Source: [selectinload(Source.saved_by), selectinload(Source.group)],
            Comment: [selectinload(Comment.author)],
            Classification: [selectinload(Classification.author)],
            Spectrum: [
                # Only the metadata is needed for the feed; skip the heavy
                # wavelengths/fluxes/errors arrays and original_file_string.
                load_only(
                    Spectrum.obj_id,
                    Spectrum.created_at,
                    Spectrum.owner_id,
                    Spectrum.instrument_id,
                ),
                selectinload(Spectrum.owner),
                selectinload(Spectrum.instrument),
            ],
            Photometry: [
                selectinload(Photometry.owner),
                selectinload(Photometry.instrument),
            ],
        }

        async with self.AsyncSession() as session:
            user_accessible_group_ids = [
                g.id for g in self.associated_user_object.accessible_groups
            ]

            # Optionally scope the feed to a single team (view filter, never a
            # permission — intersected with the user's accessible groups).
            try:
                scoped_group_ids = await team_scoped_group_ids(
                    session,
                    self.current_user,
                    query.teamID,
                    user_accessible_group_ids,
                )
            except ValueError as e:
                return self.error(str(e))

            def build_newest_stmt(
                model,
                window_days,
                include_bot_comments,
                include_ml_classifications,
                include_automatic,
            ):
                stmt = model.select(self.associated_user_object).options(
                    *loader_options.get(model, [])
                )
                if model == Source and not include_automatic:
                    stmt = stmt.where(Source.saved_by_id.not_in(AUTOMATIC_USER_IDS))
                elif model == Spectrum and not include_automatic:
                    stmt = stmt.where(Spectrum.owner_id.not_in(AUTOMATIC_USER_IDS))
                elif model == Photometry:
                    stmt = stmt.where(
                        or_(
                            Photometry.followup_request_id.isnot(None),
                            Photometry.assignment_id.isnot(None),
                        )
                    )
                    if not include_automatic:
                        stmt = stmt.where(
                            Photometry.owner_id.not_in(AUTOMATIC_USER_IDS)
                        )
                elif model == Comment:
                    stmt = stmt.where(Comment.channel.is_(None))
                    if not include_bot_comments:
                        stmt = stmt.where(Comment.bot.is_(False))
                    if not self.associated_user_object.is_admin:
                        stmt = stmt.where(
                            Comment.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(user_accessible_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )
                elif model == Classification:
                    if not include_ml_classifications:
                        stmt = stmt.where(Classification.ml.is_(False))
                    if not self.associated_user_object.is_admin:
                        stmt = stmt.where(
                            Classification.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(user_accessible_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )
                if scoped_group_ids is not None:
                    stmt = stmt.where(
                        model.obj_id.in_(
                            sa.select(Source.obj_id).where(
                                Source.group_id.in_(scoped_group_ids),
                                Source.active.is_(True),
                            )
                        )
                    )
                if window_days is not None:
                    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(
                        days=window_days
                    )
                    stmt = stmt.where(model.created_at > since)
                return (
                    stmt.order_by(desc(model.created_at))
                    .distinct(model.obj_id, model.created_at)
                    .limit(n_items)
                )

            classifications_by_obj = defaultdict(list)
            classified_obj_ids = set()

            async def load_classifications(items):
                obj_ids = {item.obj_id for item in items} - classified_obj_ids
                if not obj_ids:
                    return
                classified_obj_ids.update(obj_ids)
                result = await session.scalars(
                    Classification.select(self.associated_user_object).where(
                        Classification.obj_id.in_(obj_ids)
                    )
                )
                for c in result.unique().all():
                    classifications_by_obj[c.obj_id].append(c)

            async def fetch_newest(
                model,
                include_bot_comments=False,
                include_ml_classifications=False,
                include_automatic=False,
            ):
                newest = []
                windows = list(FEED_WINDOWS_DAYS)
                while windows:
                    window_days = windows.pop(0)
                    stmt = build_newest_stmt(
                        model,
                        window_days,
                        include_bot_comments,
                        include_ml_classifications,
                        include_automatic,
                    )
                    fetch_result = await session.scalars(stmt)
                    newest = fetch_result.unique().all()
                    if len(newest) >= n_items:
                        break
                    if not newest:
                        # Nothing at all in this window, so widening by one
                        # step will not fill it either; only no bound can.
                        windows = windows[-1:]

                if model == Comment:
                    for comment in newest:
                        comment.author_info = comment.construct_author_info_dict()

                await load_classifications(newest)
                return newest

            def latest_classification(obj_id):
                classification = None
                try:
                    if len(classifications_by_obj[obj_id]) > 0:
                        # Display the most recent non-zero probability class,
                        # and that isn't a ml classifier
                        sortedClasses = sorted(
                            (
                                c
                                for c in classifications_by_obj[obj_id]
                                if c.probability > 0 and c.ml is False
                            ),
                            key=lambda x: x.modified,
                            reverse=True,
                        )
                        if len(sortedClasses) > 0:
                            classification = sortedClasses[0].classification
                except Exception:
                    pass
                return classification

            def saver_name(user):
                full_name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                return full_name or user.username

            news_feed_items = []
            if (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("sources", True)
            ):
                include_automatic_saves = (
                    preferences.get("newsFeed", {})
                    .get("categories", {})
                    .get("includeAutomaticSaves", False)
                )
                sources = await fetch_newest(
                    Source, include_automatic=include_automatic_saves
                )
                for s in sources:
                    saver = s.saved_by
                    news_feed_items.append(
                        {
                            "type": "source",
                            "time": s.created_at,
                            "message": (
                                f"{saver_name(saver)} saved to {s.group.name}"
                                if saver
                                else f"Saved to {s.group.name}"
                            ),
                            "source_id": s.obj_id,
                            "group": {"id": s.group.id, "name": s.group.name},
                            "author_info": basic_user_display_info(saver)
                            if saver
                            else None,
                            "classification": latest_classification(s.obj_id),
                        }
                    )
            if (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("comments", True)
            ):
                include_bot_comments = (
                    preferences.get("newsFeed", {})
                    .get("categories", {})
                    .get("includeCommentsFromBots", False)
                )
                comments = await fetch_newest(Comment, include_bot_comments)
                # Add latest comments
                news_feed_items.extend(
                    [
                        {
                            "type": "comment",
                            "time": c.created_at,
                            "message": c.text,
                            "source_id": c.obj_id,
                            "author": c.author.username,
                            "author_info": c.author_info,
                            "classification": latest_classification(c.obj_id),
                        }
                        for c in comments
                    ]
                )
            if (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("classifications", True)
            ):
                classifications = await fetch_newest(Classification)
                # Add latest classifications
                news_feed_items.extend(
                    [
                        {
                            "type": "classification",
                            "time": c.created_at,
                            "message": f"New classification for {c.obj_id} added by {c.author.username}: {c.classification}",
                            "source_id": c.obj_id,
                            "classified_as": c.classification,
                            "author_info": basic_user_display_info(c.author),
                            "classification": latest_classification(c.obj_id),
                        }
                        for c in classifications
                    ]
                )
            include_automatic_uploads = (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("includeAutomaticUploads", False)
            )
            if (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("spectra", True)
            ):
                spectra = await fetch_newest(
                    Spectrum, include_automatic=include_automatic_uploads
                )
                # Add latest spectra
                news_feed_items.extend(
                    [
                        {
                            "type": "spectrum",
                            "time": s.created_at,
                            "message": f"{s.owner.first_name} {s.owner.last_name} uploaded a new spectrum taken with {s.instrument.name} for {s.obj_id}",
                            "source_id": s.obj_id,
                            "instrument": {
                                "id": s.instrument.id,
                                "name": s.instrument.name,
                            },
                            "author_info": basic_user_display_info(s.owner),
                            "classification": latest_classification(s.obj_id),
                        }
                        for s in spectra
                    ]
                )
            if (
                preferences.get("newsFeed", {})
                .get("categories", {})
                .get("photometry", True)
            ):
                photometry = await fetch_newest(
                    Photometry, include_automatic=include_automatic_uploads
                )
                # Add latest follow-up photometry
                news_feed_items.extend(
                    [
                        {
                            "type": "photometry",
                            "time": p.created_at,
                            "message": f"{p.owner.first_name} {p.owner.last_name} uploaded new follow-up photometry taken with {p.instrument.name} for {p.obj_id}",
                            "source_id": p.obj_id,
                            "instrument": {
                                "id": p.instrument.id,
                                "name": p.instrument.name,
                            },
                            "author_info": basic_user_display_info(p.owner),
                            "classification": latest_classification(p.obj_id),
                        }
                        for p in photometry
                    ]
                )

            news_feed_items.sort(key=lambda x: x["time"], reverse=True)
            news_feed_items = news_feed_items[:n_items]
            return self.success(data=news_feed_items)
