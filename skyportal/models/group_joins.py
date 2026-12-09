__all__ = [
    "GroupTaxonomy",
    "GroupComment",
    "GroupAnnotation",
    "GroupClassification",
    "GroupMMADetectorSpectrum",
    "GroupMMADetectorTimeInterval",
    "GroupPhotometry",
    "GroupPhotometricSeries",
    "GroupSpectrum",
    "GroupCommentOnSpectrum",
    "GroupCommentOnGCN",
    "GroupCommentOnEarthquake",
    "GroupCommentOnShift",
    "GroupReminder",
    "GroupReminderOnSpectrum",
    "GroupReminderOnGCN",
    "GroupReminderOnEarthquake",
    "GroupReminderOnShift",
    "GroupAnnotationOnPhotometry",
    "GroupAnnotationOnSpectrum",
    "GroupInvitation",
    "GroupSourceNotification",
    "GroupStream",
    "GroupAnalysisService",
    "GroupObjAnalysis",
    "GroupGcnEventAnalysis",
    "GroupDefaultAnalysis",
    "GroupPublicRelease",
    "GroupScanReport",
    "GroupGcnEvent",
    "GroupGalaxyCatalog",
    "GroupSpatialCatalog",
    "GroupObservingRun",
    "GroupPriorityMetric",
    "system_admin_user_ids",
]

import sqlalchemy as sa

from baselayer.app.models import (
    AccessibleIfUserMatches,
    CustomUserAccessControl,
    RoleACL,
    User,
    UserACL,
    UserRole,
    join_model,
    restricted,
)

from .analysis import (
    AnalysisService,
    DefaultAnalysis,
    GcnEventAnalysis,
    ObjAnalysis,
)
from .annotation import Annotation, AnnotationOnPhotometry, AnnotationOnSpectrum
from .classification import Classification
from .comment import (
    Comment,
    CommentOnEarthquake,
    CommentOnGCN,
    CommentOnShift,
    CommentOnSpectrum,
)
from .filter import Filter
from .galaxy import GalaxyCatalog
from .gcn import GcnEvent
from .group import Group, accessible_by_group_admins, accessible_by_group_members
from .group_sync_link import GroupSyncLink
from .invitation import Invitation
from .mmadetector import MMADetectorSpectrum, MMADetectorTimeInterval
from .observing_run import ObservingRun
from .photometric_series import PhotometricSeries
from .photometry import Photometry
from .priority_score import PriorityMetric
from .public_pages.public_release import PublicRelease
from .reminder import (
    Reminder,
    ReminderOnEarthquake,
    ReminderOnGCN,
    ReminderOnShift,
    ReminderOnSpectrum,
)
from .scan_report.scan_report import ScanReport
from .source_notification import SourceNotification
from .spatial_catalog import SpatialCatalog
from .spectrum import Spectrum
from .stream import Stream, StreamUser
from .survey_efficiency import (
    SurveyEfficiencyForObservationPlan,
    SurveyEfficiencyForObservations,
)
from .taxonomy import Taxonomy

GroupObjAnalysis = join_model("group_obj_analyses", Group, ObjAnalysis)
GroupObjAnalysis.__doc__ = "Join table mapping Groups to ObjAnalysis."
GroupObjAnalysis.delete = GroupObjAnalysis.update = (
    accessible_by_group_admins & GroupObjAnalysis.read
)

GroupGcnEventAnalysis = join_model("group_gcnevent_analyses", Group, GcnEventAnalysis)
GroupGcnEventAnalysis.__doc__ = "Join table mapping Groups to GcnEventAnalysis."
GroupGcnEventAnalysis.delete = GroupGcnEventAnalysis.update = (
    accessible_by_group_admins & GroupGcnEventAnalysis.read
)

GroupAnalysisService = join_model("group_analysisservices", Group, AnalysisService)
GroupAnalysisService.__doc__ = "Join table mapping Groups to Analysis Services."
GroupAnalysisService.delete = GroupAnalysisService.update = (
    accessible_by_group_admins & GroupAnalysisService.read
)

GroupDefaultAnalysis = join_model("group_default_analyses", Group, DefaultAnalysis)
GroupDefaultAnalysis.__doc__ = "Join table mapping Groups to Default Analyses."
GroupDefaultAnalysis.delete = GroupDefaultAnalysis.update = (
    accessible_by_group_admins & GroupDefaultAnalysis.read
)

GroupTaxonomy = join_model("group_taxonomy", Group, Taxonomy)
GroupTaxonomy.__doc__ = "Join table mapping Groups to Taxonomies."
GroupTaxonomy.delete = GroupTaxonomy.update = (
    accessible_by_group_admins & GroupTaxonomy.read
)

GroupComment = join_model("group_comments", Group, Comment)
GroupComment.__doc__ = "Join table mapping Groups to Comments."
GroupComment.delete = GroupComment.update = (
    accessible_by_group_admins & GroupComment.read
)

GroupReminder = join_model("group_reminders", Group, Reminder)
GroupReminder.__doc__ = "Join table mapping Groups to Reminders."
GroupReminder.delete = GroupReminder.update = (
    accessible_by_group_admins & GroupReminder.read
)
GroupSurveyEfficiencyForObservationPlan = join_model(
    "group_survey_efficiency_for_observation_plan",
    Group,
    SurveyEfficiencyForObservationPlan,
)
GroupSurveyEfficiencyForObservationPlan.__doc__ = (
    "Join table mapping Groups to SurveyEfficiencyForObservationPlans."
)
GroupSurveyEfficiencyForObservationPlan.delete = (
    GroupSurveyEfficiencyForObservationPlan.update
) = accessible_by_group_admins & GroupSurveyEfficiencyForObservationPlan.read

GroupSurveyEfficiencyForObservations = join_model(
    "group_survey_efficiency_for_observations", Group, SurveyEfficiencyForObservations
)
GroupSurveyEfficiencyForObservations.__doc__ = (
    "Join table mapping Groups to SurveyEfficiencyForObservations."
)
GroupSurveyEfficiencyForObservations.delete = (
    GroupSurveyEfficiencyForObservations.update
) = accessible_by_group_admins & GroupSurveyEfficiencyForObservations.read

GroupAnnotation = join_model("group_annotations", Group, Annotation)
GroupAnnotation.__doc__ = "Join table mapping Groups to Annotation."
GroupAnnotation.delete = GroupAnnotation.update = (
    accessible_by_group_admins & GroupAnnotation.read
)

GroupClassification = join_model("group_classifications", Group, Classification)
GroupClassification.__doc__ = "Join table mapping Groups to Classifications."
GroupClassification.delete = GroupClassification.update = (
    accessible_by_group_admins & GroupClassification.read
)

GroupPhotometry = join_model(
    "group_photometry", Group, Photometry, index_created_at=False, composite_pk=True
)
GroupPhotometry.__doc__ = "Join table mapping Groups to Photometry."
GroupPhotometry.delete = GroupPhotometry.update = (
    accessible_by_group_admins & GroupPhotometry.read
)

GroupPhotometricSeries = join_model(
    "group_photometric_series", Group, PhotometricSeries
)
GroupPhotometricSeries.__doc__ = "Join table mapping Groups to PhotometricSeries."
GroupPhotometricSeries.delete = GroupPhotometricSeries.update = (
    accessible_by_group_admins & GroupPhotometricSeries.read
)

GroupMMADetectorSpectrum = join_model(
    "group_mmadetector_spectra",
    Group,
    MMADetectorSpectrum,
    overlaps="mmadetector_spectra",
)
GroupMMADetectorSpectrum.__doc__ = "Join table mapping Groups to MMADetectorSpectra."
GroupMMADetectorSpectrum.update = GroupMMADetectorSpectrum.delete = (
    accessible_by_group_admins & GroupMMADetectorSpectrum.read
)

GroupMMADetectorTimeInterval = join_model(
    "group_mmadetector_time_intervals",
    Group,
    MMADetectorTimeInterval,
    overlaps="mmadetector_time_intervals",
)
GroupMMADetectorTimeInterval.__doc__ = (
    "Join table mapping Groups to MMADetectorTimeInterval."
)
GroupMMADetectorTimeInterval.update = GroupMMADetectorTimeInterval.delete = (
    accessible_by_group_admins & GroupMMADetectorTimeInterval.read
)

GroupSpectrum = join_model("group_spectra", Group, Spectrum)
GroupSpectrum.__doc__ = "Join table mapping Groups to Spectra."
GroupSpectrum.update = GroupSpectrum.delete = (
    accessible_by_group_admins & GroupSpectrum.read
)

GroupCommentOnSpectrum = join_model(
    "group_comments_on_spectra", Group, CommentOnSpectrum
)
GroupCommentOnSpectrum.__doc__ = "Join table mapping Groups to CommentOnSpectrum."
GroupCommentOnSpectrum.delete = GroupCommentOnSpectrum.update = (
    accessible_by_group_admins & GroupCommentOnSpectrum.read
)

GroupReminderOnSpectrum = join_model(
    "group_reminders_on_spectra", Group, ReminderOnSpectrum
)
GroupReminderOnSpectrum.__doc__ = "Join table mapping Groups to ReminderOnSpectrum."
GroupReminderOnSpectrum.delete = GroupReminderOnSpectrum.update = (
    accessible_by_group_admins & GroupReminderOnSpectrum.read
)

GroupAnnotationOnSpectrum = join_model(
    "group_annotations_on_spectra", Group, AnnotationOnSpectrum
)
GroupAnnotationOnSpectrum.__doc__ = "Join table mapping Groups to AnnotationOnSpectrum."
GroupAnnotationOnSpectrum.delete = GroupAnnotationOnSpectrum.update = (
    accessible_by_group_admins & GroupAnnotationOnSpectrum.read
)

GroupAnnotationOnPhotometry = join_model(
    "group_annotations_on_photometry", Group, AnnotationOnPhotometry
)
GroupAnnotationOnPhotometry.__doc__ = (
    "Join table mapping Groups to AnnotationOnPhotometry."
)
GroupAnnotationOnPhotometry.delete = GroupAnnotationOnPhotometry.update = (
    accessible_by_group_admins & GroupAnnotationOnPhotometry.read
)

GroupCommentOnGCN = join_model("group_comments_on_gcns", Group, CommentOnGCN)
GroupCommentOnGCN.__doc__ = "Join table mapping Groups to CommentOnGCN."
GroupCommentOnGCN.delete = GroupCommentOnGCN.update = (
    accessible_by_group_admins & GroupCommentOnGCN.read
)

GroupReminderOnGCN = join_model("group_reminders_on_gcns", Group, ReminderOnGCN)
GroupReminderOnGCN.__doc__ = "Join table mapping Groups to ReminderOnGCN."
GroupReminderOnGCN.delete = GroupReminderOnGCN.update = (
    accessible_by_group_admins & GroupReminderOnGCN.read
)

GroupCommentOnShift = join_model("group_comments_on_shifts", Group, CommentOnShift)
GroupCommentOnShift.__doc__ = "Join table mapping Groups to CommentOnShift."
GroupCommentOnShift.delete = GroupCommentOnShift.update = (
    accessible_by_group_admins & GroupCommentOnShift.read
)

GroupReminderOnShift = join_model("group_reminders_on_shifts", Group, ReminderOnShift)
GroupReminderOnShift.__doc__ = "Join table mapping Groups to ReminderOnShift."
GroupReminderOnShift.delete = GroupReminderOnShift.update = (
    accessible_by_group_admins & GroupReminderOnShift.read
)

GroupCommentOnEarthquake = join_model(
    "group_comments_on_earthquakes", Group, CommentOnEarthquake
)
GroupCommentOnEarthquake.__doc__ = "Join table mapping Groups to CommentOnEarthquake."
GroupCommentOnEarthquake.delete = GroupCommentOnEarthquake.update = (
    accessible_by_group_admins & GroupCommentOnEarthquake.read
)

GroupReminderOnEarthquake = join_model(
    "group_reminders_on_earthquakes", Group, ReminderOnEarthquake
)
GroupReminderOnEarthquake.__doc__ = "Join table mapping Groups to ReminderOnEarthquake."
GroupReminderOnEarthquake.delete = GroupReminderOnEarthquake.update = (
    accessible_by_group_admins & GroupReminderOnEarthquake.read
)

GroupInvitation = join_model("group_invitations", Group, Invitation)

GroupSourceNotification = join_model("group_notifications", Group, SourceNotification)
GroupSourceNotification.create = GroupSourceNotification.read = (
    accessible_by_group_members
)
GroupSourceNotification.update = GroupSourceNotification.delete = (
    accessible_by_group_admins | AccessibleIfUserMatches("sourcenotification.sent_by")
)


def system_admin_user_ids():
    return sa.union(
        sa.select(UserACL.user_id).where(UserACL.acl_id == "System admin"),
        sa.select(UserRole.user_id)
        .join(RoleACL, RoleACL.role_id == UserRole.role_id)
        .where(RoleACL.acl_id == "System admin"),
    )


GroupStream = join_model("group_streams", Group, Stream)
GroupStream.__doc__ = "Join table mapping Groups to Streams."
GroupStream.update = restricted
GroupStream.delete = (
    # only admins can delete streams from groups
    accessible_by_group_admins & GroupStream.read
) & CustomUserAccessControl(
    # Can only delete a stream from the group if none of the group's filters
    # are operating on the stream.
    lambda cls, user_or_token: (
        sa.select(cls)
        .outerjoin(Stream)
        .outerjoin(
            Filter,
            sa.and_(Filter.stream_id == Stream.id, Filter.group_id == cls.group_id),
        )
        .group_by(cls.id)
        .having(
            sa.or_(
                sa.func.bool_and(Filter.id.is_(None)),
                sa.func.bool_and(Stream.id.is_(None)),  # group has no streams
            )
        )
    )
)
GroupStream.create = (
    # only admins can add streams to groups
    accessible_by_group_admins
    & GroupStream.read
    & CustomUserAccessControl(
        # Can only add a stream to a group if all users in the group, system
        # admins aside, have access to the stream.
        # Also, cannot add stream access to single user groups.
        lambda cls, user_or_token: (
            sa.select(cls)
            .join(Group, cls.group)
            .outerjoin(User, Group.users)
            .outerjoin(
                StreamUser,
                sa.and_(
                    cls.stream_id == StreamUser.stream_id,
                    User.id == StreamUser.user_id,
                ),
            )
            .where(Group.single_user_group.is_(False))
            .group_by(cls.id)
            .having(
                sa.or_(
                    sa.func.bool_and(
                        sa.or_(
                            StreamUser.stream_id.isnot(None),
                            User.id.in_(system_admin_user_ids()),
                            # Sync bots on non-filters links don't get streams
                            # by design (see GroupSyncLink.data_types); they
                            # must not block stream additions to the group.
                            User.id.in_(
                                sa.select(GroupSyncLink.bot_user_id).where(
                                    GroupSyncLink.group_id == cls.group_id,
                                    GroupSyncLink.direction == "incoming",
                                    GroupSyncLink.state.in_(
                                        ("pending_incoming", "active")
                                    ),
                                    GroupSyncLink.bot_user_id.is_not(None),
                                )
                            ),
                        )
                    ),
                    sa.func.bool_and(User.id.is_(None)),
                )
            )
        )
    )
)

GroupPublicRelease = join_model("group_public_releases", Group, PublicRelease)
GroupPublicRelease.__doc__ = "Join table mapping Groups to Public Releases."
GroupPublicRelease.update = GroupPublicRelease.delete = (
    accessible_by_group_admins & GroupPublicRelease.read
)

GroupScanReport = join_model("group_scan_reports", Group, ScanReport)
GroupScanReport.__doc__ = "Join table mapping Groups to Scan Reports."

GroupGcnEvent = join_model("group_gcnevents", Group, GcnEvent)
GroupGcnEvent.__doc__ = "Join table mapping Groups to GcnEvents."
GroupGcnEvent.delete = GroupGcnEvent.update = (
    accessible_by_group_admins & GroupGcnEvent.read
)

GroupGalaxyCatalog = join_model("group_galaxycatalogs", Group, GalaxyCatalog)
GroupGalaxyCatalog.__doc__ = "Join table mapping Groups to GalaxyCatalogs."
GroupGalaxyCatalog.delete = GroupGalaxyCatalog.update = (
    accessible_by_group_admins & GroupGalaxyCatalog.read
)

GroupSpatialCatalog = join_model("group_spatialcatalogs", Group, SpatialCatalog)
GroupSpatialCatalog.__doc__ = "Join table mapping Groups to SpatialCatalogs."
GroupSpatialCatalog.delete = GroupSpatialCatalog.update = (
    accessible_by_group_admins & GroupSpatialCatalog.read
)

GroupObservingRun = join_model("group_observingruns", Group, ObservingRun)
GroupObservingRun.__doc__ = "Join table mapping Groups to ObservingRuns."
GroupObservingRun.delete = GroupObservingRun.update = (
    accessible_by_group_admins & GroupObservingRun.read
)

GroupPriorityMetric = join_model("group_priority_metrics", Group, PriorityMetric)
GroupPriorityMetric.__doc__ = "Join table mapping Groups to PriorityMetrics."
GroupPriorityMetric.delete = GroupPriorityMetric.update = (
    accessible_by_group_admins & GroupPriorityMetric.read
)
