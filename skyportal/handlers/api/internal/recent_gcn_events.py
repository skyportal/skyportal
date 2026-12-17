import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token

from ....models import GcnEvent, GcnEventExtraction, Localization
from ...base import BaseHandler
from ..gcn import apply_gcn_event_filters

default_prefs = {"maxNumGcnEvents": 10}


def parse_recent_gcn_tag_filters(prefs):
    """Extract and validate ``gcnTagKeep`` and ``gcnTagRemove`` preferences."""
    parsed = []
    for key in ("gcnTagKeep", "gcnTagRemove"):
        raw = prefs.get(key)
        if raw is None or raw == "":
            parsed.append([])
        elif isinstance(raw, str):
            parsed.append([t.strip() for t in raw.split(",") if t.strip()])
        elif isinstance(raw, list):
            if not all(isinstance(t, str) for t in raw):
                raise ValueError(
                    f"Invalid recentGcnEvents preference {key}: must be a list of strings"
                )
            parsed.append([t.strip() for t in raw if t.strip()])
        else:
            raise ValueError(
                f"Invalid recentGcnEvents preference {key}: must be a list of strings"
            )
    return tuple(parsed)


def latest_extraction_per_event():
    """Newest circular date for each event, as a joinable subquery.

    Prefers when the circular was published over when the row was written, so a
    bulk backfill of the archive does not collapse every event onto the date of
    the backfill. Falls back to the row timestamp where the publication date is
    unknown.
    """
    reported_at = sa.func.coalesce(
        GcnEventExtraction.circular_created_at, GcnEventExtraction.created_at
    )
    return (
        sa.select(
            GcnEventExtraction.dateobs.label("dateobs"),
            sa.func.max(reported_at).label("last_extraction"),
        )
        .group_by(GcnEventExtraction.dateobs)
        .subquery()
    )


def order_by_recent_activity(query, activity):
    """Order events by the later of the event time and its newest circular.

    A burst from last week whose circular arrived this morning is current news,
    so ordering on `dateobs` alone would bury it.
    """
    return query.outerjoin(activity, GcnEvent.dateobs == activity.c.dateobs).order_by(
        sa.func.greatest(
            GcnEvent.dateobs,
            sa.func.coalesce(activity.c.last_extraction, GcnEvent.dateobs),
        ).desc()
    )


class RecentGcnEventsHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        description: Retrieve recent GCN events
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: GcnEventHandlerGet
          400:
            content:
              application/json:
                schema: Error
        """
        user_prefs = getattr(self.current_user, "preferences", None) or {}
        recent_events_prefs = user_prefs.get("recentGcnEvents", {})
        recent_events_prefs = {**default_prefs, **recent_events_prefs}

        try:
            max_num_events = (
                int(recent_events_prefs["maxNumEvents"])
                if "maxNumEvents" in recent_events_prefs
                else 5
            )
            if max_num_events < 0:
                raise ValueError("must not be negative")
        except (TypeError, ValueError) as e:
            return self.error(f"Invalid recentGcnEvents preference maxNumEvents: {e}")

        try:
            gcn_tag_keep, gcn_tag_remove = parse_recent_gcn_tag_filters(
                recent_events_prefs
            )
        except ValueError as e:
            return self.error(str(e))

        async with self.AsyncSession() as session:
            # event.localizations.tags is traversed below, so chain
            # selectinload to that depth. joinedload would also work but
            # selectinload composes more cleanly with `.unique().all()`.
            activity = latest_extraction_per_event()
            stmt = apply_gcn_event_filters(
                GcnEvent.select(
                    session.user_or_token,
                    options=[
                        selectinload(GcnEvent.localizations).selectinload(
                            Localization.tags
                        ),
                        selectinload(GcnEvent.gcn_triggers),
                        # event.tags reads the _tags relationship below; eager-load
                        # it so the property doesn't lazy-load (MissingGreenlet) here.
                        selectinload(GcnEvent._tags),
                    ],
                ),
                session.user_or_token,
                gcn_tag_keep=gcn_tag_keep or None,
                gcn_tag_remove=gcn_tag_remove or None,
            )
            result = await session.scalars(
                order_by_recent_activity(stmt, activity).limit(max_num_events)
            )
            q = result.unique().all()
            events = []
            for event in q:
                event_info = {**event.to_dict(), "tags": list(set(event.tags))}
                event_info["localizations"] = sorted(
                    (
                        {
                            **loc.to_dict(),
                            "tags": [tag.to_dict() for tag in loc.tags],
                        }
                        for loc in event.localizations
                    ),
                    key=lambda x: x["created_at"],
                    reverse=True,
                )
                events.append(event_info)

            return self.success(data=events)
