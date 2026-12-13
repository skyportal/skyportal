import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

interface SiteAnnouncement {
  id: number;
  title: string;
  message: string;
  created_at: string;
  email?: { pending: number; sent: number; failed: number };
}

interface PublishAnnouncement {
  request_id: string;
  title: string;
  message: string;
}

const announcementApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getSiteAnnouncements: build.query<SiteAnnouncement[], void>({
      query: () => "api/site_announcements",
      providesTags: ["SiteAnnouncement"],
    }),
    publishSiteAnnouncement: build.mutation<
      { id: number },
      PublishAnnouncement
    >({
      query: (body) => ({
        url: "api/site_announcements",
        method: "POST",
        body,
      }),
      invalidatesTags: (_result, error) => (error ? [] : ["SiteAnnouncement"]),
    }),
  }),
});

invalidateOnMessage("skyportal/REFRESH_SITE_ANNOUNCEMENTS", () => [
  "SiteAnnouncement",
]);

export const {
  useGetSiteAnnouncementsQuery,
  usePublishSiteAnnouncementMutation,
} = announcementApi;
