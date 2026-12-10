import React from "react";
import PropTypes from "prop-types";

import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { makeStyles } from "tss-react/mui";
import WidgetCard from "./WidgetCard";

const useStyles = makeStyles()((theme) => ({
  feed: {
    flex: 1,
    minHeight: 0,
    overflowY: "auto",
  },
  post: {
    border: `1px solid ${theme.palette.divider}`,
    borderRadius: "0.4rem",
    marginBottom: "0.75rem",
    overflow: "hidden",
    padding: "0.75rem",
  },
  postImage: {
    borderRadius: "0.25rem",
    display: "block",
    height: "6.5rem",
    marginBottom: "0.65rem",
    objectFit: "cover",
    width: "100%",
  },
  postMeta: {
    color: theme.palette.text.secondary,
    fontSize: "0.75rem",
    fontWeight: 700,
    marginBottom: "0.35rem",
  },
  postText: {
    color: theme.palette.text.primary,
    fontSize: "0.875rem",
    lineHeight: 1.35,
  },
  actions: {
    display: "flex",
    justifyContent: "flex-end",
    marginTop: "0.5rem",
  },
}));

const normalizeHandle = (handle) => handle.replace(/^@/, "");

const defaultPosts = [
  {
    date: "Apr 21, 2026",
    text: "Roman is ready for launch after final pre-launch environmental testing at NASA Goddard.",
    url: "https://x.com/NASARoman",
    imageUrl: "/static/images/roman/roman-ready-for-launch.jpg",
  },
  {
    date: "Apr 13, 2026",
    text: "Amaze, amaze, amaze! Roman wraps final testing and prepares for shipment to NASA Kennedy.",
    url: "https://x.com/NASARoman",
    imageUrl: "/static/images/roman/roman-cleanroom-mirror.jpg",
  },
  {
    date: "Feb 20, 2026",
    text: "Roman is completely assembled at NASA Goddard and undergoing final tests before shipment.",
    url: "https://x.com/NASARoman/status/2024899638680023314",
    imageUrl: "/static/images/roman/roman-space-telescope.jpg",
  },
];

const RomanTwitterFeed = ({
  handle = "NASARoman",
  posts = defaultPosts,
  title = "Roman Space Telescope",
  url = "",
}) => {
  const { classes: styles } = useStyles();
  const normalizedHandle = normalizeHandle(handle);
  const timelineUrl = url || `https://twitter.com/${normalizedHandle}`;
  const postList = posts?.length > 0 ? posts : defaultPosts;

  return (
    <WidgetCard title={title}>
      <div>
        <div className={styles.feed}>
          {postList.map((post) => (
            <div className={styles.post} key={`${post.date}-${post.text}`}>
              {post.imageUrl && (
                <img
                  alt=""
                  className={styles.postImage}
                  loading="lazy"
                  onError={(event) => {
                    event.currentTarget.style.display = "none";
                  }}
                  src={post.imageUrl}
                />
              )}
              <div className={styles.postMeta}>
                @{normalizedHandle} | {post.date}
              </div>
              <Typography className={styles.postText}>{post.text}</Typography>
              <Link href={post.url} target="_blank" rel="noopener noreferrer">
                View post
              </Link>
            </div>
          ))}
        </div>
        <div className={styles.actions}>
          <Button
            color="primary"
            component="a"
            endIcon={<OpenInNewIcon />}
            href={timelineUrl}
            rel="noopener noreferrer"
            size="small"
            target="_blank"
          >
            Open @{normalizedHandle}
          </Button>
        </div>
      </div>
    </WidgetCard>
  );
};

RomanTwitterFeed.propTypes = {
  handle: PropTypes.string,
  posts: PropTypes.arrayOf(
    PropTypes.shape({
      date: PropTypes.string.isRequired,
      imageUrl: PropTypes.string,
      text: PropTypes.string.isRequired,
      url: PropTypes.string.isRequired,
    }),
  ),
  title: PropTypes.string,
  url: PropTypes.string,
};

export default RomanTwitterFeed;
