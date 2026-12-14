import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { v4 as uuidv4 } from "uuid";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useGetProfileQuery } from "../../ducks/profile";
import {
  useGetSiteAnnouncementsQuery,
  usePublishSiteAnnouncementMutation,
} from "../../ducks/site_announcements";

export default function SiteAnnouncements() {
  const { data: profile } = useGetProfileQuery();
  const isAdmin = profile?.permissions?.includes("System admin") === true;
  const { data, isLoading, isError } = useGetSiteAnnouncementsQuery(undefined, {
    pollingInterval: isAdmin ? 15000 : 0,
    refetchOnMountOrArgChange: true,
  });
  const { hash } = useLocation();
  const [publish, { isLoading: isPublishing }] =
    usePublishSiteAnnouncementMutation();
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [confirmation, setConfirmation] = useState(false);
  const [requestId, setRequestId] = useState<string>();
  const [published, setPublished] = useState(false);

  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [data?.length, hash]);

  const submit = async () => {
    if (!requestId || isPublishing) return;
    try {
      await publish({
        request_id: requestId,
        title: title.trim(),
        message: message.trim(),
      }).unwrap();
    } catch {
      return;
    }
    setConfirmation(false);
    setRequestId(undefined);
    setTitle("");
    setMessage("");
    setPublished(true);
  };

  return (
    <Stack spacing={2} sx={{ maxWidth: 800, mx: "auto", p: 2 }}>
      <Typography variant="h4" component="h1">
        Announcements
      </Typography>
      {isAdmin && (
        <Paper variant="outlined" sx={{ p: 2 }}>
          <Stack
            component="form"
            spacing={2}
            onSubmit={(event) => {
              event.preventDefault();
              if (!title.trim() || !message.trim()) return;
              setRequestId((id) => id ?? uuidv4());
              setConfirmation(true);
              setPublished(false);
            }}
          >
            <Typography variant="h6" component="h2">
              New announcement
            </Typography>
            <TextField
              label="Title"
              value={title}
              required
              slotProps={{ htmlInput: { maxLength: 160 } }}
              onChange={(event) => {
                setTitle(event.target.value);
                setRequestId(undefined);
              }}
            />
            <TextField
              label="Message"
              value={message}
              required
              multiline
              minRows={4}
              slotProps={{ htmlInput: { maxLength: 6000 } }}
              onChange={(event) => {
                setMessage(event.target.value);
                setRequestId(undefined);
              }}
            />
            <Button
              type="submit"
              variant="contained"
              sx={{ alignSelf: "flex-start" }}
            >
              Review announcement
            </Button>
          </Stack>
          <Dialog
            open={confirmation}
            onClose={() => !isPublishing && setConfirmation(false)}
          >
            <DialogTitle>Publish and email announcement?</DialogTitle>
            <DialogContent>
              <DialogContentText>
                This posts a banner for signed-in users across the site and
                queues an email for active user accounts with a contact email
                address.
              </DialogContentText>
              <Typography
                sx={{ mt: 2, overflowWrap: "anywhere", fontWeight: 600 }}
              >
                {title}
              </Typography>
              <Typography
                sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
              >
                {message}
              </Typography>
            </DialogContent>
            <DialogActions>
              <Button
                onClick={() => setConfirmation(false)}
                disabled={isPublishing}
              >
                Cancel
              </Button>
              <Button
                onClick={() => void submit()}
                variant="contained"
                disabled={isPublishing}
              >
                Publish and email
              </Button>
            </DialogActions>
          </Dialog>
        </Paper>
      )}
      {published && (
        <Alert severity="success">
          Announcement published. Email delivery was queued.
        </Alert>
      )}
      {isError && <Alert severity="error">Could not load announcements.</Alert>}
      {isLoading && <Typography>Loading announcements…</Typography>}
      {!isLoading && !isError && data?.length === 0 && (
        <Typography>No announcements yet.</Typography>
      )}
      {data?.map((announcement) => (
        <Paper
          key={announcement.id}
          id={`announcement-${announcement.id}`}
          variant="outlined"
          sx={{ p: 2, scrollMarginTop: 80, overflowWrap: "anywhere" }}
        >
          <Typography variant="h6" component="h2">
            {announcement.title}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {new Date(announcement.created_at).toLocaleString()}
          </Typography>
          <Typography sx={{ mt: 1, whiteSpace: "pre-wrap" }}>
            {announcement.message}
          </Typography>
          {announcement.email && (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
              Email delivery · {announcement.email.sent} sent ·{" "}
              {announcement.email.pending} pending · {announcement.email.failed}{" "}
              failed
            </Typography>
          )}
        </Paper>
      ))}
    </Stack>
  );
}
