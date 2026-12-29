import copy

from matplotlib import colormaps
from matplotlib.colors import rgb2hex

from baselayer.app.access import auth_or_token
from baselayer.app.auth_backends import configured_backends
from baselayer.app.env import load_env
from skyportal.models import cosmo
from skyportal.utils.assistant import is_enabled as assistant_enabled
from skyportal.utils.assistant import notebook_enabled
from skyportal.utils.paper_corner import paper_corner_enabled
from skyportal.utils.telegram import telegram_enabled
from skyportal.utils.tns import TNS_INSTRUMENT_IDS
from skyportal.utils.user_applications import may_decide, user_applications_enabled
from skyportal.utils.valency import (
    VALENCY_HUB_URL,
    VALENCY_SUBMIT_URL,
    get_valency_publisher,
)

from ...enum_types import (
    ALLOWED_ALLOCATION_TYPES,
    ALLOWED_SPECTRUM_TYPES,
    GCN_ACKNOWLEDGEMENTS,
    GCN_NOTICE_TYPES,
    default_spectrum_type,
)
from ..base import BaseHandler
from .photometry import BANDPASSES_COLORS, BANDPASSES_WAVELENGTHS
from .photometry_validation import USE_PHOTOMETRY_VALIDATION
from .recurring_api import ALLOWED_RECURRING_API_METHODS
from .source import MAX_NUM_DAYS_USING_LOCALIZATION
from .summary_query import USE_PGVECTOR

_, cfg = load_env()

TNS_INSTRUMENTS = list(TNS_INSTRUMENT_IDS.keys())

ALLOWED_INSTRUMENTS_FOR_SHARING = list(TNS_INSTRUMENT_IDS.keys())

cmap = colormaps[cfg.get("misc.color_palette", "turbo")]

# we convert it to a list of hex colors
cmap = [rgb2hex(cmap(i)) for i in range(cmap.N)]


def configured_backends_public():
    """Sign-in providers, without their credentials."""
    return [
        {"name": backend["name"], "label": backend["label"]}
        for backend in configured_backends()
    ]


def cosmology_parameter_rows(cosmology):
    """Cosmology parameters at full precision for display; astropy's repr rounds
    some values (e.g. H0 -> 67.7 instead of 67.66)."""
    rows = [{"name": "name", "value": str(cosmology.name)}]
    rows += [{"name": k, "value": str(v)} for k, v in cosmology.parameters.items()]
    return rows


class ConfigHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Retrieve instance config
        description: Retrieve parts of the config file that are exposed to the user/browser
        tags:
          - config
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
                          type: object
                          properties:
                            invitationsEnabled:
                              type: boolean
                              description: |
                                Boolean indicating whether new user invitation pipeline
                                is enabled in current deployment.
                            invitationsDaysUntilExpiry:
                              type: integer
                              description: Number of days an invitation link stays valid.
                            userApplicationsEnabled:
                              type: boolean
                              description: |
                                Boolean indicating whether account applications are
                                enabled in current deployment.
                            canDecideUserApplications:
                              type: boolean
                              description: |
                                Boolean indicating whether the requesting user may
                                endorse or decline account applications.
                            canManageInvitations:
                              type: boolean
                              description: |
                                Boolean indicating whether the requesting user may
                                invite users and manage invitations.
                            slackPreamble:
                              type: string
                              description: |
                                URL preamble used for forwarding slack notifications.
                                The default is "https://hooks.slack.com/".
                            cosmology:
                                type: string
                                description: Details of the cosmology used here
                            cosmoref:
                                type: string
                                description: Reference for the cosmology used.
                            allowedSpectrumTypes:
                              type: array
                              items:
                                type: string
                              description: allowed values for spectrum type.
                            defaultSpectrumType:
                              type: string
                              description: assigned to any spectrum posted without a type.
                            classificationsClasses:
                              type: object
                              description: allowed classifications classes.
        """
        summary_parameters = copy.deepcopy(
            cfg["analysis_services.openai_analysis_service.summary"]
        )
        summary_apikey_set = summary_parameters.get("api_key") is not None
        summary_parameters.pop("api_key", None)
        summary_parameters.pop("base_url", None)

        return self.success(
            data={
                "slackPreamble": cfg["slack.expected_url_preamble"],
                "notificationChannels": [
                    "email",
                    "slack",
                    *(["sms", "phone"] if cfg["twilio.from_number"] else []),
                    *(["telegram"] if telegram_enabled() else []),
                ],
                "invitationsEnabled": cfg["invitations.enabled"],
                "invitationsDaysUntilExpiry": cfg["invitations.days_until_expiry"],
                "userApplicationsEnabled": user_applications_enabled(),
                "canDecideUserApplications": may_decide(self.current_user),
                "canManageInvitations": bool(cfg["invitations.enabled"])
                and bool(
                    {"Manage users", "System admin"}
                    & set(self.current_user.permissions)
                ),
                "assistantEnabled": assistant_enabled(cfg),
                "notebookEnabled": notebook_enabled(cfg),
                "notebookPyodideUrl": (cfg.get("app.notebook") or {}).get("pyodide_url")
                or "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/",
                "paperCornerEnabled": paper_corner_enabled(cfg),
                "valencyHubUrl": (cfg.get("app.valency") or {}).get("hub_url")
                or VALENCY_HUB_URL,
                "valencySubmitUrl": (cfg.get("app.valency") or {}).get("submit_url")
                or VALENCY_SUBMIT_URL,
                "valencyDirectPublishEnabled": get_valency_publisher(
                    cfg, allow_global_token=self.current_user.is_system_admin
                ).direct_publish_enabled,
                "cosmology": str(cosmo),
                "cosmologyParams": cosmology_parameter_rows(cosmo),
                "summary_apikey_set": summary_apikey_set,
                "summary_parameters": summary_parameters,
                # The old names, until consumers outside this repo have moved.
                "openai_summary_apikey_set": summary_apikey_set,
                "openai_summary_parameters": summary_parameters,
                "cosmoref": cosmo.__doc__,
                "allowedAllocationTypes": ALLOWED_ALLOCATION_TYPES,
                "allowedSpectrumTypes": ALLOWED_SPECTRUM_TYPES,
                "defaultSpectrumType": default_spectrum_type,
                "gcnNoticeTypes": GCN_NOTICE_TYPES,
                "gcnSummaryAcknowledgements": GCN_ACKNOWLEDGEMENTS,
                "maxNumDaysUsingLocalization": MAX_NUM_DAYS_USING_LOCALIZATION,
                "allowedRecurringAPIMethods": ALLOWED_RECURRING_API_METHODS,
                "classificationsClasses": cfg["colors.classifications"],
                "mlClassificationMinProbability": cfg[
                    "app.ml_classification_min_probability"
                ],
                "summary_sourcesClasses": cfg["colors.summary_sources"],
                "tnsAllowedInstruments": TNS_INSTRUMENTS,
                "allowedInstrumentsForSharing": ALLOWED_INSTRUMENTS_FOR_SHARING,
                "gcnTagsClasses": cfg["colors.gcnTags"],
                "colorPalette": cmap,
                "bandpassesColors": BANDPASSES_COLORS,
                "bandpassesWavelengths": BANDPASSES_WAVELENGTHS,
                "useSummarySearch": USE_PGVECTOR,
                "usePhotometryValidation": USE_PHOTOMETRY_VALIDATION,
                "authBackends": configured_backends_public(),
                "publicGroupName": cfg["misc.public_group_name"],
                "shareDataWithPublicGroupByDefault": cfg.get(
                    "misc.share_data_with_public_group_by_default", False
                ),
            }
        )
