"""API handler to draft, review, and publish multi-messenger GCN Event reports (GCN Circulars and Valency Hub)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any, Literal

import arrow
import requests
import sqlalchemy as sa
from astropy.time import Time
from pydantic import BaseModel, ConfigDict, Field
from skyportal_py_models.observations import MAX_OBSERVATIONS
from sqlalchemy.orm import joinedload, selectinload, undefer
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.log import make_log

from ...models import (
    ExecutedObservation,
    GcnEvent,
    GcnEventObj,
    GcnReport,
    Group,
    Instrument,
    Localization,
    Obj,
    ObservationPlanRequest,
    Photometry,
)
from ...models.photometry import REDUCED_IMAGE_ORIGIN
from ...utils.assistant import is_enabled as assistant_enabled
from ...utils.atels import (
    build_atel_template_draft,
    format_atel,
    parse_atel_ref,
)
from ...utils.gcn_circulars import (
    DEFAULT_GCN_BASE_URL,
    GcnCircularError,
    build_gcn_webform_url,
    extract_gcn_event_facts,
    format_gcn_circular,
    submit_gcn_circular,
)
from ...utils.paper_corner import search_valency_papers, valency_search_enabled
from ...utils.publication_review import (
    PUBLICATION_DRAFT_PREFIX,
    evaluate_review_gate,
    is_record_at_or_before,
    parse_as_of_cutoff,
    review_and_revise_draft,
    review_publication,
)
from ...utils.valency import (
    DEFAULT_AI_CREDIT_ROLES,
    VALENCY_DEFAULT_PRIMARY_FIELD,
    VALENCY_HUB_URL,
    VALENCY_SUBMIT_URL,
    VALENCY_TOKENS_URL,
    ValencyApiError,
    get_valency_publisher,
    normalize_license,
    parse_valency_work_ref,
)
from ...utils.valency_reports import (
    GCN_SECTION_ORDER,
    build_gcn_valency_bundle,
    draft_gcn_valency_analysis,
)
from ..base import BaseHandler
from .gcn_circular_auth import load_or_refresh_user_gcn_token
from .observation import get_observations
from .public_pages.public_source_page import get_classifications
from .source_publication_report import (
    VALENCY_ANNOTATION_PREFIX,
    PublicationAuthor,
    PublicationDraftOverrides,
    _default_authors,
    _derive_draft_status,
    _get_public_group,
    _merge_referee_review,
    peak_photometry,
    top_classification,
)

_, cfg = load_env()
log = make_log("api/gcn_publication_report")


class GcnPublicationReportPostBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "draft",
        "review",
        "export",
        "dry_run",
        "publish",
        "submit_gcn",
        "record_atel",
        "resolve_integrity",
    ] = "draft"
    group_ids: list[int] = Field(default_factory=list)
    review_channel: Literal["valency", "gcn_circular", "atel"] = "gcn_circular"
    include_rejected: bool = True
    include_executed_observations: bool = True
    circular_archetype: Literal[
        "auto", "discovery", "vetting", "spectroscopy", "icecube"
    ] = "auto"
    collaboration_name: str | None = None
    include_literature: bool | None = None
    hub_works_only: bool = False
    extra_references: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Optional extra verified papers/circulars (e.g. from search_literature) to merge into the bibliography.",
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
    target_work_id: str | None = None
    submission_id: str | None = None
    finding_id: str | None = None
    integrity_answer: Literal["new_version", "different_work"] | None = None
    integrity_note: str | None = None
    hub_token: str | None = None
    gcn_access_token: str | None = None
    atel_ref: str | None = Field(
        default=None,
        description="Published ATel number or URL (e.g. '17123', 'ATel #17123', or astronomerstelegram.org URL) for action='record_atel'.",
    )
    atel_wavebands: list[str] = Field(default_factory=list)
    atel_subjects: list[str] = Field(default_factory=list)
    atel_link_url: str | None = None
    atel_link_title: str | None = None
    include_curated_references: bool = True
    as_of: str | None = Field(
        default=None,
        description="Optional ISO UTC historical-replay cutoff; excludes localizations, extractions, observations, candidates, photometry, and classifications ingested after this timestamp.",
    )
    review_mode: Literal["off", "advisory", "gate"] | None = None
    run_agentic_review: bool = False
    auto_revise: bool = False
    override_review: bool = False
    override_reason: str | None = None


class GcnPublicationRecordPutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_ref: str
    title: str | None = None
    license: str | None = None
    group_id: int | None = None


def _normalize_gcn_override(override: PublicationDraftOverrides) -> dict[str, Any]:
    sections = {
        key: (override.sections.get(key) or "").strip()
        for key, _heading in GCN_SECTION_ORDER
    }
    mc = override.machine_contribution or (
        {
            "used_ai": bool(override.assistant_model),
            "statement": (
                f"Initial GCN follow-up report drafted via SkyPortal Assistant ({override.assistant_model}) "
                "and edited by the authors."
                if override.assistant_model
                else "Drafted and edited by the authors without AI generation."
            ),
            "tools": (
                [
                    {
                        "name": f"SkyPortal Assistant ({override.assistant_model})",
                        "roles": list(DEFAULT_AI_CREDIT_ROLES),
                    }
                ]
                if override.assistant_model
                else []
            ),
        }
    )
    return {
        "title": override.title.strip(),
        "abstract": override.abstract.strip(),
        "sections": sections,
        "keywords": [k.strip() for k in override.keywords if k.strip()],
        "version_notes": (override.version_notes or "").strip()
        or "Initial GCN follow-up report exported from SkyPortal.",
        "draft_mode": override.draft_mode,
        "assistant_model": override.assistant_model,
        "machine_contribution": mc,
    }


def _gcn_draft_record_group_id(user, group_ids: list[int]) -> int | None:
    if len(set(group_ids)) == 1:
        return group_ids[0]
    single_user_group = user.single_user_group
    return single_user_group.id if single_user_group is not None else None


def _gcn_draft_report(session, user, dateobs: datetime, channel: str):
    return session.scalar(
        GcnReport.select(session.user_or_token, mode="update").where(
            GcnReport.dateobs == dateobs,
            GcnReport.report_name == f"{PUBLICATION_DRAFT_PREFIX}{channel}",
            GcnReport.sent_by_id == user.id,
        )
    )


def _save_gcn_draft_record(
    session,
    user,
    dateobs: datetime,
    channel: str,
    draft: dict[str, Any],
    review: dict[str, Any] | None,
    review_gate: dict[str, Any] | None,
    *,
    status: str,
    group_id: int,
    work_id: str | None = None,
    url: str | None = None,
    gcn_submission: dict[str, Any] | None = None,
    atel_submission: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dateobs_iso = dateobs.isoformat()
    record = {
        "scope": "gcn_event",
        "resource_id": dateobs_iso,
        "dateobs": dateobs_iso,
        "channel": channel,
        "title": draft.get("title") or dateobs_iso,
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
    if atel_submission is not None:
        record["atel_submission"] = atel_submission
    existing = _gcn_draft_report(session, user, dateobs, channel)
    if existing is not None:
        prev = existing.data if isinstance(existing.data, dict) else {}
        record = {
            **prev,
            **record,
            "work_id": work_id or prev.get("work_id"),
            "url": url or prev.get("url"),
        }
        existing.data = record
        existing.group_id = group_id
    else:
        session.add(
            GcnReport(
                dateobs=dateobs,
                group_id=group_id,
                sent_by_id=user.id,
                report_name=f"{PUBLICATION_DRAFT_PREFIX}{channel}",
                data=record,
                published=False,
            )
        )
    session.commit()
    return record


def _record_gcn_publication(
    session,
    user,
    dateobs: datetime,
    parsed_ref: dict[str, Any],
    *,
    title: str | None = None,
    license_name: str | None = None,
    group_id: int | None = None,
    submission_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    report_name = f"{VALENCY_ANNOTATION_PREFIX}{parsed_ref['work_id']}"
    target_gid = group_id
    if target_gid is None:
        pub = _get_public_group(session)
        if pub is not None:
            target_gid = pub.id
        elif user.single_user_group is not None:
            target_gid = user.single_user_group.id

    record = {
        "work_id": parsed_ref["work_id"],
        "version": parsed_ref.get("version") or 1,
        "permalink_id": parsed_ref["permalink_id"],
        "url": parsed_ref["url"],
        "submission_id": submission_id,
        "status": status,
        "title": title,
        "license": license_name,
        "recorded_by": user.username,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    if target_gid is not None:
        existing = session.scalar(
            sa.select(GcnReport).where(
                GcnReport.dateobs == dateobs,
                GcnReport.report_name == report_name,
            )
        )
        if existing is not None:
            existing.data = {
                **(existing.data if isinstance(existing.data, dict) else {}),
                **record,
            }
        else:
            session.add(
                GcnReport(
                    dateobs=dateobs,
                    group_id=target_gid,
                    sent_by_id=user.id,
                    report_name=report_name,
                    data=record,
                    published=False,
                )
            )
        session.commit()
    return record


async def _executed_observation_stats(
    session,
    dateobs: datetime,
    localization_name: str,
    *,
    as_of_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    end_date = dateobs + timedelta(days=7)
    if as_of_dt is not None:
        if as_of_dt < dateobs:
            return []
        end_date = min(end_date, as_of_dt)
    instrument_ids = (
        ExecutedObservation.select(session.user_or_token, mode="read")
        .with_only_columns(ExecutedObservation.instrument_id)
        .where(
            ExecutedObservation.obstime >= dateobs,
            ExecutedObservation.obstime <= end_date,
        )
        .distinct()
    )
    instruments = (
        (
            await session.scalars(
                Instrument.select(
                    session.user_or_token,
                    mode="read",
                    options=[joinedload(Instrument.telescope)],
                ).where(Instrument.id.in_(instrument_ids))
            )
        )
        .unique()
        .all()
    )

    stats: list[dict[str, Any]] = []
    for instrument in instruments:
        try:
            data = await get_observations(
                session,
                dateobs,
                end_date,
                telescope_name=instrument.telescope.name,
                instrument_name=instrument.name,
                localization_dateobs=dateobs,
                localization_name=localization_name,
                localization_cumprob=0.9,
                return_statistics=True,
                n_per_page=MAX_OBSERVATIONS,
                page_number=1,
                sort_by="obstime",
                sort_order="asc",
            )
        except Exception as exc:
            log(
                f"Executed observations lookup skipped for {dateobs} / {instrument.name}: {exc}"
            )
            continue
        observations = data["observations"]
        if not observations:
            continue

        first_t = min(o["obstime"] for o in observations)
        by_filt_lim: dict[str, list[float]] = {}
        field_counts: dict[int, int] = {}
        exps: list[float] = []
        for o in observations:
            if o.get("limmag") is not None and o.get("filt"):
                by_filt_lim.setdefault(str(o["filt"]), []).append(float(o["limmag"]))
            if o.get("instrument_field_id") is not None:
                field_counts[o["instrument_field_id"]] = (
                    field_counts.get(o["instrument_field_id"], 0) + 1
                )
            if o.get("exposure_time") is not None:
                exps.append(float(o["exposure_time"]))
        stats.append(
            {
                "instrument": instrument.name,
                "start_utc": first_t.isoformat(),
                "delay_hours": round((first_t - dateobs).total_seconds() / 3600.0, 2),
                "probability": data.get("probability"),
                "area_deg2": data.get("area"),
                "n_observations": data.get("totalMatches", len(observations)),
                "n_fields_multi_visit": sum(
                    1 for cnt in field_counts.values() if cnt >= 2
                ),
                "exposure_s": round(median(exps), 1) if exps else None,
                "median_depth_by_filter": {
                    f: round(median(vals), 2) for f, vals in by_filt_lim.items() if vals
                },
            }
        )
    stats.sort(key=lambda s: s["start_utc"])
    return stats


class GcnPublicationReportHandler(BaseHandler):
    @auth_or_token
    async def get(self, dateobs: str):
        """
        ---
        summary: Retrieve Valency Hub publishing status and recorded works for a GCN event
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        try:
            dateobs_dt = arrow.get(dateobs).naive
        except Exception as exc:
            return self.error(f"Invalid dateobs: {exc}", status=400)

        valency_cfg = cfg.get("app.valency") or {}
        assistant_cfg = cfg.get("app.assistant") or {}
        publisher = get_valency_publisher(
            cfg, allow_global_token=self.current_user.is_system_admin
        )

        with self.Session() as session:
            event = session.scalar(
                GcnEvent.select(session.user_or_token, mode="read").where(
                    GcnEvent.dateobs == dateobs_dt
                )
            )
            if event is None:
                return self.error("GCN event not found", status=404)

            reports = (
                session.scalars(
                    GcnReport.select(session.user_or_token, mode="read")
                    .where(
                        GcnReport.dateobs == dateobs_dt,
                        GcnReport.report_name.like(f"{VALENCY_ANNOTATION_PREFIX}%"),
                    )
                    .order_by(GcnReport.modified.desc())
                )
                .unique()
                .all()
            )
            publications = [r.data for r in reports if isinstance(r.data, dict)]
            public_group = _get_public_group(session)

        try:
            default_license = normalize_license(valency_cfg.get("default_license"))
        except ValueError:
            default_license = "CC-BY-4.0"

        return self.success(
            data={
                "dateobs": event.dateobs.isoformat(),
                "aliases": list(event.aliases or []),
                "publications": publications,
                "assistant_enabled": assistant_enabled(cfg),
                "assistant_model": assistant_cfg.get("model") or None,
                "literature_search_enabled": valency_search_enabled(cfg),
                "public_group_id": public_group.id if public_group else None,
                "public_group_name": (
                    public_group.name
                    if public_group
                    else cfg.get("misc.public_group_name")
                ),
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

    @auth_or_token
    async def post(self, dateobs: str, *, body: GcnPublicationReportPostBody = None):
        """
        ---
        summary: Draft, export, dry-run validate, or submit a GCN Event follow-up report to Valency Hub
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(GcnPublicationReportPostBody)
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
        record_channel = (
            "gcn_circular" if body.action == "submit_gcn" else body.review_channel
        )
        rules_channel = "atel" if record_channel == "atel" else "gcn_circular"
        try:
            dateobs_dt = arrow.get(dateobs).naive
        except Exception as exc:
            return self.error(f"Invalid dateobs: {exc}", status=400)
        try:
            norm_license = normalize_license(body.license)
        except ValueError as exc:
            return self.error(str(exc), status=400)
        try:
            as_of_dt, _as_of_mjd, as_of_iso = parse_as_of_cutoff(body.as_of)
        except Exception as exc:
            return self.error(f"Invalid as_of timestamp: {exc}", status=400)

        with self.Session() as session:
            event = session.scalar(
                GcnEvent.select(
                    session.user_or_token,
                    mode="read",
                    options=[
                        undefer(GcnEvent.circulars),
                        selectinload(GcnEvent.properties),
                        selectinload(GcnEvent.extractions),
                        selectinload(GcnEvent._tags),
                        selectinload(GcnEvent.localizations).selectinload(
                            Localization.properties
                        ),
                        selectinload(GcnEvent.localizations).selectinload(
                            Localization.tags
                        ),
                    ],
                ).where(GcnEvent.dateobs == dateobs_dt)
            )
            if event is None:
                return self.error("GCN event not found", status=404)

            effective_group_ids = list(body.group_ids)
            if not effective_group_ids:
                pub = _get_public_group(session)
                if pub is not None:
                    effective_group_ids = [pub.id]
            record_group_id = _gcn_draft_record_group_id(
                self.associated_user_object, body.group_ids
            )
            if record_group_id not in {
                g.id for g in self.current_user.accessible_groups
            }:
                return self.error(
                    f"Cannot save the draft record to group {record_group_id}.",
                    status=400,
                )

            merged_props: dict[str, Any] = {}
            for prop in event.properties or []:
                if as_of_dt is not None and not is_record_at_or_before(
                    getattr(prop, "created_at", None), as_of_dt
                ):
                    continue
                if isinstance(prop.data, dict):
                    merged_props.update(prop.data)

            extraction_dicts: list[dict[str, Any]] = []
            for ext in event.extractions or []:
                if as_of_dt is not None and not is_record_at_or_before(
                    getattr(ext, "created_at", None), as_of_dt
                ):
                    continue
                if isinstance(ext.data, dict):
                    extraction_dicts.append(
                        {
                            "origin": ext.origin,
                            "circular_id": ext.circular_id,
                            "data": ext.data,
                        }
                    )

            event_dict = {
                "dateobs": event.dateobs,
                "aliases": list(event.aliases or []),
                "tags": [
                    t.text for t in (event._tags or []) if getattr(t, "text", None)
                ],
                "properties": merged_props,
                "circulars": dict(event.circulars or {}),
                "extractions": extraction_dicts,
                "summary": event.summary,
            }

            loc_dicts: list[dict[str, Any]] = []
            for loc in sorted(
                event.localizations or [],
                key=lambda x: x.created_at or datetime.min,
                reverse=True,
            ):
                if as_of_dt is not None and not is_record_at_or_before(
                    getattr(loc, "created_at", None), as_of_dt
                ):
                    continue
                lprops: dict[str, Any] = {}
                for lp in loc.properties or []:
                    if isinstance(lp.data, dict):
                        lprops.update(lp.data)
                loc_dicts.append(
                    {
                        "id": loc.id,
                        "localization_name": loc.localization_name,
                        "properties": lprops,
                        "tags": [
                            t.text for t in (loc.tags or []) if getattr(t, "text", None)
                        ],
                    }
                )

            plan_stmt = ObservationPlanRequest.select(
                session.user_or_token,
                mode="read",
                options=[
                    selectinload(ObservationPlanRequest.allocation),
                    selectinload(ObservationPlanRequest.observation_plans),
                ],
            ).where(ObservationPlanRequest.gcnevent_id == event.id)
            if as_of_dt is not None:
                plan_stmt = plan_stmt.where(
                    ObservationPlanRequest.created_at <= as_of_dt
                )
            plan_rows = (
                session.scalars(
                    plan_stmt.order_by(ObservationPlanRequest.created_at.desc()).limit(
                        12
                    )
                )
                .unique()
                .all()
            )
            plan_dicts: list[dict[str, Any]] = []
            for req in plan_rows:
                inst_name = "unknown"
                if req.allocation is not None and getattr(
                    req.allocation, "instrument", None
                ):
                    inst_name = req.allocation.instrument.name
                first_plan = req.observation_plans[0] if req.observation_plans else None
                stats: dict[str, Any] = {}
                if first_plan is not None and getattr(first_plan, "statistics", None):
                    st0 = first_plan.statistics[0]
                    if isinstance(getattr(st0, "statistics", None), dict):
                        stats = st0.statistics
                plan_dicts.append(
                    {
                        "instrument": inst_name,
                        "status": req.status,
                        "statistics": stats,
                        "num_observations": (
                            len(first_plan.planned_observations)
                            if first_plan is not None
                            and hasattr(first_plan, "planned_observations")
                            else None
                        ),
                    }
                )

            cand_stmt = GcnEventObj.select(session.user_or_token, mode="read").where(
                GcnEventObj.dateobs == dateobs_dt
            )
            if not body.include_rejected:
                cand_stmt = cand_stmt.where(GcnEventObj.status != "rejected")
            if as_of_dt is not None:
                cand_stmt = cand_stmt.where(GcnEventObj.created_at <= as_of_dt)
            cand_sub = cand_stmt.subquery()
            cand_status_counts = dict(
                session.execute(
                    sa.select(
                        cand_sub.c.status, sa.func.count(sa.distinct(cand_sub.c.id))
                    ).group_by(cand_sub.c.status)
                ).all()
            )
            status_rank = sa.case(
                (GcnEventObj.status == "confirmed", 0),
                (GcnEventObj.status == "ambiguous", 1),
                (GcnEventObj.status == "pending", 2),
                else_=3,
            )
            cand_rows = (
                session.scalars(
                    cand_stmt.order_by(
                        status_rank, GcnEventObj.created_at.desc()
                    ).limit(30)
                )
                .unique()
                .all()
            )

            obj_ids = [c.obj_id for c in cand_rows]
            obj_map: dict[str, Obj] = {}
            if obj_ids:
                for o in (
                    session.scalars(
                        Obj.select(session.user_or_token, mode="read").where(
                            Obj.id.in_(obj_ids)
                        )
                    )
                    .unique()
                    .all()
                ):
                    obj_map[o.id] = o

            event_mjd = float(Time(dateobs_dt, scale="utc").mjd)
            cand_dicts: list[dict[str, Any]] = []
            for crow in cand_rows:
                obj = obj_map.get(crow.obj_id)
                peak_mag, peak_filter, _ = peak_photometry(
                    session, crow.obj_id, effective_group_ids, as_of_dt=as_of_dt
                )
                top_cls = top_classification(
                    get_classifications(
                        crow.obj_id,
                        effective_group_ids,
                        session,
                        created_before=as_of_dt,
                    )
                )
                n_pre_trig = 0
                pre_trig_instruments: list[str] = []
                try:
                    pre_trig_stmt = Photometry.select(
                        session.user_or_token, mode="read"
                    ).where(
                        Photometry.obj_id == crow.obj_id,
                        Photometry.mag.isnot(None),
                        Photometry.mjd < event_mjd,
                        Photometry.origin.is_distinct_from(REDUCED_IMAGE_ORIGIN),
                    )
                    if effective_group_ids:
                        pre_trig_stmt = pre_trig_stmt.where(
                            Photometry.groups.any(Group.id.in_(effective_group_ids))
                        )
                    if as_of_dt is not None:
                        pre_trig_stmt = pre_trig_stmt.where(
                            Photometry.created_at <= as_of_dt
                        )
                    pre_trig_sub = pre_trig_stmt.subquery()
                    n_pre_trig = int(
                        session.scalar(
                            sa.select(sa.func.count(sa.distinct(pre_trig_sub.c.id)))
                        )
                        or 0
                    )
                    pre_trig_instruments = sorted(
                        session.scalars(
                            sa.select(Instrument.name)
                            .join(
                                pre_trig_sub,
                                pre_trig_sub.c.instrument_id == Instrument.id,
                            )
                            .distinct()
                        ).all()
                    )
                except Exception:
                    n_pre_trig = 0
                cand_dicts.append(
                    {
                        "obj_id": crow.obj_id,
                        "tns_name": getattr(obj, "tns_name", None) if obj else None,
                        "status": crow.status,
                        "ra": getattr(obj, "ra", None) if obj else None,
                        "dec": getattr(obj, "dec", None) if obj else None,
                        "redshift": getattr(obj, "redshift", None) if obj else None,
                        "peak_mag": peak_mag,
                        "peak_filter": peak_filter,
                        "classification": top_cls,
                        "has_pre_trigger_detection": n_pre_trig > 0,
                        "pre_trigger_detections": (
                            f"{n_pre_trig} pre-trigger detection(s)"
                            + (
                                f" ({', '.join(pre_trig_instruments)})"
                                if pre_trig_instruments
                                else ""
                            )
                            if n_pre_trig > 0
                            else None
                        ),
                        "explanation": crow.explanation,
                        "notes": crow.notes,
                    }
                )

        exec_obs_dicts: list[dict[str, Any]] = []
        if body.include_executed_observations and loc_dicts:
            async with self.AsyncSession() as asession:
                exec_obs_dicts = await _executed_observation_stats(
                    asession,
                    dateobs_dt,
                    loc_dicts[0]["localization_name"],
                    as_of_dt=as_of_dt,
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
            query = " ".join(
                str(p)
                for p in (
                    *(event_dict["aliases"][:2]),
                    *(event_dict["tags"][:2]),
                    "optical counterpart follow-up",
                )
                if p
            )
            try:
                fetched_lit = await IOLoop.current().run_in_executor(
                    None,
                    lambda: search_valency_papers(
                        cfg,
                        query,
                        mode="semantic",
                        limit=5,
                        hub_works_only=body.hub_works_only,
                        include_abstract=True,
                    ),
                )
                literature.extend(fetched_lit or [])
            except Exception as exc:
                log(f"GCN literature search skipped for {dateobs}: {exc}")

        facts = extract_gcn_event_facts(
            event_dict,
            localizations=loc_dicts,
            observation_plans=plan_dicts,
            executed_observations=exec_obs_dicts,
            prior_circulars=event_dict.get("circulars"),
            extractions=extraction_dicts,
            candidates=cand_dicts,
            candidate_status_counts=cand_status_counts,
            literature=literature,
            include_curated_references=body.include_curated_references,
            circular_archetype=body.circular_archetype,
            as_of=as_of_iso,
        )
        authors = (
            [a.model_dump(exclude_none=True) for a in body.authors]
            if body.authors
            else _default_authors(self.associated_user_object)
        )
        assistant_cfg = cfg.get("app.assistant") or {}
        valency_cfg = cfg.get("app.valency") or {}
        submit_url = str(valency_cfg.get("submit_url") or VALENCY_SUBMIT_URL)

        if body.draft_override is not None:
            draft = _normalize_gcn_override(body.draft_override)
        elif body.review_channel == "atel" and (
            not body.use_assistant or not assistant_enabled(cfg)
        ):
            draft = build_atel_template_draft(
                facts,
                author_notes=body.author_notes,
            )
        else:
            effective_notes = body.author_notes
            if body.review_channel == "atel":
                atel_guidance = (
                    "Format as a concise Astronomer's Telegram (strictly under 3500 characters "
                    "so the HTML body stays < 4000 chars): descriptive non-ALL-CAPS title, "
                    "no Markdown headings, fractional-day UT dates, and ATel auto-link syntax "
                    "(ATel #NNNNN, GCN #NNNNN, ATYYYYxxx)."
                )
                effective_notes = (
                    f"{atel_guidance}\n{body.author_notes}"
                    if body.author_notes
                    else atel_guidance
                )
            try:
                draft = await IOLoop.current().run_in_executor(
                    None,
                    lambda: draft_gcn_valency_analysis(
                        facts,
                        assistant_cfg,
                        use_assistant=body.use_assistant,
                        author_notes=effective_notes,
                    ),
                )
            except Exception as exc:
                log(f"GCN Valency assistant drafting failed for {dateobs}: {exc}")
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
                    rules_channel,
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
                lambda: build_gcn_valency_bundle(
                    draft,
                    facts,
                    authors=authors,
                    license_name=norm_license,
                    primary_field=body.primary_field,
                    secondary_fields=body.secondary_fields,
                    topics=body.topics,
                    acknowledgments=body.acknowledgments,
                    submit_url=submit_url,
                ),
            )
        except Exception as exc:
            return self.error(f"Failed to build Valency bundle: {exc}", status=400)

        if effective_review_mode != "off":
            review = await IOLoop.current().run_in_executor(
                None,
                lambda: review_publication(
                    rules_channel,
                    draft,
                    facts,
                    assistant_cfg=assistant_cfg,
                    use_agentic_reviewer=use_agentic_reviewer and pre_review is None,
                    n_tables=int(
                        (bundle.get("verification") or {}).get("n_tables") or 0
                    ),
                    n_figures=int(
                        (bundle.get("verification") or {}).get("n_figures") or 0
                    ),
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
        normalized_target = None
        if body.target_work_id and body.target_work_id.strip():
            try:
                normalized_target = parse_valency_work_ref(body.target_work_id.strip())[
                    "work_id"
                ]
            except ValueError:
                normalized_target = body.target_work_id.strip()

        gcn_base_url = str(
            (cfg.get("gcn.circular_submitter") or {}).get("base_url")
            or DEFAULT_GCN_BASE_URL
        )
        gcn_formatted = format_gcn_circular(
            draft,
            facts,
            authors=authors,
            collaboration_name=body.collaboration_name,
            acknowledgments=body.acknowledgments,
        )
        gcn_webform = build_gcn_webform_url(
            gcn_formatted["subject"],
            gcn_formatted["body"],
            base_url=gcn_base_url,
        )
        gcn_circular_payload = {**gcn_formatted, **gcn_webform}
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

        target_flag = f" --target {normalized_target}" if normalized_target else ""
        response_data: dict[str, Any] = {
            "dateobs": facts["dateobs"],
            "action": body.action,
            "draft": draft,
            "facts": facts,
            "latex": bundle["latex"],
            "valency_toml": bundle["valency_toml"],
            "metadata": bundle["metadata"],
            "verification": bundle["verification"],
            "review": review,
            "review_gate": review_gate,
            "gcn_circular": gcn_circular_payload,
            "atel": atel_payload,
            "filename": bundle["filename"],
            "dir_name": bundle["dir_name"],
            "size_bytes": bundle["size_bytes"],
            "archive_sha256": bundle["tarball"]["sha256"],
            "cli_command": (
                f"unzip {bundle['filename']} -d {bundle['dir_name']} && "
                f"valency submit {bundle['dir_name']}{target_flag}"
            ),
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
                prior = _gcn_draft_report(session, user, dateobs_dt, record_channel)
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
                    f"Review gate overridden for GCN Circular submission on {dateobs} "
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
                log(f"GCN Circular submission failed for {dateobs}: {exc}")
                return self.error(f"GCN Circular submission failed: {exc}", status=502)
            response_data["gcn_submit_result"] = gcn_result
            try:
                with self.Session() as session:
                    _save_gcn_draft_record(
                        session,
                        user,
                        dateobs_dt,
                        record_channel,
                        draft,
                        review,
                        review_gate,
                        status="published",
                        group_id=record_group_id,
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
                    f"Failed to persist GCN Circular submission for {dateobs} "
                    f"(user {user.id}): {exc}"
                )
                return self.error(
                    f"GCN Circular {gcn_result.get('circular_id')} was submitted, "
                    f"but saving the draft record failed: {exc}",
                    data=response_data,
                )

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
                _save_gcn_draft_record(
                    session,
                    user,
                    dateobs_dt,
                    "atel",
                    draft,
                    review,
                    review_gate,
                    status="published",
                    group_id=record_group_id,
                    work_id=parsed_atel["atel_label"],
                    url=parsed_atel["url"],
                    atel_submission=atel_record,
                )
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
                    "This action requires a Valency Hub CLI token.", status=400
                )
            try:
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
                            target_work_id=normalized_target,
                            dry_run=is_dry_run,
                        ),
                    )
            except ValencyApiError as exc:
                status = exc.status_code if 400 <= exc.status_code < 600 else 502
                return self.error(
                    f"Valency Hub ({exc.code}): {exc.message}", status=status
                )
            except Exception as exc:
                return self.error(f"Valency submission failed: {exc}", status=502)

            response_data["publish_result"] = publish_result
            if (
                not is_dry_run
                and publish_result.get("status") == "finalized"
                and (publish_result.get("work_id") or publish_result.get("review_url"))
            ):
                canonical_work_id = str(
                    publish_result.get("work_id")
                    or normalized_target
                    or publish_result.get("submission_id")
                )
                parsed = {
                    "work_id": canonical_work_id,
                    "version": None,
                    "permalink_id": f"valency:{canonical_work_id[:8]}",
                    "url": publish_result.get("review_url") or submit_url,
                }
                with self.Session() as session:
                    response_data["recorded_publication"] = _record_gcn_publication(
                        session,
                        self.associated_user_object,
                        dateobs_dt,
                        parsed,
                        title=draft["title"],
                        license_name=norm_license,
                        group_id=body.group_ids[0] if body.group_ids else None,
                        submission_id=publish_result.get("submission_id"),
                        status=publish_result.get("status"),
                    )

        if body.action in ("draft", "review", "export", "publish"):
            pub_rec = response_data.get("recorded_publication") or {}
            pub_status = (response_data.get("publish_result") or {}).get("status")
            try:
                with self.Session() as session:
                    _save_gcn_draft_record(
                        session,
                        self.associated_user_object,
                        dateobs_dt,
                        record_channel,
                        draft,
                        review,
                        review_gate,
                        status=_derive_draft_status(
                            review, published_status=pub_status
                        ),
                        group_id=record_group_id,
                        work_id=pub_rec.get("work_id"),
                        url=pub_rec.get("url"),
                    )
            except Exception as exc:
                log(
                    f"Failed to persist GCN draft record for {dateobs} "
                    f"(user {self.associated_user_object.id}): {exc}"
                )
                return self.error(
                    f"Failed to save the draft record: {exc}", data=response_data
                )

        return self.success(data=response_data)

    @permissions(["Manage GCNs"])
    async def put(self, dateobs: str, *, body: GcnPublicationRecordPutBody = None):
        """
        ---
        summary: Record a Valency Hub work permalink on a GCN event
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(GcnPublicationRecordPutBody)
        try:
            dateobs_dt = arrow.get(dateobs).naive
            parsed = parse_valency_work_ref(body.work_ref)
        except Exception as exc:
            return self.error(str(exc), status=400)

        with self.Session() as session:
            event = session.scalar(
                GcnEvent.select(session.user_or_token, mode="read").where(
                    GcnEvent.dateobs == dateobs_dt
                )
            )
            if event is None:
                return self.error("GCN event not found", status=404)
            record = _record_gcn_publication(
                session,
                self.associated_user_object,
                dateobs_dt,
                parsed,
                title=body.title,
                license_name=body.license,
                group_id=body.group_id,
            )
        return self.success(data=record)
