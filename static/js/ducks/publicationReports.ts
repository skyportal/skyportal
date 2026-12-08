import { skyportalApi } from "../api/skyportalApi";

export type PublicationReviewChannel =
  "valency" | "astronote" | "gcn_circular" | "atel";
export type PublicationReviewMode = "off" | "advisory" | "gate";
export type GcnCircularArchetype =
  "auto" | "discovery" | "vetting" | "spectroscopy" | "icecube";
export type AstroNoteArchetype =
  "auto" | "fast_transient" | "classification" | "followup";

export interface PublicationMachineContribution {
  used_ai: boolean;
  statement: string;
  tools: Array<{ name: string; roles: string[] }>;
}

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

export interface GcnCircularPayload {
  subject: string;
  body: string;
  event_id?: string | null;
  webform_url: string;
  truncated: boolean;
}

export interface TnsAstroNotePayload {
  title: string;
  astronote_type: string;
  source_group: string;
  keywords: string[];
  authors?: string | null;
  abstract: string;
  body: string;
  related_objects: Array<{
    catalog: string;
    name: string;
    ra?: string | null;
    dec?: string | null;
    obj_type?: string | null;
    redshift?: number | null;
  }>;
  webform_url: string;
  copy_text: string;
}

export interface AtelPayload {
  title: string;
  authors?: string | null;
  email?: string | null;
  wavebands: string[];
  subjects: string[];
  body_html: string;
  body_plain: string;
  char_count: number;
  max_chars: number;
  within_char_limit: boolean;
  optional_link_url?: string | null;
  optional_link_title?: string | null;
  webform_url: string;
  copy_text: string;
}

export interface PublicationReportDraft {
  title: string;
  abstract: string;
  sections: Record<string, string>;
  keywords: string[];
  version_notes: string;
  draft_mode: "assistant" | "template" | "edited";
  assistant_model: string | null;
  machine_contribution: PublicationMachineContribution;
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
  draft?: PublicationReportDraft | null;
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

export interface GcnCircularAuthStatus {
  configured: boolean;
  connected: boolean;
  username?: string | null;
  expires_at?: string | null;
  has_refresh_token: boolean;
  base_url: string;
  callback_url: string;
}

export interface PublicationReportActionPayload {
  action:
    | "draft"
    | "review"
    | "export"
    | "dry_run"
    | "publish"
    | "submit_gcn"
    | "record_astronote"
    | "record_atel"
    | "resolve_integrity";
  review_channel?: PublicationReviewChannel;
  review_mode?: PublicationReviewMode;
  run_agentic_review?: boolean;
  auto_revise?: boolean;
  override_review?: boolean;
  override_reason?: string;
  include_curated_references?: boolean;
  include_literature?: boolean;
  hub_works_only?: boolean;
  analog_query?: string;
  extra_references?: Array<Record<string, unknown>>;
  astronote_archetype?: AstroNoteArchetype;
  source_group?: string;
  fetch_live_tns_astronotes?: boolean;
  astronote_ref?: string;
  atel_ref?: string;
  atel_wavebands?: string[];
  atel_subjects?: string[];
  atel_link_url?: string;
  atel_link_title?: string;
  include_executed_observations?: boolean;
  circular_archetype?: GcnCircularArchetype;
  collaboration_name?: string;
  target_work_id?: string;
  draft_override?: {
    title: string;
    abstract: string;
    sections: Record<string, string>;
    keywords: string[];
    version_notes?: string;
    draft_mode: "assistant" | "template" | "edited";
    assistant_model?: string | null;
    machine_contribution?: PublicationMachineContribution | null;
  };
}

export interface PublicationReportActionResponse {
  action: PublicationReportActionPayload["action"];
  draft: PublicationReportDraft;
  review?: PublicationReview | null;
  review_gate?: PublicationReviewGate | null;
  gcn_circular?: GcnCircularPayload | null;
  tns_astronote?: TnsAstroNotePayload | null;
  atel?: AtelPayload | null;
  gcn_submit_result?: {
    status?: string;
    circular_id?: number | string | null;
    url?: string;
  };
  recorded_astronote?: {
    astronote_id: string;
    url: string;
    title?: string;
  };
  recorded_atel?: {
    atel_id: number;
    atel_label: string;
    url: string;
    title?: string;
  };
  filename: string;
  bundle_base64?: string;
  publish_result?: {
    status?: string;
    review_url?: string;
    url?: string;
    message?: string;
    cli_command?: string;
  };
}

export const publicationReportsApi = skyportalApi.injectEndpoints({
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
    getGcnCircularAuthStatus: build.query<GcnCircularAuthStatus, void>({
      query: () => "api/gcn_circulars/auth",
      providesTags: [{ type: "Valency", id: "GCN_AUTH" }],
    }),
    disconnectGcnCircularAuth: build.mutation<{ connected: boolean }, void>({
      query: () => ({
        url: "api/gcn_circulars/auth",
        method: "DELETE",
      }),
      invalidatesTags: [{ type: "Valency", id: "GCN_AUTH" }],
    }),
    runSourcePublicationReport: build.mutation<
      PublicationReportActionResponse,
      { sourceId: string; payload: PublicationReportActionPayload }
    >({
      query: ({ sourceId, payload }) => ({
        url: `api/sources/${sourceId}/publication_report`,
        method: "POST",
        body: payload,
      }),
      invalidatesTags: [{ type: "Valency", id: "LIST" }],
    }),
    runGcnPublicationReport: build.mutation<
      PublicationReportActionResponse,
      { dateobs: string; payload: PublicationReportActionPayload }
    >({
      query: ({ dateobs, payload }) => ({
        url: `api/gcn_event/${encodeURIComponent(dateobs)}/publication_report`,
        method: "POST",
        body: payload,
      }),
      invalidatesTags: [{ type: "Valency", id: "LIST" }],
    }),
  }),
});

export const {
  useGetPublicationReportsQuery,
  useGetGcnCircularAuthStatusQuery,
  useDisconnectGcnCircularAuthMutation,
  useRunSourcePublicationReportMutation,
  useRunGcnPublicationReportMutation,
} = publicationReportsApi;
