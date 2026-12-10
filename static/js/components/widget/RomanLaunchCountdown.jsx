import React, { useEffect, useMemo, useState } from "react";
import PropTypes from "prop-types";

import Typography from "@mui/material/Typography";
import { makeStyles } from "tss-react/mui";
import WidgetCard from "./WidgetCard";

const useStyles = makeStyles()((theme) => ({
  card: {
    border: `1px solid ${theme.palette.divider}`,
    boxShadow: "0 0.25rem 1rem rgba(20, 27, 68, 0.08)",
  },
  content: {
    gap: "1.5rem",
  },
  eyebrow: {
    color: "#b91c1c",
    fontSize: "0.7rem",
    fontWeight: 700,
    letterSpacing: "0.18rem",
    lineHeight: 1,
    textTransform: "uppercase",
  },
  titleRow: {
    alignItems: "center",
    display: "flex",
    justifyContent: "space-between",
  },
  title: {
    color: "#111827",
    fontWeight: 700,
    lineHeight: 1.2,
    marginTop: "0.75rem",
  },
  units: {
    display: "grid",
    flex: 1,
    gap: "1rem",
    gridTemplateColumns: "repeat(4, minmax(0, 1fr))",
    minHeight: 0,
  },
  unit: {
    alignItems: "center",
    background: "#fff",
    border: "1px solid #dbe3ef",
    borderRadius: "0.75rem",
    display: "flex",
    flexDirection: "column",
    justifyContent: "center",
    minHeight: "6.75rem",
    minWidth: 0,
    padding: "0.75rem 0.5rem",
  },
  value: {
    color: "#111827",
    fontSize: "clamp(2rem, 4.5vw, 3.75rem)",
    fontWeight: 700,
    lineHeight: 1,
  },
  label: {
    color: "#334155",
    fontSize: "0.65rem",
    fontWeight: 700,
    letterSpacing: "0.16rem",
    marginTop: "0.75rem",
    textTransform: "uppercase",
  },
}));

const getLaunchClock = (launchDate) => {
  const targetTime = new Date(launchDate).getTime();
  if (!Number.isFinite(targetTime)) return null;
  const millisecondsFromLaunch = Date.now() - targetTime;
  const hasLaunched = millisecondsFromLaunch >= 0;
  const totalSeconds = Math.floor(Math.abs(millisecondsFromLaunch) / 1000);

  return {
    hasLaunched,
    days: Math.floor(totalSeconds / 86400),
    hours: Math.floor((totalSeconds % 86400) / 3600),
    minutes: Math.floor((totalSeconds % 3600) / 60),
    seconds: totalSeconds % 60,
  };
};

const formatValue = (value) => String(value).padStart(2, "0");

const RomanLaunchCountdown = ({
  launchDate = "",
  title = "Nancy Grace Roman Space Telescope Launch",
}) => {
  const { classes: styles } = useStyles();
  const [launchClock, setLaunchClock] = useState(() =>
    getLaunchClock(launchDate),
  );
  const units = useMemo(
    () =>
      launchClock
        ? [
            ["days", "Days", launchClock.days],
            ["hours", "Hours", launchClock.hours],
            ["minutes", "Min", launchClock.minutes],
            ["seconds", "Sec", launchClock.seconds],
          ]
        : [],
    [launchClock],
  );

  useEffect(() => {
    setLaunchClock(getLaunchClock(launchDate));
    if (!launchDate) return undefined;
    const interval = window.setInterval(() => {
      setLaunchClock(getLaunchClock(launchDate));
    }, 1000);

    return () => window.clearInterval(interval);
  }, [launchDate]);

  return (
    <WidgetCard title={title}>
      <div className={`${styles.card} ${styles.content}`}>
        {launchClock && (
          <Typography className={styles.eyebrow}>
            {launchClock.hasLaunched ? "Time since launch" : "Countdown"}
          </Typography>
        )}
        {!launchClock && <Typography>Launch date unavailable</Typography>}
        <div className={styles.units}>
          {units.map(([key, label, value]) => (
            <div className={styles.unit} key={key}>
              <div className={styles.value}>{formatValue(value)}</div>
              <div className={styles.label}>{label}</div>
            </div>
          ))}
        </div>
      </div>
    </WidgetCard>
  );
};

RomanLaunchCountdown.propTypes = {
  launchDate: PropTypes.string,
  title: PropTypes.string,
};

export default RomanLaunchCountdown;
