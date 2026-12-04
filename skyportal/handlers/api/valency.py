"""API handler to draft, package, and submit public GCN-style analyses to Valency Hub (CLI v1)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timezone
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import new_session
from baselayer.log import make_log

from ...models import (
    AnalysisService,
    Annotation,
    Comment,
    GcnEventObj,
    Group,
    Obj,
    ObjAnalysis,
    PublicSourcePage,
    Source,
    User,
)
from ...utils.app import get_app_base_url
from ...utils.assistant import is_enabled as assistant_enabled
from ...utils.paper_corner import search_valency_papers, valency_search_enabled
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
from .public_pages.public_source_page import (
    get_classifications,
    get_photometry,
    get_spectroscopy,
)
from .source import get_source

_, cfg = load_env()
log = make_log("api/valency")

VALENCY_ANNOTATION_PREFIX = "valency:"


class ValencyAuthor(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    given_names: str | None = None
    family_name: str | None = None
    appears_as: str | None = None
    email: str | None = None
    orcid: str | None = None
    affiliation: str | None = None
    me: bool | None = None


class ValencyDraftOverrides(BaseModel):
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


class ValencyDraftPostBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["draft", "export", "dry_run", "publish", "resolve_integrity"] = (
        "draft"
    )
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
    include_literature: bool = False
    include_lightcurve_plot: bool = True
    use_assistant: bool = True
    author_notes: str | None = None
    acknowledgments: str | None = None
    license: str = "CC-BY-4.0"
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD
    secondary_fields: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    authors: list[ValencyAuthor] = Field(default_factory=list)
    draft_override: ValencyDraftOverrides | None = None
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
    post_comment: bool = True


class ValencyRecordPutBody(BaseModel):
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

    seen_services: set[int] = set()
    out: list[dict[str, Any]] = []
    plots: list[dict[str, Any]] = []
    for row in rows:
        if row.analysis_service_id in seen_services:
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

        if not msg and not results_data:
            continue

        seen_services.add(row.analysis_service_id)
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
    obj_id: str, group_ids: list[int], session
) -> list[dict[str, Any]]:
    """Return substantive bot/agent synthesis comments (e.g. skybot/FLARE), scoped to group_ids."""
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

    rows = session.scalars(stmt).unique().all()
    out: list[dict[str, Any]] = []
    for row in rows:
        text = (row.text or "").strip()
        origin = (row.origin or "").strip()
        # Skip trivial operational notices ("Uploaded to TNS", "BTSbot save", etc.)
        if origin != "skybot" and len(text) < 80:
            continue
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
    return out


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


def _normalize_override(override: ValencyDraftOverrides) -> dict[str, Any]:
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


class ValencyAnalysisHandler(BaseHandler):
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

        try:
            default_license = normalize_license(valency_cfg.get("default_license"))
        except ValueError:
            default_license = "CC-BY-4.0"

        return self.success(
            data={
                "obj_id": obj_id,
                "publications": publications,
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
    async def post(self, obj_id: str, *, body: ValencyDraftPostBody = None):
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
        body = self.parse_body(ValencyDraftPostBody)
        try:
            norm_license = normalize_license(body.license)
        except ValueError as exc:
            return self.error(str(exc), status=400)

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

            photometry = (
                get_photometry(obj_id, effective_group_ids, body.stream_ids, session)
                if body.include_photometry
                else []
            )
            spectroscopy = (
                get_spectroscopy(obj_id, effective_group_ids, session)
                if body.include_spectroscopy
                else []
            )
            classifications = (
                get_classifications(obj_id, effective_group_ids, session)
                if body.include_classifications
                else []
            )
            if body.include_analyses:
                analyses, analysis_plots = _get_completed_analyses(
                    obj_id,
                    effective_group_ids,
                    session,
                    include_plots=body.include_analysis_plots,
                )
            else:
                analyses, analysis_plots = [], []
            agent_comments = (
                _get_agent_comments(obj_id, effective_group_ids, session)
                if body.include_agent_comments
                else []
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
            confirmed_gcn_dateobs = (
                set(
                    session.scalars(
                        sa.select(GcnEventObj.dateobs).where(
                            GcnEventObj.obj_id == obj_id,
                            GcnEventObj.status == "confirmed",
                        )
                    ).all()
                )
                if body.include_gcn_events
                else set()
            )

        literature: list[dict[str, Any]] = []
        if body.include_literature and valency_search_enabled(cfg):
            top_cls = (
                classifications[0].get("classification") if classifications else None
            )
            lit_query = " ".join(
                str(part) for part in (source.get("tns_name"), obj_id, top_cls) if part
            )
            try:
                literature = await IOLoop.current().run_in_executor(
                    None,
                    lambda: search_valency_papers(
                        cfg,
                        lit_query,
                        mode="semantic",
                        limit=5,
                        include_abstract=True,
                    ),
                )
            except Exception as exc:
                log(f"Valency literature lookup skipped for {obj_id}: {exc}")

        gcn_events = [
            g
            for g in source.get("gcn_crossmatch") or []
            if g.get("dateobs") in confirmed_gcn_dateobs
        ]
        facts = extract_source_facts(
            source,
            photometry=photometry,
            spectroscopy=spectroscopy,
            classifications=classifications,
            gcn_events=gcn_events,
            analyses=analyses,
            agent_comments=agent_comments,
            literature=literature,
            include_summary=body.include_summary,
            public_page_url=public_page_url,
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
        else:
            try:
                draft = await IOLoop.current().run_in_executor(
                    None,
                    lambda: draft_valency_analysis(
                        facts,
                        assistant_cfg,
                        use_assistant=body.use_assistant,
                        author_notes=body.author_notes,
                        updating_work=updating_work,
                    ),
                )
            except Exception as exc:
                log(f"Valency assistant drafting failed for {obj_id}: {exc}")
                return self.error(f"Assistant drafting failed: {exc}", status=502)

        try:
            bundle = await IOLoop.current().run_in_executor(
                None,
                lambda: build_valency_bundle(
                    draft,
                    facts,
                    photometry=photometry,
                    spectroscopy=spectroscopy,
                    analysis_plots=analysis_plots,
                    authors=authors,
                    license_name=norm_license,
                    primary_field=body.primary_field,
                    secondary_fields=body.secondary_fields,
                    topics=body.topics,
                    acknowledgments=body.acknowledgments,
                    include_lightcurve_plot=body.include_lightcurve_plot,
                    submit_url=submit_url,
                ),
            )
        except Exception as exc:
            log(f"Valency bundle build failed for {obj_id}: {exc}")
            return self.error(f"Failed to build Valency bundle: {exc}", status=400)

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
        response_data: dict[str, Any] = {
            "obj_id": obj_id,
            "action": body.action,
            "draft": draft,
            "facts": facts,
            "latex": bundle["latex"],
            "valency_toml": bundle["valency_toml"],
            "metadata": bundle["metadata"],
            "filename": bundle["filename"],
            "dir_name": bundle["dir_name"],
            "size_bytes": bundle["size_bytes"],
            "archive_sha256": bundle["tarball"]["sha256"],
            "cli_command": cli_command,
            "has_lightcurve_plot": bundle["has_lightcurve_plot"],
            "has_spectra_plot": bundle["has_spectra_plot"],
            "analysis_plot_count": bundle["analysis_plot_count"],
            "publisher_mode": publisher.mode,
            "direct_publish_enabled": publisher.direct_publish_enabled,
        }

        if body.action in ("export", "publish"):
            response_data["bundle_base64"] = base64.b64encode(
                bundle["bundle_bytes"]
            ).decode("ascii")

        if body.action in ("dry_run", "publish", "resolve_integrity"):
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

        return self.success(data=response_data)

    @permissions(["Manage sources"])
    async def put(self, obj_id: str, *, body: ValencyRecordPutBody = None):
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
        body = self.parse_body(ValencyRecordPutBody)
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
