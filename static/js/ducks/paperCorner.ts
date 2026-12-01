import { skyportalApi } from "../api/skyportalApi";

export interface PaperMatch {
  bibcode: string | null;
  title: string;
  first_author: string | null;
  date: string | null;
  arxiv_id: string | null;
  valency_id?: string | null;
  valency_url?: string | null;
  sources: { id: string; designations: string[] }[];
}

export interface PaperCornerData {
  enabled: boolean;
  search_enabled?: boolean;
  pending: boolean;
  query?: string;
  mode?: "semantic" | "keyword";
  papers: PaperMatch[];
}

export interface PaperCornerSearchArgs {
  q: string;
  mode?: "semantic" | "keyword";
  limit?: number;
  hubOnly?: boolean;
}

const paperCornerApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getPaperCorner: build.query<PaperCornerData, string | void>({
      query: (objID) =>
        objID === undefined
          ? "api/internal/paper_corner"
          : `api/internal/paper_corner?objID=${encodeURIComponent(objID)}`,
    }),
    searchPaperCorner: build.query<PaperCornerData, PaperCornerSearchArgs>({
      query: ({ q, mode = "semantic", limit = 10, hubOnly = false }) => {
        const params = new URLSearchParams({
          q,
          mode,
          limit: String(limit),
        });
        if (hubOnly) {
          params.set("hubOnly", "true");
        }
        return `api/internal/paper_corner?${params.toString()}`;
      },
    }),
  }),
});

export const { useGetPaperCornerQuery, useLazySearchPaperCornerQuery } =
  paperCornerApi;
