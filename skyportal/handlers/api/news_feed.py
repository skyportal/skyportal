import math
import re
from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from skyportal_py_models.news_feed import (
    DEFAULT_NEWSFEED_ITEMS,
    MAX_NEWSFEED_ITEMS,
    NewsFeedGetQuery,
)
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import load_only, selectinload

from baselayer.app.access import auth_or_token

from ...models import (
    HIGHLIGHT_WINDOW_DAYS,
    Allocation,
    Annotation,
    AstroNoteHighlight,
    Classification,
    Comment,
    FollowupRequest,
    GcnCircular,
    GcnEvent,
    GcnEventExtraction,
    GcnEventHighlight,
    Group,
    GroupUser,
    Instrument,
    Listing,
    Obj,
    ObjTag,
    Photometry,
    Source,
    SourceHighlight,
    SourceInterest,
    SourceReaction,
    SourceView,
    Spectrum,
    Thumbnail,
    TNSAstroNote,
    Topic,
    TopicSource,
    TopicSubscription,
    User,
    basic_user_display_info,
)
from ...utils.astronotes import astronote_payload, match_astronote_objs
from ...utils.calculations import downsample_spectrum
from ...utils.data_access import team_scoped_group_ids
from ...utils.embedding_store import centroid_similarity
from ...utils.parse import get_list_typed
from ...utils.similarity import detect_ml_disagreements
from ...utils.source_predictions import (
    prediction_summary_for_objs,
    user_prediction_payoffs,
)
from ..base import BaseHandler
from .internal.recent_gcn_extractions import _summarize as summarize_gcn_extraction
from .internal.source_views import t_index
from .source_highlight import (
    early_spotter_highlights,
    highlight_summary_for_astronotes,
    highlight_summary_for_gcns,
    highlight_summary_for_objs,
    reaction_summary_for_objs,
    top_highlighted_this_week,
    user_highlight_budget,
)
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
    if categories.get("gcnEvents", True):
        selection["gcnEvents"] = "all"
    if categories.get("gcnExtractions", True):
        selection["gcnExtractions"] = "all"
    if categories.get("tnsAstroNotes", True):
        selection["tnsAstroNotes"] = "all"
    return selection


HIGH_PRIORITY_GCN_TAGS = {
    "gw",
    "lvc",
    "bns",
    "nsbh",
    "bbh",
    "kilonova",
    "neutrino",
    "icecube",
    "xrf",
    "xrfcandidate",
    "tde",
}


def _trim_summary(text, max_len=240):
    if not text:
        return None
    clean = " ".join(text.split())
    return clean[: max_len - 3] + "..." if len(clean) > max_len else clean


def _gcn_event_label(event):
    if event is None:
        return "GCN event"
    aliases = list(event.aliases or [])
    if aliases:
        return aliases[0]
    return event.dateobs.strftime("%y%m%d %H:%M UTC")


def _format_extraction_summary(summary):
    parts = []
    n_phot = summary.get("n_photometry") or 0
    n_det = summary.get("n_detections") or 0
    if n_phot > 0:
        n_lim = n_phot - n_det
        counts = []
        if n_det > 0:
            counts.append(f"{n_det} det")
        if n_lim > 0:
            counts.append(f"{n_lim} lim")
        if counts:
            parts.append(", ".join(counts))
        bandpasses = summary.get("bandpasses") or []
        if bandpasses:
            shown = (
                f"{', '.join(bandpasses[:3])} +{len(bandpasses) - 3}"
                if len(bandpasses) > 3
                else ", ".join(bandpasses)
            )
            parts.append(shown)
    if summary.get("classification"):
        parts.append(summary["classification"])
    if summary.get("redshift") is not None:
        parts.append(f"z = {summary['redshift']}")
    if not parts and summary.get("subject"):
        return summary["subject"]
    if not parts and summary.get("ra") is not None and summary.get("dec") is not None:
        parts.append(f"position {summary['ra']:.3f}, {summary['dec']:.3f}")
    if not parts and (summary.get("n_references") or 0) > 0:
        n_ref = summary["n_references"]
        parts.append(f"follows up {n_ref} circular{'s' if n_ref > 1 else ''}")
    return " · ".join(parts) if parts else "Circex note"


def _gcn_event_payload(event):
    extractions = sorted(
        event.extractions or (),
        key=lambda e: e.circular_created_at or e.created_at,
        reverse=True,
    )[:3]
    return {
        "dateobs": event.dateobs,
        "aliases": list(event.aliases or []),
        "tags": list(dict.fromkeys(event.tags)),
        "summary": _trim_summary(event.summary),
        "extractions": [
            {
                "id": ext.id,
                "origin": ext.origin,
                "circular_id": ext.circular_id,
                "created_at": ext.circular_created_at or ext.created_at,
                "detail": _format_extraction_summary(
                    summarize_gcn_extraction(ext.data or {})
                ),
            }
            for ext in extractions
        ],
    }


def _clean_submitter(submitter):
    if not submitter:
        return None
    # Strip trailing "<email@host>" so submitter lines read like AstroNote authors.
    cleaned = re.sub(r"\s*<[^>]+>", "", str(submitter))
    cleaned = " ".join(cleaned.split()).strip(" ,;")
    return cleaned or None


def _trim_circular_body(body, limit=4000):
    if not body:
        return None
    # Drop leading boilerplate email header lines if present in archived circulars.
    lines = []
    for line in str(body).splitlines():
        stripped = line.strip()
        if not lines and re.match(
            r"^(TITLE|NUMBER|SUBJECT|DATE|FROM)\s*:", stripped, re.IGNORECASE
        ):
            continue
        if stripped:
            lines.append(stripped)
    text = " ".join(lines)
    if not text:
        return None
    return text[: limit - 3] + "..." if len(text) > limit else text


async def _load_gcn_circulars(session, viewer, extractions):
    cids = {ext.circular_id for ext in extractions if getattr(ext, "circular_id", None)}
    if not cids:
        return {}
    rows = (
        (
            await session.scalars(
                GcnCircular.select(viewer).where(GcnCircular.circular_id.in_(cids))
            )
        )
        .unique()
        .all()
    )
    return {row.circular_id: row for row in rows}


def _gcn_extraction_payload(ext, circular=None):
    event = ext.gcnevent
    summary = summarize_gcn_extraction(ext.data or {})
    subject = (
        circular.subject.strip() if circular is not None and circular.subject else None
    ) or summary.get("subject")
    return {
        "dateobs": ext.dateobs,
        "aliases": list(event.aliases or []) if event else [],
        "tags": list(dict.fromkeys(event.tags)) if event else [],
        "summary": _trim_summary(event.summary) if event else None,
        "circular_id": ext.circular_id,
        "origin": ext.origin,
        "subject": subject,
        "submitter": _clean_submitter(circular.submitter) if circular else None,
        "body": _trim_circular_body(circular.body) if circular else None,
        "extraction": summary,
    }


_NEWSFEED_TYPE_TO_KIND = {
    "source": "sources_saved",
    "comment": "comments",
    "classification": "classifications",
    "spectrum": "spectra",
    "photometry": "followup_requests",
    "gcn_event": "gcn_events",
    "gcn_extraction": "gcn_extractions",
    "tns_astronote": "tns_astronotes",
}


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
            GcnEvent: [
                selectinload(GcnEvent.sent_by),
                selectinload(GcnEvent._tags),
                selectinload(GcnEvent.extractions),
            ],
            GcnEventExtraction: [
                selectinload(GcnEventExtraction.sent_by),
                selectinload(GcnEventExtraction.gcnevent).selectinload(GcnEvent._tags),
            ],
        }

        feed_mode = query.mode or "latest"
        fetch_n = (
            min(max(n_items * 3, 40), MAX_NEWSFEED_ITEMS)
            if feed_mode == "for_you"
            else n_items
        )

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
                    if model is GcnEvent:
                        stmt = stmt.where(
                            GcnEvent.groups.any(Group.id.in_(scoped_group_ids))
                        )
                    elif model is GcnEventExtraction:
                        stmt = stmt.where(
                            GcnEventExtraction.gcnevent.has(
                                GcnEvent.groups.any(Group.id.in_(scoped_group_ids))
                            )
                        )
                    elif model is TNSAstroNote:
                        pass
                    else:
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
                if model in (GcnEvent, GcnEventExtraction, TNSAstroNote):
                    return (
                        stmt.order_by(desc(model.created_at), desc(model.id))
                        .distinct(model.created_at, model.id)
                        .limit(fetch_n)
                    )
                return (
                    stmt.order_by(desc(model.created_at))
                    .distinct(model.obj_id, model.created_at)
                    .limit(fetch_n)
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
                if feed_mode == "for_you" and model in (
                    GcnEvent,
                    GcnEventExtraction,
                    TNSAstroNote,
                ):
                    windows = [FOR_YOU_MAX_AGE_DAYS]
                else:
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
                    if len(newest) >= fetch_n or (feed_mode == "for_you" and newest):
                        break
                    if not newest:
                        # Nothing at all in this window, so widening by one
                        # step will not fill it either; only no bound can.
                        windows = windows[-1:]

                if model == Comment:
                    for comment in newest:
                        comment.author_info = comment.construct_author_info_dict()

                if model not in (GcnEvent, GcnEventExtraction, TNSAstroNote):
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
            if "gcnEvents" in selection:
                gcn_events = await fetch_newest(GcnEvent)
                for ev in gcn_events:
                    payload = _gcn_event_payload(ev)
                    label = _gcn_event_label(ev)
                    news_feed_items.append(
                        {
                            "type": "gcn_event",
                            "time": ev.created_at,
                            "message": f"GCN event {label}",
                            "source_id": None,
                            "author_info": basic_user_display_info(ev.sent_by)
                            if ev.sent_by
                            else None,
                            "classification": None,
                            "gcn": payload,
                        }
                    )
            if "gcnExtractions" in selection:
                gcn_extractions = await fetch_newest(GcnEventExtraction)
                circulars_by_id = await _load_gcn_circulars(
                    session, self.associated_user_object, gcn_extractions
                )
                seen_cids = set()
                for ext in gcn_extractions:
                    if ext.circular_id and ext.circular_id in seen_cids:
                        continue
                    if ext.circular_id:
                        seen_cids.add(ext.circular_id)
                    payload = _gcn_extraction_payload(
                        ext, circulars_by_id.get(ext.circular_id)
                    )
                    summary_text = _format_extraction_summary(payload["extraction"])
                    news_feed_items.append(
                        {
                            "type": "gcn_extraction",
                            "time": ext.created_at,
                            "message": summary_text,
                            "source_id": None,
                            "author_info": basic_user_display_info(ext.sent_by)
                            if ext.sent_by
                            else None,
                            "classification": payload["extraction"].get(
                                "classification"
                            ),
                            "gcn": payload,
                        }
                    )
            if "tnsAstroNotes" in selection:
                astronotes = await fetch_newest(TNSAstroNote)
                matched_map = await match_astronote_objs(
                    session,
                    session.user_or_token,
                    astronotes,
                    scoped_group_ids,
                )
                for note in astronotes:
                    matched = matched_map.get(note.astronote_id, [])
                    if scoped_group_ids is not None and not matched:
                        continue
                    primary_obj_id = matched[0]["obj_id"] if matched else None
                    news_feed_items.append(
                        {
                            "type": "tns_astronote",
                            "time": note.released_at or note.created_at,
                            "message": note.title,
                            "source_id": primary_obj_id,
                            "author_info": None,
                            "classification": latest_classification(primary_obj_id)
                            if primary_obj_id
                            else None,
                            "astronote": astronote_payload(note, matched),
                        }
                    )

            hidden_objs = set(
                (preferences.get("newsFeedSignals") or {}).get("hidden_objs") or ()
            )
            if hidden_objs:
                news_feed_items = [
                    item
                    for item in news_feed_items
                    if not item.get("source_id") or item["source_id"] not in hidden_objs
                ]

            if feed_mode == "for_you" and news_feed_items:
                now = datetime.now(UTC).replace(tzinfo=None)
                ranked_input = [
                    (
                        (
                            item["time"],
                            _NEWSFEED_TYPE_TO_KIND.get(item["type"], "sources_saved"),
                            idx,
                        ),
                        {
                            "kind": _NEWSFEED_TYPE_TO_KIND.get(
                                item["type"], "sources_saved"
                            ),
                            "created_at": item["time"],
                            "obj_id": item.get("source_id"),
                            "detail": item.get("message"),
                            "author": item.get("author_info"),
                            "gcn": item.get("gcn"),
                            "astronote": item.get("astronote"),
                            "_orig_idx": idx,
                        },
                    )
                    for idx, item in enumerate(news_feed_items)
                ]
                ordered = await _rank_for_you(
                    session,
                    session.user_or_token,
                    self.associated_user_object,
                    ranked_input,
                    n_items,
                    now,
                )
                news_feed_items = [
                    {
                        **news_feed_items[ranked["_orig_idx"]],
                        "reason": ranked.get("reason"),
                    }
                    for ranked in ordered
                ]
            else:
                news_feed_items.sort(key=lambda x: x["time"], reverse=True)
                news_feed_items = news_feed_items[:n_items]

            page_obj_ids = {
                item["source_id"] for item in news_feed_items if item.get("source_id")
            }
            if page_obj_ids:
                thumbs = await session.scalars(
                    Thumbnail.select(session.user_or_token).where(
                        Thumbnail.obj_id.in_(page_obj_ids)
                    )
                )
                thumbs_by_obj = defaultdict(list)
                for t in sorted(thumbs.unique().all(), key=lambda t: t_index(t.type)):
                    thumbs_by_obj[t.obj_id].append(
                        {
                            "id": t.id,
                            "type": t.type,
                            "public_url": t.public_url,
                            "is_grayscale": t.is_grayscale,
                        }
                    )
                redshifts = dict(
                    (
                        await session.execute(
                            sa.select(Obj.id, Obj.redshift).where(
                                Obj.id.in_(page_obj_ids), Obj.redshift.isnot(None)
                            )
                        )
                    ).all()
                )
                for item in news_feed_items:
                    oid = item.get("source_id")
                    item["thumbnails"] = thumbs_by_obj.get(oid, [])
                    item["redshift"] = redshifts.get(oid)

            return self.success(data=news_feed_items)


NEWSFEED_ACTIVITY = {
    **ACTIVITY,
    "gcn_events": (GcnEvent, "sent_by_id", lambda r: None),
    "gcn_extractions": (GcnEventExtraction, "sent_by_id", lambda r: None),
    "tns_astronotes": (TNSAstroNote, None, lambda r: r.title),
}

GCN_KINDS = {"gcn_events", "gcn_extractions"}
EXTERNAL_KINDS = GCN_KINDS | {"tns_astronotes"}

ACTIVITY_AUTHORS = {
    Source: "saved_by",
    Comment: "author",
    Classification: "author",
    Annotation: "author",
    Spectrum: "owner",
    FollowupRequest: "requester",
    GcnEvent: "sent_by",
    GcnEventExtraction: "sent_by",
    TNSAstroNote: None,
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
            Spectrum.instrument_id,
        ),
        selectinload(Spectrum.owner),
        selectinload(Spectrum.instrument),
    ],
    FollowupRequest: [
        load_only(
            FollowupRequest.obj_id,
            FollowupRequest.created_at,
            FollowupRequest.requester_id,
            FollowupRequest.allocation_id,
            FollowupRequest.status,
        ),
        selectinload(FollowupRequest.requester),
        selectinload(FollowupRequest.allocation).selectinload(Allocation.instrument),
    ],
    GcnEvent: [
        selectinload(GcnEvent.sent_by),
        selectinload(GcnEvent._tags),
        selectinload(GcnEvent.extractions),
    ],
    GcnEventExtraction: [
        selectinload(GcnEventExtraction.sent_by),
        selectinload(GcnEventExtraction.gcnevent).selectinload(GcnEvent._tags),
    ],
    TNSAstroNote: [],
}


def _activity_detail(name, row, fallback):
    if name == "spectra":
        return row.instrument.name if row.instrument else None
    if name == "followup_requests":
        inst = (
            row.allocation.instrument.name
            if row.allocation and row.allocation.instrument
            else None
        )
        if inst and row.status:
            return f"{inst} · {row.status}"
        return inst or row.status
    return fallback(row)


FOR_YOU_CANDIDATES_PER_KIND = 60
FOR_YOU_MAX_RESULTS = 300
FOR_YOU_HALF_LIFE_HOURS = 24.0
FOR_YOU_MAX_AGE_DAYS = 30
FOR_YOU_BURST_THRESHOLD = 8
FOR_YOU_KIND_WEIGHTS = {
    "spectra": 1.6,
    "classifications": 1.5,
    "tns_astronotes": 1.5,
    "gcn_events": 1.45,
    "followup_requests": 1.4,
    "gcn_extractions": 1.35,
    "comments": 1.3,
    "sources_saved": 1.0,
    "annotations": 0.9,
}


def _encode_cursor(created_at, kind, row_id):
    return f"{created_at.isoformat()}|{kind}|{row_id}"


def _decode_cursor(raw):
    parts = raw.split("|")
    if len(parts) != 3:
        raise ValueError("Invalid cursor format.")
    ts_str, kind, id_str = parts
    if kind not in NEWSFEED_ACTIVITY:
        raise ValueError("Invalid cursor kind.")
    created_at = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    if created_at.tzinfo is not None:
        created_at = created_at.astimezone(UTC).replace(tzinfo=None)
    return created_at, kind, int(id_str)


def _decode_rank_cursor(raw):
    if not raw.startswith("rank:"):
        raise ValueError("Invalid rank cursor format.")
    offset_str, _, ts_str = raw[5:].partition("|")
    offset = int(offset_str)
    if offset < 0:
        raise ValueError("Rank cursor offset must be non-negative.")
    return offset, datetime.fromisoformat(ts_str).replace(tzinfo=None)


IMPRESSION_MAX_ENTRIES = 250
IMPRESSION_RETENTION_DAYS = 14
IMPRESSION_SESSION_GAP_SECONDS = 600
IMPRESSION_DWELL_TASTE_MS = 4000
IMPRESSION_KEY_PREFIXES = ("source:", "astronote:", "gcn:")


def _impression_key(item):
    """Canonical feed impression key shared by sources, AstroNotes, and GCN events."""
    astronote = item.get("astronote")
    if astronote and astronote.get("astronote_id"):
        return f"astronote:{astronote['astronote_id']}"
    gcn = item.get("gcn")
    if gcn and gcn.get("dateobs") is not None:
        raw_dt = gcn["dateobs"]
        dt_str = (
            raw_dt.replace(tzinfo=None).isoformat()
            if isinstance(raw_dt, datetime)
            else str(raw_dt)
        )
        return f"gcn:{dt_str}"
    if item.get("obj_id"):
        return f"source:{item['obj_id']}"
    return None


def _parse_impressions(preferences, now):
    """Parse bounded recent feed impressions from ``User.preferences``."""
    raw = (preferences or {}).get("newsFeedImpressions")
    if not isinstance(raw, dict):
        return {}
    cutoff = now - timedelta(days=IMPRESSION_RETENTION_DAYS)
    parsed = {}
    for key, entry in raw.items():
        if not isinstance(key, str) or not isinstance(entry, dict):
            continue
        ts_raw = entry.get("last_seen")
        if not isinstance(ts_raw, str):
            continue
        try:
            last_seen = datetime.fromisoformat(ts_raw.rstrip("Z")).replace(tzinfo=None)
        except ValueError:
            continue
        if last_seen < cutoff:
            continue
        try:
            count = max(1, int(entry.get("count", 1)))
            dwell_ms = max(0, int(entry.get("dwell_ms", 0)))
        except (TypeError, ValueError):
            count, dwell_ms = 1, 0
        parsed[key] = (last_seen, count, dwell_ms)
    return parsed


def _impression_decay(count):
    """Multiplicative score decay for items the user already scrolled past."""
    if count <= 0:
        return 1.0
    if count == 1:
        return 0.35
    if count == 2:
        return 0.14
    return 0.05


async def _rank_for_you(session, viewer, me, ranked_items, max_select, now):
    """Score candidate activity items for `me` and diversity-rerank them."""
    if not ranked_items:
        return []

    candidate_obj_ids = {item["obj_id"] for _, item in ranked_items if item["obj_id"]}
    candidate_astronote_ids = {
        item["astronote"]["astronote_id"]
        for _, item in ranked_items
        if item.get("astronote")
    }
    candidate_gcn_dateobs = {
        item["gcn"]["dateobs"].replace(tzinfo=None)
        for _, item in ranked_items
        if item.get("gcn") and isinstance(item["gcn"].get("dateobs"), datetime)
    }

    favorite_objs = set()
    interest_objs = set()
    topic_by_obj = {}
    classes_by_obj = defaultdict(set)
    my_recent_objs = set()
    my_classes = set()
    my_highlighted_objs = set()
    highlight_counts = {}
    astronote_highlight_counts = {}
    gcn_highlight_counts = {}
    reaction_pos_counts = defaultdict(int)
    reaction_bogus_counts = defaultdict(int)
    viewers_by_obj = {}
    my_last_view = {}
    small_group_by_obj = {}
    collaborator_counts = defaultdict(int)
    embedding_sim = {}
    ml_disagreements = {}

    signals = (getattr(me, "preferences", None) or {}).get("newsFeedSignals") or {}
    impressions = _parse_impressions(getattr(me, "preferences", None), now)
    dwelled_objs = {
        key.removeprefix("source:")
        for key, (_ts, _cnt, dwell_ms) in impressions.items()
        if key.startswith("source:") and dwell_ms >= IMPRESSION_DWELL_TASTE_MS
    }
    muted_classes = {str(c).lower() for c in (signals.get("muted_classes") or ())}
    muted_authors = {
        int(u) for u in (signals.get("muted_authors") or ()) if str(u).isdigit()
    }
    followed_users = {
        int(u) for u in (signals.get("followed_users") or ()) if str(u).isdigit()
    }
    watched_gcns = set(signals.get("watched_gcns") or ())
    highlight_since = now - timedelta(days=HIGHLIGHT_WINDOW_DAYS)

    if candidate_astronote_ids:
        an_hl_rows = (
            await session.execute(
                sa.select(
                    AstroNoteHighlight.astronote_id, func.count(AstroNoteHighlight.id)
                )
                .where(
                    AstroNoteHighlight.astronote_id.in_(candidate_astronote_ids),
                    AstroNoteHighlight.created_at > highlight_since,
                    AstroNoteHighlight.created_at <= now,
                )
                .group_by(AstroNoteHighlight.astronote_id)
            )
        ).all()
        astronote_highlight_counts = dict(an_hl_rows)

    if candidate_gcn_dateobs:
        gcn_hl_rows = (
            await session.execute(
                sa.select(GcnEventHighlight.dateobs, func.count(GcnEventHighlight.id))
                .where(
                    GcnEventHighlight.dateobs.in_(candidate_gcn_dateobs),
                    GcnEventHighlight.created_at > highlight_since,
                    GcnEventHighlight.created_at <= now,
                )
                .group_by(GcnEventHighlight.dateobs)
            )
        ).all()
        gcn_highlight_counts = dict(gcn_hl_rows)

    if candidate_obj_ids:
        favorite_objs = set(
            (
                await session.scalars(
                    sa.select(Listing.obj_id).where(
                        Listing.user_id == me.id,
                        Listing.list_name == "favorites",
                        Listing.obj_id.in_(candidate_obj_ids),
                    )
                )
            ).all()
        )
        interest_objs = set(
            (
                await session.scalars(
                    sa.select(SourceInterest.obj_id).where(
                        SourceInterest.user_id == me.id,
                        SourceInterest.obj_id.in_(candidate_obj_ids),
                    )
                )
            ).all()
        )

        # Recent highlights on candidates + caller's own highlighted sources for taste profile.
        highlight_rows = (
            await session.execute(
                sa.select(SourceHighlight.obj_id, func.count(SourceHighlight.id))
                .where(
                    SourceHighlight.obj_id.in_(candidate_obj_ids),
                    SourceHighlight.created_at > highlight_since,
                    SourceHighlight.created_at <= now,
                )
                .group_by(SourceHighlight.obj_id)
            )
        ).all()
        highlight_counts = dict(highlight_rows)

        react_rows = (
            await session.execute(
                sa.select(
                    SourceReaction.obj_id,
                    SourceReaction.reaction,
                    func.count(SourceReaction.id),
                )
                .where(SourceReaction.obj_id.in_(candidate_obj_ids))
                .group_by(SourceReaction.obj_id, SourceReaction.reaction)
            )
        ).all()
        for oid, r_kind, cnt in react_rows:
            if r_kind == "bogus":
                reaction_bogus_counts[oid] += int(cnt)
            else:
                reaction_pos_counts[oid] += int(cnt)

        my_highlighted_objs = set(
            (
                await session.scalars(
                    sa.select(SourceHighlight.obj_id)
                    .where(SourceHighlight.user_id == me.id)
                    .order_by(desc(SourceHighlight.created_at))
                    .limit(20)
                )
            ).all()
        )

        subscribed_topics = (
            await session.scalars(
                sa.select(Topic)
                .join(TopicSubscription, TopicSubscription.topic_id == Topic.id)
                .where(TopicSubscription.user_id == me.id)
            )
        ).all()
        topic_by_class = {}
        topic_by_tag_id = {}
        topic_by_id = {}
        for topic in subscribed_topics:
            topic_by_id[topic.id] = topic.name
            for cls_name in topic.classifications or ():
                topic_by_class.setdefault(cls_name, topic.name)
            for tag_id in topic.tag_ids or ():
                topic_by_tag_id.setdefault(tag_id, topic.name)

        if topic_by_id:
            topic_sources = (
                await session.execute(
                    sa.select(TopicSource.obj_id, TopicSource.topic_id).where(
                        TopicSource.topic_id.in_(topic_by_id),
                        TopicSource.obj_id.in_(candidate_obj_ids),
                    )
                )
            ).all()
            for obj_id, topic_id in topic_sources:
                topic_by_obj.setdefault(obj_id, topic_by_id[topic_id])

        if topic_by_tag_id:
            tag_rows = (
                await session.execute(
                    ObjTag.select(
                        viewer, columns=[ObjTag.obj_id, ObjTag.objtagoption_id]
                    ).where(
                        ObjTag.obj_id.in_(candidate_obj_ids),
                        ObjTag.objtagoption_id.in_(topic_by_tag_id),
                    )
                )
            ).all()
            for obj_id, tag_id in tag_rows:
                topic_by_obj.setdefault(obj_id, topic_by_tag_id[tag_id])

        cls_rows = (
            await session.execute(
                Classification.select(
                    viewer,
                    columns=[Classification.obj_id, Classification.classification],
                ).where(
                    Classification.obj_id.in_(candidate_obj_ids),
                    Classification.ml.is_(False),
                    sa.or_(
                        Classification.probability.is_(None),
                        Classification.probability > 0,
                    ),
                )
            )
        ).all()
        for obj_id, cls_name in cls_rows:
            classes_by_obj[obj_id].add(cls_name)
            if cls_name in topic_by_class:
                topic_by_obj.setdefault(obj_id, topic_by_class[cls_name])

        my_comment_objs = (
            await session.scalars(
                sa.select(Comment.obj_id)
                .where(Comment.author_id == me.id, Comment.channel.is_(None))
                .order_by(desc(Comment.created_at))
                .limit(50)
            )
        ).all()
        my_recent_objs.update(my_comment_objs)

        my_cls_rows = (
            await session.execute(
                sa.select(Classification.obj_id, Classification.classification)
                .where(
                    Classification.author_id == me.id,
                    Classification.ml.is_(False),
                )
                .order_by(desc(Classification.created_at))
                .limit(50)
            )
        ).all()
        for obj_id, cls_name in my_cls_rows:
            my_recent_objs.add(obj_id)
            my_classes.add(cls_name)

        week_ago = now - timedelta(days=7)
        viewer_rows = (
            await session.execute(
                sa.select(
                    SourceView.obj_id,
                    func.count(func.distinct(SourceView.username_or_token_id)),
                )
                .where(
                    SourceView.obj_id.in_(candidate_obj_ids),
                    SourceView.is_token.is_(False),
                    SourceView.created_at > week_ago,
                    SourceView.created_at <= now,
                )
                .group_by(SourceView.obj_id)
            )
        ).all()
        viewers_by_obj = dict(viewer_rows)

        my_view_rows = (
            await session.execute(
                sa.select(SourceView.obj_id, func.max(SourceView.created_at))
                .where(
                    SourceView.obj_id.in_(candidate_obj_ids),
                    SourceView.username_or_token_id == me.username,
                    SourceView.is_token.is_(False),
                    SourceView.created_at <= now,
                )
                .group_by(SourceView.obj_id)
            )
        ).all()
        my_last_view = dict(my_view_rows)

        # Group-size-weighted affinity (IDF-style): smaller working groups carry
        # stronger signal than huge sitewide groups.
        my_groups = [
            g
            for g in me.accessible_groups
            if not getattr(g, "single_user_group", False)
        ]
        if my_groups:
            my_group_names = {g.id: g.name for g in my_groups}
            member_counts = dict(
                (
                    await session.execute(
                        sa.select(GroupUser.group_id, func.count(GroupUser.user_id))
                        .where(GroupUser.group_id.in_(my_group_names))
                        .group_by(GroupUser.group_id)
                    )
                ).all()
            )
            # Exclude sitewide-scale groups (>100 members) from group-affinity boost.
            focused_groups = {
                gid: count for gid, count in member_counts.items() if count <= 100
            }
            if focused_groups:
                src_group_rows = (
                    await session.execute(
                        sa.select(Source.obj_id, Source.group_id).where(
                            Source.obj_id.in_(candidate_obj_ids),
                            Source.group_id.in_(focused_groups),
                            Source.active.is_(True),
                        )
                    )
                ).all()
                for obj_id, gid in src_group_rows:
                    size = focused_groups[gid]
                    weight = 1.5 / math.log2(max(size, 2) + 1)
                    prev = small_group_by_obj.get(obj_id)
                    if prev is None or weight > prev[0]:
                        small_group_by_obj[obj_id] = (
                            weight,
                            size,
                            my_group_names[gid],
                        )

        # Collaborator affinity: authors whose sources `me` recently viewed/worked on.
        month_ago = now - timedelta(days=30)
        my_viewed_recently = set(
            (
                await session.scalars(
                    sa.select(SourceView.obj_id)
                    .where(
                        SourceView.username_or_token_id == me.username,
                        SourceView.is_token.is_(False),
                        SourceView.created_at > month_ago,
                        SourceView.created_at <= now,
                    )
                    .order_by(desc(SourceView.created_at))
                    .limit(100)
                )
            ).all()
        )
        engaged_objs = (
            my_recent_objs | my_viewed_recently | my_highlighted_objs | dwelled_objs
        )
        if dwelled_objs:
            dwelled_cls = (
                await session.scalars(
                    Classification.select(
                        viewer, columns=[Classification.classification]
                    )
                    .where(
                        Classification.obj_id.in_(list(dwelled_objs)[:30]),
                        sa.or_(
                            Classification.probability.is_(None),
                            Classification.probability > 0,
                        ),
                    )
                    .order_by(Classification.ml.asc(), desc(Classification.created_at))
                    .limit(40)
                )
            ).all()
            my_classes.update(dwelled_cls)
        if engaged_objs:
            co_authors = (
                await session.scalars(
                    sa.select(Comment.author_id).where(
                        Comment.obj_id.in_(engaged_objs),
                        Comment.author_id != me.id,
                        Comment.bot.is_(False),
                        Comment.channel.is_(None),
                    )
                )
            ).all()
            for uid in co_authors:
                collaborator_counts[uid] += 1

        # Optional semantic taste similarity via pgvector SummaryEmbedding.
        taste_objs = (
            favorite_objs
            | interest_objs
            | my_highlighted_objs
            | my_recent_objs
            | dwelled_objs
        )
        embedding_sim = await centroid_similarity(
            session, taste_objs, candidate_obj_ids
        )
        ml_disagreements = await detect_ml_disagreements(
            session, viewer, candidate_obj_ids
        )

    actors_by_obj = defaultdict(set)
    kinds_by_obj = defaultdict(set)
    burst_counts = defaultdict(int)
    for _, item in ranked_items:
        obj_id = item["obj_id"]
        author = item["author"]
        if obj_id:
            kinds_by_obj[obj_id].add(item["kind"])
        if obj_id and author:
            actors_by_obj[obj_id].add(author["id"])
            if author["id"] == me.id:
                my_recent_objs.add(obj_id)
        if author:
            burst_counts[(author["id"], item["kind"])] += 1

    scored = []
    for key, item in ranked_items:
        created_at, kind, _row_id = key
        obj_id = item["obj_id"]
        author_id = item["author"]["id"] if item["author"] else None
        reasons = []
        bonus = 0.0

        recent_viewers = viewers_by_obj.get(obj_id, 0)
        if item.get("astronote"):
            highlight_count = astronote_highlight_counts.get(
                item["astronote"]["astronote_id"], 0
            )
            underdog = 1.0
        elif item.get("gcn"):
            raw_dt = item["gcn"].get("dateobs")
            dt_key = (
                raw_dt.replace(tzinfo=None) if isinstance(raw_dt, datetime) else None
            )
            highlight_count = gcn_highlight_counts.get(dt_key, 0) if dt_key else 0
            underdog = 1.0
        else:
            highlight_count = highlight_counts.get(obj_id, 0)
            # Underdog multiplier: overlooked sources with few views get an
            # extra lift when someone spends a weekly highlight on them.
            underdog = 1.5 if recent_viewers <= 3 else 1.0
        if highlight_count > 0:
            highlight_boost = 3.5 * math.log1p(highlight_count) * underdog
            bonus += highlight_boost
            noun = "person" if highlight_count == 1 else "people"
            reasons.append(
                (highlight_boost, f"Highlighted by {highlight_count} {noun}")
            )

        if obj_id in interest_objs:
            bonus += 3.0
            reasons.append((3.0, "Your interest"))
        if obj_id in favorite_objs:
            bonus += 2.5
            reasons.append((2.5, "Favorited"))
        if author_id is not None and author_id in followed_users:
            author_label = (
                (item["author"].get("first_name") or item["author"].get("username"))
                if item.get("author")
                else "teammate"
            )
            bonus += 1.8
            reasons.append((1.8, f"Following {author_label}"))
        pos_reacts = reaction_pos_counts.get(obj_id, 0)
        if pos_reacts > 0:
            r_boost = 0.9 * math.log1p(pos_reacts)
            bonus += r_boost
            reasons.append(
                (
                    r_boost,
                    f"{pos_reacts} teammate reaction{'s' if pos_reacts != 1 else ''}",
                )
            )
        bogus_reacts = reaction_bogus_counts.get(obj_id, 0)
        if bogus_reacts > 0:
            bonus -= min(1.5 * bogus_reacts, 3.0)
        if obj_id in topic_by_obj:
            bonus += 2.5
            reasons.append((2.5, f"Topic: {topic_by_obj[obj_id]}"))
        if obj_id in my_recent_objs and author_id != me.id:
            bonus += 2.0
            reasons.append((2.0, "Source you worked on"))

        last_view = my_last_view.get(obj_id)
        seen_factor = 1.0
        if last_view is not None:
            if created_at > last_view:
                bonus += 1.2
                reasons.append((1.2, "New since you viewed"))
            else:
                seen_factor = 0.55

        imp_key = _impression_key(item)
        imp = impressions.get(imp_key) if imp_key else None
        if imp is not None:
            imp_seen, imp_count, _imp_dwell = imp
            if created_at > imp_seen:
                if last_view is None:
                    bonus += 1.0
                    reasons.append((1.0, "New since you saw it"))
            else:
                seen_factor = min(seen_factor, _impression_decay(imp_count))

        matched_classes = classes_by_obj.get(obj_id, set()) & my_classes
        if matched_classes:
            cls_name = sorted(matched_classes)[0]
            bonus += 1.0
            reasons.append((1.0, f"Matches {cls_name}"))

        if muted_classes & {c.lower() for c in classes_by_obj.get(obj_id, ())}:
            bonus -= 2.5

        sim = embedding_sim.get(obj_id)
        if sim is not None and sim >= 0.55 and obj_id not in favorite_objs:
            sim_boost = 2.0 * (sim - 0.4)
            bonus += sim_boost
            reasons.append((sim_boost, "Similar to your recent sources"))

        group_affinity = small_group_by_obj.get(obj_id)
        if group_affinity is not None:
            g_weight, g_size, g_name = group_affinity
            bonus += g_weight
            if g_size <= 25:
                reasons.append((g_weight, f"In {g_name}"))

        if author_id is not None and collaborator_counts.get(author_id, 0) > 0:
            collab_boost = min(0.4 * math.log1p(collaborator_counts[author_id]), 1.2)
            bonus += collab_boost

        distinct_actors = len(actors_by_obj.get(obj_id, ()))
        if distinct_actors >= 2:
            actor_boost = 0.8 * math.log1p(distinct_actors - 1)
            bonus += actor_boost
            reasons.append((actor_boost, f"{distinct_actors} people active"))

        if recent_viewers >= 3:
            view_boost = 0.5 * math.log1p(recent_viewers)
            bonus += view_boost
            reasons.append((view_boost, f"{recent_viewers} views this week"))

        gcn = item.get("gcn")
        if gcn:
            dateobs_str = (
                gcn["dateobs"].isoformat()
                if hasattr(gcn.get("dateobs"), "isoformat")
                else str(gcn.get("dateobs") or "")
            )
            if dateobs_str and dateobs_str in watched_gcns:
                bonus += 2.6
                reasons.append((2.6, "Following this event"))
            tag_set = {t.lower() for t in (gcn.get("tags") or ())}
            if tag_set & HIGH_PRIORITY_GCN_TAGS:
                gcn_boost = 2.2
                bonus += gcn_boost
                label = (
                    "GW alert" if tag_set & {"gw", "lvc"} else "Multi-messenger alert"
                )
                reasons.append((gcn_boost, label))
            ext = gcn.get("extraction") or {}
            if ext.get("classification"):
                ext_boost = 1.6
                bonus += ext_boost
                reasons.append((ext_boost, f"Circex: {ext['classification']}"))
            elif ext.get("redshift") is not None:
                ext_boost = 1.3
                bonus += ext_boost
                reasons.append((ext_boost, f"Circex z = {ext['redshift']}"))

        astronote = item.get("astronote")
        if astronote:
            if obj_id:
                an_boost = 2.2
                bonus += an_boost
                reasons.append((an_boost, "TNS AstroNote for a tracked source"))
            elif "discovery" in (astronote.get("note_type") or "").lower() or (
                "classification" in (astronote.get("note_type") or "").lower()
            ):
                bonus += 0.8

        disagreement = ml_disagreements.get(obj_id)
        if disagreement:
            pair_label = " vs ".join(disagreement["classes"][:2])
            if disagreement["needs_human"]:
                ml_boost = 2.1 if disagreement["tier"] == "wild_1" else 1.5
                bonus += ml_boost
                reasons.append((ml_boost, f"ML models disagree: {pair_label}"))
            else:
                bonus += 0.5
                reasons.append((0.5, f"ML models disagree: {pair_label}"))

        age_hours = max((now - created_at).total_seconds() / 3600.0, 0.0)
        decay = 2.0 ** (-age_hours / FOR_YOU_HALF_LIFE_HOURS)
        self_factor = 0.6 if (author_id == me.id and not gcn) else 1.0
        muted_author_factor = (
            0.35 if (author_id is not None and author_id in muted_authors) else 1.0
        )
        burst = burst_counts.get((author_id, kind), 1) if author_id is not None else 1
        burst_factor = (
            1.0 / math.log2(burst) if burst >= FOR_YOU_BURST_THRESHOLD else 1.0
        )
        base_score = (
            max(FOR_YOU_KIND_WEIGHTS.get(kind, 1.0) + bonus, 0.05)
            * decay
            * seen_factor
            * self_factor
            * muted_author_factor
            * burst_factor
        )
        top_reason = max(reasons, key=lambda r: r[0])[1] if reasons else None
        scored.append((base_score, key, {**item, "reason": top_reason}))

    # Greedy diversity rerank: penalize repeated sources/GCN events strongly and cap
    # per-author (and per-external-stream) dominance both globally and within the
    # recent 5-card window.
    remaining = list(scored)
    selected = []
    entity_counts = defaultdict(int)
    actor_counts = defaultdict(int)
    recent_actors = []
    target = min(len(remaining), max_select, FOR_YOU_MAX_RESULTS)
    while len(selected) < target:
        best_idx = 0
        best_rank = None
        for idx, (base_score, key, item) in enumerate(remaining):
            gcn = item.get("gcn")
            astronote = item.get("astronote")
            entity_key = (
                item["obj_id"]
                or (
                    f"gcn_circular:{gcn['circular_id']}"
                    if item["kind"] == "gcn_extractions"
                    and gcn
                    and gcn.get("circular_id")
                    else None
                )
                or (f"gcn:{gcn['dateobs']}" if gcn and gcn.get("dateobs") else None)
                or (
                    f"astronote:{astronote['astronote_id']}"
                    if astronote and astronote.get("astronote_id")
                    else None
                )
            )
            if item["author"] and not gcn and not astronote:
                actor_key = ("user", item["author"]["id"])
            elif item["kind"] in EXTERNAL_KINDS:
                actor_key = ("kind", item["kind"])
            else:
                actor_key = None
            entity_penalty = 0.2 ** entity_counts[entity_key] if entity_key else 1.0
            actor_penalty = (
                (0.65 ** actor_counts[actor_key])
                * (0.6 ** recent_actors.count(actor_key))
                if actor_key is not None
                else 1.0
            )
            rank = (base_score * entity_penalty * actor_penalty, key)
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_idx = idx
        _, _, chosen = remaining.pop(best_idx)
        selected.append(chosen)
        chosen_gcn = chosen.get("gcn")
        chosen_an = chosen.get("astronote")
        chosen_entity = (
            chosen["obj_id"]
            or (
                f"gcn_circular:{chosen_gcn['circular_id']}"
                if chosen["kind"] == "gcn_extractions"
                and chosen_gcn
                and chosen_gcn.get("circular_id")
                else None
            )
            or (
                f"gcn:{chosen_gcn['dateobs']}"
                if chosen_gcn and chosen_gcn.get("dateobs")
                else None
            )
            or (
                f"astronote:{chosen_an['astronote_id']}"
                if chosen_an and chosen_an.get("astronote_id")
                else None
            )
        )
        if chosen_entity:
            entity_counts[chosen_entity] += 1
        if chosen["author"] and not chosen_gcn and not chosen_an:
            chosen_actor = ("user", chosen["author"]["id"])
        elif chosen["kind"] in EXTERNAL_KINDS:
            chosen_actor = ("kind", chosen["kind"])
        else:
            chosen_actor = None
        if chosen_actor is not None:
            actor_counts[chosen_actor] += 1
            recent_actors.append(chosen_actor)
            if len(recent_actors) > 5:
                recent_actors.pop(0)

    return selected


class NewsFeedActivityHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Get recent activity across all users
        description: >
            Cursor-paginated stream of sources saved, comments,
            classifications, annotations, spectra and follow-up requests across
            all users that the requester is allowed to see, newest first or
            ranked for the current user, with cutouts and detections for the
            sources on the page.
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
            name: mode
            schema:
              type: string
              enum: [latest, for_you]
            description: Feed ordering — latest (chronological) or for_you (ranked by relevance).
          - in: query
            name: kind
            schema:
              type: string
            description: Only list this kind of activity.
          - in: query
            name: kinds
            schema:
              type: string
            description: Comma-separated activity kinds to include.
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
          - in: query
            name: includeCommentsFromBots
            schema:
              type: boolean
            description: Include bot comments posted via API tokens or bot accounts.
          - in: query
            name: includeAutomaticSaves
            schema:
              type: boolean
            description: Include sources saved by TNS, filter auto-save or bots.
          - in: query
            name: includeAutomaticUploads
            schema:
              type: boolean
            description: Include spectra uploaded by TNS or bots.
          - in: query
            name: highlightedOnly
            schema:
              type: boolean
            description: Only include activity on sources highlighted within the last 30 days.
          - in: query
            name: disagreementOnly
            schema:
              type: boolean
            description: Only include activity on sources where ML classifiers disagree on incompatible taxonomy branches.
          - in: query
            name: mutedOrigins
            schema:
              type: string
            description: Comma-separated annotation origins to hide.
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

        mode = self.get_query_argument("mode", "latest")
        if mode not in ("latest", "for_you"):
            return self.error("mode must be 'latest' or 'for_you'.")

        cursor_arg = self.get_query_argument("cursor", None)
        cursor = None
        rank_offset = 0
        ranked_at = None
        if cursor_arg not in (None, ""):
            try:
                if mode == "for_you":
                    rank_offset, ranked_at = _decode_rank_cursor(cursor_arg)
                else:
                    cursor = _decode_cursor(cursor_arg)
            except ValueError as e:
                return self.error(f"Invalid cursor: {e}")

        kind = self.get_query_argument("kind", None)
        if kind is not None and kind not in NEWSFEED_ACTIVITY:
            return self.error(f"kind must be one of {', '.join(NEWSFEED_ACTIVITY)}.")

        kinds_arg = self.get_query_argument("kinds", None)
        if kinds_arg is not None:
            requested_kinds = [k.strip() for k in kinds_arg.split(",") if k.strip()]
            invalid = [k for k in requested_kinds if k not in NEWSFEED_ACTIVITY]
            if invalid:
                return self.error(
                    f"kinds must be drawn from {', '.join(NEWSFEED_ACTIVITY)}."
                )
        elif kind is not None:
            requested_kinds = [kind]
        else:
            requested_kinds = list(NEWSFEED_ACTIVITY)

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

        def _bool_arg(name):
            return self.get_query_argument(name, "false").lower() in ("true", "1")

        include_bots = _bool_arg("includeBots")
        include_bot_comments = _bool_arg("includeCommentsFromBots")
        include_auto_saves = _bool_arg("includeAutomaticSaves")
        include_auto_uploads = _bool_arg("includeAutomaticUploads")
        highlighted_only = _bool_arg("highlightedOnly")
        disagreement_only = _bool_arg("disagreementOnly")

        muted_origins_arg = self.get_query_argument("mutedOrigins", None)
        muted_origins = (
            [o.strip() for o in muted_origins_arg.split(",") if o.strip()]
            if muted_origins_arg
            else []
        )

        # Build per-kind author filter ("all" | "human" | "automatic"), mirroring
        # the front-page NewsFeed widget: ticking an automatic checkbox on its own
        # shows automatic items for that kind even if the main kind is unchecked.
        kind_author_mode = {}
        for k in requested_kinds:
            if k in EXTERNAL_KINDS:
                # GCN notices, Circex extractions, and TNS AstroNotes are system-ingested.
                kind_author_mode[k] = "all"
            else:
                kind_author_mode[k] = "all" if include_bots else "human"
        for k, flag in (
            ("comments", include_bot_comments),
            ("sources_saved", include_auto_saves),
            ("spectra", include_auto_uploads),
        ):
            if flag:
                if k in kind_author_mode:
                    kind_author_mode[k] = "all"
                else:
                    kind_author_mode[k] = "automatic"

        async with self.AsyncSession() as session:
            viewer = session.user_or_token
            me_id = self.associated_user_object.id
            signals = (
                getattr(self.associated_user_object, "preferences", None) or {}
            ).get("newsFeedSignals") or {}
            hidden_objs = set(signals.get("hidden_objs") or ())
            highlight_budget = await user_highlight_budget(session, me_id)
            is_first_page = cursor_arg in (None, "")
            top_highlighted = (
                await top_highlighted_this_week(session, viewer, me_id)
                if is_first_page
                else None
            )
            early_spotter = (
                await early_spotter_highlights(session, viewer, me_id)
                if is_first_page
                else None
            )
            prediction_payoffs = (
                await user_prediction_payoffs(session, viewer, me_id)
                if is_first_page
                else None
            )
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

            if (
                scoped_group_ids is not None and not scoped_group_ids
            ) or not kind_author_mode:
                return self.success(
                    data={
                        "items": [],
                        "has_more": False,
                        "next_cursor": None,
                        "objs": {},
                        "filter_colors": {},
                        "highlight_budget": highlight_budget,
                        **(
                            {"top_highlighted": top_highlighted}
                            if top_highlighted is not None
                            else {}
                        ),
                        **(
                            {"early_spotter": early_spotter}
                            if early_spotter is not None
                            else {}
                        ),
                        **(
                            {"prediction_payoffs": prediction_payoffs}
                            if prediction_payoffs is not None
                            else {}
                        ),
                    }
                )

            kinds = list(kind_author_mode)
            if mode == "latest" and not disagreement_only:
                fetch_limit = limit + 1
            elif len(kinds) > 1:
                fetch_limit = FOR_YOU_CANDIDATES_PER_KIND
            else:
                fetch_limit = FOR_YOU_MAX_RESULTS
            anchor = (
                cursor[0]
                if cursor is not None
                else ranked_at or datetime.now(UTC).replace(tzinfo=None)
            )
            highlight_filter_since = anchor - timedelta(days=30)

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
                elif model is Annotation and muted_origins:
                    stmt = stmt.where(Annotation.origin.notin_(muted_origins))

                author_mode = kind_author_mode[name]
                if author_mode != "all":
                    col = getattr(model, column)
                    if model is Comment:
                        if author_mode == "human":
                            stmt = stmt.where(
                                Comment.bot.is_(False),
                                Comment.author_id.not_in(AUTOMATIC_USER_IDS),
                            )
                        else:
                            stmt = stmt.where(
                                sa.or_(
                                    Comment.bot.is_(True),
                                    Comment.author_id.in_(AUTOMATIC_USER_IDS),
                                )
                            )
                    elif model is Classification:
                        stmt = stmt.where(
                            Classification.ml.is_(False),
                            Classification.author_id.not_in(AUTOMATIC_USER_IDS),
                        )
                    elif author_mode == "human":
                        stmt = stmt.where(
                            col.isnot(None),
                            col.not_in(AUTOMATIC_USER_IDS),
                        )
                    else:
                        stmt = stmt.where(
                            sa.or_(col.is_(None), col.in_(AUTOMATIC_USER_IDS))
                        )

                if scoped_group_ids is not None:
                    if model is Source:
                        stmt = stmt.where(Source.group_id.in_(scoped_group_ids))
                    elif model is GcnEvent:
                        stmt = stmt.where(
                            GcnEvent.groups.any(Group.id.in_(scoped_group_ids))
                        )
                    elif model is GcnEventExtraction:
                        stmt = stmt.where(
                            GcnEventExtraction.gcnevent.has(
                                GcnEvent.groups.any(Group.id.in_(scoped_group_ids))
                            )
                        )
                    elif model is TNSAstroNote:
                        pass
                    else:
                        stmt = stmt.where(
                            model.obj_id.in_(
                                sa.select(Source.obj_id).where(
                                    Source.group_id.in_(scoped_group_ids),
                                    Source.active.is_(True),
                                )
                            )
                        )

                if highlighted_only:
                    if model is TNSAstroNote:
                        stmt = stmt.where(
                            TNSAstroNote.astronote_id.in_(
                                sa.select(AstroNoteHighlight.astronote_id).where(
                                    AstroNoteHighlight.created_at
                                    > highlight_filter_since
                                )
                            )
                        )
                    elif model in (GcnEvent, GcnEventExtraction):
                        stmt = stmt.where(
                            model.dateobs.in_(
                                sa.select(GcnEventHighlight.dateobs).where(
                                    GcnEventHighlight.created_at
                                    > highlight_filter_since
                                )
                            )
                        )
                    else:
                        stmt = stmt.where(
                            model.obj_id.in_(
                                sa.select(SourceHighlight.obj_id).where(
                                    SourceHighlight.created_at > highlight_filter_since
                                )
                            )
                        )
                if hidden_objs and name not in EXTERNAL_KINDS:
                    stmt = stmt.where(model.obj_id.notin_(hidden_objs))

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

                if mode == "for_you":
                    stmt = stmt.where(model.created_at <= anchor)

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
                if disagreement_only and name in EXTERNAL_KINDS:
                    continue
                model, column, detail = NEWSFEED_ACTIVITY[name]
                rows = []
                if mode == "for_you" and name in EXTERNAL_KINDS:
                    windows = [FOR_YOU_MAX_AGE_DAYS]
                else:
                    windows = list(FEED_WINDOWS_DAYS)
                while windows:
                    window_days = windows.pop(0)
                    result = await session.scalars(
                        build_stmt(name, model, column, window_days)
                    )
                    rows = result.unique().all()
                    if len(rows) >= fetch_limit or (mode == "for_you" and rows):
                        break
                    if not rows:
                        windows = windows[-1:]

                astronote_matches = (
                    await match_astronote_objs(session, viewer, rows, scoped_group_ids)
                    if model is TNSAstroNote
                    else {}
                )
                gcn_circulars = (
                    await _load_gcn_circulars(session, viewer, rows)
                    if model is GcnEventExtraction
                    else {}
                )
                seen_circular_ids = set()
                author_attr = ACTIVITY_AUTHORS[model]
                for row in rows:
                    author = getattr(row, author_attr, None) if author_attr else None
                    item = {
                        "kind": name,
                        "created_at": row.created_at,
                        "obj_id": getattr(row, "obj_id", None),
                        "detail": _activity_detail(name, row, detail),
                        "author": basic_user_display_info(author)
                        if author is not None
                        else None,
                    }
                    if model is Source:
                        item["groups"] = [{"id": row.group.id, "name": row.group.name}]
                    elif model is GcnEvent:
                        item["gcn"] = _gcn_event_payload(row)
                        item["detail"] = _gcn_event_label(row)
                    elif model is GcnEventExtraction:
                        if mode == "for_you" and row.circular_id:
                            if row.circular_id in seen_circular_ids:
                                continue
                            seen_circular_ids.add(row.circular_id)
                        gcn_payload = _gcn_extraction_payload(
                            row, gcn_circulars.get(row.circular_id)
                        )
                        item["gcn"] = gcn_payload
                        item["detail"] = _format_extraction_summary(
                            gcn_payload["extraction"]
                        )
                    elif model is TNSAstroNote:
                        matched = astronote_matches.get(row.astronote_id, [])
                        if scoped_group_ids is not None and not matched:
                            continue
                        primary_obj = matched[0]["obj_id"] if matched else None
                        if primary_obj and primary_obj in hidden_objs:
                            continue
                        item["obj_id"] = primary_obj
                        item["astronote"] = astronote_payload(row, matched)
                        item["detail"] = row.title
                    ranked_items.append(((row.created_at, name, row.id), item))

            if disagreement_only and ranked_items:
                cand_ids = {
                    item["obj_id"] for _, item in ranked_items if item.get("obj_id")
                }
                clashing = await detect_ml_disagreements(session, viewer, cand_ids)
                ranked_items = [
                    pair for pair in ranked_items if pair[1].get("obj_id") in clashing
                ]

            if mode == "for_you":
                if rank_offset >= FOR_YOU_MAX_RESULTS:
                    page_items = []
                    has_more = False
                    next_cursor = None
                else:
                    ordered = await _rank_for_you(
                        session,
                        viewer,
                        self.associated_user_object,
                        ranked_items,
                        rank_offset + limit + 1,
                        anchor,
                    )
                    has_more = len(ordered) > rank_offset + limit
                    page_items = ordered[rank_offset : rank_offset + limit]
                    next_cursor = (
                        f"rank:{rank_offset + limit}|{anchor.isoformat()}"
                        if has_more and page_items
                        else None
                    )
            else:
                ranked_items.sort(key=lambda pair: pair[0], reverse=True)
                has_more = len(ranked_items) > limit
                page = ranked_items[:limit]
                page_items = [item for _, item in page]
                next_cursor = (
                    _encode_cursor(*page[-1][0]) if has_more and page else None
                )

            page_obj_ids = {item["obj_id"] for item in page_items if item["obj_id"]}
            page_astronote_ids = {
                item["astronote"]["astronote_id"]
                for item in page_items
                if item.get("astronote")
            }
            page_gcn_dateobs = {
                item["gcn"]["dateobs"]
                for item in page_items
                if item.get("gcn") and item["gcn"].get("dateobs") is not None
            }
            objs, filter_colors = await activity_objs(session, viewer, page_obj_ids)
            highlights = await highlight_summary_for_objs(
                session, viewer, me_id, page_obj_ids
            )
            astronote_highlights = await highlight_summary_for_astronotes(
                session, viewer, me_id, page_astronote_ids
            )
            gcn_highlights = await highlight_summary_for_gcns(
                session, viewer, me_id, page_gcn_dateobs
            )
            reactions = await reaction_summary_for_objs(
                session, viewer, me_id, page_obj_ids
            )
            predictions = await prediction_summary_for_objs(
                session, viewer, me_id, page_obj_ids
            )
            for obj_id, highlight in highlights.items():
                if obj_id in objs:
                    objs[obj_id]["highlight"] = highlight
            for item in page_items:
                if item.get("astronote"):
                    an_id = item["astronote"]["astronote_id"]
                    if an_id in astronote_highlights:
                        item["astronote"]["highlight"] = astronote_highlights[an_id]
                if item.get("gcn") and item["gcn"].get("dateobs") is not None:
                    raw_dt = item["gcn"]["dateobs"]
                    dt_key = (
                        raw_dt.replace(tzinfo=None).isoformat()
                        if isinstance(raw_dt, datetime)
                        else str(raw_dt)
                    )
                    if dt_key in gcn_highlights:
                        item["gcn"]["highlight"] = gcn_highlights[dt_key]
            for obj_id, react_map in reactions.items():
                if obj_id in objs:
                    objs[obj_id]["reactions"] = react_map
            for obj_id, pred in predictions.items():
                if obj_id in objs:
                    objs[obj_id]["prediction"] = pred
            if page_obj_ids:
                redshifts = await session.execute(
                    sa.select(Obj.id, Obj.redshift).where(
                        Obj.id.in_(page_obj_ids), Obj.redshift.isnot(None)
                    )
                )
                for obj_id, redshift in redshifts:
                    objs[obj_id]["redshift"] = redshift
                page_disagreements = await detect_ml_disagreements(
                    session, viewer, page_obj_ids
                )
                for obj_id, dis in page_disagreements.items():
                    if obj_id in objs:
                        objs[obj_id]["ml_disagreement"] = dis
                cls_rows = (
                    await session.execute(
                        Classification.select(
                            viewer,
                            columns=[
                                Classification.obj_id,
                                Classification.classification,
                                Classification.probability,
                                Classification.ml,
                            ],
                        )
                        .where(
                            Classification.obj_id.in_(page_obj_ids),
                            sa.or_(
                                Classification.probability.is_(None),
                                Classification.probability > 0,
                            ),
                        )
                        .order_by(
                            Classification.ml.asc(),
                            desc(Classification.probability),
                            desc(Classification.created_at),
                        )
                    )
                ).all()
                for obj_id, cls_name, prob, _ml in cls_rows:
                    if obj_id in objs and "classification" not in objs[obj_id]:
                        objs[obj_id]["classification"] = {
                            "name": cls_name,
                            "probability": round(float(prob), 2)
                            if prob is not None
                            else None,
                        }
                spec_obj_ids = {
                    item["obj_id"]
                    for item in page_items
                    if item["kind"] == "spectra" and item["obj_id"]
                }
                if spec_obj_ids:
                    readable_specs = Spectrum.select(
                        viewer, columns=[Spectrum.id]
                    ).where(Spectrum.obj_id.in_(spec_obj_ids))
                    spec_rows = (
                        await session.execute(
                            sa.select(
                                Spectrum.obj_id,
                                Spectrum.wavelengths,
                                Spectrum.fluxes,
                                Instrument.name,
                            )
                            .outerjoin(
                                Instrument, Instrument.id == Spectrum.instrument_id
                            )
                            .where(Spectrum.id.in_(readable_specs))
                            .order_by(desc(Spectrum.created_at))
                        )
                    ).all()
                    for obj_id, wavelengths, fluxes, inst_name in spec_rows:
                        if obj_id in objs and "spectrum" not in objs[obj_id]:
                            pts = downsample_spectrum(wavelengths, fluxes)
                            if pts:
                                objs[obj_id]["spectrum"] = {
                                    "points": pts,
                                    "instrument": inst_name,
                                }
            return self.success(
                data={
                    "items": page_items,
                    "has_more": has_more,
                    "next_cursor": next_cursor,
                    "objs": objs,
                    "filter_colors": filter_colors,
                    "highlight_budget": highlight_budget,
                    **(
                        {"top_highlighted": top_highlighted}
                        if top_highlighted is not None
                        else {}
                    ),
                    **(
                        {"early_spotter": early_spotter}
                        if early_spotter is not None
                        else {}
                    ),
                    **(
                        {"prediction_payoffs": prediction_payoffs}
                        if prediction_payoffs is not None
                        else {}
                    ),
                }
            )


class NewsFeedImpressionsHandler(BaseHandler):
    @auth_or_token
    async def post(self):
        """
        ---
        summary: Record news feed scroll impressions
        description: >
            Record feed items the user scrolled past (with dwell duration) so
            For you ranking can demote already-seen items on subsequent loads
            and use longer pauses as a soft taste signal.
        tags:
          - news feed
        requestBody:
          content:
            application/json:
              schema:
                type: object
                properties:
                  items:
                    type: array
                    items:
                      type: object
                      properties:
                        key:
                          type: string
                        dwell_ms:
                          type: integer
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
        data = self.get_json()
        raw_items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(raw_items, list):
            return self.error("`items` must be a list of {key, dwell_ms} objects")

        cleaned = []
        for entry in raw_items[:100]:
            if not isinstance(entry, dict):
                continue
            key = entry.get("key")
            if (
                not isinstance(key, str)
                or len(key) > 128
                or not key.startswith(IMPRESSION_KEY_PREFIXES)
            ):
                continue
            try:
                dwell_ms = int(entry.get("dwell_ms", 0))
            except (TypeError, ValueError):
                dwell_ms = 0
            dwell_ms = max(0, min(dwell_ms, 300_000))
            cleaned.append((key, dwell_ms))

        if not cleaned:
            return self.success(data={"recorded": 0})

        now = datetime.now(UTC).replace(tzinfo=None)
        now_iso = now.isoformat()
        cutoff = now - timedelta(days=IMPRESSION_RETENTION_DAYS)
        me_id = self.associated_user_object.id

        async with self.AsyncSession() as session:
            user = await session.scalar(
                sa.select(User).where(User.id == me_id).with_for_update()
            )
            if user is None:
                return self.error("User not found")
            prefs = deepcopy(user.preferences or {})
            existing_raw = prefs.get("newsFeedImpressions")
            stored = dict(existing_raw) if isinstance(existing_raw, dict) else {}

            # Prune expired or malformed entries before merging the new batch.
            pruned = {}
            for key, entry in stored.items():
                if not isinstance(key, str) or not isinstance(entry, dict):
                    continue
                ts_raw = entry.get("last_seen")
                if not isinstance(ts_raw, str):
                    continue
                try:
                    ts = datetime.fromisoformat(ts_raw.rstrip("Z")).replace(tzinfo=None)
                except ValueError:
                    continue
                if ts >= cutoff:
                    pruned[key] = entry

            for key, dwell_ms in cleaned:
                prev = pruned.get(key)
                if prev is not None:
                    try:
                        prev_ts = datetime.fromisoformat(
                            prev["last_seen"].rstrip("Z")
                        ).replace(tzinfo=None)
                    except (KeyError, ValueError, AttributeError):
                        prev_ts = None
                    prev_count = max(1, int(prev.get("count", 1)))
                    prev_dwell = max(0, int(prev.get("dwell_ms", 0)))
                    same_session = (
                        prev_ts is not None
                        and (now - prev_ts).total_seconds()
                        < IMPRESSION_SESSION_GAP_SECONDS
                    )
                    pruned[key] = {
                        "last_seen": now_iso,
                        "count": prev_count if same_session else prev_count + 1,
                        "dwell_ms": max(prev_dwell, dwell_ms),
                    }
                else:
                    pruned[key] = {
                        "last_seen": now_iso,
                        "count": 1,
                        "dwell_ms": dwell_ms,
                    }

            if len(pruned) > IMPRESSION_MAX_ENTRIES:
                ordered = sorted(
                    pruned.items(),
                    key=lambda kv: kv[1].get("last_seen", ""),
                    reverse=True,
                )[:IMPRESSION_MAX_ENTRIES]
                pruned = dict(ordered)

            prefs["newsFeedImpressions"] = pruned
            user.preferences = prefs
            await session.commit()

        return self.success(data={"recorded": len(cleaned)})
