import asyncio
import concurrent.futures

import sentry_sdk
import sqlalchemy as sa
import tornado.web
from astropy.utils.iers import conf as iers_conf
from sentry_sdk.integrations.tornado import TornadoIntegration

from baselayer.app.app_server import MainPageHandler
from baselayer.app.auth_backends import configured_backends
from baselayer.app.model_util import create_tables
from baselayer.log import make_log
from skyportal.handlers import BecomeUserHandler, LogoutHandler
from skyportal.handlers.api import (
    ACLHandler,
    AllocationHandler,
    AllocationObservationPlanHandler,
    AllocationReportHandler,
    ALMAQueryHandler,
    AnalysisHandler,
    AnalysisProductsHandler,
    AnalysisServiceHandler,
    AnalysisUploadOnlyHandler,
    AnalysisWebhookHandler,
    AnnotationHandler,
    AnomalyQueueHandler,
    AnomalyQueuesHandler,
    AnomalyReviewHandler,
    AssignmentHandler,
    AssistantConversationHandler,
    AssistantMessageHandler,
    AssistantQueryHandler,
    AssistantQueryRunHandler,
    AssistantQuerySubscriptionHandler,
    AssistantUsageHandler,
    AstroNoteHighlightHandler,
    BrokerAlertsHandler,
    BrokerAPIsHandler,
    BrokerConeSearchHandler,
    BrokerCredentialHandler,
    BrokerCutoutsHandler,
    BrokerDefaultHostsHandler,
    BrokerDefaultPhotometryHandler,
    BrokerFilterAttachHandler,
    BrokerFilterBackfillHandler,
    BrokerFilterCatalogHandler,
    BrokerFilterModulesHandler,
    BrokerFiltersHandler,
    BrokerFilterTestHandler,
    BrokerFilterValidateHandler,
    BrokerHandler,
    BrokerObjectHandler,
    BrokerPhotometryHandler,
    BrokerSaveHandler,
    BulkDataShareHandler,
    BulkDeleteCandidatesHandler,
    BulkDeletePhotometryHandler,
    BulkSpectraHandler,
    CampaignDataProductHandler,
    CampaignDecisionHandler,
    CampaignHandler,
    CampaignPlanFromDefaultHandler,
    CampaignPlanHandler,
    CampaignPlanSubscriptionHandler,
    CampaignPlanSubscriptionListHandler,
    CandidateFilterHandler,
    CandidateHandler,
    CatalogQueryHandler,
    CatalogUploadChunkHandler,
    CatalogUploadFinalizeHandler,
    CatalogUploadHandler,
    CatalogUploadStatusHandler,
    ClassificationHandler,
    ClassificationQueueHandler,
    ClassificationVotesHandler,
    CommentAttachmentHandler,
    CommentAttachmentUpdateHandler,
    CommentChannelHandler,
    CommentHandler,
    CommentThreadHandler,
    ConfigHandler,
    DataAccessRequestHandler,
    DataAvailabilityHandler,
    DatalabQueryHandler,
    DefaultAnalysisHandler,
    DefaultFollowupRequestHandler,
    DefaultGcnTagHandler,
    DefaultObservationPlanRequestHandler,
    DefaultSurveyEfficiencyRequestHandler,
    DeploymentHandler,
    DiscussionHandler,
    DiscussionMemberHandler,
    DiscussionMembershipHandler,
    DiscussionMessageHandler,
    DuplicateSchedulingHandler,
    EarthquakeHandler,
    EarthquakeMeasurementHandler,
    EarthquakePredictionHandler,
    EarthquakeStatusHandler,
    EnumTypesHandler,
    FacilityMessageHandler,
    FeedbackHandler,
    FeedbackReplyHandler,
    FilterHandler,
    FinderChartFacilitiesHandler,
    FollowupAPIsHandler,
    FollowupRequestCommentHandler,
    FollowupRequestHandler,
    FollowupRequestPhotometryHandler,
    FollowupRequestPrioritizationHandler,
    FollowupRequestSchedulerHandler,
    FollowupRequestScriptHandler,
    FollowupRequestWatcherHandler,
    GaiaPhotometricAlertsQueryHandler,
    GaiaQueryHandler,
    GalaxyASCIIFileHandler,
    GalaxyCatalogHandler,
    GcnAssociationRuleHandler,
    GcnCircularAuthAuthorizeHandler,
    GcnCircularAuthCallbackHandler,
    GcnCircularAuthHandler,
    GcnCircularHandler,
    GcnEventAliasesHandler,
    GcnEventAssociationsHandler,
    GcnEventCatalogQueryHandler,
    GcnEventCircularsHandler,
    GcnEventCrossmatchHandler,
    GcnEventExtractionsHandler,
    GcnEventHandler,
    GcnEventHighlightHandler,
    GcnEventInstrumentFieldHandler,
    GcnEventNoticeDownloadHandler,
    GcnEventObjHandler,
    GcnEventObservationPlanRequestsHandler,
    GcnEventPropertiesHandler,
    GcnEventSummarizeHandler,
    GcnEventSurveyEfficiencyHandler,
    GcnEventTagsHandler,
    GcnEventTriggerHandler,
    GcnEventUserHandler,
    GcnGraceDBHandler,
    GcnPublicationReportHandler,
    GcnReportHandler,
    GCNsAssociatedWithSourceHandler,
    GcnSummaryHandler,
    GcnTachHandler,
    GroupAdmissionRequestHandler,
    GroupHandler,
    GroupStreamHandler,
    GroupSyncLinkAcceptHandler,
    GroupSyncLinkHandler,
    GroupSyncLinkRejectHandler,
    GroupUserHandler,
    GroupUsersFromOtherGroupsHandler,
    GroupValencyAnalysisHandler,
    HealpixUpdateHandler,
    InstanceManagerHandler,
    InstrumentFieldHandler,
    InstrumentHandler,
    InstrumentLogExternalAPIHandler,
    InstrumentLogHandler,
    InstrumentStatusHandler,
    InvalidEndpointHandler,
    InvitationHandler,
    IRSAQueryWISEHandler,
    LocalCatalogCrossmatchHandler,
    LocalCatalogHandler,
    LocalCatalogResolveHandler,
    LocalizationCrossmatchHandler,
    LocalizationDownloadHandler,
    LocalizationHandler,
    LocalizationNoticeHandler,
    LocalizationPropertiesHandler,
    LocalizationTagsHandler,
    MetricsHandler,
    MMADetectorHandler,
    MMADetectorSpectrumHandler,
    MMADetectorTimeIntervalHandler,
    MoreLikeThisHandler,
    MovingObjectFollowupHandler,
    MovingObjectTrackHandler,
    MovingObjectTrackKnownHandler,
    MovingObjectTrackLookupHandler,
    MovingObjectTrackMPCHandler,
    NewsFeedActivityHandler,
    NewsFeedBriefingAudioHandler,
    NewsFeedBriefingHandler,
    NewsFeedHandler,
    NewsFeedImpressionsHandler,
    ObjAcknowledgmentHandler,
    ObjClassificationHandler,
    ObjClassificationQueryHandler,
    ObjColorMagHandler,
    ObjGcnEventHandler,
    ObjGroupsHandler,
    ObjHandler,
    ObjHostHandler,
    ObjMPCHandler,
    ObjPhotometryHandler,
    ObjPositionHandler,
    ObjPriorityScoreBulkHandler,
    ObjPriorityScoreHandler,
    ObjSpectraHandler,
    ObjTagHandler,
    ObjTagOptionHandler,
    ObjTNSHandler,
    ObservationAirmassHandler,
    ObservationASCIIFileHandler,
    ObservationExternalAPIHandler,
    ObservationHandler,
    ObservationPlanAirmassChartHandler,
    ObservationPlanCreateObservingRunHandler,
    ObservationPlanFieldsHandler,
    ObservationPlanGCNHandler,
    ObservationPlanGeoJSONHandler,
    ObservationPlanManualRequestHandler,
    ObservationPlanMovieHandler,
    ObservationPlanNameHandler,
    ObservationPlanObservabilityPlotHandler,
    ObservationPlanRequestHandler,
    ObservationPlanSimSurveyHandler,
    ObservationPlanSimSurveyPlotHandler,
    ObservationPlanSubmitHandler,
    ObservationPlanSurveyEfficiencyHandler,
    ObservationPlanTreasureMapHandler,
    ObservationPlanWorldmapPlotHandler,
    ObservationQualityHandler,
    ObservationSimSurveyHandler,
    ObservationSimSurveyPlotHandler,
    ObservationTreasureMapHandler,
    ObservingRunBulkEditHandler,
    ObservingRunHandler,
    PeerInstanceGroupsHandler,
    PeerInstanceHandler,
    PhotometricSeriesHandler,
    PhotometryAlertHandler,
    PhotometryGroupsHandler,
    PhotometryHandler,
    PhotometryOriginHandler,
    PhotometryRangeHandler,
    PhotometryRequestHandler,
    PhotometryValidationHandler,
    PhotStatAggregateHandler,
    PhotStatHandler,
    PhotStatUpdateHandler,
    PriorityMetricHandler,
    PS1QueryHandler,
    PublicationReportsHandler,
    PublicGroupHandler,
    PublicReleaseHandler,
    PublicSourcePageHandler,
    ReasoningLedgerHandler,
    RecurringAPIHandler,
    ReminderHandler,
    RoleHandler,
    RomanCoverageHandler,
    ScanReportHandler,
    ScanReportItemHandler,
    ScheduledObservationsHandler,
    ScoutEphemerisHandler,
    SharingHandler,
    SharingServiceCoauthorHandler,
    SharingServiceGroupAutoPublisherHandler,
    SharingServiceGroupHandler,
    SharingServiceHandler,
    SharingServiceSubmissionHandler,
    ShiftHandler,
    ShiftSummary,
    ShiftUserHandler,
    SimilarityVettingHandler,
    SimilarSourcesHandler,
    SkymapTriggerAPIHandler,
    SourceAllocationTriggerHandler,
    SourceColocatedRecordsHandler,
    SourceCopyPhotometryHandler,
    SourceExistsHandler,
    SourceFinderHandler,
    SourceGroupsHandler,
    SourceHandler,
    SourceHighlightHandler,
    SourceInterestHandler,
    SourceInterestListHandler,
    SourceLabelsHandler,
    SourceNotificationHandler,
    SourceObservabilityPlotHandler,
    SourceOffsetsHandler,
    SourcePositionSearchHandler,
    SourcePredictionHandler,
    SourcePublicationCheckHandler,
    SourcePublicationReportHandler,
    SourceReactionHandler,
    SpatialCatalogASCIIFileHandler,
    SpatialCatalogContainmentHandler,
    SpatialCatalogHandler,
    SpectrumASCIIFileHandler,
    SpectrumASCIIFileParser,
    SpectrumGroupsHandler,
    SpectrumHandler,
    SpectrumRangeHandler,
    SpherexQueryHandler,
    StatsHandler,
    StatsHistoryHandler,
    StreamHandler,
    StreamUserHandler,
    SummaryQueryHandler,
    SuperObjHandler,
    SurveyEfficiencyForObservationPlanHandler,
    SurveyEfficiencyForObservationsHandler,
    SurveyThumbnailHandler,
    SwiftLSXPSQueryHandler,
    SyncCopyHandler,
    SyncLinkAcceptedHandler,
    SyncLinkProposeHandler,
    SyncLinkRejectedHandler,
    SyncLinkRemovedHandler,
    SyncPeerGroupsHandler,
    SyncPeerHandshakeHandler,
    SyntheticPhotometryHandler,
    SysInfoHandler,
    TaxonomyHandler,
    TeamHandler,
    TeamImageHandler,
    TelescopeHandler,
    TermsOfServiceHandler,
    ThumbnailHandler,
    ThumbnailPathHandler,
    TNSClassificationsHandler,
    TNSValuesHandler,
    TopicFeedHandler,
    TopicHandler,
    TopicSourceHandler,
    TopicSubscriptionHandler,
    UnsourcedFinderHandler,
    UserACLHandler,
    UserActivityHandler,
    UserApplicationHandler,
    UserHandler,
    UserObjListHandler,
    UserPublicProfileHandler,
    UserRoleHandler,
    VizierQueryHandler,
    WeatherHandler,
)
from skyportal.handlers.api.internal import (
    AcrossInstrumentsHandler,
    AcrossJointVisibilityHandler,
    AltdataInfoHandler,
    AnnotationsInfoHandler,
    BulkNotificationHandler,
    DBInfoHandler,
    EphemerisHandler,
    FilterWavelengthHandler,
    LogHandler,
    MemoryHandler,
    NotificationHandler,
    NotificationTestHandler,
    PaperCornerHandler,
    PlotAssignmentAirmassHandler,
    PlotHoursBelowAirmassHandler,
    PlotObjTelAirmassHandler,
    ProfileHandler,
    ProfileLoginHandler,
    RecentGcnEventsHandler,
    RecentGcnExtractionsHandler,
    RecentSourcesHandler,
    RoboticInstrumentsHandler,
    SourceCountHandler,
    SourceViewsHandler,
    StandardsHandler,
    TelegramLinkHandler,
    TokenHandler,
    TopContributorsHandler,
)
from skyportal.handlers.api.observation_log import SourceObservationLogHandler
from skyportal.handlers.api.site_announcement import SiteAnnouncementHandler
from skyportal.handlers.api.source_explorer import (
    SourceExplorerColumnsHandler,
    SourceExplorerRefreshHandler,
    SourceExplorerTableHandler,
)
from skyportal.handlers.mcp import MCPHandler
from skyportal.handlers.public import (
    ApplyPageHandler,
    CachedSourceFinderHandler,
    PublicCampaignPageHandler,
    PublicCampaignProductDownloadHandler,
    PublicGcnEventPageHandler,
    ReleaseHandler,
    ReleaseSourcePageHandler,
    ReportHandler,
    SourcePageHandler,
)

from . import model_util
from .models import DBSession, db_engine, init_db
from .utils.observability import setup_observability

log = make_log("app_server")

DEFAULT_SECRET_KEY = "abc01234"


class CustomApplication(tornado.web.Application):
    def log_request(self, handler):
        # We don't want to log expected exceptions intentionally raised
        # during auth pipeline; those requests are routed to the auth backend
        if any(
            f"/{backend['name']}" in str(handler.request.uri)
            for backend in configured_backends()
        ):
            return
        return super().log_request(handler)


skyportal_handlers = [
    # API endpoints
    (r"/api/acls", ACLHandler),
    (r"/api/allocation/report(/[0-9]+)", AllocationReportHandler),
    (r"/api/allocation/observation_plans/([0-9]+)", AllocationObservationPlanHandler),
    (r"/api/allocation(/.*)?", AllocationHandler),
    (r"/api/analysis_service(/[0-9]+)?/default_analysis(/.*)?", DefaultAnalysisHandler),
    (r"/api/analysis_service(/.*)?", AnalysisServiceHandler),
    (
        r"/api/(obj)/([0-9A-Za-z-_]+)/analysis_upload(/[0-9]+)?",
        AnalysisUploadOnlyHandler,
    ),
    (r"/api/(obj)/([0-9A-Za-z-_]+)/analysis(/[0-9]+)?", AnalysisHandler),
    (r"/api/(obj)/analysis(/[0-9]+)?", AnalysisHandler),
    (
        r"/api/(obj)/analysis(/[0-9]+)/(corner|results|plots)(/[0-9]+)?",
        AnalysisProductsHandler,
    ),
    # GCN-event analyses: the resource id is a dateobs (has ':'/'T'), so match it
    # broadly like the other /api/gcn_event routes. The trailing capture is the
    # analysis_service_id on POST and the analysis_id on GET/DELETE.
    (r"/api/(gcn_event)/(.*)/analysis(/[0-9]+)?", AnalysisHandler),
    (r"/api/(gcn_event)/analysis(/[0-9]+)?", AnalysisHandler),
    (
        r"/api/(gcn_event)/analysis(/[0-9]+)/(corner|results|plots)(/[0-9]+)?",
        AnalysisProductsHandler,
    ),
    (r"/api/assignment(/.*)?", AssignmentHandler),
    (r"/api/brokers/([0-9]+)/filter/test", BrokerFilterTestHandler),
    (
        r"/api/brokers/([0-9]+)/filters/([0-9]+)/validate",
        BrokerFilterValidateHandler,
    ),
    (
        r"/api/brokers/([0-9]+)/filters/([0-9]+)/backfill",
        BrokerFilterBackfillHandler,
    ),
    (r"/api/brokers/([0-9]+)/filter_modules(?:/([^/]+))?", BrokerFilterModulesHandler),
    (r"/api/brokers/filters", BrokerFilterCatalogHandler),
    (r"/api/brokers/filters/([0-9]+)/attach", BrokerFilterAttachHandler),
    (
        r"/api/brokers/([0-9]+)/credentials(?:/(topics|replay))?",
        BrokerCredentialHandler,
    ),
    (r"/api/brokers/([0-9]+)/filters(?:/([0-9]+))?", BrokerFiltersHandler),
    (r"/api/brokers/([0-9]+)/alerts/([^/]+)/cutouts", BrokerCutoutsHandler),
    (r"/api/brokers/([0-9]+)/cone_search", BrokerConeSearchHandler),
    (r"/api/brokers/([0-9]+)/objects/([^/]+)/photometry", BrokerPhotometryHandler),
    (r"/api/brokers/([0-9]+)/alerts/([^/]+)/photometry", BrokerPhotometryHandler),
    # Before the bare photometry route below, whose [^/]+ would otherwise
    # swallow the id and never reach this one.
    (r"/api/brokers/photometry/([0-9]+)/alert", PhotometryAlertHandler),
    # Broker-served points were never saved, so they carry their own
    # alert id instead of a row to look it up by.
    (r"/api/brokers/photometry/alert", PhotometryAlertHandler),
    # non-numeric, so this never shadows the numeric /api/brokers/{id} routes
    (r"/api/brokers/photometry/([^/]+)", BrokerDefaultPhotometryHandler),
    (r"/api/brokers/hosts", BrokerDefaultHostsHandler),
    (r"/api/brokers/([0-9]+)/objects/([^/]+)/save", BrokerSaveHandler),
    (r"/api/brokers/([0-9]+)/alerts/([^/]+)/save", BrokerSaveHandler),
    (r"/api/brokers/([0-9]+)/objects/([^/]+)", BrokerObjectHandler),
    (r"/api/brokers/([0-9]+)/alerts/(.+)", BrokerObjectHandler),
    (r"/api/brokers/([0-9]+)/alerts", BrokerAlertsHandler),
    (r"/api/brokers(?:/([0-9]+))?", BrokerHandler),
    (r"/api/candidates_filter", CandidateFilterHandler),
    (r"/api/candidates/scan_reports/([0-9]+)/items(/[0-9]+)?", ScanReportItemHandler),
    (r"/api/candidates/scan_reports", ScanReportHandler),
    (r"/api/candidates/bulk_delete", BulkDeleteCandidatesHandler),
    (r"/api/candidates(/[0-9A-Za-z-_]+)/([0-9]+)", CandidateHandler),
    (r"/api/candidates(/.*)?", CandidateHandler),
    (r"/api/catalogs/swift_lsxps", SwiftLSXPSQueryHandler),
    (r"/api/catalogs/gaia_alerts", GaiaPhotometricAlertsQueryHandler),
    (r"/api/catalogs", LocalCatalogHandler),
    (r"/api/catalogs/resolve", LocalCatalogResolveHandler),
    (r"/api/catalogs/crossmatch", LocalCatalogCrossmatchHandler),
    (r"/api/catalogs/uploads", CatalogUploadHandler),
    (r"/api/catalogs/uploads/([0-9a-f-]{36})", CatalogUploadStatusHandler),
    (r"/api/catalogs/uploads/([0-9a-f-]{36})/finalize", CatalogUploadFinalizeHandler),
    (
        r"/api/catalogs/uploads/([0-9a-f-]{36})/(galaxies|basic|ident|points)/([0-9]{1,6})",
        CatalogUploadChunkHandler,
    ),
    (r"/api/catalog_queries", CatalogQueryHandler),
    (r"/api/classification_queue", ClassificationQueueHandler),
    (r"/api/classification/votes(/.*)?", ClassificationVotesHandler),
    (r"/api/classification/sources(/.*)?", ObjClassificationQueryHandler),
    (r"/api/classification(/[0-9]+)?", ClassificationHandler),
    (r"/api/enum_types", EnumTypesHandler),
    (
        r"/api/default_followup_request(/[0-9A-Za-z-_\.\+]+)?",
        DefaultFollowupRequestHandler,
    ),
    (
        r"/api/default_gcn_tag(/[0-9A-Za-z-_\.\+]+)?",
        DefaultGcnTagHandler,
    ),
    (
        r"/api/default_observation_plan(/[0-9A-Za-z-_\.\+]+)?",
        DefaultObservationPlanRequestHandler,
    ),
    (
        r"/api/default_survey_efficiency(/[0-9A-Za-z-_\.\+]+)?",
        DefaultSurveyEfficiencyRequestHandler,
    ),
    (r"/api/facility", FacilityMessageHandler),
    (r"/api/filters(/.*)?", FilterHandler),
    (
        r"/api/followup_request/([0-9A-Za-z-_\.\+]+)/comment",
        FollowupRequestCommentHandler,
    ),
    (r"/api/followup_request/watch(/[0-9]+)", FollowupRequestWatcherHandler),
    (r"/api/followup_request/schedule(/[0-9]+)", FollowupRequestSchedulerHandler),
    (r"/api/followup_request/([0-9]+)/script", FollowupRequestScriptHandler),
    (
        r"/api/followup_request/prioritization(/.*)?",
        FollowupRequestPrioritizationHandler,
    ),
    (r"/api/followup_request/([0-9]+)/photometry", FollowupRequestPhotometryHandler),
    (r"/api/followup_request(/.*)?", FollowupRequestHandler),
    (r"/api/photometry_request(/.*)", PhotometryRequestHandler),
    (r"/api/galaxy_catalog/ascii", GalaxyASCIIFileHandler),
    (r"/api/galaxy_catalog(/[0-9A-Za-z-_\.\+]+)?", GalaxyCatalogHandler),
    (
        r"/api/earthquake/([0-9A-Za-z-_\.\+]+)/mmadetector/([0-9A-Za-z-_\.\+]+)/predictions",
        EarthquakePredictionHandler,
    ),
    (
        r"/api/earthquake/([0-9A-Za-z-_\.\+]+)/mmadetector/([0-9A-Za-z-_\.\+]+)/measurements",
        EarthquakeMeasurementHandler,
    ),
    (
        r"/api/(sources|spectra|gcn_event|shift|earthquake)(/[0-9A-Za-z-_\.\+:]+)?/comments(/[0-9]+)?",
        CommentHandler,
    ),
    (
        r"/api/(sources|spectra|gcn_event|shift|earthquake)(/[0-9A-Za-z-_\.\+:]+)/comments(/[0-9]+)/attachment",
        CommentAttachmentHandler,
    ),
    # Allow the '.pdf' suffix for the attachment route, as the
    # react-file-previewer package expects URLs ending with '.pdf' to
    # load PDF files.
    (
        r"/api/(sources|spectra|gcn_event|shift|earthquake)/([0-9A-Za-z-_\.\+:]+)/comments(/[0-9]+)/attachment.pdf",
        CommentAttachmentHandler,
    ),
    (
        r"/api/gcn_event(/[0-9]+)/observation_plan_requests",
        GcnEventObservationPlanRequestsHandler,
    ),
    (
        r"/api/gcn_event(/[0-9]+)/survey_efficiency",
        GcnEventSurveyEfficiencyHandler,
    ),
    (
        r"/api/gcn_event(/[0-9]+)/catalog_query",
        GcnEventCatalogQueryHandler,
    ),
    (
        r"/api/(source|spectra|gcn_event|shift|earthquake)/([0-9A-Za-z-_\.\+]+)/reminders(/[0-9]+)?",
        ReminderHandler,
    ),
    (r"/api/moving_object/([0-9A-Za-z-_\.\+]+)/followup", MovingObjectFollowupHandler),
    (r"/api/moving_object/track", MovingObjectTrackHandler),
    (r"/api/moving_object/track/([0-9A-Za-z-_.+~]+)/mpc", MovingObjectTrackMPCHandler),
    (
        r"/api/moving_object/track/([0-9A-Za-z-_.+~]+)/known",
        MovingObjectTrackKnownHandler,
    ),
    (r"/api/moving_object/track/([0-9A-Za-z-_.+~]+)", MovingObjectTrackLookupHandler),
    (r"/api/earthquake/status", EarthquakeStatusHandler),
    (r"/api/earthquake(/.*)?", EarthquakeHandler),
    (r"/api/gcn_event(/.*)/alias", GcnEventAliasesHandler),
    (r"/api/gcn_event(/[^/]+)/associations(?:/([0-9]+))?", GcnEventAssociationsHandler),
    (
        r"/api/campaign_plans/subscriptions",
        CampaignPlanSubscriptionListHandler,
    ),
    (r"/api/campaign_plans/([0-9]+)", CampaignPlanHandler),
    (
        r"/api/campaign_plans/([0-9]+)/from_default",
        CampaignPlanFromDefaultHandler,
    ),
    (
        r"/api/campaign_plans/([0-9]+)/subscriptions",
        CampaignPlanSubscriptionHandler,
    ),
    (r"/api/campaigns", CampaignHandler),
    (r"/api/campaigns/event/([0-9]+)", CampaignHandler),
    (r"/api/campaigns/([0-9]+)/decision", CampaignDecisionHandler),
    (r"/api/campaigns/([0-9]+)/products(/[0-9]+)?", CampaignDataProductHandler),
    (r"/api/gcn_association_rules(/[0-9]+)?", GcnAssociationRuleHandler),
    (r"/api/gcn_event(/.*)/triggered(/.*)?", GcnEventTriggerHandler),
    (r"/api/gcn_event(/.*)/gracedb", GcnGraceDBHandler),
    (r"/api/gcn_event/(.*)/crossmatch", GcnEventCrossmatchHandler),
    (r"/api/gcn_event/(.*)/report(/.*)?", GcnReportHandler),
    (r"/api/gcn_event(/.*)/tach", GcnTachHandler),
    (r"/api/gcn_event/(.*)/summary(/.*)?", GcnSummaryHandler),
    (r"/api/gcn_event/(.*)/instrument(/.*)?", GcnEventInstrumentFieldHandler),
    (r"/api/gcn_event(/.*)/users(/[0-9]+)?", GcnEventUserHandler),
    (r"/api/gcn_event(/.*)/notice/([0-9]+)/download", GcnEventNoticeDownloadHandler),
    (r"/api/gcn_event/tags(/.*)?", GcnEventTagsHandler),
    (r"/api/gcn_event/(.*)/extractions", GcnEventExtractionsHandler),
    (r"/api/gcn_event/properties", GcnEventPropertiesHandler),
    (r"/api/gcn_event/circulars", GcnEventCircularsHandler),
    (r"/api/gcn_event/(.*)/summarize", GcnEventSummarizeHandler),
    (r"/api/gcn_event/(.*)/valency", GcnPublicationReportHandler),
    (r"/api/gcn_event/(.*)/publication_report", GcnPublicationReportHandler),
    (r"/api/gcn_event/(.*)/highlight", GcnEventHighlightHandler),
    (r"/api/gcn_circulars/auth", GcnCircularAuthHandler),
    (r"/api/gcn_circulars/([0-9]+)", GcnCircularHandler),
    (r"/api/gcn_circulars/auth/authorize", GcnCircularAuthAuthorizeHandler),
    (r"/api/gcn_circulars/auth/callback", GcnCircularAuthCallbackHandler),
    (r"/api/gcn_event(/.*)?", GcnEventHandler),
    (r"/api/sources_in_gcn/([0-9T\\:\\.\\-]+)(/.*)?", GcnEventObjHandler),
    (r"/api/associated_gcns/(.*)", GCNsAssociatedWithSourceHandler),
    (
        r"/api/localization(/[0-9]+)/observability",
        ObservationPlanObservabilityPlotHandler,
    ),
    (
        r"/api/localization(/[0-9]+)/airmass(/[0-9]+)?",
        ObservationPlanAirmassChartHandler,
    ),
    (
        r"/api/localization(/[0-9]+)/worldmap",
        ObservationPlanWorldmapPlotHandler,
    ),
    (r"/api/healpix", HealpixUpdateHandler),
    (r"/api/comment_attachment", CommentAttachmentUpdateHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/phot_stat", PhotStatHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/roman_coverage", RomanCoverageHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/similar", SimilarSourcesHandler),
    (r"/api/similarity/vetting", SimilarityVettingHandler),
    (r"/api/similarity/more_like_this", MoreLikeThisHandler),
    (r"/api/phot_stats", PhotStatUpdateHandler),
    (r"/api/phot_stats/aggregate", PhotStatAggregateHandler),
    (r"/api/localization/tags", LocalizationTagsHandler),
    (r"/api/localization/properties", LocalizationPropertiesHandler),
    (r"/api/localization(/.*)/name(/.*)/download", LocalizationDownloadHandler),
    (r"/api/localization(/.*)/name(/.*)?", LocalizationHandler),
    (r"/api/localization(/.*)/notice(/.*)?", LocalizationNoticeHandler),
    (r"/api/localizationcrossmatch", LocalizationCrossmatchHandler),
    (r"/api/groups/public", PublicGroupHandler),
    (r"/api/groups(/[0-9]+)/streams(/[0-9]+)?", GroupStreamHandler),
    (r"/api/groups(/[0-9]+)/users(/.*)?", GroupUserHandler),
    (
        r"/api/groups(/[0-9]+)/usersFromGroups(/.*)?",
        GroupUsersFromOtherGroupsHandler,
    ),
    (r"/api/groups/([0-9]+)/valency", GroupValencyAnalysisHandler),
    (
        r"/api/groups/([0-9]+)/sync_links/([0-9]+)/accept",
        GroupSyncLinkAcceptHandler,
    ),
    (
        r"/api/groups/([0-9]+)/sync_links/([0-9]+)/reject",
        GroupSyncLinkRejectHandler,
    ),
    (r"/api/groups/([0-9]+)/sync_links(?:/([0-9]+))?", GroupSyncLinkHandler),
    (r"/api/groups/([0-9]+)/anomaly_queues", AnomalyQueuesHandler),
    (r"/api/groups/([0-9]+)/anomaly_queues/([0-9]+)", AnomalyQueueHandler),
    (
        r"/api/groups/([0-9]+)/anomaly_queues/([0-9]+)/reviews/([0-9A-Za-z-_\.\+]+)",
        AnomalyReviewHandler,
    ),
    (r"/api/groups(/[0-9]+)?", GroupHandler),
    (r"/api/mmadetector(/[0-9]+)?", MMADetectorHandler),
    (r"/api/mmadetector/spectra(/[0-9]+)?", MMADetectorSpectrumHandler),
    (r"/api/mmadetector/time_intervals(/[0-9]+)?", MMADetectorTimeIntervalHandler),
    (r"/api/listing(/[0-9]+)?", UserObjListHandler),
    (r"/api/group_admission_requests(/[0-9]+)?", GroupAdmissionRequestHandler),
    (r"/api/instrument(/[0-9]+)/fields", InstrumentFieldHandler),
    (r"/api/instrument(/[0-9]+)/log", InstrumentLogHandler),
    (r"/api/instrument(/[0-9]+)/external_api", InstrumentLogExternalAPIHandler),
    (r"/api/instrument(/[0-9]+)/status", InstrumentStatusHandler),
    (r"/api/instrument(/[0-9]+)?", InstrumentHandler),
    (r"/api/invitations(/.*)?", InvitationHandler),
    (r"/api/newsfeed", NewsFeedHandler),
    (r"/api/newsfeed/activity", NewsFeedActivityHandler),
    (r"/api/newsfeed/impressions", NewsFeedImpressionsHandler),
    (r"/api/newsfeed/briefing", NewsFeedBriefingHandler),
    (r"/api/newsfeed/briefing/audio", NewsFeedBriefingAudioHandler),
    (r"/api/observation(/[0-9]+)?", ObservationHandler),
    (r"/api/observation/airmass", ObservationAirmassHandler),
    (r"/api/observation/ascii(/[0-9]+)?", ObservationASCIIFileHandler),
    (r"/api/observation/simsurvey(/[0-9]+)?", ObservationSimSurveyHandler),
    (r"/api/observation/simsurvey(/[0-9]+)/plot", ObservationSimSurveyPlotHandler),
    (r"/api/observation/treasuremap(/[0-9]+)", ObservationTreasureMapHandler),
    (r"/api/observation/external_api(/[0-9]+)?", ObservationExternalAPIHandler),
    (r"/api/observation/quality", ObservationQualityHandler),
    (r"/api/observing_run(/[0-9]+)/not_observed", ObservingRunBulkEditHandler),
    (r"/api/observing_run(/[0-9]+)?", ObservingRunHandler),
    (r"/api/observation_plan/manual", ObservationPlanManualRequestHandler),
    (r"/api/observation_plan/plan_names", ObservationPlanNameHandler),
    (r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)?", ObservationPlanRequestHandler),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/treasuremap",
        ObservationPlanTreasureMapHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/gcn",
        ObservationPlanGCNHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/queue",
        ObservationPlanSubmitHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/movie",
        ObservationPlanMovieHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/simsurvey/plot",
        ObservationPlanSimSurveyPlotHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/simsurvey",
        ObservationPlanSimSurveyHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/geojson",
        ObservationPlanGeoJSONHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/survey_efficiency",
        ObservationPlanSurveyEfficiencyHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/observing_run",
        ObservationPlanCreateObservingRunHandler,
    ),
    (
        r"/api/observation_plan(/[0-9A-Za-z-_\.\+]+)/fields",
        ObservationPlanFieldsHandler,
    ),
    (r"/api/objs(/[0-9A-Za-z-_\.\+]+)", ObjHandler),
    (r"/api/objtagoption(/[0-9]+)?", ObjTagOptionHandler),
    (r"/api/objtag(/[0-9]+)?", ObjTagHandler),
    (r"/api/photometry/([0-9]+)/groups/([0-9]+)", PhotometryGroupsHandler),
    (r"/api/photometry(/[0-9]+)?", PhotometryHandler),
    (r"/api/photometry(/[0-9]+)/validation", PhotometryValidationHandler),
    (r"/api/photometric_series(/[0-9]+)?", PhotometricSeriesHandler),
    (r"/api/summary_query", SummaryQueryHandler),
    (r"/api/data_access_request(/[0-9]+)?", DataAccessRequestHandler),
    (r"/api/sharing", SharingHandler),
    (r"/api/shifts/summary(/[0-9]+)?", ShiftSummary),
    (r"/api/shifts(/[0-9]+)?", ShiftHandler),
    (r"/api/shifts(/[0-9]+)/users(/[0-9]+)?", ShiftUserHandler),
    (r"/api/photometry/bulk_delete/(.*)", BulkDeletePhotometryHandler),
    (r"/api/photometry/range(/.*)?", PhotometryRangeHandler),
    (r"/api/photometry/origins", PhotometryOriginHandler),
    (r"/api/recurring_api(/.*)?", RecurringAPIHandler),
    (r"/api/roles", RoleHandler),
    (r"/api/skymap_trigger(/[0-9]+)?", SkymapTriggerAPIHandler),
    (r"/api/peer_instances/([0-9]+)/groups", PeerInstanceGroupsHandler),
    (r"/api/peer_instances(?:/([0-9]+))?", PeerInstanceHandler),
    (r"/api/sync_links/copies/(comment|spectrum)/([0-9]+)", SyncCopyHandler),
    (r"/api/sync_links/handshake", SyncPeerHandshakeHandler),
    (r"/api/sync_links/groups", SyncPeerGroupsHandler),
    (r"/api/sync_links/propose", SyncLinkProposeHandler),
    (r"/api/sync_links/([0-9]+)/accepted", SyncLinkAcceptedHandler),
    (r"/api/sync_links/([0-9]+)/rejected", SyncLinkRejectedHandler),
    (r"/api/sync_links/([0-9]+)/removed", SyncLinkRemovedHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/copy_photometry", SourceCopyPhotometryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/photometry", ObjPhotometryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/spectra", ObjSpectraHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/host", ObjHostHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/offsets", SourceOffsetsHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/finder", SourceFinderHandler),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/scout_ephemeris",
        ScoutEphemerisHandler,
    ),
    (r"/api/finder_chart/facilities", FinderChartFacilitiesHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/classifications", ObjClassificationHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/groups", ObjGroupsHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/labels", SourceLabelsHandler),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/data_availability",
        DataAvailabilityHandler,
    ),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/scheduled_observations",
        ScheduledObservationsHandler,
    ),
    (r"/api/duplicate_scheduling", DuplicateSchedulingHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/highlight", SourceHighlightHandler),
    (r"/api/astronotes/([0-9]+-[0-9]+)/highlight", AstroNoteHighlightHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/prediction", SourcePredictionHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/reactions", SourceReactionHandler),
    (r"/api/source_interests", SourceInterestListHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/interests", SourceInterestHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/interests(/[0-9]+)", SourceInterestHandler),
    (r"/api/priority_metrics(/[0-9]+)?", PriorityMetricHandler),
    (r"/api/priority_scores/bulk", ObjPriorityScoreBulkHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/priority_scores", ObjPriorityScoreHandler),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/priority_scores(/[0-9]+)",
        ObjPriorityScoreHandler,
    ),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/color_mag", ObjColorMagHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/gcn_event", ObjGcnEventHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/mpc", ObjMPCHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/tns", ObjTNSHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/position", ObjPositionHandler),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/acknowledgment",
        ObjAcknowledgmentHandler,
    ),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/observability",
        SourceObservabilityPlotHandler,
    ),
    (
        r"/api/(sources|spectra|gcn_event|shift|earthquake)/([0-9A-Za-z-_\.\+:]+)/comments/channels",
        CommentChannelHandler,
    ),
    (r"/api/(sources|spectra)/([0-9A-Za-z-_\.\+]+)/comments", CommentHandler),
    (r"/api/(sources|spectra)/([0-9A-Za-z-_\.\+]+)/comments(/[0-9]+)?", CommentHandler),
    (
        r"/api/(sources|spectra)(/[0-9A-Za-z-_\.\+]+)/comments(/[0-9]+)/attachment",
        CommentAttachmentHandler,
    ),
    # Allow the '.pdf' suffix for the attachment route, as the
    # react-file-previewer package expects URLs ending with '.pdf' to
    # load PDF files.
    (
        r"/api/(sources|spectra)/([0-9A-Za-z-_\.\+]+)/comments(/[0-9]+)/attachment.pdf",
        CommentAttachmentHandler,
    ),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/alma", ALMAQueryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/gaia", GaiaQueryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/irsa", IRSAQueryWISEHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/vizier", VizierQueryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/datalab", DatalabQueryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/ps1", PS1QueryHandler),
    (r"/api/sources(/[0-9A-Za-z-_\.\+]+)/annotations/spherex", SpherexQueryHandler),
    (
        r"/api/(sources|spectra|photometry)(/[0-9A-Za-z-_\.\+]+)/annotations",
        AnnotationHandler,
    ),
    (
        r"/api/(sources|spectra|photometry)(/[0-9A-Za-z-_\.\+]+)/annotations(/[0-9]+)?",
        AnnotationHandler,
    ),
    (
        r"/api/sources(/[0-9A-Za-z-_\.\+]+)/triggers(/[0-9]+)?",
        SourceAllocationTriggerHandler,
    ),
    (r"/api/source_table", SourceExplorerTableHandler),
    (r"/api/source_table/columns", SourceExplorerColumnsHandler),
    (r"/api/source_table/refresh", SourceExplorerRefreshHandler),
    (
        r"/api/sources/([0-9A-Za-z-_\.\+]+)/observation_log",
        SourceObservationLogHandler,
    ),
    (
        r"/api/sources/([0-9A-Za-z-_\.\+]+)/observation_log/([0-9A-Za-z-]+)",
        SourceObservationLogHandler,
    ),
    (r"/api/sources(/[^/]*)?", SourceHandler),
    (r"/api/source_exists(/.*)?", SourceExistsHandler),
    (r"/api/source_notifications", SourceNotificationHandler),
    (r"/api/source_position_search", SourcePositionSearchHandler),
    (r"/api/source_groups(/.*)?", SourceGroupsHandler),
    (r"/api/data_sharing/bulk", BulkDataShareHandler),
    (r"/api/spatial_catalog/ascii", SpatialCatalogASCIIFileHandler),
    (r"/api/spatial_catalog/contains", SpatialCatalogContainmentHandler),
    (r"/api/spatial_catalog(/[0-9A-Za-z-_\.\+]+)?", SpatialCatalogHandler),
    (r"/api/spectra/bulk", BulkSpectraHandler),
    (r"/api/spectra/([0-9]+)/groups/([0-9]+)", SpectrumGroupsHandler),
    (r"/api/spectra(/[0-9]+)?", SpectrumHandler),
    (r"/api/spectra/parse/ascii", SpectrumASCIIFileParser),
    (r"/api/spectra/ascii(/[0-9]+)?", SpectrumASCIIFileHandler),
    (r"/api/spectra/synthphot(/[0-9]+)?", SyntheticPhotometryHandler),
    (r"/api/spectra/range(/.*)?", SpectrumRangeHandler),
    # FIXME: TODO: Deprecated, to be removed in an upcoming release
    (r"/api/spectrum(/[0-9]+)?", SpectrumHandler),
    (r"/api/spectrum/parse/ascii", SpectrumASCIIFileParser),
    (r"/api/spectrum/ascii(/[0-9]+)?", SpectrumASCIIFileHandler),
    (r"/api/spectrum/range(/.*)?", SpectrumRangeHandler),
    # End deprecated
    (r"/api/streams(/[0-9]+)/users(/.*)?", StreamUserHandler),
    (r"/api/streams(/[0-9]+)?", StreamHandler),
    (r"/api/super_objs(/[0-9]+)?", SuperObjHandler),
    (
        r"/api/survey_efficiency/observations(/[0-9]+)?",
        SurveyEfficiencyForObservationsHandler,
    ),
    (
        r"/api/survey_efficiency/observation_plan(/[0-9]+)?",
        SurveyEfficiencyForObservationPlanHandler,
    ),
    (r"/api/db_stats", StatsHandler),
    (r"/api/db_stats/history", StatsHistoryHandler),
    (r"/api/sysinfo", SysInfoHandler),
    (r"/api/deployments", DeploymentHandler),
    (r"/api/site_announcements", SiteAnnouncementHandler),
    (r"/api/instance_managers(/[0-9]+)?", InstanceManagerHandler),
    (r"/api/feedback(/[0-9]+)?", FeedbackHandler),
    (r"/api/feedback/([0-9]+)/replies", FeedbackReplyHandler),
    (r"/api/discussions(/[0-9]+)?", DiscussionHandler),
    (r"/api/discussions/([0-9]+)/messages(/[0-9]+)?", DiscussionMessageHandler),
    (r"/api/discussions/([0-9]+)/members(/[0-9]+)?", DiscussionMemberHandler),
    (r"/api/discussions/([0-9]+)/membership", DiscussionMembershipHandler),
    (r"/api/comment_threads", CommentThreadHandler),
    (r"/api/topics/feed", TopicFeedHandler),
    (r"/api/topics(/[0-9]+)?", TopicHandler),
    (r"/api/topics/([0-9]+)/subscription", TopicSubscriptionHandler),
    (r"/api/topics/([0-9]+)/sources(/[0-9A-Za-z-_\.\+]+)?", TopicSourceHandler),
    (r"/api/config", ConfigHandler),
    (r"/api/assistant/conversations", AssistantConversationHandler),
    (r"/api/assistant/messages", AssistantMessageHandler),
    (r"/api/assistant/usage", AssistantUsageHandler),
    (r"/api/reasoning_ledger/([a-z_]+)/([^/]+)", ReasoningLedgerHandler),
    (r"/api/assistant_queries(/[0-9]+)?", AssistantQueryHandler),
    (r"/api/assistant_queries/([0-9]+)/runs", AssistantQueryRunHandler),
    (
        r"/api/assistant_queries/([0-9]+)/subscription",
        AssistantQuerySubscriptionHandler,
    ),
    (r"/api/taxonomy(/.*)?", TaxonomyHandler),
    (r"/api/teams(/[0-9]+)?", TeamHandler),
    (r"/api/teams/([0-9]+)/(logo|background)", TeamImageHandler),
    (r"/api/telescope(/[0-9]+)?", TelescopeHandler),
    (r"/api/terms_of_service", TermsOfServiceHandler),
    (r"/api/thumbnail(/[0-9]+)?", ThumbnailHandler),
    (r"/api/thumbnailPath", ThumbnailPathHandler),
    # Sharing service endpoints
    (
        r"/api/sharing_service/submission(/[0-9]+)?",
        SharingServiceSubmissionHandler,
    ),
    (r"/api/sharing_service/tns_classifications", TNSClassificationsHandler),
    (r"/api/sharing_service/tns_values", TNSValuesHandler),
    (r"/api/sharing_service/publication_reports", PublicationReportsHandler),
    (
        r"/api/sharing_service(/[0-9]+)/coauthor(/[0-9]+)?",
        SharingServiceCoauthorHandler,
    ),
    (
        r"/api/sharing_service(/[0-9]+)/group(/[0-9]+)?",
        SharingServiceGroupHandler,
    ),
    (
        r"/api/sharing_service(/[0-9]+)/group(/[0-9]+)/auto_publisher(/[0-9]+)?",
        SharingServiceGroupAutoPublisherHandler,
    ),
    (r"/api/sharing_service(/[0-9]+)?", SharingServiceHandler),
    (r"/api/unsourced_finder", UnsourcedFinderHandler),
    (r"/api/user_applications(/[0-9]+)?", UserApplicationHandler),
    (r"/api/user/([0-9]+)/activity", UserActivityHandler),
    (r"/api/user/([0-9]+)/profile", UserPublicProfileHandler),
    (r"/api/user(/[0-9]+)/acls(/.*)?", UserACLHandler),
    (r"/api/user(/[0-9]+)/roles(/.*)?", UserRoleHandler),
    (r"/api/user(/.*)?", UserHandler),
    (r"/api/weather(/.*)?", WeatherHandler),
    # strictly require uuid4 token for this unauthenticated endpoint
    (
        r"/api/webhook/(obj|gcn_event)_analysis/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})?",
        AnalysisWebhookHandler,
    ),
    # Public pages managed by the API.
    (r"/api/public_pages/source(/[0-9A-Za-z-_\.\+]+)", PublicSourcePageHandler),
    (r"/api/public_pages/release(/[0-9]+)?", PublicReleaseHandler),
    (r"/api/sources/([0-9A-Za-z-_\.\+]+)/valency", SourcePublicationReportHandler),
    (
        r"/api/sources/([0-9A-Za-z-_\.\+]+)/publication_report",
        SourcePublicationReportHandler,
    ),
    (
        r"/api/sources/([0-9A-Za-z-_\.\+]+)/publication_report/check",
        SourcePublicationCheckHandler,
    ),
    (
        r"/api/sources/([0-9A-Za-z-_\.\+]+)/colocated_records",
        SourceColocatedRecordsHandler,
    ),
    # Internal API endpoints
    (r"/api/internal/tokens(/[0-9A-Za-z-]+)?", TokenHandler),
    (r"/api/internal/profile(/[0-9]+)?", ProfileHandler),
    (r"/api/internal/profile/logins/([0-9]+)", ProfileLoginHandler),
    (r"/api/internal/dbinfo", DBInfoHandler),
    (r"/api/internal/memory", MemoryHandler),
    (r"/api/internal/source_views(/.*)?", SourceViewsHandler),
    (r"/api/internal/source_counts(/.*)?", SourceCountHandler),
    (r"/api/internal/top_contributors(/.*)?", TopContributorsHandler),
    (r"/api/internal/source_savers(/.*)?", TopContributorsHandler),
    (r"/api/internal/instrument_forms", RoboticInstrumentsHandler),
    (r"/api/internal/broker_apis", BrokerAPIsHandler),
    (r"/api/internal/followup_apis", FollowupAPIsHandler),
    (r"/api/internal/standards", StandardsHandler),
    (r"/api/internal/wavelengths(/.*)?", FilterWavelengthHandler),
    (r"/api/internal/plot/airmass/assignment/(.*)", PlotAssignmentAirmassHandler),
    (
        r"/api/internal/plot/airmass/objtel/(.*)/([0-9]+)",
        PlotObjTelAirmassHandler,
    ),
    (
        r"/api/internal/plot/airmass/hours_below/(.*)/([0-9]+)",
        PlotHoursBelowAirmassHandler,
    ),
    (r"/api/internal/ephemeris(/[0-9]+)?", EphemerisHandler),
    (r"/api/internal/across/instruments", AcrossInstrumentsHandler),
    (
        r"/api/internal/across/joint_visibility/(.*)",
        AcrossJointVisibilityHandler,
    ),
    (r"/api/internal/log(/.*)?", LogHandler),
    (r"/api/internal/paper_corner", PaperCornerHandler),
    (r"/api/internal/recent_sources(/.*)?", RecentSourcesHandler),
    (r"/api/internal/altdata_info", AltdataInfoHandler),
    (r"/api/internal/annotations_info", AnnotationsInfoHandler),
    (r"/api/internal/notifications(/[0-9]+)?", NotificationHandler),
    (r"/api/internal/notifications/all", BulkNotificationHandler),
    (r"/api/internal/notifications_test(/[0-9]+)?", NotificationTestHandler),
    (r"/api/internal/telegram_link", TelegramLinkHandler),
    (r"/api/internal/survey_thumbnail", SurveyThumbnailHandler),
    (r"/api/internal/recent_gcn_events", RecentGcnEventsHandler),
    (r"/api/internal/recent_gcn_extractions", RecentGcnExtractionsHandler),
    (r"/api/.*", InvalidEndpointHandler),
    # Stateless MCP endpoint for AI assistants; see doc/mcp.md
    (r"/mcp", MCPHandler),
    # Public pages.
    (
        r"/public/sources(?:/)?([0-9A-Za-z-_\.\+]+)?(?:/)?(?:version)?(?:/)?([0-9a-f]+)?",
        SourcePageHandler,
    ),
    (
        r"/public/releases/([0-9A-Za-z-_\.\+]+)/sources/([0-9A-Za-z-_\.\+]+)/version/([0-9a-f]+)",
        ReleaseSourcePageHandler,
    ),
    (r"/public/releases(?:/)?([0-9A-Za-z-_\.\+]+)?", ReleaseHandler),
    (r"/public/reports/(gcn)(/[0-9]+)?(/.*)?", ReportHandler),
    (
        r"/public/campaigns/([0-9]+)/products/([0-9]+)/download",
        PublicCampaignProductDownloadHandler,
    ),
    (r"/public/campaigns(/[0-9]+)?", PublicCampaignPageHandler),
    (r"/public/gcn/([^/]+)", PublicGcnEventPageHandler),
    (r"/public/finding_charts(?:/)?(.*)?", CachedSourceFinderHandler),
    (r"/public/.*", InvalidEndpointHandler),
    # Account application form, for people who do not have an account yet.
    (r"/apply(?:/)?", ApplyPageHandler),
    # Debug and logout pages.
    (r"/become_user(/.*)?", BecomeUserHandler),
    (r"/logout", LogoutHandler),
    # User-facing pages.
    # Route all frontend pages, such as
    # `/source/g647ba`, through the main page.
    (r"/.*", MainPageHandler),
    #
    # Refer to Main.jsx for routing info.
]


def make_app(cfg, baselayer_handlers, baselayer_settings, process=None, env=None):
    """Create and return a `tornado.web.Application` object with specified
    handlers and settings.

    Parameters
    ----------
    cfg : Config
        Loaded configuration.  Can be specified with '--config'
        (multiple uses allowed).
    baselayer_handlers : list
        Tornado handlers needed for baselayer to function.
    baselayer_settings : cfg
        Settings needed for baselayer to function.
    process : int
        When launching multiple app servers, which number is this?
    env : dict
        Environment in which the app was launched.  Currently only has
        one key, 'debug'---true if launched with `--debug`.

    """
    if cfg["app.secret_key"] == DEFAULT_SECRET_KEY:
        if env is None or not env.debug:
            raise RuntimeError(
                "app.secret_key is the one shipped in config.yaml.defaults, so "
                "session cookies and the credentials encrypted in the database "
                "are readable by anyone. Set it to a random string."
            )
        log("Running on the default app.secret_key; development only")

    if cfg.get("testing", False):
        iers_conf.auto_download = False
        iers_conf.iers_degraded_accuracy = "ignore"

    handlers = baselayer_handlers + skyportal_handlers

    # Opt-in OpenTelemetry instrumentation; exposes Prometheus metrics at
    # /api/internal/metrics (matched before the /api/.* catch-all) per worker.
    if setup_observability(cfg):
        handlers = [(r"/api/internal/metrics", MetricsHandler), *handlers]

    settings = baselayer_settings
    # Default Google OAuth2 to prompt=select_account (preserving any
    # operator-configured extra arguments) so users with multiple Google
    # accounts can pick which one to sign in with or link.
    google_auth_extra = dict(
        settings.get("SOCIAL_AUTH_GOOGLE_OAUTH2_AUTH_EXTRA_ARGUMENTS") or {}
    )
    google_auth_extra.setdefault("prompt", "select_account")
    settings.update(
        {
            "SOCIAL_AUTH_GOOGLE_OAUTH2_AUTH_EXTRA_ARGUMENTS": google_auth_extra,
            "SOCIAL_AUTH_PIPELINE": (
                # Get the information we can about the user and return it in a simple
                # format to create the user instance later. In some cases the details are
                # already part of the auth response from the provider, but sometimes this
                # could hit a provider API.
                "social_core.pipeline.social_auth.social_details",
                # Get the social uid from whichever service we're authing thru. The uid is
                # the unique identifier of the given user in the provider.
                "social_core.pipeline.social_auth.social_uid",
                # Verify that the current auth process is valid within the current
                # project, this is where emails and domains whitelists are applied (if
                # defined).
                "social_core.pipeline.social_auth.auth_allowed",
                # Checks if the current social-account is already associated in the site.
                "social_core.pipeline.social_auth.social_user",
                "skyportal.onboarding.get_username",
                "skyportal.onboarding.create_user",
                # Create a user account if we haven't found one yet.
                # 'social_core.pipeline.user.create_user',
                # Create the record that associates the social account with the user.
                "social_core.pipeline.social_auth.associate_user",
                # Populate the extra_data field in the social record with the values
                # specified by settings (and the default ones like access_token, etc).
                "social_core.pipeline.social_auth.load_extra_data",
                # Record provider-reported email/username on the association so
                # multiple accounts from the same provider can be told apart.
                "skyportal.onboarding.save_login_details",
                # Update the user record with info from the auth service only if blank
                "skyportal.onboarding.user_details",
                "skyportal.onboarding.setup_invited_user_permissions",
            ),
            "SOCIAL_AUTH_FIELDS_STORED_IN_SESSION": ["invite_token"],
            "debug": env.debug if env is not None else False,
        }
    )

    sentry_endpoint = cfg.get("external_logging.sentry.endpoint")
    traces_sample_rate = cfg.get("external_logging.sentry.traces_sample_rate", 1.0)
    profiles_sample_rate = cfg.get("external_logging.sentry.profiles_sample_rate", 1.0)

    if sentry_endpoint is not None:
        sentry_sdk.init(
            sentry_endpoint,
            traces_sample_rate=traces_sample_rate,
            profiles_sample_rate=profiles_sample_rate,
            integrations=[TornadoIntegration()],
        )

    app = CustomApplication(handlers, **settings)

    thread_pool_size = cfg.get("app.thread_pool_size")
    if thread_pool_size:
        asyncio.get_event_loop().set_default_executor(
            concurrent.futures.ThreadPoolExecutor(max_workers=int(thread_pool_size))
        )

    default_engine_args = {"pool_size": 10, "max_overflow": 15, "pool_recycle": 3600}
    database_cfg = cfg["database"]
    if database_cfg.get("engine_args", {}) in [None, "", {}]:
        database_cfg["engine_args"] = default_engine_args
    else:
        database_cfg["engine_args"] = {
            **default_engine_args,
            **database_cfg["engine_args"],
        }

    init_db(
        **database_cfg,
        autoflush=False,
    )

    # If tables are found in the database, new tables will only be added
    # in debug mode.  In production, we leave the tables alone, since
    # migrations might be used.
    create_tables(add=env.debug)

    # create_tables() is a no-op outside debug mode, so an unmigrated database
    # reaches this point empty and every later step fails on a missing table or
    # type -- once per worker, on every supervisor restart. Say so instead.
    if not sa.inspect(db_engine()).has_table("users"):
        raise RuntimeError(
            "No tables found in the database. Create the schema first: "
            "`make db_create_tables` (or `alembic upgrade head` where "
            "migrations are used), then start the app."
        )

    model_util.refresh_enums()

    model_util.setup_permissions()
    app.cfg = cfg

    admin_token = model_util.provision_token()
    with open(".tokens.yaml", "w") as f:
        f.write(f"INITIAL_ADMIN: {admin_token.id}\n")
    with open(".tokens.yaml") as f:
        print("-" * 78)
        print("Tokens in .tokens.yaml:")
        print("\n".join(f.readlines()), end="")
        print("-" * 78)

    model_util.provision_public_group()
    if not process:
        try:
            model_util.record_deployment()
        except Exception as e:
            log(f"Could not record the deployment: {e}")
    DBSession.remove()

    return app
