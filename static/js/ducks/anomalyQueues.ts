import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";
import type { RouteData } from "../types/routeSchemaMap";

export type AnomalyQueue =
  RouteData<"POST /api/groups/{group_id}/anomaly_queues">;

export type AnomalyVerdict = "interesting" | "routine" | "skip";

export interface AnomalyQueueSettings {
  instrument_id: number;
  bands: string[];
  days: number;
  commenter_ids: number[];
  comment_terms?: string[];
}

const url = (groupId: number, queueId?: number) =>
  `api/groups/${groupId}/anomaly_queues${queueId == null ? "" : `/${queueId}`}`;

const anomalyQueuesApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getAnomalyQueues: build.query<AnomalyQueue[], number>({
      query: (groupId) => url(groupId),
      providesTags: ["AnomalyQueues"],
    }),
    createAnomalyQueue: build.mutation<
      AnomalyQueue,
      { groupId: number; body: AnomalyQueueSettings }
    >({
      query: ({ groupId, body }) => ({
        url: url(groupId),
        method: "POST",
        body,
      }),
      invalidatesTags: ["AnomalyQueues", "PriorityMetrics"],
    }),
    updateAnomalyQueue: build.mutation<
      AnomalyQueue,
      {
        groupId: number;
        queueId: number;
        body: Partial<AnomalyQueueSettings> & { active?: boolean };
      }
    >({
      query: ({ groupId, queueId, body }) => ({
        url: url(groupId, queueId),
        method: "PATCH",
        body,
      }),
      invalidatesTags: ["AnomalyQueues", "PriorityMetrics"],
    }),
    deleteAnomalyQueue: build.mutation<
      void,
      { groupId: number; queueId: number }
    >({
      query: ({ groupId, queueId }) => ({
        url: url(groupId, queueId),
        method: "DELETE",
      }),
      invalidatesTags: ["AnomalyQueues", "PriorityMetrics"],
    }),
    reviewAnomaly: build.mutation<
      void,
      {
        groupId: number;
        queueId: number;
        objId: string;
        verdict: AnomalyVerdict;
      }
    >({
      query: ({ groupId, queueId, objId, verdict }) => ({
        url: `${url(groupId, queueId)}/reviews/${objId}`,
        method: "PUT",
        body: { verdict },
      }),
      invalidatesTags: ["Sources"],
    }),
  }),
});

invalidateOnMessage("skyportal/REFRESH_ANOMALY_QUEUES", (payload) => {
  const shown = new URLSearchParams(window.location.search).get(
    "priorityMetricId",
  );
  // Only the Source List ranked by this queue needs new scores.
  const ranked = payload?.metric_id && shown === String(payload.metric_id);
  return [
    "AnomalyQueues",
    "PriorityMetrics",
    ...(ranked ? (["Sources"] as const) : []),
  ];
});

export const {
  useGetAnomalyQueuesQuery,
  useCreateAnomalyQueueMutation,
  useUpdateAnomalyQueueMutation,
  useDeleteAnomalyQueueMutation,
  useReviewAnomalyMutation,
} = anomalyQueuesApi;
