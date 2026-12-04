import { skyportalApi } from "../api/skyportalApi";

export interface PaperMatch {
  bibcode: string | null;
  title: string;
  first_author: string | null;
  date: string | null;
  arxiv_id: string | null;
  valency_id?: string | null;
  valency_url?: string | null;
  citation_count?: number | null;
  sources: { id: string; designations: string[] }[];
}

export type PaperSearchMode = "semantic" | "keyword" | "title";
export type PaperSortBy = "relevance" | "citations";

export interface PaperCornerData {
  enabled: boolean;
  search_enabled?: boolean;
  pending: boolean;
  query?: string;
  mode?: PaperSearchMode;
  start_date?: string | null;
  end_date?: string | null;
  author?: string | null;
  category?: string | null;
  sort_by?: PaperSortBy;
  hub_only?: boolean;
  papers: PaperMatch[];
}

export interface PaperCornerFeedArgs {
  objID?: string;
  startDate?: string;
  endDate?: string;
}

export interface PaperCornerSearchArgs {
  q?: string;
  mode?: PaperSearchMode;
  limit?: number;
  hubOnly?: boolean;
  startDate?: string;
  endDate?: string;
  author?: string;
  category?: string;
  sortBy?: PaperSortBy;
  search?: boolean;
}

const paperCornerApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getPaperCorner: build.query<
      PaperCornerData,
      string | PaperCornerFeedArgs | void
    >({
      query: (arg) => {
        if (arg === undefined) {
          return "api/internal/paper_corner";
        }
        if (typeof arg === "string") {
          return `api/internal/paper_corner?objID=${encodeURIComponent(arg)}`;
        }
        const params = new URLSearchParams();
        if (arg.objID) params.set("objID", arg.objID);
        if (arg.startDate) params.set("startDate", arg.startDate);
        if (arg.endDate) params.set("endDate", arg.endDate);
        const qs = params.toString();
        return qs
          ? `api/internal/paper_corner?${qs}`
          : "api/internal/paper_corner";
      },
    }),
    searchPaperCorner: build.query<PaperCornerData, PaperCornerSearchArgs>({
      query: ({
        q,
        mode = "semantic",
        limit = 10,
        hubOnly = false,
        startDate,
        endDate,
        author,
        category,
        sortBy = "relevance",
        search = true,
      }) => {
        const params = new URLSearchParams({
          mode,
          limit: String(limit),
          sortBy,
        });
        if (search) params.set("search", "true");
        if (q) params.set("q", q);
        if (hubOnly) params.set("hubOnly", "true");
        if (startDate) params.set("startDate", startDate);
        if (endDate) params.set("endDate", endDate);
        if (author) params.set("author", author);
        if (category) params.set("category", category);
        return `api/internal/paper_corner?${params.toString()}`;
      },
    }),
  }),
});

export const { useGetPaperCornerQuery, useLazySearchPaperCornerQuery } =
  paperCornerApi;
