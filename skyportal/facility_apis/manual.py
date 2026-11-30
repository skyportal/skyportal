import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from . import FollowUpAPI
from .interface import push_followup_refresh


def observation_choices(instrument):
    choices = list(instrument.to_dict()["filters"] or [])
    if "spectrograph" in str(instrument.type):
        choices.insert(0, "Spectroscopy")
    return choices


async def _load(request, session):
    from ..models import FollowupRequest

    return await session.scalar(
        sa.select(FollowupRequest)
        .where(FollowupRequest.id == request.id)
        .options(selectinload(FollowupRequest.obj))
    )


class MANUALAPI(FollowUpAPI):
    manual_status = True

    @staticmethod
    async def submit(request, session, **kwargs):
        request = await _load(request, session)
        request.status = "submitted"
        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def update(request, session, **kwargs):
        request = await _load(request, session)
        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def delete(request, session, **kwargs):
        request = await _load(request, session)
        request.status = "deleted"
        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    def custom_json_schema(instrument, user, **kwargs):
        return {
            "type": "object",
            "properties": {
                "observation_choices": {
                    "type": "array",
                    "title": "Desired Observations",
                    "items": {
                        "type": "string",
                        "enum": observation_choices(instrument),
                    },
                    "uniqueItems": True,
                    "minItems": 1,
                },
                "setup": {"type": "string", "title": "Setup"},
                "notes": {"type": "string", "title": "Notes"},
            },
            "required": ["observation_choices"],
        }

    ui_json_schema = {
        "observation_choices": {"ui:widget": "checkboxes"},
        "notes": {"ui:widget": "textarea"},
    }

    alias_lookup = {"observation_choices": "Request"}
