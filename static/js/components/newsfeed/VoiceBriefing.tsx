import { MouseEvent, useEffect, useRef, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Link from "@mui/material/Link";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import CloseIcon from "@mui/icons-material/Close";
import PauseIcon from "@mui/icons-material/Pause";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import RefreshIcon from "@mui/icons-material/Refresh";
import SkipNextIcon from "@mui/icons-material/SkipNext";
import SkipPreviousIcon from "@mui/icons-material/SkipPrevious";
import TuneIcon from "@mui/icons-material/Tune";

import Paper from "../Paper";
import {
  NEURAL_VOICES,
  fetchBriefingAudio,
  getEnglishVoices,
  isSpeechSupported,
  speakBriefing,
} from "./speech";
import type { BriefingBeat } from "../../ducks/newsFeed";

interface VoiceBriefingProps {
  active: boolean;
  loading: boolean;
  title: string;
  beats: BriefingBeat[];
  ttsAvailable: boolean;
  onFocusBeat: (key: string | null) => void;
  onRefresh: () => void;
  onStop: () => void;
}

const BROWSER_VOICE_KEY = "skyportal_newsfeed_voice";
const NEURAL_VOICE_KEY = "skyportal_newsfeed_neural_voice";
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

const keyRoute = (key: string | null): string | null => {
  if (!key) return null;
  if (key.startsWith("source:")) return `/source/${key.slice(7)}`;
  if (key.startsWith("gcn:")) return `/gcn_events/${key.slice(4)}`;
  return null;
};

const VoiceBriefing = ({
  active,
  loading,
  title,
  beats,
  ttsAvailable,
  onFocusBeat,
  onRefresh,
  onStop,
}: VoiceBriefingProps) => {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [useNeural, setUseNeural] = useState(ttsAvailable);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() =>
    getEnglishVoices(),
  );
  const [browserVoice, setBrowserVoice] = useState<string | null>(() =>
    readStored(BROWSER_VOICE_KEY),
  );
  const [neuralVoice, setNeuralVoice] = useState<string>(() => {
    const stored = readStored(NEURAL_VOICE_KEY);
    return stored && (NEURAL_VOICES as readonly string[]).includes(stored)
      ? stored
      : "coral";
  });
  const [rate, setRate] = useState<number>(() => {
    const raw = readStored(RATE_STORAGE_KEY);
    const parsed = raw ? Number(raw) : NaN;
    return SPEED_OPTIONS.includes(parsed) ? parsed : 1.0;
  });
  const [menuAnchor, setMenuAnchor] = useState<Element | null>(null);

  const audioCacheRef = useRef<Map<string, string>>(new Map());
  const audioElRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setUseNeural(ttsAvailable);
  }, [ttsAvailable]);

  useEffect(() => {
    setIndex(0);
    setPaused(false);
  }, [beats]);

  useEffect(() => {
    const cache = audioCacheRef.current;
    return () => {
      cache.forEach((url) => URL.revokeObjectURL(url));
      cache.clear();
    };
  }, []);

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

  const safeIndex = Math.min(index, Math.max(beats.length - 1, 0));
  const current = beats[safeIndex];
  const currentKey = current?.key ?? null;
  const spoken = current?.spoken ?? "";
  const nextSpoken = beats[safeIndex + 1]?.spoken ?? "";

  const beatCountRef = useRef(beats.length);
  useEffect(() => {
    beatCountRef.current = beats.length;
  }, [beats.length]);

  // Prefetch the next beat's neural audio while the current beat plays.
  useEffect(() => {
    if (!active || loading || !useNeural || !nextSpoken) return undefined;
    const cacheKey = `${neuralVoice}|${rate}|${nextSpoken}`;
    if (audioCacheRef.current.has(cacheKey)) return undefined;
    const controller = new AbortController();
    fetchBriefingAudio(nextSpoken, {
      voice: neuralVoice,
      speed: rate,
      signal: controller.signal,
    }).then((url) => {
      if (url && !controller.signal.aborted) {
        audioCacheRef.current.set(cacheKey, url);
      } else if (url) {
        URL.revokeObjectURL(url);
      }
    });
    return () => controller.abort();
  }, [active, loading, useNeural, nextSpoken, neuralVoice, rate]);

  useEffect(() => {
    if (!active || loading || paused || !spoken) return undefined;
    onFocusBeat(currentKey);

    let cancelled = false;
    const controller = new AbortController();
    let fallbackTimer: number | null = null;

    const advance = () => {
      if (cancelled) return;
      if (safeIndex + 1 >= beatCountRef.current) {
        setIndex(0);
        onStop();
      } else {
        setIndex(safeIndex + 1);
      }
    };

    const playBrowserSpeech = () => {
      if (cancelled) return;
      if (isSpeechSupported()) {
        speakBriefing(spoken, {
          voiceName: browserVoice,
          rate,
          onEnd: advance,
        });
      } else {
        fallbackTimer = window.setTimeout(advance, 5500);
      }
    };

    const playNeural = async () => {
      const cacheKey = `${neuralVoice}|${rate}|${spoken}`;
      let url = audioCacheRef.current.get(cacheKey) ?? null;
      if (!url) {
        url = await fetchBriefingAudio(spoken, {
          voice: neuralVoice,
          speed: rate,
          signal: controller.signal,
        });
        if (cancelled) {
          if (url) URL.revokeObjectURL(url);
          return;
        }
        if (url) {
          audioCacheRef.current.set(cacheKey, url);
        }
      }
      if (!url) {
        setUseNeural(false);
        playBrowserSpeech();
        return;
      }
      const audio = new Audio(url);
      audioElRef.current = audio;
      audio.onended = advance;
      audio.onerror = () => {
        if (!cancelled) playBrowserSpeech();
      };
      try {
        await audio.play();
      } catch {
        if (!cancelled) playBrowserSpeech();
      }
    };

    if (useNeural) {
      playNeural();
    } else {
      playBrowserSpeech();
    }

    return () => {
      cancelled = true;
      controller.abort();
      if (fallbackTimer !== null) {
        window.clearTimeout(fallbackTimer);
      }
      if (audioElRef.current) {
        audioElRef.current.pause();
        audioElRef.current.onended = null;
        audioElRef.current.onerror = null;
        audioElRef.current = null;
      }
      if (isSpeechSupported()) {
        window.speechSynthesis.cancel();
      }
    };
  }, [
    active,
    loading,
    paused,
    currentKey,
    spoken,
    safeIndex,
    useNeural,
    neuralVoice,
    browserVoice,
    rate,
    onFocusBeat,
    onStop,
  ]);

  if (!active) return null;

  const handleStop = () => {
    setIndex(0);
    setPaused(false);
    onStop();
  };

  if (loading) {
    return (
      <Paper data-testid="voiceBriefingBar" sx={{ py: 1.25, px: 1.5, mb: 1 }}>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1,
            mb: 1,
          }}
        >
          <Typography variant="body2" color="textSecondary">
            Putting together your guided tour...
          </Typography>
          <IconButton
            size="small"
            aria-label="Cancel briefing"
            onClick={handleStop}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Box>
        <LinearProgress />
      </Paper>
    );
  }

  if (!current) return null;

  const openMenu = (event: MouseEvent) => setMenuAnchor(event.currentTarget);
  const closeMenu = () => setMenuAnchor(null);
  const targetRoute = keyRoute(current.key);

  return (
    <Paper
      data-testid="voiceBriefingBar"
      sx={{
        position: "sticky",
        top: 72,
        zIndex: 2,
        py: 1.25,
        px: 1.5,
        mb: 1,
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <Box sx={{ display: "flex", alignItems: "center", flexShrink: 0 }}>
          <Tooltip title="Previous">
            <span>
              <IconButton
                size="small"
                aria-label="Previous beat"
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
                aria-label="Next beat"
                disabled={safeIndex + 1 >= beats.length}
                onClick={() =>
                  setIndex((prev) => Math.min(prev + 1, beats.length - 1))
                }
              >
                <SkipNextIcon fontSize="small" />
              </IconButton>
            </span>
          </Tooltip>
        </Box>
        <Box sx={{ minWidth: 0, flexGrow: 1 }}>
          <Box sx={{ display: "flex", alignItems: "baseline", gap: 1 }}>
            <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>
              {safeIndex + 1} / {beats.length} · {current.headline}
            </Typography>
            {targetRoute && (
              <Link
                component={RouterLink}
                to={targetRoute}
                variant="caption"
                underline="hover"
                sx={{ flexShrink: 0 }}
              >
                Open
              </Link>
            )}
          </Box>
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", flexShrink: 0 }}>
          <Tooltip title={`Regenerate ${title.toLowerCase()}`}>
            <IconButton
              size="small"
              aria-label="Refresh tour"
              onClick={() => {
                setIndex(0);
                setPaused(false);
                onRefresh();
              }}
            >
              <RefreshIcon fontSize="small" />
            </IconButton>
          </Tooltip>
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
      </Box>
      <Typography variant="body2" color="textSecondary" sx={{ mt: 0.75 }}>
        {current.spoken}
      </Typography>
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
        {useNeural ? (
          <>
            <Divider sx={{ my: 0.5 }} />
            <Typography
              variant="caption"
              color="textSecondary"
              sx={{ px: 2, py: 0.5, display: "block" }}
            >
              Voice
            </Typography>
            {NEURAL_VOICES.map((voice) => (
              <MenuItem
                key={voice}
                dense
                selected={neuralVoice === voice}
                onClick={() => {
                  setNeuralVoice(voice);
                  writeStored(NEURAL_VOICE_KEY, voice);
                  closeMenu();
                }}
              >
                {voice.charAt(0).toUpperCase() + voice.slice(1)}
              </MenuItem>
            ))}
          </>
        ) : (
          voices.length > 0 && (
            <>
              <Divider sx={{ my: 0.5 }} />
              <Typography
                variant="caption"
                color="textSecondary"
                sx={{ px: 2, py: 0.5, display: "block" }}
              >
                Voice
              </Typography>
              {voices.slice(0, 12).map((voice) => (
                <MenuItem
                  key={voice.name}
                  dense
                  selected={
                    browserVoice
                      ? voice.name === browserVoice
                      : voice === voices[0]
                  }
                  onClick={() => {
                    setBrowserVoice(voice.name);
                    writeStored(BROWSER_VOICE_KEY, voice.name);
                    closeMenu();
                  }}
                >
                  {voice.name}
                </MenuItem>
              ))}
            </>
          )
        )}
      </Menu>
    </Paper>
  );
};

export default VoiceBriefing;
