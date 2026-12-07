import { skyportalApi } from "../api/skyportalApi";
import { buildQueryString, filterOutEmptyValues } from "../API";

export interface QueueItem {
  type: "followup_request" | "assignment";
  id: number;
  obj_id: string;
  status: string;
  created_at: string;
  modified: string;
  requester: { id: number; username: string } | null;
  instrument: { id: number; name: string };
  allocation?: { id: number; pi: string | null; group: string | null };
  run?: { id: number; calendar_date: string };
  purpose?: string | null;
  priority?: number | string | null;
}

export interface QueueSource {
  obj_id: string;
  ra: number;
  dec: number;
  last_detected_mag: number | null;
  last_detected_mjd: number | null;
  classification: {
    classification: string;
    probability: number | null;
    ml: boolean | null;
    created_at: string;
  } | null;
  items: QueueItem[];
}

export const classificationQueueApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getClassificationQueue: build.query<
      { sources: QueueSource[]; totalMatches: number },
      Record<string, any>
    >({
      query: (params) => {
        const queryString = buildQueryString(filterOutEmptyValues(params));
        return queryString
          ? `api/classification_queue?${queryString}`
          : "api/classification_queue";
      },
      providesTags: ["FollowupRequest", "ObservingRun"],
    }),
  }),
});

export const { useGetClassificationQueueQuery } = classificationQueueApi;
