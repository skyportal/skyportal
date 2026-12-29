"""Live unauthenticated public pages for published observing campaigns and GCN events."""

import os

import arrow
import jinja2
import sqlalchemy as sa
from sqlalchemy.orm import selectinload, undefer

from baselayer.app.env import load_env
from baselayer.app.json_util import to_json
from baselayer.app.models import DBSession

from ...models import (
    Allocation,
    Campaign,
    CampaignDataProduct,
    GcnEvent,
    GcnEventExtraction,
    Instrument,
)
from ...utils.acknowledgment import build_campaign_acknowledgment
from ...utils.campaign import is_dry_run
from ...utils.campaign_flow_svg import render_campaign_flow_svg
from ...utils.campaign_rules import CampaignStepInput
from ...utils.naive_datetime import utcnow_naive
from ..api.campaign import serialize_data_product
from ..api.internal.recent_gcn_extractions import _summarize
from ..base import BaseHandler

_, cfg = load_env()

TEMPLATE_DIR = "./static/public_pages/campaigns"


def _jinja_env():
    env = jinja2.Environment(
        autoescape=True,
        loader=jinja2.FileSystemLoader(TEMPLATE_DIR),
    )
    env.policies["json.dumps_function"] = to_json
    env.globals["render_campaign_flow_svg"] = render_campaign_flow_svg
    return env


def _step_instruments(session, step_defs):
    alloc_ids = {s.allocation_id for s in step_defs}
    if not alloc_ids:
        return {}
    rows = session.scalars(
        sa.select(Allocation)
        .where(Allocation.id.in_(alloc_ids))
        .options(selectinload(Allocation.instrument).selectinload(Instrument.telescope))
    ).all()
    return {
        alloc.id: {
            "instrument": alloc.instrument.name if alloc.instrument else None,
            "telescope": (
                (alloc.instrument.telescope.nickname or alloc.instrument.telescope.name)
                if alloc.instrument and alloc.instrument.telescope
                else None
            ),
        }
        for alloc in rows
    }


def build_public_campaign_payload(session, campaign):
    """Build live public JSON/template context for one published campaign."""
    step_defs = [
        CampaignStepInput.model_validate(item)
        for item in (campaign.plan.definition or {}).get("steps", [])
    ]
    alloc_info = _step_instruments(session, step_defs)
    rows_by_key = {row.key: row for row in campaign.steps}

    steps = []
    remaining_phases = []
    observed_count = 0
    quality_passed_count = 0
    active_or_waiting_count = 0
    failed_or_expired_count = 0

    for step_def in step_defs:
        row = rows_by_key.get(step_def.key)
        state = row.state if row else "waiting"
        quality_state = getattr(row, "quality_state", None) if row else None
        evidence = (row.evidence or {}) if row else {}
        n_obs = len(evidence.get("observations") or [])
        inst = alloc_info.get(step_def.allocation_id) or {}

        if state == "observed":
            observed_count += 1
            if (
                not step_def.require_quality_check
                or quality_state in step_def.accepted_quality
            ):
                quality_passed_count += 1
        elif state in {
            "waiting",
            "awaiting_approval",
            "planning",
            "planned",
            "sending",
            "queued",
        }:
            active_or_waiting_count += 1
            if step_def.phase not in remaining_phases:
                remaining_phases.append(step_def.phase)
        elif state in {"failed", "expired"}:
            failed_or_expired_count += 1

        steps.append(
            {
                "key": step_def.key,
                "phase": step_def.phase,
                "request_kind": step_def.request_kind,
                "allocation_id": step_def.allocation_id,
                "instrument": inst.get("instrument"),
                "telescope": inst.get("telescope"),
                "start_minute": step_def.start_minute,
                "end_minute": step_def.end_minute,
                "state": state,
                "quality_state": quality_state,
                "require_quality_check": step_def.require_quality_check,
                "n_executed_observations": n_obs,
                "start_after": step_def.start_after,
                "fallback_for": step_def.fallback_for,
                "cancel_if_observed": step_def.cancel_if_observed,
            }
        )

    act = campaign.activation or {}
    event = campaign.event
    products = [
        serialize_data_product(product, is_public=True)
        for product in (campaign.data_products or [])
    ]
    ack = build_campaign_acknowledgment(session, campaign)

    return {
        "id": campaign.id,
        "mode": campaign.mode,
        "dry_run": is_dry_run(campaign),
        "state": campaign.state,
        "plan_version": campaign.plan.version,
        "group_name": campaign.group.name if campaign.group else None,
        "created_at": campaign.created_at.isoformat() if campaign.created_at else None,
        "approved_at": campaign.approved_at.isoformat()
        if campaign.approved_at
        else None,
        "stopped_at": campaign.stopped_at.isoformat() if campaign.stopped_at else None,
        "stop_reason": campaign.stop_reason,
        "public_url": f"/public/campaigns/{campaign.id}",
        "public_event_url": (
            f"/public/gcn/{event.dateobs.isoformat()}" if event else None
        ),
        "activation": {
            "area_90_deg2": act.get("area_90_deg2"),
            "distance_mpc": act.get("distance_mpc"),
            "has_ns": act.get("has_ns"),
            "confirmed_grb": act.get("confirmed_grb"),
        },
        "event": (
            {
                "dateobs": event.dateobs.isoformat(),
                "aliases": list(event.aliases or []),
                "tags": list(event.tags or []),
                "retracted": bool(event.retracted),
            }
            if event
            else None
        ),
        "coverage_summary": {
            "total_steps": len(steps),
            "observed_steps": observed_count,
            "quality_passed_steps": quality_passed_count,
            "active_or_waiting_steps": active_or_waiting_count,
            "failed_or_expired_steps": failed_or_expired_count,
            "remaining_phases": remaining_phases,
        },
        "steps": steps,
        "data_products": products,
        "acknowledgment": ack,
    }


def public_event_extractions(session, dateobs, limit=50):
    """Summarize live circular extractions (e.g., Circex) for a published public event."""
    rows = session.scalars(
        sa.select(GcnEventExtraction)
        .where(
            GcnEventExtraction.dateobs == dateobs,
            GcnEventExtraction.circular_id.isnot(None),
        )
        .order_by(
            GcnEventExtraction.circular_created_at.desc().nullslast(),
            GcnEventExtraction.created_at.desc(),
        )
        .limit(limit)
    ).all()
    out = []
    for row in rows:
        summary = _summarize(row.data or {})
        out.append(
            {
                "id": row.id,
                "origin": row.origin,
                "circular_id": row.circular_id,
                "circular_url": (
                    f"https://gcn.nasa.gov/circulars/{row.circular_id}"
                    if row.circular_id
                    else None
                ),
                "circular_created_at": (
                    row.circular_created_at.isoformat()
                    if row.circular_created_at
                    else None
                ),
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "summary": summary,
            }
        )
    return out


def _campaign_query():
    return sa.select(Campaign).options(
        selectinload(Campaign.event).selectinload(GcnEvent._tags),
        selectinload(Campaign.group),
        selectinload(Campaign.plan),
        selectinload(Campaign.steps),
        selectinload(Campaign.data_products).selectinload(
            CampaignDataProduct.instrument
        ),
        selectinload(Campaign.data_products).selectinload(CampaignDataProduct.step),
    )


class PublicCampaignPageHandler(BaseHandler):
    def get(self, campaign_id: str | None = None):
        """
        ---
        single:
          summary: Live public page (HTML or JSON) for a published observing campaign
          tags:
            - public
            - gcn events
          responses:
            200:
              description: Live public campaign page
            404:
              description: Campaign not found or not public
        multiple:
          summary: List all published public observing campaigns
          tags:
            - public
            - gcn events
          responses:
            200:
              description: Live index of public observing campaigns
        """
        fmt = self.get_query_argument("format", "html").lower()
        self.set_header("Cache-Control", "public, max-age=30")

        with DBSession() as session:
            if campaign_id is None:
                campaigns = (
                    session.scalars(
                        _campaign_query()
                        .where(Campaign.is_public.is_(True))
                        .order_by(Campaign.created_at.desc())
                    )
                    .unique()
                    .all()
                )
                items = [build_public_campaign_payload(session, c) for c in campaigns]
                if fmt == "json":
                    return self.success(data=items)
                html = (
                    _jinja_env()
                    .get_template("campaigns_template.html")
                    .render(
                        campaigns=items,
                        generated_at=utcnow_naive().isoformat(timespec="seconds") + "Z",
                    )
                )
                self.set_header("Content-Type", "text/html; charset=utf-8")
                return self.write(html)

            cid = int(str(campaign_id).lstrip("/"))
            campaign = session.scalar(
                _campaign_query().where(
                    Campaign.id == cid,
                    Campaign.is_public.is_(True),
                )
            )
            if campaign is None:
                return self.error("Public campaign page not found", status=404)

            payload = build_public_campaign_payload(session, campaign)
            extractions = (
                public_event_extractions(session, campaign.event.dateobs)
                if campaign.event
                else []
            )
            if fmt == "json":
                return self.success(data={**payload, "extractions": extractions})
            html = (
                _jinja_env()
                .get_template("campaign_template.html")
                .render(
                    title=(
                        f"{payload['event']['aliases'][0]} ({payload['event']['dateobs']})"
                        if payload["event"] and payload["event"]["aliases"]
                        else (
                            payload["event"]["dateobs"]
                            if payload["event"]
                            else f"Campaign {campaign.id}"
                        )
                    ),
                    event=payload["event"],
                    campaigns=[payload],
                    extractions=extractions,
                    generated_at=utcnow_naive().isoformat(timespec="seconds") + "Z",
                )
            )
            self.set_header("Content-Type", "text/html; charset=utf-8")
            return self.write(html)


class PublicGcnEventPageHandler(BaseHandler):
    def get(self, dateobs: str):
        """
        ---
        summary: Live public GCN event page aggregating published campaigns and circular extractions
        tags:
          - public
          - gcn events
        responses:
          200:
            description: Live public GCN event page (HTML or JSON via ?format=json)
          404:
            description: No published public campaigns found for this GCN event
        """
        fmt = self.get_query_argument("format", "html").lower()
        try:
            parsed_dateobs = arrow.get(dateobs).naive
        except (ValueError, TypeError):
            return self.error("Invalid dateobs format", status=400)

        self.set_header("Cache-Control", "public, max-age=30")
        with DBSession() as session:
            event = session.scalar(
                sa.select(GcnEvent)
                .where(GcnEvent.dateobs == parsed_dateobs)
                .options(selectinload(GcnEvent._tags))
            )
            if event is None:
                return self.error("Public GCN event page not found", status=404)
            campaigns = (
                session.scalars(
                    _campaign_query()
                    .where(
                        Campaign.event_id == event.id,
                        Campaign.is_public.is_(True),
                    )
                    .order_by(Campaign.created_at.desc())
                )
                .unique()
                .all()
            )
            if not campaigns:
                return self.error("Public GCN event page not found", status=404)

            campaign_payloads = [
                build_public_campaign_payload(session, c) for c in campaigns
            ]
            extractions = public_event_extractions(session, event.dateobs)
            event_info = {
                "dateobs": event.dateobs.isoformat(),
                "aliases": list(event.aliases or []),
                "tags": list(event.tags or []),
                "retracted": bool(event.retracted),
            }
            if fmt == "json":
                return self.success(
                    data={
                        "event": event_info,
                        "campaigns": campaign_payloads,
                        "extractions": extractions,
                    }
                )
            html = (
                _jinja_env()
                .get_template("campaign_template.html")
                .render(
                    title=(
                        f"{event_info['aliases'][0]} ({event_info['dateobs']})"
                        if event_info["aliases"]
                        else event_info["dateobs"]
                    ),
                    event=event_info,
                    campaigns=campaign_payloads,
                    extractions=extractions,
                    generated_at=utcnow_naive().isoformat(timespec="seconds") + "Z",
                )
            )
            self.set_header("Content-Type", "text/html; charset=utf-8")
            return self.write(html)


class PublicCampaignProductDownloadHandler(BaseHandler):
    def get(self, campaign_id: str, product_id: str):
        """
        ---
        summary: Download a hosted quick-look product from a published public campaign
        tags:
          - public
          - gcn events
        responses:
          200:
            description: Quick-look file download
          404:
            description: Product not found or campaign is not public
        """
        with DBSession() as session:
            product = session.scalar(
                sa.select(CampaignDataProduct)
                .join(Campaign, CampaignDataProduct.campaign_id == Campaign.id)
                .where(
                    Campaign.id == int(campaign_id),
                    Campaign.is_public.is_(True),
                    CampaignDataProduct.id == int(product_id),
                )
                .options(undefer(CampaignDataProduct.attachment_bytes))
            )
            if (
                product is None
                or not product.attachment_name
                or product.attachment_bytes is None
            ):
                return self.error("Quick-look product not found", status=404)
            filename = os.path.basename(product.attachment_name).replace('"', "")
            self.set_header("Content-Type", "application/octet-stream")
            self.set_header("X-Content-Type-Options", "nosniff")
            self.set_header("Content-Disposition", f'attachment; filename="{filename}"')
            return self.write(product.attachment_bytes)
