import React, { useEffect, useState } from "react";
import PropTypes from "prop-types";

import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import Tooltip from "@mui/material/Tooltip";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { makeStyles } from "tss-react/mui";
import WidgetCard from "./WidgetCard";

const useStyles = makeStyles()((theme) => ({
  body: {
    display: "grid",
    flex: 1,
    gap: "0.75rem",
    gridTemplateColumns: "minmax(0, 1.2fr) minmax(0, 1fr)",
    minHeight: 0,
  },
  media: {
    backgroundColor: theme.palette.background.default,
    border: `1px solid ${theme.palette.divider}`,
    borderRadius: "0.4rem",
    height: "100%",
    minHeight: 0,
    objectFit: "cover",
    overflow: "hidden",
    width: "100%",
  },
  details: {
    display: "flex",
    flexDirection: "column",
    minHeight: 0,
  },
  explanation: {
    color: theme.palette.text.secondary,
    flex: 1,
    fontSize: "0.78rem",
    lineHeight: 1.35,
    overflowY: "auto",
  },
  actions: {
    display: "flex",
    justifyContent: "flex-end",
    marginTop: "0.5rem",
  },
  movieNotice: {
    alignItems: "center",
    color: theme.palette.text.secondary,
    display: "flex",
    fontSize: "0.75rem",
    gap: "0.25rem",
    marginTop: "0.25rem",
  },
  placeholder: {
    alignItems: "center",
    border: `1px solid ${theme.palette.divider}`,
    borderRadius: "0.4rem",
    color: theme.palette.text.secondary,
    display: "flex",
    gridColumn: "1 / -1",
    justifyContent: "center",
    padding: "1rem",
  },
}));

const getRandomApodApiUrl = (apiUrl) => {
  const url = new URL(apiUrl);
  url.searchParams.set("count", "1");
  return url.toString();
};

const fetchApod = async (url) => {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error("APOD request failed");
  }

  const data = await response.json();
  return Array.isArray(data) ? data[0] : data;
};

const NasaApodWidget = ({
  apiUrl = "https://api.nasa.gov/planetary/apod?api_key=DEMO_KEY",
  fallbackUrl = "https://science.nasa.gov/apod/",
  randomPageUrl = "https://science.nasa.gov/apod/random-apod/",
  title = "NASA Astronomy Picture of the Day",
}) => {
  const { classes: styles } = useStyles();
  const [apod, setApod] = useState(null);
  const [error, setError] = useState(false);
  const [todayIsMovie, setTodayIsMovie] = useState(false);

  useEffect(() => {
    let ignore = false;

    const loadApod = async () => {
      try {
        const today = await fetchApod(apiUrl);

        if (today.media_type === "image") {
          if (!ignore) {
            setApod(today);
            setTodayIsMovie(false);
          }
          return;
        }

        // The APOD API returns a random entry when count=1 is supplied. Retry
        // a few times because historical APOD entries can also be movies.
        const randomApiUrl = getRandomApodApiUrl(apiUrl);
        for (let attempt = 0; attempt < 5; attempt += 1) {
          // Keep fallback requests sequential to stay within the APOD API quota.
          // eslint-disable-next-line no-await-in-loop
          const randomApod = await fetchApod(randomApiUrl);
          if (randomApod?.media_type === "image") {
            if (!ignore) {
              setApod(randomApod);
              setTodayIsMovie(true);
            }
            return;
          }
        }

        throw new Error("No image APOD was returned");
      } catch {
        if (!ignore) {
          setError(true);
        }
      }
    };

    loadApod();

    return () => {
      ignore = true;
    };
  }, [apiUrl]);

  const apodUrl = todayIsMovie ? randomPageUrl : fallbackUrl;

  return (
    <WidgetCard title={title}>
      <div>
        <div className={styles.body}>
          {apod && !error ? (
            <>
              <img
                alt={apod.title}
                className={styles.media}
                loading="lazy"
                src={apod.url}
              />
              <div className={styles.details}>
                <Typography variant="subtitle2">{apod.title}</Typography>
                {todayIsMovie && (
                  <Tooltip title="Today's APOD is a movie and cannot be displayed here. Showing a random image APOD instead.">
                    <Typography className={styles.movieNotice}>
                      Showing a random APOD image{" "}
                      <InfoOutlinedIcon fontSize="inherit" />
                    </Typography>
                  </Tooltip>
                )}
                <Typography className={styles.explanation}>
                  {apod.explanation}
                </Typography>
              </div>
            </>
          ) : (
            <div className={styles.placeholder}>
              {error ? "APOD could not be loaded." : "Loading APOD..."}
            </div>
          )}
        </div>
        <div className={styles.actions}>
          <Button
            color="primary"
            component="a"
            endIcon={<OpenInNewIcon />}
            href={apodUrl}
            rel="noopener noreferrer"
            size="small"
            target="_blank"
          >
            {todayIsMovie ? "Open Random APOD" : "Open APOD"}
          </Button>
        </div>
      </div>
    </WidgetCard>
  );
};

NasaApodWidget.propTypes = {
  apiUrl: PropTypes.string,
  fallbackUrl: PropTypes.string,
  randomPageUrl: PropTypes.string,
  title: PropTypes.string,
};

export default NasaApodWidget;
