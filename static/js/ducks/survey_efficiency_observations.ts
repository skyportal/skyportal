/**
 * Survey efficiency analyses for observations.
 *
 * RTK Query conversion of the old `FETCH_SURVEY_EFFICIENCY_OBSERVATIONS` duck.
 * The endpoint is injected into the central `skyportalApi`. The list query
 * provides the `SurveyEfficiencyObservation` tag; submit and delete are
 * mutations that invalidate it so the active list refetches.
 *
 * Submit issues an `simsurvey` run (the backend kicks off the analysis); the
 * old duck used `API.GET` for it, so the mutation keeps the `GET` method with
 * the form data as query params.
 */
import { skyportalApi } from "../api/skyportalApi";
import type { RouteData } from "../types/routeSchemaMap";

export const surveyEfficiencyObservationsApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getSurveyEfficiencyObservations: build.query<
      RouteData<"GET /api/survey_efficiency/observations">,
      Record<string, any> | void
    >({
      query: (params) => ({
        url: "api/survey_efficiency/observations",
        params: params ?? {},
      }),
      providesTags: ["SurveyEfficiencyObservation"],
    }),
    submitSurveyEfficiencyObservations: build.mutation<
      unknown,
      { id: number | string; data?: Record<string, any> | undefined }
    >({
      query: ({ id, data = {} }) => ({
        url: `api/observation/simsurvey/${id}`,
        method: "GET",
        params: data,
      }),
      invalidatesTags: ["SurveyEfficiencyObservation", "GcnEvent"],
    }),
    deleteSurveyEfficiencyObservations: build.mutation<
      unknown,
      number | string
    >({
      query: (id) => ({
        url: `api/observation/simsurvey/${id}`,
        method: "DELETE",
      }),
      invalidatesTags: ["SurveyEfficiencyObservation", "GcnEvent"],
    }),
  }),
});

export const {
  useGetSurveyEfficiencyObservationsQuery,
  useSubmitSurveyEfficiencyObservationsMutation,
  useDeleteSurveyEfficiencyObservationsMutation,
} = surveyEfficiencyObservationsApi;
