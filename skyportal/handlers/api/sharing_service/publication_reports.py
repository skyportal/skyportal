"""Unified status endpoint for generated, reviewed, and published reports.

Aggregates Valency papers, TNS AstroNote drafts, and GCN Circular drafts stored
as source ``Annotation`` rows (``publication_draft:*`` / ``valency:*``) and
``GcnReport`` rows so astronomers can inspect generation & referee-review status,
edit text, re-run agentic review, and publish from one workspace.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import sqlalchemy as sa

from baselayer.app.access import auth_or_token

from ....models import Annotation, GcnReport
from ....utils.naive_datetime import utcnow_naive
from ....utils.publication_review import (
    PUBLICATION_DRAFT_PREFIX,
    normalize_publication_report_rows,
)
from ...base import BaseHandler
from ..source_publication_report import VALENCY_ANNOTATION_PREFIX


class PublicationReportsHandler(BaseHandler):
    @auth_or_token
    def get(self):
        """
        ---
        summary: Retrieve status of generated, reviewed, and published Valency/AstroNote/GCN/ATel reports
        tags:
          - sharing services
        parameters:
          - in: query
            name: days
            required: false
            schema:
              type: integer
              default: 30
          - in: query
            name: channel
            required: false
            schema:
              type: string
              enum: [valency, astronote, gcn_circular, atel]
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        raw_days = self.get_query_argument("days", "30")
        try:
            days = max(1, min(int(raw_days), 365))
        except ValueError:
            return self.error("Invalid days parameter", status=400)

        channel_filter = (self.get_query_argument("channel", "") or "").strip() or None
        if channel_filter and channel_filter not in (
            "valency",
            "astronote",
            "gcn_circular",
            "atel",
        ):
            return self.error(
                f"Unsupported channel filter: {channel_filter}", status=400
            )

        cutoff = utcnow_naive() - timedelta(days=days)
        source_records: list[dict[str, Any]] = []
        gcn_records: list[dict[str, Any]] = []

        with self.Session() as session:
            anns = (
                session.scalars(
                    Annotation.select(session.user_or_token, mode="read")
                    .where(
                        sa.or_(
                            Annotation.origin.like(f"{PUBLICATION_DRAFT_PREFIX}%"),
                            Annotation.origin.like(f"{VALENCY_ANNOTATION_PREFIX}%"),
                        ),
                        Annotation.modified >= cutoff,
                    )
                    .order_by(Annotation.modified.desc())
                    .limit(300)
                )
                .unique()
                .all()
            )
            for ann in anns:
                data = ann.data if isinstance(ann.data, dict) else {}
                origin = str(ann.origin or "")
                work_id = data.get("work_id")
                if origin.startswith(PUBLICATION_DRAFT_PREFIX):
                    ch = data.get("channel") or origin.removeprefix(
                        PUBLICATION_DRAFT_PREFIX
                    )
                    status = data.get("status") or "draft"
                    row_id = f"source:{ann.obj_id}:{ch}:draft:{ann.author_id}"
                else:
                    ch = data.get("channel") or "valency"
                    status = (
                        "published"
                        if data.get("status") in ("finalized", "published")
                        or data.get("url")
                        else (data.get("status") or "published")
                    )
                    work_id = work_id or origin.removeprefix(VALENCY_ANNOTATION_PREFIX)
                    row_id = f"source:{ann.obj_id}:{ch}:{work_id}"
                source_records.append(
                    {
                        "id": row_id,
                        "scope": "source",
                        "resource_id": ann.obj_id,
                        "obj_id": ann.obj_id,
                        "channel": ch,
                        "title": data.get("title") or ann.obj_id,
                        "status": status,
                        "draft": data.get("draft"),
                        "review": data.get("review"),
                        "review_gate": data.get("review_gate"),
                        "work_id": work_id,
                        "url": data.get("url"),
                        "updated_by": data.get("updated_by")
                        or data.get("recorded_by")
                        or (ann.author.username if ann.author else None),
                        "updated_at": data.get("updated_at")
                        or data.get("recorded_at")
                        or (ann.modified.isoformat() if ann.modified else None),
                    }
                )

            reports = (
                session.scalars(
                    GcnReport.select(session.user_or_token, mode="read")
                    .where(
                        sa.or_(
                            GcnReport.report_name.like(f"{PUBLICATION_DRAFT_PREFIX}%"),
                            GcnReport.report_name.like(f"{VALENCY_ANNOTATION_PREFIX}%"),
                        ),
                        GcnReport.modified >= cutoff,
                    )
                    .order_by(GcnReport.modified.desc())
                    .limit(200)
                )
                .unique()
                .all()
            )
            for rep in reports:
                data = rep.data if isinstance(rep.data, dict) else {}
                rname = str(rep.report_name or "")
                dateobs_iso = rep.dateobs.isoformat() if rep.dateobs else ""
                work_id = data.get("work_id")
                if rname.startswith(PUBLICATION_DRAFT_PREFIX):
                    ch = data.get("channel") or rname.removeprefix(
                        PUBLICATION_DRAFT_PREFIX
                    )
                    status = data.get("status") or "draft"
                    row_id = f"gcn:{dateobs_iso}:{ch}:draft:{rep.sent_by_id}"
                else:
                    ch = data.get("channel") or "valency"
                    status = (
                        "published"
                        if data.get("status") in ("finalized", "published")
                        or data.get("url")
                        else (data.get("status") or "published")
                    )
                    work_id = work_id or rname.removeprefix(VALENCY_ANNOTATION_PREFIX)
                    row_id = f"gcn:{dateobs_iso}:{ch}:{work_id}"
                gcn_records.append(
                    {
                        "id": row_id,
                        "scope": "gcn_event",
                        "resource_id": dateobs_iso,
                        "dateobs": dateobs_iso,
                        "channel": ch,
                        "title": data.get("title") or dateobs_iso,
                        "status": status,
                        "draft": data.get("draft"),
                        "review": data.get("review"),
                        "review_gate": data.get("review_gate"),
                        "work_id": work_id,
                        "url": data.get("url"),
                        "updated_by": data.get("updated_by")
                        or data.get("recorded_by")
                        or (rep.sent_by.username if rep.sent_by else None),
                        "updated_at": data.get("updated_at")
                        or data.get("recorded_at")
                        or (rep.modified.isoformat() if rep.modified else None),
                    }
                )

        rows = normalize_publication_report_rows(
            source_records, gcn_records, channel=channel_filter
        )
        return self.success(
            data={
                "days": days,
                "channel": channel_filter,
                "reports": rows,
            }
        )
