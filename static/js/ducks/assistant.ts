import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";
import type { NotebookContextSnapshot } from "../contexts/NotebookBridgeContext";

export interface AssistantToolCall {
  name: string;
  arguments: Record<string, any>;
  ok: boolean;
  summary: string;
}

export interface AssistantProposal {
  pipeline: any[];
  preview: { summary: string; start_jd: number | null; end_jd: number | null };
  target: { broker_id: number; filter_id: number } | null;
  broker_id?: number | null;
  lasair?: { broker_id: number; tree: any; count: number | null };
}

// A run_analysis call the assistant checked; it starts only from its card.
export interface AssistantAnalysisRun {
  obj_id: string;
  analysis_service_id: number;
  analysis_parameters: Record<string, any>;
  group_ids: number[] | null;
  show_plots: boolean;
  show_parameters: boolean;
  show_corner: boolean;
}

// Code for the source's notebook; it runs only from its card.
export interface AssistantNotebookCell {
  obj_id: string;
  title: string | null;
  description: string | null;
  code: string;
}

// A filter proposal's fields are absent when an answer offers only the others.
export type AssistantOffer = Partial<AssistantProposal> & {
  analyses?: AssistantAnalysisRun[];
  notebook_cells?: AssistantNotebookCell[];
};

export const isFilterProposal = (
  offer: AssistantOffer,
): offer is AssistantProposal & AssistantOffer =>
  Array.isArray(offer.pipeline) || offer.lasair != null;

export interface ArtifactProvenance {
  trace_id: string;
  status: string;
  stale_reason?: string | null;
  stale_at?: string | null;
}

export interface AssistantMessage {
  id: number;
  text: string;
  system: boolean;
  channel: string | null;
  created_at: string;
  tool_calls?: AssistantToolCall[] | null;
  proposal?: AssistantOffer | null;
  model?: string | null;
  provenance?: ArtifactProvenance | null;
}

export interface AssistantUsage {
  model: string | null;
  fallback: string | null;
  spent?: number;
  limit?: number;
  left?: number;
}

export interface AssistantQuestion {
  text: string;
  channel: string;
  model?: string;
  context_type?: string | undefined;
  context_id?: string | undefined;
  notebook_context?: NotebookContextSnapshot;
}

const conversationUrl = (channel: string) =>
  `api/assistant/conversations?channel=${encodeURIComponent(channel)}`;

export const assistantApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getAssistantConversations: build.query<string[], void>({
      query: () => "api/assistant/conversations",
      providesTags: ["Assistant"],
    }),
    getAssistantConversation: build.query<AssistantMessage[], string>({
      query: (channel) =>
        `api/assistant/messages?channel=${encodeURIComponent(channel)}`,
      providesTags: ["Assistant"],
    }),
    getAssistantUsage: build.query<AssistantUsage, void>({
      query: () => "api/assistant/usage",
      providesTags: ["Assistant"],
    }),
    askAssistant: build.mutation<{ id: number }, AssistantQuestion>({
      query: (body) => ({
        url: "api/assistant/messages",
        method: "POST",
        body,
      }),
      invalidatesTags: ["Assistant"],
    }),
    renameAssistantConversation: build.mutation<
      unknown,
      { channel: string; name: string }
    >({
      query: ({ channel, name }) => ({
        url: conversationUrl(channel),
        method: "PATCH",
        body: { name },
      }),
      invalidatesTags: ["Assistant"],
    }),
    deleteAssistantConversation: build.mutation<unknown, string>({
      query: (channel) => ({
        url: conversationUrl(channel),
        method: "DELETE",
      }),
      invalidatesTags: ["Assistant"],
    }),
  }),
});

invalidateOnMessage("skyportal/REFRESH_ASSISTANT", () => ["Assistant"]);

export const {
  useGetAssistantConversationsQuery,
  useGetAssistantConversationQuery,
  useGetAssistantUsageQuery,
  useAskAssistantMutation,
  useRenameAssistantConversationMutation,
  useDeleteAssistantConversationMutation,
} = assistantApi;
