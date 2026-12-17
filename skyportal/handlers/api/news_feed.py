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
    Annotation,
    Classification,
    Comment,
    FollowupRequest,
    Photometry,
    Source,
    Spectrum,
    User,
    basic_user_display_info,
)
from ...utils.data_access import team_scoped_group_ids
from ...utils.parse import get_list_typed
from ..base import BaseHandler
from .user import (
    ACTIVITY,
    ACTIVITY_PAGE,
    ACTIVITY_PAGE_MAX,
    activity_objs,
)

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

# Each automatic option and the main categories whose automatic items it shows.
AUTOMATIC_OPTIONS = {
    "includeAutomaticSaves": ("sources",),
    "includeCommentsFromBots": ("comments",),
    "includeAutomaticUploads": ("spectra", "photometry"),
}


def feed_selection(categories):
    """Map newsFeed category preferences to the items shown for each category.

    Values are "all", "human" or "automatic"; categories left out are not shown.
    An automatic option adds its items to the ticked categories it goes with, and
    shows them on their own when none of those is ticked.
    """
    selection = {}
    for option, kinds in AUTOMATIC_OPTIONS.items():
        include_automatic = categories.get(option, False)
        ticked = [kind for kind in kinds if categories.get(kind, True)]
        for kind in ticked:
            selection[kind] = "all" if include_automatic else "human"
        if include_automatic and not ticked:
            for kind in kinds:
                selection[kind] = "automatic"
    if categories.get("classifications", True):
        selection["classifications"] = "all"
    return selection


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

            def by_author(column, authors):
                if authors == "human":
                    return column.not_in(AUTOMATIC_USER_IDS)
                if authors == "automatic":
                    return column.in_(AUTOMATIC_USER_IDS)
                return sa.true()

            def build_newest_stmt(
                model,
                window_days,
                authors,
                include_ml_classifications,
            ):
                stmt = model.select(self.associated_user_object).options(
                    *loader_options.get(model, [])
                )
                if model == Source:
                    stmt = stmt.where(by_author(Source.saved_by_id, authors))
                elif model == Spectrum:
                    stmt = stmt.where(by_author(Spectrum.owner_id, authors))
                elif model == Photometry:
                    stmt = stmt.where(
                        or_(
                            Photometry.followup_request_id.isnot(None),
                            Photometry.assignment_id.isnot(None),
                        ),
                        by_author(Photometry.owner_id, authors),
                    )
                elif model == Comment:
                    stmt = stmt.where(Comment.channel.is_(None))
                    if authors != "all":
                        stmt = stmt.where(Comment.bot.is_(authors == "automatic"))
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
                authors="all",
                include_ml_classifications=False,
            ):
                newest = []
                windows = list(FEED_WINDOWS_DAYS)
                while windows:
                    window_days = windows.pop(0)
                    stmt = build_newest_stmt(
                        model,
                        window_days,
                        authors,
                        include_ml_classifications,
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

            selection = feed_selection(
                preferences.get("newsFeed", {}).get("categories", {})
            )
            news_feed_items = []
            if "sources" in selection:
                sources = await fetch_newest(Source, selection["sources"])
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
            if "comments" in selection:
                comments = await fetch_newest(Comment, selection["comments"])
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
            if "classifications" in selection:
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
            if "spectra" in selection:
                spectra = await fetch_newest(Spectrum, selection["spectra"])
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
            if "photometry" in selection:
                photometry = await fetch_newest(Photometry, selection["photometry"])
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


ACTIVITY_AUTHORS = {
    Source: "saved_by",
    Comment: "author",
    Classification: "author",
    Annotation: "author",
    Spectrum: "owner",
    FollowupRequest: "requester",
}

ACTIVITY_FEED_LOADERS = {
    Source: [selectinload(Source.saved_by), selectinload(Source.group)],
    Comment: [selectinload(Comment.author)],
    Classification: [selectinload(Classification.author)],
    Annotation: [
        load_only(
            Annotation.obj_id,
            Annotation.created_at,
            Annotation.author_id,
            Annotation.origin,
        ),
        selectinload(Annotation.author),
    ],
    Spectrum: [
        load_only(
            Spectrum.obj_id,
            Spectrum.created_at,
            Spectrum.owner_id,
        ),
        selectinload(Spectrum.owner),
    ],
    FollowupRequest: [
        load_only(
            FollowupRequest.obj_id,
            FollowupRequest.created_at,
            FollowupRequest.requester_id,
            FollowupRequest.status,
        ),
        selectinload(FollowupRequest.requester),
    ],
}


def _encode_cursor(created_at, kind, row_id):
    return f"{created_at.isoformat()}|{kind}|{row_id}"


def _decode_cursor(raw):
    parts = raw.split("|")
    if len(parts) != 3:
        raise ValueError("Invalid cursor format.")
    ts_str, kind, id_str = parts
    if kind not in ACTIVITY:
        raise ValueError("Invalid cursor kind.")
    created_at = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    if created_at.tzinfo is not None:
        created_at = created_at.astimezone(UTC).replace(tzinfo=None)
    return created_at, kind, int(id_str)


class NewsFeedActivityHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Get recent activity across all users
        description: >
            Cursor-paginated stream of sources saved, comments,
            classifications, annotations, spectra and follow-up requests across
            all users that the requester is allowed to see, newest first, with
            cutouts and detections for the sources on the page.
        tags:
          - news_feed
        parameters:
          - in: query
            name: limit
            schema:
              type: integer
            description: Items per page, capped at 100.
          - in: query
            name: cursor
            schema:
              type: string
            description: Opaque keyset cursor returned as next_cursor by the previous page.
          - in: query
            name: kind
            schema:
              type: string
            description: Only list this kind of activity.
          - in: query
            name: teamID
            schema:
              type: integer
            description: Scope to groups belonging to this team.
          - in: query
            name: groupIDs
            schema:
              type: string
            description: Comma-separated group IDs to filter by.
          - in: query
            name: includeBots
            schema:
              type: boolean
            description: Include bot, ML, and automated activity (default false).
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
        try:
            limit = min(
                max(int(self.get_query_argument("limit", ACTIVITY_PAGE)), 1),
                ACTIVITY_PAGE_MAX,
            )
        except ValueError:
            return self.error("limit must be a number.")

        cursor_arg = self.get_query_argument("cursor", None)
        cursor = None
        if cursor_arg not in (None, ""):
            try:
                cursor = _decode_cursor(cursor_arg)
            except ValueError as e:
                return self.error(f"Invalid cursor: {e}")

        kind = self.get_query_argument("kind", None)
        if kind is not None and kind not in ACTIVITY:
            return self.error(f"kind must be one of {', '.join(ACTIVITY)}.")

        team_id_arg = self.get_query_argument("teamID", None)
        team_id = None
        if team_id_arg not in (None, ""):
            try:
                team_id = int(team_id_arg)
            except ValueError:
                return self.error("teamID must be an integer.")

        group_ids_arg = self.get_query_argument("groupIDs", None)
        requested_group_ids = None
        if group_ids_arg not in (None, ""):
            try:
                requested_group_ids = get_list_typed(
                    group_ids_arg,
                    int,
                    "groupIDs must be a comma-separated list of integers.",
                )
            except ValueError as e:
                return self.error(str(e))

        include_bots = self.get_query_argument("includeBots", "false").lower() in (
            "true",
            "1",
        )

        async with self.AsyncSession() as session:
            viewer = session.user_or_token
            user_accessible_group_ids = [
                g.id for g in self.associated_user_object.accessible_groups
            ]
            try:
                scoped_group_ids = await team_scoped_group_ids(
                    session,
                    self.current_user,
                    team_id,
                    user_accessible_group_ids,
                )
            except ValueError as e:
                return self.error(str(e))

            if requested_group_ids is not None:
                allowed = (
                    set(scoped_group_ids)
                    if scoped_group_ids is not None
                    else set(user_accessible_group_ids)
                )
                scoped_group_ids = [
                    gid for gid in requested_group_ids if gid in allowed
                ]

            if scoped_group_ids is not None and not scoped_group_ids:
                return self.success(
                    data={
                        "items": [],
                        "has_more": False,
                        "next_cursor": None,
                        "objs": {},
                        "filter_colors": {},
                    }
                )

            kinds = list(ACTIVITY) if kind is None else [kind]
            fetch_limit = limit + 1
            anchor = (
                cursor[0]
                if cursor is not None
                else datetime.now(UTC).replace(tzinfo=None)
            )

            def build_stmt(name, model, column, window_days):
                stmt = model.select(viewer).options(*ACTIVITY_FEED_LOADERS[model])
                if model is Source:
                    stmt = stmt.where(
                        sa.or_(
                            Source.active.is_(True),
                            Source.unsaved_by_id.isnot(None),
                        )
                    )
                elif model is Comment:
                    stmt = stmt.where(Comment.channel.is_(None))
                    if not self.associated_user_object.is_admin:
                        stmt = stmt.where(
                            Comment.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(user_accessible_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )
                elif model is Classification:
                    if not self.associated_user_object.is_admin:
                        stmt = stmt.where(
                            Classification.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(user_accessible_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )

                if not include_bots:
                    col = getattr(model, column)
                    if model is Comment:
                        stmt = stmt.where(
                            Comment.bot.is_(False),
                            Comment.author_id.not_in(AUTOMATIC_USER_IDS),
                        )
                    elif model is Classification:
                        stmt = stmt.where(
                            Classification.ml.is_(False),
                            Classification.author_id.not_in(AUTOMATIC_USER_IDS),
                        )
                    else:
                        stmt = stmt.where(
                            col.isnot(None),
                            col.not_in(AUTOMATIC_USER_IDS),
                        )

                if scoped_group_ids is not None:
                    if model is Source:
                        stmt = stmt.where(Source.group_id.in_(scoped_group_ids))
                    else:
                        stmt = stmt.where(
                            model.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(scoped_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )

                # Keyset bound matching the (created_at, kind, id) DESC order so
                # simultaneous bulk writes are never skipped or repeated.
                if cursor is not None:
                    cursor_time, cursor_kind, cursor_id = cursor
                    if name > cursor_kind:
                        stmt = stmt.where(model.created_at < cursor_time)
                    elif name == cursor_kind:
                        stmt = stmt.where(
                            model.created_at <= cursor_time,
                            sa.or_(
                                model.created_at < cursor_time,
                                model.id < cursor_id,
                            ),
                        )
                    else:
                        stmt = stmt.where(model.created_at <= cursor_time)

                if window_days is not None:
                    since = anchor - timedelta(days=window_days)
                    stmt = stmt.where(model.created_at > since)

                return (
                    stmt.order_by(desc(model.created_at), desc(model.id))
                    .distinct(model.created_at, model.id)
                    .limit(fetch_limit)
                )

            ranked_items = []
            for name in kinds:
                model, column, detail = ACTIVITY[name]
                rows = []
                windows = list(FEED_WINDOWS_DAYS)
                while windows:
                    window_days = windows.pop(0)
                    result = await session.scalars(
                        build_stmt(name, model, column, window_days)
                    )
                    rows = result.unique().all()
                    if len(rows) >= fetch_limit:
                        break
                    if not rows:
                        windows = windows[-1:]

                author_attr = ACTIVITY_AUTHORS[model]
                for row in rows:
                    author = getattr(row, author_attr, None)
                    item = {
                        "kind": name,
                        "created_at": row.created_at,
                        "obj_id": getattr(row, "obj_id", None),
                        "detail": detail(row),
                        "author": basic_user_display_info(author)
                        if author is not None
                        else None,
                    }
                    if model is Source:
                        item["groups"] = [{"id": row.group.id, "name": row.group.name}]
                    ranked_items.append(((row.created_at, name, row.id), item))

            ranked_items.sort(key=lambda pair: pair[0], reverse=True)
            has_more = len(ranked_items) > limit
            page = ranked_items[:limit]
            page_items = [item for _, item in page]
            next_cursor = _encode_cursor(*page[-1][0]) if has_more and page else None
            objs, filter_colors = await activity_objs(
                session,
                viewer,
                {item["obj_id"] for item in page_items if item["obj_id"]},
            )
            return self.success(
                data={
                    "items": page_items,
                    "has_more": has_more,
                    "next_cursor": next_cursor,
                    "objs": objs,
                    "filter_colors": filter_colors,
                }
            )
