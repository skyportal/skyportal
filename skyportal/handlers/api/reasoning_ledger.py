"""Read-only provenance and W3C PROV export endpoint for agent artifacts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from baselayer.app.access import auth_or_token

from ...models import AssistantMessage, Comment, CommentOnGCN
from ...utils.reasoning_ledger import export_prov, verify_hash_chain
from ...utils.reasoning_ledger_db import get_trace_for_artifact_async, step_to_dict
from ..base import BaseHandler

ARTIFACT_MODELS = {
    "assistant_message": AssistantMessage,
    "comment": Comment,
    "comment_on_gcn": CommentOnGCN,
}


class ReasoningLedgerGetQuery(BaseModel):
    """Query parameters for fetching an artifact's reasoning trace."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["json", "prov"] = Field(
        default="json",
        description="Response format: 'json' (summary + steps) or 'prov' (W3C PROV JSON-LD).",
    )


class ReasoningLedgerHandler(BaseHandler):
    @auth_or_token
    async def get(
        self,
        artifact_type: str,
        artifact_id: str,
        *,
        query: ReasoningLedgerGetQuery = None,
    ):
        """
        ---
        summary: Retrieve provenance trace for an agent-generated artifact
        description: >
            Return the hash-chained reasoning steps, propagated access policy,
            and staleness status for an AssistantMessage, Comment, or
            CommentOnGCN, filtered by the caller's read permissions on that
            artifact. Pass format=prov for W3C PROV JSON-LD export.
        tags:
          - assistant
        parameters:
          - in: path
            name: artifact_type
            required: true
            schema:
              type: string
              enum: [assistant_message, comment, comment_on_gcn]
          - in: path
            name: artifact_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          404:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(ReasoningLedgerGetQuery)
        model = ARTIFACT_MODELS.get(artifact_type)
        if model is None:
            return self.error(f"Unsupported artifact_type: {artifact_type}", status=400)
        try:
            numeric_id = int(artifact_id)
        except (TypeError, ValueError):
            return self.error("artifact_id must be an integer", status=400)

        async with self.AsyncSession() as session:
            # Gate on read access to the artifact so restricted traces never leak existence.
            artifact = await session.scalar(
                model.select(session.user_or_token).where(model.id == numeric_id)
            )
            if artifact is None:
                return self.error("Artifact not found", status=404)

            steps = await get_trace_for_artifact_async(
                session, artifact_type, str(numeric_id)
            )
            if not steps:
                return self.error(
                    "No provenance trace recorded for this artifact", status=404
                )

            step_dicts = [step_to_dict(s) for s in steps]
            if query.format == "prov":
                return self.success(
                    data=export_prov(
                        step_dicts,
                        artifact_type=artifact_type,
                        artifact_id=str(numeric_id),
                    )
                )

            latest = step_dicts[-1]
            return self.success(
                data={
                    "trace_id": latest["trace_id"],
                    "artifact_type": artifact_type,
                    "artifact_id": str(numeric_id),
                    "status": latest["status"],
                    "stale_reason": latest["stale_reason"],
                    "stale_at": latest["stale_at"],
                    "hash_chain_valid": verify_hash_chain(step_dicts),
                    "effective_policy": latest["effective_policy"],
                    "steps": step_dicts,
                }
            )
