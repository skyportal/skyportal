import { MouseEvent, useEffect, useRef, useState } from "react";

import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import CloseIcon from "@mui/icons-material/Close";
import PauseIcon from "@mui/icons-material/Pause";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import SkipNextIcon from "@mui/icons-material/SkipNext";
import SkipPreviousIcon from "@mui/icons-material/SkipPrevious";
import TuneIcon from "@mui/icons-material/Tune";

import Paper from "../Paper";
import { getEnglishVoices, isSpeechSupported, speakBriefing } from "./speech";

export interface BriefingSlide {
  key: string;
  label: string;
  narration: string;
}

interface VoiceBriefingProps {
  active: boolean;
  slides: BriefingSlide[];
  onFocusSlide: (key: string) => void;
  onStop: () => void;
}

const VOICE_STORAGE_KEY = "skyportal_newsfeed_voice";
const RATE_STORAGE_KEY = "skyportal_newsfeed_voice_rate";
const SPEED_OPTIONS = [0.9, 1.0, 1.15, 1.3];

const readStored = (key: string): string | null => {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
};

const writeStored = (key: string, value: string) => {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota / privacy mode errors.
  }
};

const VoiceBriefing = ({
  active,
  slides,
  onFocusSlide,
  onStop,
}: VoiceBriefingProps) => {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() =>
    getEnglishVoices(),
  );
  const [voiceName, setVoiceName] = useState<string | null>(() =>
    readStored(VOICE_STORAGE_KEY),
  );
  const [rate, setRate] = useState<number>(() => {
    const raw = readStored(RATE_STORAGE_KEY);
    const parsed = raw ? Number(raw) : NaN;
    return SPEED_OPTIONS.includes(parsed) ? parsed : 1.0;
  });
  const [menuAnchor, setMenuAnchor] = useState<Element | null>(null);

  useEffect(() => {
    if (!isSpeechSupported()) return undefined;
    const refreshVoices = () => setVoices(getEnglishVoices());
    refreshVoices();
    window.speechSynthesis.addEventListener("voiceschanged", refreshVoices);
    return () =>
      window.speechSynthesis.removeEventListener(
        "voiceschanged",
        refreshVoices,
      );
  }, []);

  const safeIndex = Math.min(index, Math.max(slides.length - 1, 0));
  const current = slides[safeIndex];
  const currentKey = current?.key;
  const narration = current?.narration;

  // A ref, so that loading more slides does not restart the current one.
  const slideCountRef = useRef(slides.length);
  useEffect(() => {
    slideCountRef.current = slides.length;
  }, [slides.length]);

  useEffect(() => {
    if (!active || paused || !currentKey) return undefined;
    onFocusSlide(currentKey);

    // Cancelling speech fires the same callback as reaching the end of it.
    let cancelled = false;
    const advance = () => {
      if (cancelled) return;
      if (safeIndex + 1 >= slideCountRef.current) {
        setIndex(0);
        onStop();
      } else {
        setIndex(safeIndex + 1);
      }
    };

    if (isSpeechSupported() && narration) {
      speakBriefing(narration, { voiceName, rate, onEnd: advance });
      return () => {
        cancelled = true;
        window.speechSynthesis.cancel();
      };
    }

    const timer = window.setTimeout(advance, 4500);
    return () => window.clearTimeout(timer);
  }, [
    active,
    paused,
    currentKey,
    narration,
    safeIndex,
    voiceName,
    rate,
    onFocusSlide,
    onStop,
  ]);

  if (!active || !current) return null;

  const openMenu = (event: MouseEvent) => setMenuAnchor(event.currentTarget);
  const closeMenu = () => setMenuAnchor(null);

  const handleStop = () => {
    setIndex(0);
    setPaused(false);
    onStop();
  };

  return (
    <Paper
      data-testid="voiceBriefingBar"
      sx={{
        display: "flex",
        alignItems: "center",
        gap: 1,
        py: 1,
        px: 1.5,
        mb: 1,
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", flexShrink: 0 }}>
        <Tooltip title="Previous">
          <span>
            <IconButton
              size="small"
              aria-label="Previous item"
              disabled={safeIndex === 0}
              onClick={() => setIndex((prev) => Math.max(prev - 1, 0))}
            >
              <SkipPreviousIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
        <Tooltip title={paused ? "Resume" : "Pause"}>
          <IconButton
            size="small"
            aria-label={paused ? "Resume briefing" : "Pause briefing"}
            onClick={() => setPaused((prev) => !prev)}
          >
            {paused ? (
              <PlayArrowIcon fontSize="small" />
            ) : (
              <PauseIcon fontSize="small" />
            )}
          </IconButton>
        </Tooltip>
        <Tooltip title="Next">
          <span>
            <IconButton
              size="small"
              aria-label="Next item"
              disabled={safeIndex + 1 >= slides.length}
              onClick={() =>
                setIndex((prev) => Math.min(prev + 1, slides.length - 1))
              }
            >
              <SkipNextIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
      </Box>
      <Box sx={{ minWidth: 0, flexGrow: 1 }}>
        <Typography variant="body2" noWrap sx={{ fontWeight: 500 }}>
          {safeIndex + 1} / {slides.length} · {current.label}
        </Typography>
        <Typography
          variant="caption"
          color="textSecondary"
          noWrap
          sx={{ display: "block" }}
        >
          {current.narration}
        </Typography>
      </Box>
      <Box sx={{ display: "flex", alignItems: "center", flexShrink: 0 }}>
        <Tooltip title="Voice and speed">
          <IconButton
            size="small"
            aria-label="Voice settings"
            onClick={openMenu}
          >
            <TuneIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        <Tooltip title="Stop">
          <IconButton
            size="small"
            aria-label="Stop briefing"
            onClick={handleStop}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      </Box>
      <Menu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={closeMenu}
        transitionDuration={50}
      >
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ px: 2, py: 0.5, display: "block" }}
        >
          Speed
        </Typography>
        {SPEED_OPTIONS.map((option) => (
          <MenuItem
            key={option}
            dense
            selected={rate === option}
            onClick={() => {
              setRate(option);
              writeStored(RATE_STORAGE_KEY, String(option));
              closeMenu();
            }}
          >
            {option}x
          </MenuItem>
        ))}
        {voices.length > 0 && <Divider sx={{ my: 0.5 }} />}
        {voices.length > 0 && (
          <Typography
            variant="caption"
            color="textSecondary"
            sx={{ px: 2, py: 0.5, display: "block" }}
          >
            Voice
          </Typography>
        )}
        {voices.slice(0, 12).map((voice) => (
          <MenuItem
            key={voice.name}
            dense
            selected={
              voiceName ? voice.name === voiceName : voice === voices[0]
            }
            onClick={() => {
              setVoiceName(voice.name);
              writeStored(VOICE_STORAGE_KEY, voice.name);
              closeMenu();
            }}
          >
            {voice.name}
          </MenuItem>
        ))}
      </Menu>
    </Paper>
  );
};

export default VoiceBriefing;
