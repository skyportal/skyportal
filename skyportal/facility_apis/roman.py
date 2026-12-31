from datetime import timedelta

from ..utils.naive_datetime import utcnow_naive
from . import FollowUpAPI, analysis_photometry

FILTERS = ("f062", "f087", "f106", "f129", "f146", "f158", "f184", "f213")
DEFAULT_MAX_VISITS = 6


def analysis_parameters(payload):
    """The parameters of the roman_forced_phot analysis service for a request."""
    return {
        **analysis_photometry.analysis_dates(payload),
        "filters": ",".join(f.upper() for f in payload.get("filters") or []),
        "max_visits": payload.get("max_visits") or DEFAULT_MAX_VISITS,
    }


class ROMANAPI(FollowUpAPI):
    """An interface to Roman WFI forced photometry, measured on the OSG."""

    @staticmethod
    async def submit(request, session, **kwargs):
        """Start the forced photometry analysis of a request.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to add to the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        await analysis_photometry.submit(
            request, session, analysis_parameters(request.payload), **kwargs
        )

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a Roman forced photometry request.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        await analysis_photometry.delete(request, session, **kwargs)

    form_json_schema_forced_photometry = {
        "type": "object",
        "description": (
            "The dates choose which images are measured and saved. Whatever the dates, "
            "the earliest usable Roman images of the position are subtracted first. If "
            "the transient is already in those, its fluxes come out too low."
        ),
        "properties": {
            "start_date": {
                "type": "string",
                "default": str(utcnow_naive() - timedelta(days=30)).replace("T", ""),
                "title": "Start Date (UT)",
            },
            "end_date": {
                "type": "string",
                "title": "End Date (UT)",
                "default": str(utcnow_naive()).replace("T", ""),
            },
            "filters": {
                "type": "array",
                "title": "Filters (none for all)",
                "items": {"type": "string", "enum": list(FILTERS)},
                "uniqueItems": True,
            },
            "max_visits": {
                "type": "integer",
                "title": "Latest visits to measure in each filter",
                "default": DEFAULT_MAX_VISITS,
                "minimum": 1,
                "maximum": 20,
            },
        },
        "required": ["start_date", "end_date"],
    }

    ui_json_schema = {"filters": {"ui:widget": "checkboxes"}}

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "analysis_service_id": {
                "type": "integer",
                "title": "ID of the roman_forced_phot analysis service",
            },
        },
        "required": ["analysis_service_id"],
    }
