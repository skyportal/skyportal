from .acls import ACLHandler, UserACLHandler
from .allocation import (
    AllocationHandler,
    AllocationObservationPlanHandler,
    AllocationReportHandler,
)
from .analysis import (
    AnalysisHandler,
    AnalysisProductsHandler,
    AnalysisServiceHandler,
    AnalysisUploadOnlyHandler,
    DefaultAnalysisHandler,
)
from .annotation import AnnotationHandler
from .annotation_services import (
    ALMAQueryHandler,
    DatalabQueryHandler,
    GaiaQueryHandler,
    IRSAQueryWISEHandler,
    PS1QueryHandler,
    SpherexQueryHandler,
    VizierQueryHandler,
)
from .anomaly_queue import (
    AnomalyQueueHandler,
    AnomalyQueuesHandler,
    AnomalyReviewHandler,
)
from .assistant import (
    AssistantConversationHandler,
    AssistantMessageHandler,
    AssistantUsageHandler,
)
from .assistant_query import (
    AssistantQueryHandler,
    AssistantQueryRunHandler,
    AssistantQuerySubscriptionHandler,
)
from .broker import (
    BrokerAlertsHandler,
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
    PhotometryAlertHandler,
)
from .broker_apis import BrokerAPIsHandler
from .campaign import (
    CampaignDataProductHandler,
    CampaignDecisionHandler,
    CampaignHandler,
    CampaignPlanFromDefaultHandler,
    CampaignPlanHandler,
    CampaignPlanSubscriptionHandler,
    CampaignPlanSubscriptionListHandler,
)
from .candidate.candidate import BulkDeleteCandidatesHandler, CandidateHandler
from .candidate.candidate_filter import CandidateFilterHandler
from .candidate.scan_report import ScanReportHandler
from .candidate.scan_report_item import ScanReportItemHandler
from .catalog_services import (
    CatalogQueryHandler,
    GaiaPhotometricAlertsQueryHandler,
    SwiftLSXPSQueryHandler,
)
from .catalog_upload import (
    CatalogUploadChunkHandler,
    CatalogUploadFinalizeHandler,
    CatalogUploadHandler,
    CatalogUploadStatusHandler,
)
from .classification import (
    ClassificationHandler,
    ClassificationVotesHandler,
    ObjClassificationHandler,
    ObjClassificationQueryHandler,
)
from .classification_queue import ClassificationQueueHandler
from .colocated_records import SourceColocatedRecordsHandler
from .color_mag import ObjColorMagHandler
from .comment import CommentAttachmentHandler, CommentChannelHandler, CommentHandler
from .comment_attachment import CommentAttachmentUpdateHandler
from .config_handler import ConfigHandler
from .data_access_request import (
    DataAccessRequestHandler,
    DataAvailabilityHandler,
    DuplicateSchedulingHandler,
    ScheduledObservationsHandler,
)
from .data_sharing import (
    BulkDataShareHandler,
    PhotometryGroupsHandler,
    SpectrumGroupsHandler,
)
from .db_stats import StatsHandler, StatsHistoryHandler
from .deployment import DeploymentHandler, InstanceManagerHandler
from .discussion import (
    CommentThreadHandler,
    DiscussionHandler,
    DiscussionMemberHandler,
    DiscussionMembershipHandler,
    DiscussionMessageHandler,
)
from .earthquake import (
    EarthquakeHandler,
    EarthquakeMeasurementHandler,
    EarthquakePredictionHandler,
    EarthquakeStatusHandler,
)
from .enum_types import EnumTypesHandler
from .facility_listener import FacilityMessageHandler
from .feedback import FeedbackHandler, FeedbackReplyHandler
from .filter import FilterHandler
from .followup_apis import FollowupAPIsHandler
from .followup_request import (
    AssignmentHandler,
    DefaultFollowupRequestHandler,
    FollowupRequestCommentHandler,
    FollowupRequestHandler,
    FollowupRequestPrioritizationHandler,
    FollowupRequestSchedulerHandler,
    FollowupRequestScriptHandler,
    FollowupRequestWatcherHandler,
)
from .galaxy import (
    GalaxyASCIIFileHandler,
    GalaxyCatalogHandler,
    ObjHostHandler,
)
from .gcn import (
    DefaultGcnTagHandler,
    GcnCircularHandler,
    GcnEventAliasesHandler,
    GcnEventAssociationsHandler,
    GcnEventCatalogQueryHandler,
    GcnEventCircularsHandler,
    GcnEventExtractionsHandler,
    GcnEventHandler,
    GcnEventInstrumentFieldHandler,
    GcnEventNoticeDownloadHandler,
    GcnEventObservationPlanRequestsHandler,
    GcnEventPropertiesHandler,
    GcnEventSummarizeHandler,
    GcnEventSurveyEfficiencyHandler,
    GcnEventTagsHandler,
    GcnEventTriggerHandler,
    GcnEventUserHandler,
    GcnReportHandler,
    GcnSummaryHandler,
    LocalizationCrossmatchHandler,
    LocalizationDownloadHandler,
    LocalizationHandler,
    LocalizationNoticeHandler,
    LocalizationPropertiesHandler,
    LocalizationTagsHandler,
    ObjGcnEventHandler,
)
from .gcn_association_rule import GcnAssociationRuleHandler  # noqa: F401
from .gcn_circular_auth import (
    GcnCircularAuthAuthorizeHandler,
    GcnCircularAuthCallbackHandler,
    GcnCircularAuthHandler,
)
from .gcn_crossmatch import GcnEventCrossmatchHandler  # noqa: F401
from .gcn_event_obj import (
    GcnEventObjHandler,
    GCNsAssociatedWithSourceHandler,
)
from .gcn_gracedb import GcnGraceDBHandler
from .gcn_publication_report import GcnPublicationReportHandler
from .gcn_tach import GcnTachHandler
from .group import (
    GroupHandler,
    GroupStreamHandler,
    GroupUserHandler,
    GroupUsersFromOtherGroupsHandler,
    ObjGroupsHandler,
)
from .group_admission_request import GroupAdmissionRequestHandler
from .group_sync_link import (
    GroupSyncLinkAcceptHandler,
    GroupSyncLinkHandler,
    GroupSyncLinkRejectHandler,
    SyncCopyHandler,
    SyncLinkAcceptedHandler,
    SyncLinkProposeHandler,
    SyncLinkRejectedHandler,
    SyncLinkRemovedHandler,
    SyncPeerGroupsHandler,
    SyncPeerHandshakeHandler,
)
from .group_valency import GroupValencyAnalysisHandler
from .healpix import HealpixUpdateHandler
from .instrument import InstrumentFieldHandler, InstrumentHandler
from .instrument_log import (
    InstrumentLogExternalAPIHandler,
    InstrumentLogHandler,
    InstrumentStatusHandler,
)
from .invalid import InvalidEndpointHandler
from .invitations import InvitationHandler
from .local_catalog import (
    LocalCatalogCrossmatchHandler,
    LocalCatalogHandler,
    LocalCatalogResolveHandler,
)
from .metrics import MetricsHandler
from .mmadetector import (
    MMADetectorHandler,
    MMADetectorSpectrumHandler,
    MMADetectorTimeIntervalHandler,
)
from .moving_object import (
    MovingObjectFollowupHandler,
    MovingObjectTrackHandler,
    MovingObjectTrackKnownHandler,
    MovingObjectTrackLookupHandler,
    MovingObjectTrackMPCHandler,
)
from .mpc import ObjMPCHandler
from .news_feed import (
    NewsFeedActivityHandler,
    NewsFeedBriefingAudioHandler,
    NewsFeedBriefingHandler,
    NewsFeedHandler,
    NewsFeedImpressionsHandler,
)
from .obj import ObjAcknowledgmentHandler, ObjHandler, ObjPositionHandler
from .observation import (
    ObservationAirmassHandler,
    ObservationASCIIFileHandler,
    ObservationExternalAPIHandler,
    ObservationHandler,
    ObservationQualityHandler,
    ObservationSimSurveyHandler,
    ObservationSimSurveyPlotHandler,
    ObservationTreasureMapHandler,
)
from .observation_plan import (
    DefaultObservationPlanRequestHandler,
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
)
from .observingrun import ObservingRunBulkEditHandler, ObservingRunHandler
from .peer_instance import PeerInstanceGroupsHandler, PeerInstanceHandler
from .phot_stat import (
    PhotStatAggregateHandler,
    PhotStatHandler,
    PhotStatUpdateHandler,
)
from .photometric_series import PhotometricSeriesHandler
from .photometry import (
    BulkDeletePhotometryHandler,
    ObjPhotometryHandler,
    PhotometryHandler,
    PhotometryOriginHandler,
    PhotometryRangeHandler,
)
from .photometry_request import (
    FollowupRequestPhotometryHandler,
    PhotometryRequestHandler,
)
from .photometry_validation import PhotometryValidationHandler
from .priority_score import (
    ObjPriorityScoreBulkHandler,
    ObjPriorityScoreHandler,
    PriorityMetricHandler,
)
from .public_group import PublicGroupHandler
from .public_pages.public_release import PublicReleaseHandler
from .public_pages.public_source_page import PublicSourcePageHandler
from .reasoning_ledger import ReasoningLedgerHandler
from .recurring_api import RecurringAPIHandler
from .reminder import ReminderHandler
from .roles import RoleHandler, UserRoleHandler
from .roman_coverage import RomanCoverageHandler
from .scout import ScoutEphemerisHandler  # noqa: F401
from .sharing import SharingHandler
from .sharing_service.publication_reports import PublicationReportsHandler
from .sharing_service.sharing_service import SharingServiceHandler
from .sharing_service.sharing_service_coauthor import (
    SharingServiceCoauthorHandler,
)
from .sharing_service.sharing_service_group import (
    SharingServiceGroupHandler,
)
from .sharing_service.sharing_service_group_auto_publisher import (
    SharingServiceGroupAutoPublisherHandler,
)
from .sharing_service.sharing_service_submission import (
    SharingServiceSubmissionHandler,
)
from .sharing_service.tns_classifications import TNSClassificationsHandler
from .sharing_service.tns_values import TNSValuesHandler
from .shift import ShiftHandler, ShiftSummary, ShiftUserHandler
from .similarity import (
    MoreLikeThisHandler,
    SimilarityVettingHandler,
    SimilarSourcesHandler,
)
from .skymap_trigger import SkymapTriggerAPIHandler
from .source import (
    FinderChartFacilitiesHandler,
    SourceCopyPhotometryHandler,
    SourceFinderHandler,
    SourceHandler,
    SourceNotificationHandler,
    SourceObservabilityPlotHandler,
    SourceOffsetsHandler,
    SurveyThumbnailHandler,
)
from .source_exists import SourceExistsHandler
from .source_groups import SourceGroupsHandler
from .source_highlight import (
    AstroNoteHighlightHandler,
    GcnEventHighlightHandler,
    SourceHighlightHandler,
    SourcePredictionHandler,
    SourceReactionHandler,
)
from .source_interest import SourceInterestHandler, SourceInterestListHandler
from .source_labels import SourceLabelsHandler
from .source_position_search import SourcePositionSearchHandler
from .source_publication_report import (
    SourcePublicationCheckHandler,
    SourcePublicationReportHandler,
)
from .source_trigger import SourceAllocationTriggerHandler
from .spatial_catalog import (
    SpatialCatalogASCIIFileHandler,
    SpatialCatalogContainmentHandler,
    SpatialCatalogHandler,
)
from .spectrum import (
    BulkSpectraHandler,
    ObjSpectraHandler,
    SpectrumASCIIFileHandler,
    SpectrumASCIIFileParser,
    SpectrumHandler,
    SpectrumRangeHandler,
    SyntheticPhotometryHandler,
)
from .stream import StreamHandler, StreamUserHandler
from .summary_query import SummaryQueryHandler
from .super_obj import SuperObjHandler
from .survey_efficiency import (
    DefaultSurveyEfficiencyRequestHandler,
    SurveyEfficiencyForObservationPlanHandler,
    SurveyEfficiencyForObservationsHandler,
)
from .sysinfo import SysInfoHandler
from .tag import ObjTagHandler, ObjTagOptionHandler
from .taxonomy import TaxonomyHandler
from .team import TeamHandler, TeamImageHandler
from .telescope import TelescopeHandler
from .terms_of_service import TermsOfServiceHandler
from .thumbnail import ThumbnailHandler, ThumbnailPathHandler
from .tns.obj_tns import ObjTNSHandler
from .topic import (
    TopicFeedHandler,
    TopicHandler,
    TopicSourceHandler,
    TopicSubscriptionHandler,
)
from .unsourced_finder import UnsourcedFinderHandler
from .user import (
    UserActivityHandler,
    UserHandler,
    UserPublicProfileHandler,
    set_default_acls,
    set_default_group,
    set_default_role,
)
from .user_application import UserApplicationHandler
from .user_obj_list import UserObjListHandler
from .weather import WeatherHandler
from .webhook import AnalysisWebhookHandler
