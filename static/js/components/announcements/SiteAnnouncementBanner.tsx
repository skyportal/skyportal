import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";
import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetSiteAnnouncementsQuery } from "../../ducks/site_announcements";

const storageKey = "skyportal:dismissedSiteAnnouncement";

export default function SiteAnnouncementBanner() {
  const { data: profile } = useGetProfileQuery();
  const { data } = useGetSiteAnnouncementsQuery(undefined, {
    skip: !profile?.id || profile.is_anonymous === true,
    refetchOnFocus: true,
    refetchOnReconnect: true,
  });
  const [dismissedId, setDismissedId] = useState(() =>
    window.sessionStorage.getItem(storageKey),
  );
  const latest = data?.[0];

  if (!latest || String(latest.id) === dismissedId) return null;

  return (
    <Alert
      severity="info"
      sx={{ mx: 1.5, my: 1, overflowWrap: "anywhere" }}
      onClose={() => {
        const id = String(latest.id);
        window.sessionStorage.setItem(storageKey, id);
        setDismissedId(id);
      }}
    >
      <AlertTitle>{latest.title}</AlertTitle>
      <Box
        sx={{
          whiteSpace: "pre-wrap",
          display: "-webkit-box",
          WebkitLineClamp: 3,
          WebkitBoxOrient: "vertical",
          overflow: "hidden",
        }}
      >
        {latest.message}
      </Box>
      <Link
        component={RouterLink}
        to={`/announcements#announcement-${latest.id}`}
      >
        View announcements
      </Link>
    </Alert>
  );
}
