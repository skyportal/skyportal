/**
 * RTK Query endpoints for drafting, exporting, and submitting public
 * GCN-style Valency Hub analyses via CLI API v1 (/api/cli/v1/*).
 */
import { skyportalApi } from "../api/skyportalApi";

export interface ValencyRevision {
  version?: number;
  submission_id?: string | null;
  url?: string;
  status?: string | null;
  archive_sha256?: string | null;
  version_notes?: string | null;
  recorded_by?: string | null;
  recorded_at?: string | null;
}

export interface ValencyPublication {
  work_id: string;
  version?: number | null;
  permalink_id: string;
  url: string;
  submission_id?: string | null;
  status?: string | null;
  title?: string | null;
  license?: string | null;
  draft_mode?: string | null;
  assistant_model?: string | null;
  archive_sha256?: string | null;
  version_notes?: string | null;
  revisions?: ValencyRevision[];
  recorded_by?: string | null;
  recorded_at?: string | null;
}

export interface ValencyAnalysisServiceOption {
  id: number;
  name: string;
  display_name: string;
  analysis_type?: string | null;
  input_data_types?: string[];
  already_completed: boolean;
}

export interface ValencyVerification {
  passed: boolean;
  warnings: string[];
  checked_citations: number[];
  checked_floats: string[];
  n_tables: number;
  n_figures: number;
}

export interface ValencyTriggeredAnalysis {
  service_id: number;
  service_name: string;
  analysis_id?: number | null;
  status: string;
  message?: string;
}

export interface ValencyStatusData {
  obj_id: string;
  publications: ValencyPublication[];
  available_analysis_services?: ValencyAnalysisServiceOption[];
  assistant_enabled: boolean;
  assistant_model: string | null;
  literature_search_enabled?: boolean;
  public_group_id?: number | null;
  public_group_name?: string | null;
  publisher_mode: "export" | "cli_v1";
  direct_publish_enabled: boolean;
  hub_url: string;
  submit_url: string;
  tokens_url: string;
  default_license: "CC-BY-4.0" | "CC-BY-SA-4.0";
  default_primary_field: string;
}

export interface ValencyMachineContribution {
  used_ai: boolean;
  statement: string;
  tools: Array<{ name: string; roles: string[] }>;
}

export interface ValencyDraft {
  title: string;
  abstract: string;
  sections: {
    discovery_and_observations: string;
    photometry_and_spectroscopy: string;
    interpretation: string;
    followup_recommendations: string;
  };
  keywords: string[];
  version_notes: string;
  draft_mode: "assistant" | "template" | "edited";
  assistant_model: string | null;
  machine_contribution: ValencyMachineContribution;
}

export interface ValencyMetadata {
  submit_url: string;
  title: string;
  abstract: string;
  authors: Array<{
    kind?: string;
    given_names?: string;
    family_name?: string;
    email?: string;
  }>;
  license: "CC-BY-4.0" | "CC-BY-SA-4.0";
  primary_subject: string;
  fields: { primary: string; secondary?: string[]; topics?: string[] };
  keywords: string[];
  version_notes: string;
  machine_contribution: ValencyMachineContribution;
  ancillary_files: string[];
  archive_sha256: string;
  source_obj_id: string;
  generated_at_utc: string;
}

export interface ValencyIntegrityMatch {
  relationship?: string;
  work?: {
    id?: string;
    valency_identifier?: string | null;
    title?: string;
    version_number?: number | null;
    state?: string;
    url?: string;
  } | null;
}

export interface ValencyPublishResult {
  mode: string;
  status: string;
  submission_id?: string;
  work_id?: string | null;
  version_of?: string | null;
  is_new_version?: boolean;
  target_work_id?: string | null;
  review_url?: string;
  profile_url?: string;
  submit_url?: string;
  url?: string;
  finding_id?: string;
  match?: ValencyIntegrityMatch;
  allowed_answers?: Array<{ answer: string; note_required?: boolean }>;
  archive_sha256?: string;
  size_bytes?: number;
  cli_command?: string;
  message?: string;
}

export type PublicationReviewChannel = "valency" | "astronote" | "gcn_circular";
export type PublicationReviewMode = "off" | "advisory" | "gate";

export interface PublicationReviewFinding {
  severity: "blocker" | "major" | "minor";
  category:
    | "data_integrity"
    | "physics"
    | "classification"
    | "citation"
    | "figure"
    | "policy";
  claim: string;
  evidence: string;
  suggested_fix: string;
  source?: "deterministic" | "agentic";
}

export interface PublicationReview {
  channel: string;
  verdict: "approve" | "revise" | "block";
  passed: boolean;
  deterministic_passed: boolean;
  agentic_ran: boolean;
  agentic_error?: string | null;
  reviewer_model?: string | null;
  summary: string;
  counts: {
    blocker: number;
    major: number;
    minor: number;
  };
  findings: PublicationReviewFinding[];
  auto_fixable?: boolean;
  revision_instructions?: string;
  revisions_applied?: number;
  reviewed_at?: string;
}

export interface PublicationReviewGate {
  allowed: boolean;
  mode: PublicationReviewMode;
  overridden: boolean;
  override_reason?: string;
  reason: string;
}

export interface PublicationReportItem {
  id: string;
  scope: "source" | "gcn_event";
  resource_id: string;
  obj_id?: string;
  dateobs?: string;
  channel: PublicationReviewChannel;
  title: string;
  status: "draft" | "approved" | "needs_revision" | "blocked" | "published";
  draft?: ValencyReportDraft | null;
  review?: PublicationReview | null;
  review_gate?: PublicationReviewGate | null;
  work_id?: string | null;
  url?: string | null;
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface PublicationReportsResponse {
  days: number;
  channel?: PublicationReviewChannel | null;
  reports: PublicationReportItem[];
}

export interface GcnCircularPayload {
  subject: string;
  body: string;
  event_id?: string | null;
  webform_url: string;
  truncated: boolean;
}

export interface ValencyDraftResponse {
  obj_id: string;
  action:
    | "draft"
    | "review"
    | "export"
    | "dry_run"
    | "publish"
    | "submit_gcn"
    | "resolve_integrity";
  draft: ValencyDraft;
  facts: {
    obj_id: string;
    facts_lines: string[];
    facts_text: string;
    n_detections: number;
    n_upper_limits: number;
  };
  latex: string;
  valency_toml: string;
  metadata: ValencyMetadata;
  verification?: ValencyVerification;
  review?: PublicationReview | null;
  review_gate?: PublicationReviewGate | null;
  gcn_circular?: GcnCircularPayload | null;
  filename: string;
  dir_name: string;
  size_bytes: number;
  archive_sha256: string;
  cli_command: string;
  has_lightcurve_plot: boolean;
  has_spectra_plot?: boolean;
  has_cutout_plot?: boolean;
  has_phase_space_plot?: boolean;
  has_multiwavelength_lc?: boolean;
  has_broadband_sed?: boolean;
  has_sample_grid?: boolean;
  analysis_plot_count?: number;
  triggered_analyses?: ValencyTriggeredAnalysis[];
  publisher_mode: "export" | "cli_v1";
  direct_publish_enabled: boolean;
  bundle_base64?: string;
  publish_result?: ValencyPublishResult;
  recorded_publication?: ValencyPublication;
}

export interface ValencyActionPayload {
  action:
    "draft" | "review" | "export" | "dry_run" | "publish" | "resolve_integrity";
  group_ids?: number[];
  stream_ids?: number[];
  include_photometry?: boolean;
  include_spectroscopy?: boolean;
  include_classifications?: boolean;
  include_summary?: boolean;
  include_gcn_events?: boolean;
  include_analyses?: boolean;
  include_analysis_plots?: boolean;
  include_agent_comments?: boolean;
  include_literature?: boolean;
  include_curated_references?: boolean;
  review_channel?: PublicationReviewChannel;
  review_mode?: PublicationReviewMode;
  run_agentic_review?: boolean;
  auto_revise?: boolean;
  override_review?: boolean;
  override_reason?: string;
  analog_query?: string;
  include_lightcurve_plot?: boolean;
  include_color_panel?: boolean;
  include_cutout_plot?: boolean;
  include_phase_space_plot?: boolean;
  trigger_service_ids?: number[];
  use_assistant?: boolean;
  author_notes?: string;
  acknowledgments?: string;
  license?: "CC-BY-4.0" | "CC-BY-SA-4.0";
  primary_field?: string;
  secondary_fields?: string[];
  topics?: string[];
  target_work_id?: string;
  submission_id?: string;
  finding_id?: string;
  integrity_answer?: "new_version" | "different_work";
  integrity_note?: string;
  hub_token?: string;
  authors?: Array<{
    name?: string;
    given_names?: string;
    family_name?: string;
    email?: string;
    orcid?: string;
    affiliation?: string;
    me?: boolean;
  }>;
  draft_override?: {
    title: string;
    abstract: string;
    sections: Record<string, string>;
    keywords: string[];
    version_notes?: string;
    draft_mode: "assistant" | "template" | "edited";
    assistant_model?: string | null;
    machine_contribution?: ValencyMachineContribution | null;
  };
  post_comment?: boolean;
}

export interface ValencyRecordPayload {
  work_ref: string;
  title?: string;
  license?: string;
  draft_mode?: string;
  assistant_model?: string | null;
  group_ids?: number[];
  post_comment?: boolean;
}

export interface ValencyReportStatus {
  dateobs?: string;
  group_id?: number;
  group_name?: string;
  n_sources?: number;
  assistant_enabled?: boolean;
  assistant_model?: string | null;
  literature_search_enabled?: boolean;
  publisher_mode?: "export" | "cli_v1";
  direct_publish_enabled?: boolean;
  hub_url?: string;
  submit_url?: string;
}

export type GcnCircularArchetype =
  "auto" | "discovery" | "vetting" | "spectroscopy" | "icecube";

export interface ValencyReportPayload {
  action:
    | "draft"
    | "review"
    | "export"
    | "dry_run"
    | "publish"
    | "submit_gcn"
    | "resolve_integrity";
  use_assistant?: boolean;
  include_literature?: boolean;
  include_curated_references?: boolean;
  include_executed_observations?: boolean;
  circular_archetype?: GcnCircularArchetype;
  collaboration_name?: string;
  review_mode?: PublicationReviewMode;
  run_agentic_review?: boolean;
  auto_revise?: boolean;
  override_review?: boolean;
  override_reason?: string;
  include_rejected?: boolean;
  include_sample_grid?: boolean;
  max_sources?: number;
  classification_filter?: string;
  author_notes?: string;
  hub_token?: string;
  draft_override?: {
    title: string;
    abstract: string;
    sections: Record<string, string>;
    keywords: string[];
    version_notes?: string;
    draft_mode: "assistant" | "template" | "edited";
    assistant_model?: string | null;
    machine_contribution?: ValencyMachineContribution | null;
  };
}

export interface ValencyReportDraft {
  title: string;
  abstract: string;
  sections: Record<string, string>;
  keywords: string[];
  version_notes: string;
  draft_mode: "assistant" | "template" | "edited";
  assistant_model: string | null;
  machine_contribution: ValencyMachineContribution;
}

export interface ValencyReportResponse {
  action:
    "draft" | "review" | "export" | "dry_run" | "publish" | "resolve_integrity";
  draft: ValencyReportDraft;
  facts: {
    facts_lines: string[];
    facts_text: string;
  };
  latex: string;
  valency_toml: string;
  metadata: ValencyMetadata;
  verification?: ValencyVerification;
  review?: PublicationReview | null;
  review_gate?: PublicationReviewGate | null;
  gcn_circular?: GcnCircularPayload | null;
  has_sample_grid?: boolean;
  filename: string;
  dir_name: string;
  size_bytes: number;
  archive_sha256: string;
  cli_command: string;
  publisher_mode: "export" | "cli_v1";
  direct_publish_enabled: boolean;
  bundle_base64?: string;
  publish_result?: ValencyPublishResult;
  recorded_publication?: ValencyPublication;
}

export const valencyApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getPublicationReports: build.query<
      PublicationReportsResponse,
      { days?: number; channel?: PublicationReviewChannel | "" } | void
    >({
      query: (params) => {
        const search = new URLSearchParams();
        if (params && params.days) {
          search.set("days", String(params.days));
        }
        if (params && params.channel) {
          search.set("channel", params.channel);
        }
        const qs = search.toString();
        return `api/sharing_service/publication_reports${qs ? `?${qs}` : ""}`;
      },
      providesTags: [{ type: "Valency", id: "LIST" }],
    }),
    getValencyStatus: build.query<ValencyStatusData, string>({
      query: (sourceId) => `api/sources/${sourceId}/valency`,
      providesTags: (_result, _error, sourceId) => [
        { type: "Valency", id: sourceId },
      ],
    }),
    runValencyAnalysis: build.mutation<
      ValencyDraftResponse,
      { sourceId: string; payload: ValencyActionPayload }
    >({
      query: ({ sourceId, payload }) => ({
        url: `api/sources/${sourceId}/valency`,
        method: "POST",
        body: payload,
      }),
      invalidatesTags: (_result, _error, { sourceId, payload }) =>
        payload.action === "publish" || payload.action === "resolve_integrity"
          ? [
              { type: "Valency", id: sourceId },
              { type: "Valency", id: "LIST" },
              { type: "Source", id: sourceId },
            ]
          : [{ type: "Valency", id: "LIST" }],
    }),
    recordValencyWork: build.mutation<
      ValencyPublication,
      { sourceId: string; payload: ValencyRecordPayload }
    >({
      query: ({ sourceId, payload }) => ({
        url: `api/sources/${sourceId}/valency`,
        method: "PUT",
        body: payload,
      }),
      invalidatesTags: (_result, _error, { sourceId }) => [
        { type: "Valency", id: sourceId },
        { type: "Valency", id: "LIST" },
        { type: "Source", id: sourceId },
      ],
    }),
    getGcnValencyStatus: build.query<ValencyReportStatus, string>({
      query: (dateobs) =>
        `api/gcn_event/${encodeURIComponent(dateobs)}/valency`,
    }),
    runGcnValencyReport: build.mutation<
      ValencyReportResponse,
      { dateobs: string; payload: ValencyReportPayload }
    >({
      query: ({ dateobs, payload }) => ({
        url: `api/gcn_event/${encodeURIComponent(dateobs)}/valency`,
        method: "POST",
        body: payload,
      }),
      invalidatesTags: [{ type: "Valency", id: "LIST" }],
    }),
    getGroupValencyStatus: build.query<ValencyReportStatus, string | number>({
      query: (groupId) => `api/groups/${groupId}/valency`,
    }),
    runGroupValencyReport: build.mutation<
      ValencyReportResponse,
      { groupId: string | number; payload: ValencyReportPayload }
    >({
      query: ({ groupId, payload }) => ({
        url: `api/groups/${groupId}/valency`,
        method: "POST",
        body: payload,
      }),
    }),
  }),
});

export const {
  useGetPublicationReportsQuery,
  useGetValencyStatusQuery,
  useRunValencyAnalysisMutation,
  useRecordValencyWorkMutation,
  useGetGcnValencyStatusQuery,
  useRunGcnValencyReportMutation,
  useGetGroupValencyStatusQuery,
  useRunGroupValencyReportMutation,
} = valencyApi;
