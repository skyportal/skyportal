"""API handler to draft, package, and submit Group / Sample Digest reports to Valency Hub."""

from __future__ import annotations

import base64
from typing import Any, Literal

import arrow
import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ...models import Classification, Group, Obj, Source, Spectrum
from ...utils.assistant import is_enabled as assistant_enabled
from ...utils.cosmology import establish_cosmology
from ...utils.paper_corner import search_valency_papers, valency_search_enabled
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
    GROUP_SECTION_ORDER,
    build_group_valency_bundle,
    draft_group_valency_analysis,
    extract_group_digest_facts,
)
from ..base import BaseHandler
from .public_pages.public_source_page import get_classifications, get_photometry
from .source_publication_report import (
    PublicationAuthor as ValencyAuthor,
)
from .source_publication_report import (
    PublicationDraftOverrides as ValencyDraftOverrides,
)
from .source_publication_report import (
    _default_authors,
    _get_public_group,
    peak_photometry,
    top_classification,
)

_, cfg = load_env()
log = make_log("api/group_valency")


class GroupValencyPostBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["draft", "export", "dry_run", "publish", "resolve_integrity"] = (
        "draft"
    )
    start_date: str | None = Field(
        default=None, description="Optional ISO start date filter on Source.saved_at."
    )
    end_date: str | None = Field(
        default=None, description="Optional ISO end date filter on Source.saved_at."
    )
    max_sources: int = Field(default=12, ge=1, le=30)
    classification_filter: str | None = None
    include_non_public_data: bool = False
    include_sample_grid: bool = True
    include_literature: bool = False
    use_assistant: bool = True
    author_notes: str | None = None
    acknowledgments: str | None = None
    license: str = "CC-BY-4.0"
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD
    secondary_fields: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    authors: list[ValencyAuthor] = Field(default_factory=list)
    draft_override: ValencyDraftOverrides | None = None
    target_work_id: str | None = None
    submission_id: str | None = None
    finding_id: str | None = None
    integrity_answer: Literal["new_version", "different_work"] | None = None
    integrity_note: str | None = None
    hub_token: str | None = None


def _normalize_group_override(override: ValencyDraftOverrides) -> dict[str, Any]:
    sections = {
        key: (override.sections.get(key) or "").strip()
        for key, _heading in GROUP_SECTION_ORDER
    }
    mc = override.machine_contribution or (
        {
            "used_ai": bool(override.assistant_model),
            "statement": (
                f"Initial sample digest drafted via SkyPortal Assistant ({override.assistant_model}) "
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
        or "Initial sample digest exported from SkyPortal.",
        "draft_mode": override.draft_mode,
        "assistant_model": override.assistant_model,
        "machine_contribution": mc,
    }


class GroupValencyAnalysisHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: str):
        """
        ---
        summary: Retrieve Valency Hub publishing status for a group sample digest
        tags:
          - groups
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        try:
            gid = int(group_id)
        except ValueError:
            return self.error("Invalid group_id", status=400)

        valency_cfg = cfg.get("app.valency") or {}
        assistant_cfg = cfg.get("app.assistant") or {}
        publisher = get_valency_publisher(
            cfg, allow_global_token=self.current_user.is_system_admin
        )

        with self.Session() as session:
            group = session.scalar(
                Group.select(session.user_or_token, mode="read").where(Group.id == gid)
            )
            if group is None:
                return self.error("Group not found", status=404)
            n_sources = session.scalar(
                sa.select(sa.func.count()).select_from(
                    Source.select(session.user_or_token, mode="read")
                    .where(Source.group_id == gid, Source.active.is_(True))
                    .subquery()
                )
            )
            public_group = _get_public_group(session)

        try:
            default_license = normalize_license(valency_cfg.get("default_license"))
        except ValueError:
            default_license = "CC-BY-4.0"

        return self.success(
            data={
                "group_id": gid,
                "group_name": group.name,
                "n_sources": int(n_sources or 0),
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
    async def post(self, group_id: str, *, body: GroupValencyPostBody = None):
        """
        ---
        summary: Draft, export, dry-run validate, or submit a Group Sample Digest to Valency Hub
        tags:
          - groups
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(GroupValencyPostBody)
        try:
            gid = int(group_id)
        except ValueError:
            return self.error("Invalid group_id", status=400)
        try:
            norm_license = normalize_license(body.license)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        start_dt = None
        end_dt = None
        if body.start_date:
            try:
                start_dt = arrow.get(body.start_date).naive
            except Exception as exc:
                return self.error(f"Invalid start_date: {exc}", status=400)
        if body.end_date:
            try:
                end_dt = arrow.get(body.end_date).naive
            except Exception as exc:
                return self.error(f"Invalid end_date: {exc}", status=400)

        with self.Session() as session:
            group = session.scalar(
                Group.select(session.user_or_token, mode="read").where(Group.id == gid)
            )
            if group is None:
                return self.error("Group not found", status=404)

            pub = _get_public_group(session)
            if body.include_non_public_data:
                data_group_ids = [gid]
                if pub is not None and pub.id != gid:
                    data_group_ids.append(pub.id)
            else:
                data_group_ids = [pub.id] if pub is not None else [gid]

            src_stmt = (
                Source.select(session.user_or_token, mode="read")
                .where(Source.group_id == gid, Source.active.is_(True))
                .order_by(Source.saved_at.desc())
            )
            if start_dt is not None:
                src_stmt = src_stmt.where(Source.saved_at >= start_dt)
            if end_dt is not None:
                src_stmt = src_stmt.where(Source.saved_at <= end_dt)
            cls_filter = (body.classification_filter or "").strip().lower()
            if cls_filter:
                src_stmt = src_stmt.where(
                    Source.obj_id.in_(
                        Classification.select(
                            session.user_or_token,
                            mode="read",
                            columns=[Classification.obj_id],
                        ).where(
                            sa.func.lower(Classification.classification).contains(
                                cls_filter, autoescape=True
                            ),
                            Classification.groups.any(Group.id.in_(data_group_ids)),
                        )
                    )
                )
            src_rows = session.scalars(src_stmt.limit(body.max_sources * 2)).all()

            obj_ids = [s.obj_id for s in src_rows]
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

            cosmo = establish_cosmology()
            source_entries: list[dict[str, Any]] = []
            n_grid = 0
            for srow in src_rows:
                if len(source_entries) >= body.max_sources:
                    break
                obj = obj_map.get(srow.obj_id)
                if obj is None:
                    continue
                top_cls = top_classification(
                    get_classifications(obj.id, data_group_ids, session)
                )
                if cls_filter and cls_filter not in str(top_cls or "").lower():
                    continue
                peak_mag, peak_filter, n_det = peak_photometry(
                    session, obj.id, data_group_ids
                )
                phot = []
                if body.include_sample_grid and n_grid < 6 and n_det >= 2:
                    phot = get_photometry(
                        obj.id, data_group_ids, [], session, include_reduced=False
                    )
                    n_grid += 1
                peak_abs = None
                if (
                    peak_mag is not None
                    and obj.redshift is not None
                    and obj.redshift > 0
                ):
                    try:
                        peak_abs = round(
                            peak_mag - float(cosmo.distmod(obj.redshift).value), 2
                        )
                    except Exception:
                        peak_abs = None
                n_spec = session.scalar(
                    sa.select(sa.func.count(Spectrum.id)).where(
                        Spectrum.obj_id == obj.id,
                        Spectrum.groups.any(Group.id.in_(data_group_ids)),
                    )
                )
                source_entries.append(
                    {
                        "obj_id": obj.id,
                        "tns_name": getattr(obj, "tns_name", None),
                        "ra": obj.ra,
                        "dec": obj.dec,
                        "redshift": obj.redshift,
                        "peak_mag": peak_mag,
                        "peak_filter": peak_filter,
                        "peak_abs_mag": peak_abs,
                        "classification": top_cls or "Unclassified",
                        "n_detections": n_det,
                        "n_spectra": int(n_spec or 0),
                        "photometry": phot,
                    }
                )

            group_dict = {
                "id": group.id,
                "name": group.name,
                "description": group.description,
            }

        literature: list[dict[str, Any]] = []
        if body.include_literature and valency_search_enabled(cfg):
            top_classes = sorted(
                {
                    e["classification"]
                    for e in source_entries
                    if e["classification"] != "Unclassified"
                }
            )[:3]
            lit_query = " ".join(
                [group_dict["name"], *top_classes, "optical transient sample"]
            )
            try:
                literature = await IOLoop.current().run_in_executor(
                    None,
                    lambda: search_valency_papers(
                        cfg, lit_query, mode="semantic", limit=5, include_abstract=True
                    ),
                )
            except Exception as exc:
                log(f"Group literature search skipped for group {gid}: {exc}")

        facts = extract_group_digest_facts(
            group_dict,
            source_entries,
            start_date=body.start_date,
            end_date=body.end_date,
            literature=literature,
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
            draft = _normalize_group_override(body.draft_override)
        else:
            try:
                draft = await IOLoop.current().run_in_executor(
                    None,
                    lambda: draft_group_valency_analysis(
                        facts,
                        assistant_cfg,
                        use_assistant=body.use_assistant,
                        author_notes=body.author_notes,
                    ),
                )
            except Exception as exc:
                log(f"Group Valency assistant drafting failed for {gid}: {exc}")
                return self.error(f"Assistant drafting failed: {exc}", status=502)

        try:
            bundle = await IOLoop.current().run_in_executor(
                None,
                lambda: build_group_valency_bundle(
                    draft,
                    facts,
                    source_entries=source_entries,
                    include_sample_grid=body.include_sample_grid,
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

        target_flag = f" --target {normalized_target}" if normalized_target else ""
        response_data: dict[str, Any] = {
            "group_id": gid,
            "group_name": group_dict["name"],
            "action": body.action,
            "draft": draft,
            "facts": facts,
            "latex": bundle["latex"],
            "valency_toml": bundle["valency_toml"],
            "metadata": bundle["metadata"],
            "verification": bundle["verification"],
            "has_sample_grid": bundle["has_sample_grid"],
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

        if body.action in ("dry_run", "publish", "resolve_integrity"):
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

        return self.success(data=response_data)
