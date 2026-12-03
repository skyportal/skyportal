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

export interface ValencyStatusData {
  obj_id: string;
  publications: ValencyPublication[];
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

export interface ValencyDraftResponse {
  obj_id: string;
  action: "draft" | "export" | "dry_run" | "publish" | "resolve_integrity";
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
  filename: string;
  dir_name: string;
  size_bytes: number;
  archive_sha256: string;
  cli_command: string;
  has_lightcurve_plot: boolean;
  has_spectra_plot?: boolean;
  analysis_plot_count?: number;
  publisher_mode: "export" | "cli_v1";
  direct_publish_enabled: boolean;
  bundle_base64?: string;
  publish_result?: ValencyPublishResult;
  recorded_publication?: ValencyPublication;
}

export interface ValencyActionPayload {
  action: "draft" | "export" | "dry_run" | "publish" | "resolve_integrity";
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
  include_lightcurve_plot?: boolean;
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

export const valencyApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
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
              { type: "Source", id: sourceId },
            ]
          : [],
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
        { type: "Source", id: sourceId },
      ],
    }),
  }),
});

export const {
  useGetValencyStatusQuery,
  useRunValencyAnalysisMutation,
  useRecordValencyWorkMutation,
} = valencyApi;
