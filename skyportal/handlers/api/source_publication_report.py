"""API handler to draft, review, and publish single-source reports (TNS AstroNotes, GCN Circulars, and Valency Hub)."""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime, timezone
from typing import Any, Literal

import requests
import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import selectinload, undefer
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import new_session
from baselayer.log import make_log

from ...models import (
    AnalysisService,
    Annotation,
    Classification,
    Comment,
    GcnEvent,
    GcnEventObj,
    Group,
    Obj,
    ObjAnalysis,
    Photometry,
    PublicSourcePage,
    Source,
    Thumbnail,
    User,
)
from ...models.photometry import REDUCED_IMAGE_ORIGIN
from ...utils.app import get_app_base_url
from ...utils.assistant import is_enabled as assistant_enabled
from ...utils.astronotes import (
    build_astronote_template_draft,
    fetch_tns_astronotes_for_object,
    format_tns_astronote,
    parse_tns_astronote_ref,
)
from ...utils.atels import (
    build_atel_template_draft,
    format_atel,
    parse_atel_ref,
)
from ...utils.colocated_records import colocated_records
from ...utils.gcn_circulars import (
    DEFAULT_GCN_BASE_URL,
    GcnCircularError,
    build_gcn_webform_url,
    format_gcn_circular,
    submit_gcn_circular,
)
from ...utils.paper_corner import (
    find_similar_valency_papers,
    search_valency_papers,
    valency_search_enabled,
)
from ...utils.publication_review import (
    PUBLICATION_DRAFT_PREFIX,
    evaluate_review_gate,
    is_record_at_or_before,
    parse_as_of_cutoff,
    review_and_revise_draft,
    review_publication,
    run_deterministic_preflight,
)
from ...utils.valency import (
    DEFAULT_AI_CREDIT_ROLES,
    SECTION_ORDER,
    VALENCY_DEFAULT_PRIMARY_FIELD,
    VALENCY_HUB_URL,
    VALENCY_SUBMIT_URL,
    VALENCY_TOKENS_URL,
    ValencyApiError,
    build_valency_bundle,
    draft_valency_analysis,
    extract_source_facts,
    get_valency_publisher,
    normalize_license,
    parse_valency_work_ref,
)
from ..base import BaseHandler
from .analysis import post_analysis
from .gcn_circular_auth import load_or_refresh_user_gcn_token
from .public_pages.public_source_page import (
    get_classifications,
    get_photometry,
    get_spectroscopy,
)
from .source import get_source

_, cfg = load_env()
log = make_log("api/source_publication_report")

VALENCY_ANNOTATION_PREFIX = "valency:"
_RELEVANT_HUMAN_COMMENT_RE = re.compile(
    r"\b(?:gcn|grb\s*\d{6}[a-z]?|astronote|tnsan|atel|icecube|lvk|ligo|afterglow)\b"
    r"|gcn\.nasa\.gov/circulars/|wis-tns\.org/astronotes/|astronomerstelegram\.org/",
    re.IGNORECASE,
)


def peak_photometry(session, obj_id, group_ids, *, as_of_dt: datetime | None = None):
    stmt = Photometry.select(session.user_or_token, mode="read").where(
        Photometry.obj_id == obj_id,
        Photometry.mag.isnot(None),
        Photometry.origin.is_distinct_from(REDUCED_IMAGE_ORIGIN),
    )
    if group_ids:
        stmt = stmt.where(Photometry.groups.any(Group.id.in_(group_ids)))
    if as_of_dt is not None:
        stmt = stmt.where(Photometry.created_at <= as_of_dt)
    sub = stmt.subquery()
    n_det = session.scalar(sa.select(sa.func.count(sa.distinct(sub.c.id))))
    if not n_det:
        return None, None, 0
    brightest = session.scalars(stmt.order_by(Photometry.flux.desc()).limit(1)).first()
    return float(brightest.mag), brightest.filter, n_det


def top_classification(classifications):
    ranked = sorted(
        (c for c in classifications if c.get("classification")),
        key=lambda c: (
            bool(c.get("ml")),
            -(c["probability"] if c.get("probability") is not None else -1.0),
        ),
    )
    return ranked[0]["classification"] if ranked else None


class PublicationAuthor(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    given_names: str | None = None
    family_name: str | None = None
    appears_as: str | None = None
    email: str | None = None
    orcid: str | None = None
    affiliation: str | None = None
    me: bool | None = None


class PublicationDraftOverrides(BaseModel):
    """Optional astronomer edits applied on top of (or instead of) an AI draft."""

    model_config = ConfigDict(extra="forbid")

    title: str
    abstract: str
    sections: dict[str, str] = Field(default_factory=dict)
    keywords: list[str] = Field(default_factory=list)
    version_notes: str | None = None
    draft_mode: Literal["assistant", "template", "edited"] = "edited"
    assistant_model: str | None = None
    machine_contribution: dict[str, Any] | None = None


class SourcePublicationReportPostBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "draft",
        "review",
        "export",
        "dry_run",
        "publish",
        "submit_gcn",
        "record_astronote",
        "record_atel",
        "resolve_integrity",
    ] = "draft"
    group_ids: list[int] = Field(default_factory=list)
    stream_ids: list[int] = Field(default_factory=list)
    include_photometry: bool = True
    include_spectroscopy: bool = True
    include_classifications: bool = True
    include_summary: bool = True
    include_gcn_events: bool = True
    include_analyses: bool = True
    include_analysis_plots: bool = True
    include_agent_comments: bool = True
    include_literature: bool | None = None
    hub_works_only: bool = False
    extra_references: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Optional extra verified papers (e.g. from search_literature / find_similar_papers) to merge into the bibliography.",
    )
    analog_query: str | None = Field(
        default=None,
        description="Optional physical-analog literature query (e.g. 'relativistic jetted TDE fast blue optical transient').",
    )
    astronote_archetype: Literal[
        "auto", "fast_transient", "classification", "followup"
    ] = "auto"
    source_group: str | None = Field(
        default=None,
        description="Optional TNS Source Group attribution (e.g. 'ZTF') when formatting a TNS AstroNote.",
    )
    fetch_live_tns_astronotes: bool = Field(
        default=False,
        description="Fetch public TNS AstroNotes linked on wis-tns.org for this source's IAU TNS name.",
    )
    astronote_ref: str | None = Field(
        default=None,
        description="Published TNS AstroNote ID or URL (e.g. '2026-142' or 'https://www.wis-tns.org/astronotes/astronote/2026-142') for action='record_astronote'.",
    )
    atel_ref: str | None = Field(
        default=None,
        description="Published ATel number or URL (e.g. '17123', 'ATel #17123', or 'https://www.astronomerstelegram.org/?read=17123') for action='record_atel'.",
    )
    atel_wavebands: list[str] = Field(
        default_factory=list,
        description="Optional ATel Waveband checkboxes override (defaults to inferred bands).",
    )
    atel_subjects: list[str] = Field(
        default_factory=list,
        description="Optional ATel Object/Subject checkboxes override (defaults to inferred subjects).",
    )
    atel_link_url: str | None = Field(
        default=None,
        description="Optional Link URL highlighted at the bottom of an ATel.",
    )
    atel_link_title: str | None = Field(
        default=None,
        description="Optional Link Title describing atel_link_url.",
    )
    include_lightcurve_plot: bool = True
    include_color_panel: bool = True
    include_cutout_plot: bool = True
    include_phase_space_plot: bool = True
    trigger_service_ids: list[int] = Field(
        default_factory=list,
        description="Optional SkyPortal AnalysisService IDs to trigger on demand for this source.",
    )
    use_assistant: bool = True
    author_notes: str | None = None
    acknowledgments: str | None = None
    license: str = "CC-BY-4.0"
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD
    secondary_fields: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    authors: list[PublicationAuthor] = Field(default_factory=list)
    draft_override: PublicationDraftOverrides | None = None
    target_work_id: str | None = Field(
        default=None,
        description="Optional Valency work UUID (or hub.valency.io URL) to submit a new revision against.",
    )
    submission_id: str | None = Field(
        default=None,
        description="Pending Valency submission UUID (for action='resolve_integrity').",
    )
    finding_id: str | None = Field(
        default=None,
        description="Open Valency integrity finding UUID (for action='resolve_integrity').",
    )
    integrity_answer: Literal["new_version", "different_work"] | None = Field(
        default=None,
        description="Answer to an open Valency duplicate-work prompt (for action='resolve_integrity').",
    )
    integrity_note: str | None = Field(
        default=None,
        description="Optional explanation note required when integrity_answer='different_work'.",
    )
    hub_token: str | None = Field(
        default=None,
        description="Optional per-request Valency Hub CLI personal access token (never logged or stored).",
    )
    gcn_access_token: str | None = Field(
        default=None,
        description="Optional per-request NASA GCN OAuth2 user Bearer token (scope gcn.nasa.gov/circular-submitter; never logged or stored).",
    )
    include_curated_references: bool = True
    as_of: str | None = Field(
        default=None,
        description="Optional ISO UTC historical-replay cutoff; excludes photometry, spectroscopy, classifications, analyses, comments, and annotations ingested (created_at) after this timestamp.",
    )
    review_channel: Literal["valency", "astronote", "gcn_circular", "atel"] = "valency"
    review_mode: Literal["off", "advisory", "gate"] | None = None
    run_agentic_review: bool = False
    auto_revise: bool = False
    override_review: bool = False
    override_reason: str | None = None
    post_comment: bool = True


class SourcePublicationCheckPostBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="The draft's title or subject line.")
    text: str = Field(
        min_length=1,
        description="The draft's text about this source, without the title.",
    )
    channel: Literal["gcn_circular", "astronote"] = Field(
        default="gcn_circular", description="What the draft is for."
    )
    dateobs: str | None = Field(
        default=None,
        description=(
            "The GCN event the draft reports on. Its aliases, circulars and error "
            "circles are checked even if the source is not confirmed for it."
        ),
    )
    as_of: str | None = Field(
        default=None,
        description=(
            "ISO 8601 UTC cutoff for a historical replay: only records ingested "
            "by then count."
        ),
    )


class PublicationRecordPutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_ref: str = Field(
        description="Valency Hub work ID (W_...), vlnc: permalink, UUID, or hub.valency.io URL."
    )
    title: str | None = None
    license: str | None = None
    draft_mode: str | None = None
    assistant_model: str | None = None
    group_ids: list[int] = Field(default_factory=list)
    post_comment: bool = True


def _default_authors(user: User) -> list[dict[str, Any]]:
    entry: dict[str, Any] = {"me": True}
    if getattr(user, "first_name", None):
        entry["given_names"] = user.first_name
    if getattr(user, "last_name", None):
        entry["family_name"] = user.last_name
    full_name = (
        " ".join(part for part in (user.first_name, user.last_name) if part).strip()
        or user.username
    )
    entry["name"] = full_name
    if getattr(user, "contact_email", None):
        entry["email"] = user.contact_email
    if getattr(user, "affiliations", None):
        entry["affiliation"] = ", ".join(str(a) for a in user.affiliations if a)
    return [entry]


def _get_public_group(session) -> Group | None:
    public_group_name = cfg.get("misc.public_group_name")
    if not public_group_name:
        return None
    return session.scalar(
        Group.select(session.user_or_token, mode="read").where(
            Group.name == public_group_name
        )
    )


def _get_completed_analyses(
    obj_id: str,
    group_ids: list[int],
    session,
    *,
    include_plots: bool = True,
    as_of_dt: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return latest completed ObjAnalysis results + optional fit plots per service."""
    stmt = (
        ObjAnalysis.select(session.user_or_token, mode="read")
        .where(
            ObjAnalysis.obj_id == obj_id,
            ObjAnalysis.status == "completed",
        )
        .order_by(ObjAnalysis.created_at.desc())
    )
    if group_ids:
        stmt = stmt.where(ObjAnalysis.groups.any(Group.id.in_(group_ids)))
    if as_of_dt is not None:
        stmt = stmt.where(ObjAnalysis.created_at <= as_of_dt)

    rows = session.scalars(stmt).unique().all()
    if not rows:
        return [], []

    svc_ids = {r.analysis_service_id for r in rows if r.analysis_service_id}
    svc_map: dict[int, AnalysisService] = {}
    if svc_ids:
        for svc in session.scalars(
            sa.select(AnalysisService).where(AnalysisService.id.in_(svc_ids))
        ).all():
            svc_map[svc.id] = svc

    seen_keys: set[tuple[int | None, str]] = set()
    seen_runs: set[tuple[int | None, str]] = set()
    out: list[dict[str, Any]] = []
    plots: list[dict[str, Any]] = []
    for row in rows:
        run_key = (
            row.analysis_service_id,
            json.dumps(row.analysis_parameters, sort_keys=True, default=str),
        )
        if run_key in seen_runs:
            continue
        msg = (row.status_message or "").strip()
        results_data: dict[str, Any] = {}
        try:
            if row.has_results_data:
                serialized = row.serialize_results_data()
                if isinstance(serialized, dict):
                    results_data = serialized
        except Exception as exc:
            log(f"Skipping unreadable results for ObjAnalysis {row.id}: {exc}")

        model_lightcurve = None
        model_lightcurves = None
        model_name = None
        try:
            adata = row.data or {}
            if isinstance(adata, dict):
                model_lightcurve = adata.get("model_lightcurve")
                model_lightcurves = adata.get("model_lightcurves")
                model_name = adata.get("model_name")
        except Exception as exc:
            log(f"Skipping unreadable model lightcurve for ObjAnalysis {row.id}: {exc}")

        if (
            not msg
            and not results_data
            and not model_lightcurve
            and not model_lightcurves
        ):
            continue

        analysis_params = (
            dict(row.analysis_parameters)
            if isinstance(row.analysis_parameters, dict)
            else {}
        )
        analysis_params.pop("openai_api_key", None)
        # Preserve distinct model runs under the same service (e.g., Fiesta grouped
        # fit + Redback Arnett + Redback Afterglow), while deduplicating re-runs.
        model_tag = str(
            model_name
            or results_data.get("source")
            or results_data.get("model")
            or analysis_params.get("source")
            or (
                ",".join(sorted(str(s) for s in analysis_params["sources"]))
                if isinstance(analysis_params.get("sources"), list)
                else ""
            )
            or (
                ",".join(sorted(model_lightcurves.keys()))
                if isinstance(model_lightcurves, dict)
                else ""
            )
        ).strip()
        seen_runs.add(run_key)
        dedup_key = (row.analysis_service_id, model_tag)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        svc = svc_map.get(row.analysis_service_id)
        svc_name = (
            svc.display_name or svc.name if svc is not None else "Analysis Service"
        )
        out.append(
            {
                "id": row.id,
                "service_name": svc_name,
                "analysis_type": svc.analysis_type if svc is not None else None,
                "status_message": msg,
                "results": results_data,
                "model_name": model_name,
                "model_lightcurve": model_lightcurve,
                "model_lightcurves": model_lightcurves,
                "analysis_parameters": analysis_params,
                "created_at": (
                    row.created_at.isoformat() if row.created_at is not None else None
                ),
            }
        )

        if include_plots and len(plots) < 3:
            try:
                if row.has_plot_data and row.number_of_analysis_plots > 0:
                    plot_obj = row.get_analysis_plot(0)
                    if plot_obj and plot_obj.get("plot_data") is not None:
                        fmt = str(plot_obj.get("plot_type") or "png").lower()
                        if fmt in ("png", "jpg", "jpeg"):
                            raw_bytes = plot_obj["plot_data"].getvalue()
                            if raw_bytes:
                                caption = (
                                    f"SkyPortal {svc_name} fit output for {obj_id}: {msg}"
                                    if msg
                                    else f"SkyPortal {svc_name} fit output for {obj_id}."
                                )
                                plots.append(
                                    {
                                        "analysis_id": row.id,
                                        "service_name": svc_name,
                                        "format": fmt,
                                        "bytes": raw_bytes,
                                        "caption": caption[:300],
                                    }
                                )
            except Exception as exc:
                log(f"Skipping unreadable plot for ObjAnalysis {row.id}: {exc}")

        if len(out) >= 8:
            break
    return out, plots


def _get_agent_comments(
    obj_id: str,
    group_ids: list[int],
    session,
    *,
    as_of_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return substantive bot/agent synthesis comments plus human GCN/GRB/AstroNote comments."""
    stmt = (
        Comment.select(session.user_or_token, mode="read")
        .where(
            Comment.obj_id == obj_id,
            Comment.bot.is_(True),
        )
        .order_by(Comment.created_at.desc())
        .limit(20)
    )
    if group_ids:
        stmt = stmt.where(Comment.groups.any(Group.id.in_(group_ids)))
    if as_of_dt is not None:
        stmt = stmt.where(Comment.created_at <= as_of_dt)

    rows = session.scalars(stmt).unique().all()
    out: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for row in rows:
        text = (row.text or "").strip()
        origin = (row.origin or "").strip()
        # Skip trivial operational notices ("Uploaded to TNS", "BTSbot save", etc.)
        if origin != "skybot" and len(text) < 80:
            continue
        seen_ids.add(row.id)
        out.append(
            {
                "id": row.id,
                "origin": origin or "bot",
                "text": text,
                "created_at": (
                    row.created_at.isoformat() if row.created_at is not None else None
                ),
            }
        )
        if len(out) >= 3:
            break

    # Also capture recent human comments referencing GCN circulars, GRBs, AstroNotes, or afterglows.
    human_stmt = (
        Comment.select(session.user_or_token, mode="read")
        .where(
            Comment.obj_id == obj_id,
            sa.or_(Comment.bot.is_(False), Comment.bot.is_(None)),
        )
        .order_by(Comment.created_at.desc())
        .limit(25)
    )
    if group_ids:
        human_stmt = human_stmt.where(Comment.groups.any(Group.id.in_(group_ids)))
    if as_of_dt is not None:
        human_stmt = human_stmt.where(Comment.created_at <= as_of_dt)

    human_added = 0
    for row in session.scalars(human_stmt).unique().all():
        if row.id in seen_ids:
            continue
        text = (row.text or "").strip()
        if not text or not _RELEVANT_HUMAN_COMMENT_RE.search(text):
            continue
        seen_ids.add(row.id)
        out.append(
            {
                "id": row.id,
                "origin": (row.origin or "").strip() or "human",
                "text": text,
                "created_at": (
                    row.created_at.isoformat() if row.created_at is not None else None
                ),
            }
        )
        human_added += 1
        if human_added >= 5:
            break
    return out


def _get_catalog_annotations(
    obj_id: str,
    group_ids: list[int],
    session,
    *,
    as_of_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return public-scoped catalog annotations (Legacy Survey, WISE, Gaia, PS1, ORACLE)."""
    stmt = (
        Annotation.select(session.user_or_token, mode="read")
        .where(
            Annotation.obj_id == obj_id,
            ~Annotation.origin.like(f"{VALENCY_ANNOTATION_PREFIX}%"),
        )
        .order_by(Annotation.modified.desc())
        .limit(30)
    )
    if group_ids:
        stmt = stmt.where(Annotation.groups.any(Group.id.in_(group_ids)))
    if as_of_dt is not None:
        stmt = stmt.where(Annotation.created_at <= as_of_dt)
    rows = session.scalars(stmt).unique().all()
    return [
        {"origin": r.origin, "data": r.data}
        for r in rows
        if isinstance(r.data, dict) and r.data
    ]


def _get_thumbnails(obj_id: str, session) -> list[dict[str, Any]]:
    """Return Thumbnail metadata (including local file_uri) for cutout rendering."""
    rows = (
        session.scalars(
            Thumbnail.select(session.user_or_token, mode="read")
            .where(Thumbnail.obj_id == obj_id)
            .order_by(Thumbnail.created_at.desc())
        )
        .unique()
        .all()
    )
    return [
        {
            "type": r.type,
            "file_uri": r.file_uri,
            "public_url": r.public_url,
            "survey": r.survey,
            "observed_at": (
                r.observed_at.isoformat() if r.observed_at is not None else None
            ),
        }
        for r in rows
    ]


def _get_confirmed_gcn_events(
    obj_id: str,
    source: dict[str, Any],
    session,
    *,
    as_of_dt: datetime | None = None,
    extra_dateobs: list[datetime] = (),
) -> list[dict[str, Any]]:
    """Return confirmed GCN events, plus any in extra_dateobs, enriched with
    GcnProperty, GcnEventExtraction, and Localization metadata."""
    gcn_obj_stmt = sa.select(GcnEventObj.dateobs).where(
        GcnEventObj.obj_id == obj_id,
        GcnEventObj.status == "confirmed",
    )
    if as_of_dt is not None:
        gcn_obj_stmt = gcn_obj_stmt.where(GcnEventObj.created_at <= as_of_dt)
    confirmed_dateobs = list(session.scalars(gcn_obj_stmt).all())
    confirmed_dateobs += [d for d in extra_dateobs if d not in confirmed_dateobs]
    if not confirmed_dateobs:
        return []

    confirmed_set = set(confirmed_dateobs)
    fallback_by_dateobs = {
        g.get("dateobs"): g
        for g in (source.get("gcn_crossmatch") or [])
        if g.get("dateobs") in confirmed_set
    }

    rows = (
        session.scalars(
            GcnEvent.select(session.user_or_token, mode="read")
            .options(
                undefer(GcnEvent.circulars),
                selectinload(GcnEvent.properties),
                selectinload(GcnEvent.extractions),
                selectinload(GcnEvent._tags),
                selectinload(GcnEvent.localizations),
            )
            .where(GcnEvent.dateobs.in_(confirmed_dateobs))
            .order_by(GcnEvent.dateobs.asc())
        )
        .unique()
        .all()
    )

    enriched: list[dict[str, Any]] = []
    seen_dates: set[Any] = set()
    for ev in rows:
        seen_dates.add(ev.dateobs)
        merged_props: dict[str, Any] = {}
        for prop in ev.properties or []:
            if as_of_dt is not None and not is_record_at_or_before(
                getattr(prop, "created_at", None), as_of_dt
            ):
                continue
            if isinstance(prop.data, dict):
                merged_props.update(prop.data)
        extractions_list: list[dict[str, Any]] = []
        for ext in ev.extractions or []:
            if as_of_dt is not None and not is_record_at_or_before(
                getattr(ext, "created_at", None), as_of_dt
            ):
                continue
            if isinstance(ext.data, dict):
                extractions_list.append(
                    {
                        "origin": ext.origin,
                        "circular_id": ext.circular_id,
                        "data": ext.data,
                    }
                )
        loc_list: list[dict[str, Any]] = []
        for loc in sorted(
            ev.localizations or [],
            key=lambda x: x.created_at or datetime.min,
            reverse=True,
        ):
            if as_of_dt is not None and not is_record_at_or_before(
                getattr(loc, "created_at", None), as_of_dt
            ):
                continue
            loc_list.append(
                {
                    "localization_name": loc.localization_name,
                    "created_at": (
                        loc.created_at.isoformat()
                        if loc.created_at is not None
                        else None
                    ),
                }
            )
        fallback = fallback_by_dateobs.get(ev.dateobs) or {}
        tags = list(getattr(ev, "tags", None) or fallback.get("tags") or [])
        aliases = list(getattr(ev, "aliases", None) or fallback.get("aliases") or [])
        enriched.append(
            {
                "dateobs": ev.dateobs,
                "trigger_id": ev.trigger_id,
                "tags": tags,
                "aliases": aliases,
                "properties": merged_props,
                "circulars": dict(ev.circulars or {}),
                "extractions": extractions_list,
                "localizations": loc_list,
            }
        )

    for dt, g in fallback_by_dateobs.items():
        if dt not in seen_dates:
            enriched.append(g)
    return enriched


def _list_available_analysis_services(obj_id: str, session) -> list[dict[str, Any]]:
    """Return enabled AnalysisServices accessible to the user, noting which already ran."""
    completed_ids = set(
        session.scalars(
            ObjAnalysis.select(session.user_or_token, mode="read")
            .with_only_columns(ObjAnalysis.analysis_service_id)
            .where(
                ObjAnalysis.obj_id == obj_id,
                ObjAnalysis.status == "completed",
            )
        ).all()
    )
    services = (
        session.scalars(
            AnalysisService.select(session.user_or_token, mode="read")
            .where(AnalysisService.enabled.is_(True))
            .order_by(AnalysisService.display_name.asc(), AnalysisService.name.asc())
        )
        .unique()
        .all()
    )
    out: list[dict[str, Any]] = []
    for svc in services[:40]:
        out.append(
            {
                "id": svc.id,
                "name": svc.name,
                "display_name": svc.display_name or svc.name,
                "analysis_type": svc.analysis_type,
                "input_data_types": list(svc.input_data_types or []),
                "already_completed": svc.id in completed_ids,
            }
        )
    return out


def _trigger_analysis_services(
    obj_id: str,
    service_ids: list[int],
    user: User,
    target_groups: list[Group],
    session,
) -> list[dict[str, Any]]:
    """Trigger requested SkyPortal AnalysisServices on demand for obj_id."""
    triggered: list[dict[str, Any]] = []
    if not service_ids:
        return triggered
    services = (
        session.scalars(
            AnalysisService.select(session.user_or_token, mode="read").where(
                AnalysisService.id.in_(service_ids),
                AnalysisService.enabled.is_(True),
            )
        )
        .unique()
        .all()
    )
    for svc in services[:5]:
        svc_label = svc.display_name or svc.name
        try:
            analysis_id = post_analysis(
                "obj",
                obj_id,
                user,
                user,
                target_groups,
                svc,
                session,
                analysis_parameters={},
                show_parameters=True,
                show_plots=True,
            )
            triggered.append(
                {
                    "service_id": svc.id,
                    "service_name": svc_label,
                    "analysis_id": analysis_id,
                    "status": "queued",
                }
            )
        except Exception as exc:
            log(f"On-demand analysis trigger failed for {obj_id}/{svc_label}: {exc}")
            triggered.append(
                {
                    "service_id": svc.id,
                    "service_name": svc_label,
                    "analysis_id": None,
                    "status": "error",
                    "message": str(exc)[:200],
                }
            )
    return triggered


def _fetch_literature_with_analogs(
    obj_id: str,
    source: dict[str, Any],
    classifications: list[dict[str, Any]],
    *,
    analog_query: str | None = None,
    hub_works_only: bool = False,
) -> list[dict[str, Any]]:
    """Retrieve direct object papers + physical-analog literature via Valency Bond."""
    top_cls = classifications[0].get("classification") if classifications else None
    direct_query = " ".join(
        str(part) for part in (source.get("tns_name"), obj_id, top_cls) if part
    )
    papers: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(items: list[dict[str, Any]]) -> None:
        for p in items:
            key = (
                str(p.get("arxiv_id") or "").strip().lower()
                or str(p.get("valency_id") or "").strip().lower()
                or str(p.get("title") or "").strip().lower()
            )
            if key and key not in seen:
                seen.add(key)
                papers.append(p)

    if direct_query.strip():
        _add(
            search_valency_papers(
                cfg,
                direct_query,
                mode="semantic",
                limit=5,
                hub_works_only=hub_works_only,
                include_abstract=True,
            )
        )

    # Expand with physical-analog search when explicitly requested or when few
    # direct papers exist for a newly discovered transient.
    eff_analog = (analog_query or "").strip()
    if not eff_analog and len(papers) < 3 and top_cls:
        eff_analog = (
            f"{top_cls} optical transient light curve spectroscopy physical mechanism"
        )
    if eff_analog:
        try:
            _add(
                search_valency_papers(
                    cfg,
                    eff_analog,
                    mode="semantic",
                    limit=4,
                    hub_works_only=hub_works_only,
                    include_abstract=True,
                )
            )
        except Exception as exc:
            log(f"Valency analog search skipped for {obj_id}: {exc}")

    # If we found an arXiv seed paper and still have room, pull similar papers.
    if len(papers) < 5:
        seed_arxiv = next(
            (p.get("arxiv_id") for p in papers if p.get("arxiv_id")), None
        )
        if seed_arxiv:
            try:
                _add(
                    find_similar_valency_papers(
                        cfg,
                        str(seed_arxiv),
                        limit=3,
                        include_abstract=True,
                    )
                )
            except Exception as exc:
                log(f"Valency similar-paper expansion skipped for {obj_id}: {exc}")

    return papers[:6]


def _resolve_target_groups(
    session, obj_id: str, requested_ids: list[int]
) -> list[Group]:
    if requested_ids:
        return (
            session.scalars(
                Group.select(session.user_or_token, mode="read").where(
                    Group.id.in_(requested_ids)
                )
            )
            .unique()
            .all()
        )
    source_group_ids = session.scalars(
        sa.select(Source.group_id).where(
            Source.obj_id == obj_id, Source.active.is_(True)
        )
    ).all()
    if not source_group_ids:
        return []
    return (
        session.scalars(
            Group.select(session.user_or_token, mode="read").where(
                Group.id.in_(source_group_ids)
            )
        )
        .unique()
        .all()
    )


def _derive_draft_status(
    review: dict[str, Any] | None,
    *,
    published_status: str | None = None,
) -> str:
    if published_status == "finalized":
        return "published"
    if not review:
        return "draft"
    verdict = str(review.get("verdict") or "").lower()
    if verdict == "block":
        return "blocked"
    if verdict == "revise":
        return "needs_revision"
    return "approved"


_VERDICT_RANK = {"approve": 0, "revise": 1, "block": 2}


def _merge_referee_review(
    review: dict[str, Any], referee_review: dict[str, Any]
) -> dict[str, Any]:
    merged = {
        **review,
        "agentic_error": referee_review.get("agentic_error"),
        "revisions_applied": referee_review.get("revisions_applied", 0),
        "review_history": referee_review.get("review_history") or [],
    }
    if not referee_review.get("agentic_ran"):
        return merged
    findings = [
        *review["findings"],
        *(f for f in referee_review["findings"] if f.get("source") == "agentic"),
    ]
    verdict = max(review["verdict"], referee_review["verdict"], key=_VERDICT_RANK.get)
    return {
        **merged,
        "verdict": verdict,
        "passed": verdict == "approve",
        "agentic_ran": True,
        "reviewer_model": referee_review.get("reviewer_model"),
        "summary": referee_review.get("summary") or review.get("summary"),
        "counts": {
            sev: sum(1 for f in findings if f.get("severity") == sev)
            for sev in ("blocker", "major", "minor")
        },
        "findings": findings,
        "auto_fixable": referee_review.get("auto_fixable", False),
        "revision_instructions": referee_review.get("revision_instructions") or "",
    }


def _draft_record_group_ids(user: User, group_ids: list[int]) -> list[int]:
    if group_ids:
        return list(dict.fromkeys(group_ids))
    single_user_group = user.single_user_group
    return [single_user_group.id] if single_user_group is not None else []


def _draft_record_groups(session, group_ids: list[int]) -> list[Group]:
    groups = (
        session.scalars(
            Group.select(session.user_or_token, mode="read").where(
                Group.id.in_(group_ids)
            )
        )
        .unique()
        .all()
    )
    if not groups or {g.id for g in groups} != set(group_ids):
        raise ValueError(f"Cannot find one or more groups with IDs: {group_ids}.")
    return list(groups)


def _publication_draft_annotation(session, user: User, obj_id: str, channel: str):
    return session.scalar(
        Annotation.select(session.user_or_token, mode="update").where(
            Annotation.obj_id == obj_id,
            Annotation.origin == f"{PUBLICATION_DRAFT_PREFIX}{channel}:{user.id}",
        )
    )


def _save_publication_draft_record(
    session,
    user: User,
    obj_id: str,
    channel: str,
    draft: dict[str, Any],
    review: dict[str, Any] | None,
    review_gate: dict[str, Any] | None,
    *,
    status: str,
    group_ids: list[int],
    work_id: str | None = None,
    url: str | None = None,
    gcn_submission: dict[str, Any] | None = None,
    astronote_submission: dict[str, Any] | None = None,
    atel_submission: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist the user's latest source draft and review state on an Annotation for the status page."""
    groups = _draft_record_groups(session, group_ids)
    record = {
        "scope": "source",
        "resource_id": obj_id,
        "obj_id": obj_id,
        "channel": channel,
        "title": draft.get("title") or obj_id,
        "status": status,
        "draft": draft,
        "review": review,
        "review_gate": review_gate,
        "work_id": work_id,
        "url": url,
        "updated_by": user.username,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if gcn_submission is not None:
        record["gcn_submission"] = gcn_submission
    if astronote_submission is not None:
        record["astronote_submission"] = astronote_submission
    if atel_submission is not None:
        record["atel_submission"] = atel_submission

    existing = _publication_draft_annotation(session, user, obj_id, channel)
    if existing is not None:
        prev = existing.data if isinstance(existing.data, dict) else {}
        record = {
            **prev,
            **record,
            "work_id": work_id or prev.get("work_id"),
            "url": url or prev.get("url"),
        }
        existing.data = record
        existing.groups = groups
    else:
        session.add(
            Annotation(
                obj_id=obj_id,
                origin=f"{PUBLICATION_DRAFT_PREFIX}{channel}:{user.id}",
                data=record,
                author_id=user.id,
                groups=groups,
            )
        )
    session.commit()
    return record


def _find_publication_annotation(session, obj_id: str, work_id: str):
    return session.scalar(
        sa.select(Annotation).where(
            Annotation.obj_id == obj_id,
            Annotation.origin == f"{VALENCY_ANNOTATION_PREFIX}{work_id}",
        )
    )


def _record_publication(
    session,
    user: User,
    obj_id: str,
    parsed_ref: dict[str, Any],
    *,
    title: str | None = None,
    license_name: str | None = None,
    draft_mode: str | None = None,
    assistant_model: str | None = None,
    submission_id: str | None = None,
    status: str | None = None,
    archive_sha256: str | None = None,
    version_notes: str | None = None,
    group_ids: list[int] | None = None,
    post_comment: bool = True,
) -> dict[str, Any]:
    origin = f"{VALENCY_ANNOTATION_PREFIX}{parsed_ref['work_id']}"
    target_groups = _resolve_target_groups(session, obj_id, group_ids or [])
    target_group_ids = [g.id for g in target_groups]
    now_iso = datetime.now(UTC).isoformat()

    ann_session = new_session()
    try:
        record, is_update, version = _upsert_publication_annotation(
            ann_session,
            user,
            obj_id,
            origin,
            parsed_ref,
            target_group_ids,
            now_iso,
            title=title,
            license_name=license_name,
            draft_mode=draft_mode,
            assistant_model=assistant_model,
            submission_id=submission_id,
            status=status,
            archive_sha256=archive_sha256,
            version_notes=version_notes,
        )
        ann_session.commit()
    finally:
        ann_session.close()

    if post_comment and target_groups:
        title_part = f' "{record["title"]}"' if record.get("title") else ""
        if status == "finalized":
            verb = (
                f"Submitted v{version} draft update of"
                if is_update
                else "Submitted draft analysis"
            )
        else:
            verb = "Recorded Valency Hub analysis"
        comment_text = (
            f"{verb}{title_part} on Valency Hub: "
            f"[{parsed_ref['permalink_id']}]({parsed_ref['url']})"
        )
        session.add(
            Comment(
                obj_id=obj_id,
                text=comment_text,
                author=user,
                groups=target_groups,
                bot=False,
            )
        )

    session.commit()
    obj_key = session.scalar(sa.select(Obj.internal_key).where(Obj.id == obj_id))
    Flow().push("*", "skyportal/REFRESH_SOURCE", payload={"obj_key": obj_key})
    return record


def _upsert_publication_annotation(
    ann_session,
    user: User,
    obj_id: str,
    origin: str,
    parsed_ref: dict[str, Any],
    target_group_ids: list[int],
    now_iso: str,
    *,
    title: str | None,
    license_name: str | None,
    draft_mode: str | None,
    assistant_model: str | None,
    submission_id: str | None,
    status: str | None,
    archive_sha256: str | None,
    version_notes: str | None,
) -> tuple[dict[str, Any], bool, Any]:
    existing = _find_publication_annotation(ann_session, obj_id, parsed_ref["work_id"])
    prev_data = (
        existing.data
        if (existing is not None and isinstance(existing.data, dict))
        else {}
    )
    prev_revisions = list(prev_data.get("revisions") or [])
    prev_version = prev_data.get("version") or (
        len(prev_revisions) if prev_revisions else 0
    )
    is_update = existing is not None
    version = parsed_ref.get("version") or (int(prev_version) + 1 if is_update else 1)

    revision_entry = {
        "version": version,
        "submission_id": submission_id,
        "url": parsed_ref["url"],
        "status": status,
        "archive_sha256": archive_sha256,
        "version_notes": version_notes,
        "recorded_by": user.username,
        "recorded_at": now_iso,
    }
    if (
        not prev_revisions
        or prev_revisions[-1].get("submission_id") != submission_id
        or submission_id is None
    ):
        prev_revisions.append(revision_entry)

    record = {
        "work_id": parsed_ref["work_id"],
        "version": version,
        "permalink_id": parsed_ref["permalink_id"],
        "url": parsed_ref["url"],
        "submission_id": submission_id,
        "status": status,
        "title": title or prev_data.get("title"),
        "license": license_name or prev_data.get("license"),
        "draft_mode": draft_mode or prev_data.get("draft_mode"),
        "assistant_model": assistant_model,
        "archive_sha256": archive_sha256,
        "version_notes": version_notes,
        "revisions": prev_revisions[-20:],
        "recorded_by": user.username,
        "recorded_at": now_iso,
    }

    new_groups = (
        ann_session.scalars(sa.select(Group).where(Group.id.in_(target_group_ids)))
        .unique()
        .all()
        if target_group_ids
        else []
    )
    if existing is not None:
        existing.data = {**prev_data, **record}
        existing.groups = list(
            {g.id: g for g in [*existing.groups, *new_groups]}.values()
        )
    else:
        ann_session.add(
            Annotation(
                obj_id=obj_id,
                origin=origin,
                data=record,
                author_id=user.id,
                groups=new_groups,
            )
        )
    return record, is_update, version


def _normalize_override(override: PublicationDraftOverrides) -> dict[str, Any]:
    sections = {
        key: (override.sections.get(key) or "").strip()
        for key, _heading in SECTION_ORDER
    }
    mc = override.machine_contribution
    if mc is None:
        if override.assistant_model:
            mc = {
                "used_ai": True,
                "statement": (
                    f"Initial prose draft generated via SkyPortal Assistant ({override.assistant_model}) "
                    "and edited by the authors."
                ),
                "tools": [
                    {
                        "name": f"SkyPortal Assistant ({override.assistant_model})",
                        "roles": list(DEFAULT_AI_CREDIT_ROLES),
                    }
                ],
            }
        else:
            mc = {
                "used_ai": False,
                "statement": "Drafted and edited by the authors without AI generation.",
                "tools": [],
            }
    return {
        "title": override.title.strip(),
        "abstract": override.abstract.strip(),
        "sections": sections,
        "keywords": [k.strip() for k in override.keywords if k.strip()],
        "version_notes": (override.version_notes or "").strip()
        or "Initial public analysis exported from SkyPortal.",
        "draft_mode": override.draft_mode,
        "assistant_model": override.assistant_model,
        "machine_contribution": mc,
    }


class SourcePublicationReportHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str):
        """
        ---
        summary: Retrieve Valency Hub publishing status and recorded works for a source
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        valency_cfg = cfg.get("app.valency") or {}
        assistant_cfg = cfg.get("app.assistant") or {}
        publisher = get_valency_publisher(
            cfg, allow_global_token=self.current_user.is_system_admin
        )

        with self.Session() as session:
            obj = session.scalar(
                Obj.select(session.user_or_token, mode="read").where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Source not found", status=404)

            anns = (
                session.scalars(
                    Annotation.select(session.user_or_token, mode="read")
                    .where(
                        Annotation.obj_id == obj_id,
                        Annotation.origin.like(f"{VALENCY_ANNOTATION_PREFIX}%"),
                    )
                    .order_by(Annotation.modified.desc())
                )
                .unique()
                .all()
            )
            publications = [ann.data for ann in anns if isinstance(ann.data, dict)]
            public_group = _get_public_group(session)
            public_group_id = public_group.id if public_group is not None else None
            public_group_name = (
                public_group.name
                if public_group is not None
                else cfg.get("misc.public_group_name")
            )
            available_analysis_services = _list_available_analysis_services(
                obj_id, session
            )

        try:
            default_license = normalize_license(valency_cfg.get("default_license"))
        except ValueError:
            default_license = "CC-BY-4.0"

        return self.success(
            data={
                "obj_id": obj_id,
                "publications": publications,
                "available_analysis_services": available_analysis_services,
                "assistant_enabled": assistant_enabled(cfg),
                "assistant_model": assistant_cfg.get("model") or None,
                "literature_search_enabled": valency_search_enabled(cfg),
                "public_group_id": public_group_id,
                "public_group_name": public_group_name,
                "publisher_mode": publisher.mode,
                "direct_publish_enabled": publisher.direct_publish_enabled,
                "hub_url": valency_cfg.get("hub_url") or VALENCY_HUB_URL,
                "submit_url": valency_cfg.get("submit_url") or VALENCY_SUBMIT_URL,
                "tokens_url": VALENCY_TOKENS_URL,
                "default_license": default_license,
                "default_primary_field": valency_cfg.get("default_primary_field")
                or VALENCY_DEFAULT_PRIMARY_FIELD,
            }
        )

    @permissions(["Manage sources"])
    async def post(self, obj_id: str, *, body: SourcePublicationReportPostBody = None):
        """
        ---
        summary: Draft, export, dry-run validate, or submit a GCN-style draft to Valency Hub (CLI v1)
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(SourcePublicationReportPostBody)
        if (
            body.action in ("publish", "resolve_integrity")
            and body.review_channel != "valency"
        ):
            return self.error(
                f"action='{body.action}' submits to Valency Hub and requires review_channel='valency'.",
                status=400,
            )
        if body.action == "submit_gcn" and body.draft_override is None:
            return self.error(
                "action='submit_gcn' requires draft_override with the reviewed text to post.",
                status=400,
            )
        review_channel = (
            "gcn_circular" if body.action == "submit_gcn" else body.review_channel
        )
        try:
            norm_license = normalize_license(body.license)
        except ValueError as exc:
            return self.error(str(exc), status=400)
        try:
            as_of_dt, _, as_of_iso = parse_as_of_cutoff(body.as_of)
        except Exception as exc:
            return self.error(f"Invalid as_of timestamp: {exc}", status=400)

        async with self.AsyncSession() as session:
            try:
                source = await get_source(
                    obj_id=obj_id,
                    user_id=self.associated_user_object.id,
                    session=session,
                    include_detection_stats=body.include_photometry,
                    include_gcn_crossmatches=body.include_gcn_events,
                )
            except ValueError:
                return self.error("Source not found", status=404)
            if source is None:
                return self.error("Source not found", status=404)

        with self.Session() as session:
            # Default strictly to the sitewide public group (matching TNS/GCN
            # reporting) unless the user explicitly opts into other groups/streams.
            effective_group_ids = list(body.group_ids)
            if not effective_group_ids and not body.stream_ids:
                public_group = _get_public_group(session)
                if public_group is not None:
                    effective_group_ids = [public_group.id]
            record_group_ids = _draft_record_group_ids(
                self.associated_user_object, effective_group_ids
            )
            try:
                _draft_record_groups(session, record_group_ids)
            except ValueError as exc:
                return self.error(str(exc), status=400)

            photometry = (
                get_photometry(
                    obj_id,
                    effective_group_ids,
                    body.stream_ids,
                    session,
                    created_before=as_of_dt,
                    include_reduced=False,
                )
                if body.include_photometry
                else []
            )
            spectroscopy = (
                get_spectroscopy(
                    obj_id, effective_group_ids, session, created_before=as_of_dt
                )
                if body.include_spectroscopy
                else []
            )
            classifications = (
                get_classifications(
                    obj_id, effective_group_ids, session, created_before=as_of_dt
                )
                if body.include_classifications
                else []
            )
            if body.include_analyses:
                analyses, analysis_plots = _get_completed_analyses(
                    obj_id,
                    effective_group_ids,
                    session,
                    include_plots=body.include_analysis_plots,
                    as_of_dt=as_of_dt,
                )
            else:
                analyses, analysis_plots = [], []
            agent_comments = (
                _get_agent_comments(
                    obj_id, effective_group_ids, session, as_of_dt=as_of_dt
                )
                if body.include_agent_comments
                else []
            )
            catalog_annotations = _get_catalog_annotations(
                obj_id, effective_group_ids, session, as_of_dt=as_of_dt
            )
            duplicate_records = colocated_records(
                obj_id,
                source.get("ra"),
                source.get("dec"),
                effective_group_ids,
                session,
                as_of_dt=as_of_dt,
            )
            thumbnails = (
                _get_thumbnails(obj_id, session) if body.include_cutout_plot else []
            )
            triggered_analyses: list[dict[str, Any]] = []
            if body.trigger_service_ids:
                target_groups = _resolve_target_groups(
                    session, obj_id, effective_group_ids
                )
                triggered_analyses = _trigger_analysis_services(
                    obj_id,
                    body.trigger_service_ids,
                    self.associated_user_object,
                    target_groups,
                    session,
                )
            latest_public_page = session.scalar(
                sa.select(PublicSourcePage)
                .where(
                    PublicSourcePage.source_id == obj_id,
                    PublicSourcePage.is_visible.is_(True),
                )
                .order_by(PublicSourcePage.created_at.desc())
                .limit(1)
            )
            public_page_url = (
                f"{get_app_base_url().rstrip('/')}/public/sources/{obj_id}/version/{latest_public_page.hash}"
                if latest_public_page is not None
                else None
            )
            gcn_events = (
                _get_confirmed_gcn_events(obj_id, source, session, as_of_dt=as_of_dt)
                if body.include_gcn_events
                else []
            )

        literature: list[dict[str, Any]] = [
            dict(ref) for ref in body.extra_references if isinstance(ref, dict)
        ]
        should_fetch_lit = (
            valency_search_enabled(cfg)
            if body.include_literature is None
            else bool(body.include_literature and valency_search_enabled(cfg))
        )
        if should_fetch_lit:
            try:
                fetched_lit = await IOLoop.current().run_in_executor(
                    None,
                    lambda: _fetch_literature_with_analogs(
                        obj_id,
                        source,
                        classifications,
                        analog_query=body.analog_query,
                        hub_works_only=body.hub_works_only,
                    ),
                )
                literature.extend(fetched_lit or [])
            except Exception as exc:
                log(f"Valency literature lookup skipped for {obj_id}: {exc}")

        external_astronotes: list[dict[str, Any]] = []
        if body.fetch_live_tns_astronotes and source.get("tns_name"):
            try:
                external_astronotes = await IOLoop.current().run_in_executor(
                    None,
                    lambda: fetch_tns_astronotes_for_object(source.get("tns_name")),
                )
            except Exception as exc:
                log(f"Live TNS AstroNote lookup skipped for {obj_id}: {exc}")

        facts = await IOLoop.current().run_in_executor(
            None,
            lambda: extract_source_facts(
                source,
                photometry=photometry,
                spectroscopy=spectroscopy,
                classifications=classifications,
                gcn_events=gcn_events,
                analyses=analyses,
                agent_comments=agent_comments,
                literature=literature,
                annotations=catalog_annotations,
                external_astronotes=external_astronotes,
                duplicate_records=duplicate_records,
                as_of=as_of_iso,
                include_summary=body.include_summary,
                include_curated_references=body.include_curated_references,
                public_page_url=public_page_url,
            ),
        )

        authors = (
            [a.model_dump(exclude_none=True) for a in body.authors]
            if body.authors
            else _default_authors(self.associated_user_object)
        )
        assistant_cfg = cfg.get("app.assistant") or {}
        valency_cfg = cfg.get("app.valency") or {}
        submit_url = str(valency_cfg.get("submit_url") or VALENCY_SUBMIT_URL)

        normalized_target_work_id: str | None = None
        if body.target_work_id and body.target_work_id.strip():
            raw_target = body.target_work_id.strip()
            try:
                normalized_target_work_id = parse_valency_work_ref(raw_target)[
                    "work_id"
                ]
            except ValueError:
                normalized_target_work_id = raw_target

        updating_work: dict[str, Any] | None = None
        if normalized_target_work_id:
            with self.Session() as session:
                existing_ann = _find_publication_annotation(
                    session, obj_id, normalized_target_work_id
                )
                if existing_ann is not None and isinstance(existing_ann.data, dict):
                    updating_work = existing_ann.data
                else:
                    updating_work = {"work_id": normalized_target_work_id, "version": 1}

        if body.draft_override is not None:
            draft = _normalize_override(body.draft_override)
        elif body.review_channel == "astronote" and (
            not body.use_assistant or not assistant_enabled(cfg)
        ):
            draft = build_astronote_template_draft(
                facts,
                archetype=body.astronote_archetype,
                author_notes=body.author_notes,
            )
        elif body.review_channel == "atel" and (
            not body.use_assistant or not assistant_enabled(cfg)
        ):
            draft = build_atel_template_draft(
                facts,
                author_notes=body.author_notes,
            )
        else:
            effective_notes = body.author_notes
            if body.review_channel == "astronote":
                an_guidance = (
                    "Format as a concise TNS AstroNote (250-550 words, clean prose paragraphs, "
                    "no paper-style Markdown section headers): state discovery UT/MJD, J2000 "
                    "sexagesimal & decimal coordinates + Galactic latitude, AB mag / Milky Way "
                    "extinction convention, last pre-detection upper limit, rise/fade rates & "
                    "duration above half-max, host offset & conditional peak absolute magnitude "
                    "if only photo-z is known, spectroscopic/multi-wavelength follow-up, analog "
                    "comparison (e.g. AT2018cow/AT2020xnd/AT2020mrf/AT2022tsd when relevant), "
                    "and an explicit foreground CV / dwarf nova caveat if featureless without z_spec."
                )
                effective_notes = (
                    f"{an_guidance}\n{body.author_notes}"
                    if body.author_notes
                    else an_guidance
                )
            elif body.review_channel == "atel":
                atel_guidance = (
                    "Format as a concise Astronomer's Telegram (strictly under 3500 characters "
                    "so the HTML body stays < 4000 chars): write a descriptive non-ALL-CAPS title, "
                    "do not put the author list in the body, avoid Markdown headings or forbidden "
                    "HTML tags (IMG/HR/FRAME/APPLET/META), report dates in fractional-day UT "
                    "(e.g. '2025 Dec 5.99 UT') with quantitative AB magnitudes and uncertainties, "
                    "and use ATel auto-link syntax (ATel #NNNNN, GCN #NNNNN, ATYYYYxxx)."
                )
                effective_notes = (
                    f"{atel_guidance}\n{body.author_notes}"
                    if body.author_notes
                    else atel_guidance
                )
            try:
                draft = await IOLoop.current().run_in_executor(
                    None,
                    lambda: draft_valency_analysis(
                        facts,
                        assistant_cfg,
                        use_assistant=body.use_assistant,
                        author_notes=effective_notes,
                        updating_work=updating_work,
                    ),
                )
            except Exception as exc:
                log(f"Valency assistant drafting failed for {obj_id}: {exc}")
                return self.error(f"Assistant drafting failed: {exc}", status=502)

        effective_review_mode = str(
            body.review_mode or valency_cfg.get("review_mode") or "advisory"
        )
        use_agentic_reviewer = bool(
            body.run_agentic_review
            or body.auto_revise
            or body.action == "review"
            or (
                effective_review_mode == "gate"
                and bool(valency_cfg.get("agentic_review_on_gate", True))
            )
        )
        if (
            body.action in ("draft", "review")
            and body.auto_revise
            and effective_review_mode != "off"
        ):
            draft, pre_review = await IOLoop.current().run_in_executor(
                None,
                lambda: review_and_revise_draft(
                    review_channel,
                    draft,
                    facts,
                    assistant_cfg=assistant_cfg,
                    max_revisions=1,
                ),
            )
        else:
            pre_review = None

        try:
            bundle = await IOLoop.current().run_in_executor(
                None,
                lambda: build_valency_bundle(
                    draft,
                    facts,
                    photometry=photometry,
                    spectroscopy=spectroscopy,
                    thumbnails=thumbnails,
                    analyses=analyses,
                    analysis_plots=analysis_plots,
                    authors=authors,
                    license_name=norm_license,
                    primary_field=body.primary_field,
                    secondary_fields=body.secondary_fields,
                    topics=body.topics,
                    acknowledgments=body.acknowledgments,
                    include_lightcurve_plot=body.include_lightcurve_plot,
                    include_color_panel=body.include_color_panel,
                    include_cutout_plot=body.include_cutout_plot,
                    include_phase_space_plot=body.include_phase_space_plot,
                    submit_url=submit_url,
                ),
            )
        except Exception as exc:
            log(f"Valency bundle build failed for {obj_id}: {exc}")
            return self.error(f"Failed to build Valency bundle: {exc}", status=400)

        if effective_review_mode != "off":
            review = await IOLoop.current().run_in_executor(
                None,
                lambda: review_publication(
                    review_channel,
                    draft,
                    facts,
                    assistant_cfg=assistant_cfg,
                    use_agentic_reviewer=use_agentic_reviewer and pre_review is None,
                    n_tables=bundle.get("n_tables", 0),
                    n_figures=bundle.get("n_figures", 0),
                ),
            )
            if pre_review is not None:
                review = _merge_referee_review(review, pre_review)
        else:
            review = None
        review_gate = evaluate_review_gate(
            review,
            mode=effective_review_mode,
            override_review=body.override_review,
            override_reason=body.override_reason,
        )

        publisher = get_valency_publisher(
            cfg,
            token_override=body.hub_token,
            allow_global_token=self.current_user.is_system_admin,
        )
        target_flag = (
            f" --target {normalized_target_work_id}"
            if normalized_target_work_id
            else ""
        )
        cli_command = (
            f"unzip {bundle['filename']} -d {bundle['dir_name']} && "
            f"valency submit {bundle['dir_name']}{target_flag}"
        )
        gcn_base_url = str(
            (cfg.get("gcn.circular_submitter") or {}).get("base_url")
            or DEFAULT_GCN_BASE_URL
        )
        gcn_formatted = format_gcn_circular(draft, facts, authors=authors)
        gcn_webform = build_gcn_webform_url(
            gcn_formatted["subject"],
            gcn_formatted["body"],
            base_url=gcn_base_url,
        )
        gcn_circular_payload = {**gcn_formatted, **gcn_webform}
        tns_astronote_payload = format_tns_astronote(
            draft,
            facts,
            authors=authors,
            source_group=body.source_group,
            acknowledgments=body.acknowledgments,
        )
        atel_payload = format_atel(
            draft,
            facts,
            authors=authors,
            email=getattr(self.associated_user_object, "contact_email", None),
            wavebands=body.atel_wavebands or None,
            subjects=body.atel_subjects or None,
            optional_link_url=body.atel_link_url,
            optional_link_title=body.atel_link_title,
        )

        response_data: dict[str, Any] = {
            "obj_id": obj_id,
            "action": body.action,
            "draft": draft,
            "facts": {k: v for k, v in facts.items() if not k.startswith("_")},
            "latex": bundle["latex"],
            "valency_toml": bundle["valency_toml"],
            "metadata": bundle["metadata"],
            "verification": bundle["verification"],
            "review": review,
            "review_gate": review_gate,
            "gcn_circular": gcn_circular_payload,
            "tns_astronote": tns_astronote_payload,
            "atel": atel_payload,
            "filename": bundle["filename"],
            "dir_name": bundle["dir_name"],
            "size_bytes": bundle["size_bytes"],
            "archive_sha256": bundle["tarball"]["sha256"],
            "cli_command": cli_command,
            "has_lightcurve_plot": bundle["has_lightcurve_plot"],
            "has_spectra_plot": bundle["has_spectra_plot"],
            "has_cutout_plot": bundle["has_cutout_plot"],
            "has_phase_space_plot": bundle["has_phase_space_plot"],
            "has_multiwavelength_lc": bundle["has_multiwavelength_lc"],
            "has_broadband_sed": bundle["has_broadband_sed"],
            "analysis_plot_count": bundle["analysis_plot_count"],
            "triggered_analyses": triggered_analyses,
            "publisher_mode": publisher.mode,
            "direct_publish_enabled": publisher.direct_publish_enabled,
        }

        if body.action in ("export", "publish"):
            response_data["bundle_base64"] = base64.b64encode(
                bundle["bundle_bytes"]
            ).decode("ascii")

        if body.action == "submit_gcn":
            if not review_gate["allowed"]:
                return self.error(
                    review_gate["reason"],
                    status=422,
                    data={"review": review, "review_gate": review_gate},
                )
            user = self.associated_user_object
            with self.Session() as session:
                prior = _publication_draft_annotation(
                    session, user, obj_id, review_channel
                )
                prior_data = (
                    prior.data
                    if prior is not None and isinstance(prior.data, dict)
                    else {}
                )
            prior_submission = prior_data.get("gcn_submission")
            if prior_submission and prior_data.get("status") == "published":
                return self.error(
                    "This draft was already submitted as GCN Circular "
                    f"{prior_submission.get('circular_id')}; draft or review it again "
                    "before submitting a new circular.",
                    status=409,
                )
            if review_gate.get("overridden"):
                log(
                    f"Review gate overridden for GCN Circular submission on {obj_id} "
                    f"by {user.username} (user {user.id}): {review_gate.get('override_reason')}"
                )
            token = (body.gcn_access_token or "").strip()
            if not token:
                try:
                    token, _ = await load_or_refresh_user_gcn_token(
                        self.Session, user.id
                    )
                except GcnCircularError as exc:
                    status = exc.status_code if 400 <= exc.status_code < 600 else 401
                    return self.error(str(exc), status=status)
            try:
                gcn_result = await IOLoop.current().run_in_executor(
                    None,
                    lambda: submit_gcn_circular(
                        gcn_circular_payload["subject"],
                        gcn_circular_payload["body"],
                        access_token=token,
                        event_id=gcn_circular_payload.get("event_id"),
                        base_url=gcn_base_url,
                    ),
                )
            except GcnCircularError as exc:
                status = exc.status_code if 400 <= exc.status_code < 600 else 502
                return self.error(str(exc), status=status)
            except requests.exceptions.RequestException as exc:
                log(f"GCN Circular submission failed for {obj_id}: {exc}")
                return self.error(f"GCN Circular submission failed: {exc}", status=502)
            response_data["gcn_submit_result"] = gcn_result
            try:
                with self.Session() as session:
                    _save_publication_draft_record(
                        session,
                        user,
                        obj_id,
                        review_channel,
                        draft,
                        review,
                        review_gate,
                        status="published",
                        group_ids=record_group_ids,
                        url=gcn_result.get("url"),
                        gcn_submission={
                            "circular_id": gcn_result.get("circular_id"),
                            "url": gcn_result.get("url"),
                            "subject": gcn_circular_payload["subject"],
                            "submitted_by": user.username,
                            "submitted_at": datetime.now(UTC).isoformat(),
                            "override_reason": review_gate.get("override_reason"),
                        },
                    )
            except Exception as exc:
                log(
                    f"Failed to persist GCN Circular submission for {obj_id} "
                    f"(user {user.id}): {exc}"
                )
                return self.error(
                    f"GCN Circular {gcn_result.get('circular_id')} was submitted, "
                    f"but saving the draft record failed: {exc}",
                    data=response_data,
                )

        if body.action == "record_astronote":
            if not body.astronote_ref or not body.astronote_ref.strip():
                return self.error(
                    "action='record_astronote' requires astronote_ref (e.g. '2026-142' or wis-tns.org URL).",
                    status=400,
                )
            try:
                parsed_an = parse_tns_astronote_ref(body.astronote_ref)
            except ValueError as exc:
                return self.error(str(exc), status=400)
            user = self.associated_user_object
            an_record = {
                "astronote_id": parsed_an["astronote_id"],
                "url": parsed_an["url"],
                "title": tns_astronote_payload["title"],
                "source_group": tns_astronote_payload["source_group"],
                "recorded_by": user.username,
                "recorded_at": datetime.now(UTC).isoformat(),
            }
            with self.Session() as session:
                _save_publication_draft_record(
                    session,
                    user,
                    obj_id,
                    "astronote",
                    draft,
                    review,
                    review_gate,
                    status="published",
                    group_ids=record_group_ids,
                    work_id=f"AstroNote {parsed_an['astronote_id']}",
                    url=parsed_an["url"],
                    astronote_submission=an_record,
                )
                if body.post_comment:
                    comment_groups = _resolve_target_groups(
                        session, obj_id, record_group_ids
                    )
                    if comment_groups:
                        session.add(
                            Comment(
                                text=(
                                    f"Published TNS AstroNote {parsed_an['astronote_id']}: "
                                    f"{tns_astronote_payload['title']} — {parsed_an['url']}"
                                ),
                                obj_id=obj_id,
                                author=user,
                                groups=comment_groups,
                            )
                        )
                        session.commit()
            response_data["recorded_astronote"] = an_record

        if body.action == "record_atel":
            if not body.atel_ref or not body.atel_ref.strip():
                return self.error(
                    "action='record_atel' requires atel_ref (e.g. '17123', 'ATel #17123', or astronomerstelegram.org URL).",
                    status=400,
                )
            try:
                parsed_atel = parse_atel_ref(body.atel_ref)
            except ValueError as exc:
                return self.error(str(exc), status=400)
            user = self.associated_user_object
            atel_record = {
                "atel_id": parsed_atel["atel_id"],
                "atel_label": parsed_atel["atel_label"],
                "url": parsed_atel["url"],
                "title": atel_payload["title"],
                "wavebands": atel_payload["wavebands"],
                "subjects": atel_payload["subjects"],
                "recorded_by": user.username,
                "recorded_at": datetime.now(UTC).isoformat(),
            }
            with self.Session() as session:
                _save_publication_draft_record(
                    session,
                    user,
                    obj_id,
                    "atel",
                    draft,
                    review,
                    review_gate,
                    status="published",
                    group_ids=record_group_ids,
                    work_id=parsed_atel["atel_label"],
                    url=parsed_atel["url"],
                    atel_submission=atel_record,
                )
                if body.post_comment:
                    comment_groups = _resolve_target_groups(
                        session, obj_id, record_group_ids
                    )
                    if comment_groups:
                        session.add(
                            Comment(
                                text=(
                                    f"Published {parsed_atel['atel_label']}: "
                                    f"{atel_payload['title']} — {parsed_atel['url']}"
                                ),
                                obj_id=obj_id,
                                author=user,
                                groups=comment_groups,
                            )
                        )
                        session.commit()
            response_data["recorded_atel"] = atel_record

        if body.action in ("dry_run", "publish", "resolve_integrity"):
            if body.action == "publish" and not review_gate["allowed"]:
                return self.error(
                    review_gate["reason"],
                    status=422,
                    data={"review": review, "review_gate": review_gate},
                )
            is_dry_run = body.action == "dry_run"
            if (
                body.action in ("dry_run", "resolve_integrity")
                and not publisher.direct_publish_enabled
            ):
                return self.error(
                    "This action requires a Valency Hub CLI token (set app.valency.hub_token or supply hub_token).",
                    status=400,
                )
            if body.action == "resolve_integrity":
                if (
                    not body.submission_id
                    or not body.finding_id
                    or not body.integrity_answer
                ):
                    return self.error(
                        "action='resolve_integrity' requires submission_id, finding_id, and integrity_answer.",
                        status=400,
                    )
            try:
                if body.action == "resolve_integrity":
                    publish_result = await IOLoop.current().run_in_executor(
                        None,
                        lambda: publisher.resolve_integrity(
                            body.submission_id,
                            body.finding_id,
                            body.integrity_answer,
                            bundle,
                            draft,
                            note=body.integrity_note,
                        ),
                    )
                else:
                    publish_result = await IOLoop.current().run_in_executor(
                        None,
                        lambda: publisher.publish(
                            bundle,
                            draft,
                            target_work_id=normalized_target_work_id,
                            dry_run=is_dry_run,
                        ),
                    )
            except ValencyApiError as exc:
                log(f"Valency CLI API error for {obj_id}: {exc.code}")
                status = exc.status_code if 400 <= exc.status_code < 600 else 502
                return self.error(
                    f"Valency Hub ({exc.code}): {exc.message}", status=status
                )
            except Exception as exc:
                log(f"Valency submission failed for {obj_id}: {type(exc).__name__}")
                return self.error(f"Valency submission failed: {exc}", status=502)

            response_data["publish_result"] = publish_result
            if (
                not is_dry_run
                and publish_result.get("status") == "finalized"
                and (publish_result.get("work_id") or publish_result.get("review_url"))
            ):
                # Always key the SkyPortal Annotation by the canonical Valency work_id
                # (not the transient submission_id) so future updates attach to the same paper.
                canonical_work_id = str(
                    publish_result.get("work_id")
                    or normalized_target_work_id
                    or publish_result.get("submission_id")
                )
                review_link = publish_result.get("review_url") or submit_url
                parsed = {
                    "work_id": canonical_work_id,
                    "version": None,
                    "permalink_id": f"valency:{canonical_work_id[:8]}",
                    "url": review_link,
                }
                with self.Session() as session:
                    response_data["recorded_publication"] = _record_publication(
                        session,
                        self.associated_user_object,
                        obj_id,
                        parsed,
                        title=draft["title"],
                        license_name=norm_license,
                        draft_mode=draft.get("draft_mode"),
                        assistant_model=draft.get("assistant_model"),
                        submission_id=publish_result.get("submission_id"),
                        status=publish_result.get("status"),
                        archive_sha256=publish_result.get("archive_sha256"),
                        version_notes=draft.get("version_notes"),
                        group_ids=body.group_ids,
                        post_comment=body.post_comment,
                    )

        if body.action in ("draft", "review", "export", "publish"):
            pub_rec = response_data.get("recorded_publication") or {}
            pub_status = (response_data.get("publish_result") or {}).get("status")
            try:
                with self.Session() as session:
                    _save_publication_draft_record(
                        session,
                        self.associated_user_object,
                        obj_id,
                        review_channel,
                        draft,
                        review,
                        review_gate,
                        status=_derive_draft_status(
                            review, published_status=pub_status
                        ),
                        group_ids=record_group_ids,
                        work_id=pub_rec.get("work_id"),
                        url=pub_rec.get("url"),
                    )
            except Exception as exc:
                log(
                    f"Failed to persist publication draft record for {obj_id} "
                    f"(user {self.associated_user_object.id}): {exc}"
                )
                return self.error(
                    f"Failed to save the draft record: {exc}", data=response_data
                )

        return self.success(data=response_data)

    @permissions(["Manage sources"])
    async def put(self, obj_id: str, *, body: PublicationRecordPutBody = None):
        """
        ---
        summary: Record a published Valency Hub work permalink on a source
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(PublicationRecordPutBody)
        try:
            parsed = parse_valency_work_ref(body.work_ref)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        with self.Session() as session:
            obj = session.scalar(
                Obj.select(session.user_or_token, mode="read").where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Source not found", status=404)

            record = _record_publication(
                session,
                self.associated_user_object,
                obj_id,
                parsed,
                title=body.title,
                license_name=body.license,
                draft_mode=body.draft_mode,
                assistant_model=body.assistant_model,
                group_ids=body.group_ids,
                post_comment=body.post_comment,
            )

        return self.success(data=record)


def _naive_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


class SourcePublicationCheckHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: str, *, body: SourcePublicationCheckPostBody = None):
        """
        ---
        summary: Check a draft circular or AstroNote against a source's records
        description: |
          Runs the deterministic pre-publication checks on a draft without
          saving it or calling a model: redshifts and GRB names the records do
          not support, "within" claims for a source outside an error circle, a
          co-located record holding data this one lacks, and a first detection
          from forced photometry called an alert. Uses every record the caller
          can read.
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
          404:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(SourcePublicationCheckPostBody)
        try:
            as_of_dt, _, as_of_iso = parse_as_of_cutoff(body.as_of)
        except Exception as exc:
            return self.error(f"Invalid as_of timestamp: {exc}", status=400)
        try:
            extra_dateobs = [_naive_utc(body.dateobs)] if body.dateobs else []
        except ValueError as exc:
            return self.error(f"Invalid dateobs: {exc}", status=400)

        async with self.AsyncSession() as session:
            try:
                source = await get_source(
                    obj_id=obj_id,
                    user_id=self.associated_user_object.id,
                    session=session,
                    include_detection_stats=True,
                    include_gcn_crossmatches=True,
                )
            except ValueError:
                source = None
        if source is None:
            return self.error("Source not found", status=404)

        with self.Session() as session:
            photometry = get_photometry(
                obj_id,
                [],
                [],
                session,
                created_before=as_of_dt,
                include_reduced=False,
            )
            spectroscopy = get_spectroscopy(
                obj_id, [], session, created_before=as_of_dt
            )
            classifications = get_classifications(
                obj_id, [], session, created_before=as_of_dt
            )
            analyses, _ = _get_completed_analyses(
                obj_id, [], session, include_plots=False, as_of_dt=as_of_dt
            )
            agent_comments = _get_agent_comments(obj_id, [], session, as_of_dt=as_of_dt)
            catalog_annotations = _get_catalog_annotations(
                obj_id, [], session, as_of_dt=as_of_dt
            )
            duplicate_records = colocated_records(
                obj_id,
                source.get("ra"),
                source.get("dec"),
                [],
                session,
                as_of_dt=as_of_dt,
            )
            gcn_events = _get_confirmed_gcn_events(
                obj_id,
                source,
                session,
                as_of_dt=as_of_dt,
                extra_dateobs=extra_dateobs,
            )

        facts = await IOLoop.current().run_in_executor(
            None,
            lambda: extract_source_facts(
                source,
                photometry=photometry,
                spectroscopy=spectroscopy,
                classifications=classifications,
                gcn_events=gcn_events,
                analyses=analyses,
                agent_comments=agent_comments,
                annotations=catalog_annotations,
                duplicate_records=duplicate_records,
                as_of=as_of_iso,
                include_summary=False,
                include_curated_references=False,
            ),
        )
        findings = run_deterministic_preflight(
            body.channel, {"title": body.title, "body": body.text}, facts
        )
        return self.success(
            data={
                "obj_id": obj_id,
                "findings": findings,
                "n_blockers": sum(f["severity"] == "blocker" for f in findings),
                "n_major": sum(f["severity"] == "major" for f in findings),
                "facts_text": facts.get("facts_text"),
            }
        )
