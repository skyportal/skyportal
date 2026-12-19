import { useEffect, useId, useMemo, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ArticleIcon from "@mui/icons-material/Article";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import BedtimeIcon from "@mui/icons-material/Bedtime";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import FlareIcon from "@mui/icons-material/Flare";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import PublicIcon from "@mui/icons-material/Public";
import TrendingDownIcon from "@mui/icons-material/TrendingDown";
import TrendingUpIcon from "@mui/icons-material/TrendingUp";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import type {
  ActivityAstroNote,
  ActivityGcn,
  ActivityGcnExtractionSummary,
  ActivityItem,
  ActivityKind,
  ActivityObj,
  ActivitySpectrum,
  ActivityThumbnail,
} from "../../ducks/users";

dayjs.extend(utc);

export interface ClassAccent {
  fg: string;
  bg: string;
  border: string;
}

export const classificationAccent = (name: string): ClassAccent => {
  const n = name.toLowerCase();
  if (n.includes("kilonova") || n.includes("kn") || n.includes("gw")) {
    return {
      fg: "#f59e0b",
      bg: "rgba(245, 158, 11, 0.14)",
      border: "rgba(245, 158, 11, 0.45)",
    };
  }
  if (n.includes("tde") || n.includes("tidal")) {
    return {
      fg: "#a855f7",
      bg: "rgba(168, 85, 247, 0.14)",
      border: "rgba(168, 85, 247, 0.45)",
    };
  }
  if (n.includes("sn") || n.includes("supernova") || n.includes("slsn")) {
    return {
      fg: "#ef4444",
      bg: "rgba(239, 68, 68, 0.13)",
      border: "rgba(239, 68, 68, 0.42)",
    };
  }
  if (n.includes("cv") || n.includes("nova") || n.includes("cataclysmic")) {
    return {
      fg: "#06b6d4",
      bg: "rgba(6, 182, 212, 0.14)",
      border: "rgba(6, 182, 212, 0.42)",
    };
  }
  if (n.includes("agn") || n.includes("qso") || n.includes("blazar")) {
    return {
      fg: "#6366f1",
      bg: "rgba(99, 102, 241, 0.14)",
      border: "rgba(99, 102, 241, 0.42)",
    };
  }
  if (n.includes("var") || n.includes("star") || n.includes("eb")) {
    return {
      fg: "#14b8a6",
      bg: "rgba(20, 184, 166, 0.14)",
      border: "rgba(20, 184, 166, 0.42)",
    };
  }
  return {
    fg: "#3b82f6",
    bg: "rgba(59, 130, 246, 0.13)",
    border: "rgba(59, 130, 246, 0.42)",
  };
};

export interface PhotometryStats {
  latestMag: number;
  latestBand: string;
  ageDays: number;
  /** Positive means brightening (mag decreased); negative means fading. */
  deltaMag: number | null;
}

export const photometrySummary = (
  points: [number, number, string][],
): PhotometryStats | null => {
  if (!points.length) return null;
  const first = points[0];
  const last = points[points.length - 1];
  if (!first || !last) return null;
  const [firstMjd] = first;
  const [lastMjd, lastMag, lastBand] = last;
  const todayMjd = Date.now() / 86400000 + 40587;
  const ageDays = Math.max(todayMjd - firstMjd, 0);

  // Compare latest point to an earlier point in the same band (preferring 1-14d ago).
  const sameBand = points.filter(([, , b]) => b === lastBand);
  let deltaMag: number | null = null;
  if (sameBand.length >= 2) {
    const windowPrev = [...sameBand]
      .reverse()
      .find(([mjd]) => lastMjd - mjd >= 0.5 && lastMjd - mjd <= 14);
    const prev = windowPrev ?? sameBand[sameBand.length - 2];
    if (prev) {
      const diff = prev[1] - lastMag;
      if (Math.abs(diff) >= 0.15) {
        deltaMag = diff;
      }
    }
  }
  return {
    latestMag: lastMag,
    latestBand: lastBand,
    ageDays,
    deltaMag,
  };
};

const shortBand = (band: string): string => {
  const cleaned = band.replace(/^ztf/i, "").replace(/^sdss/i, "");
  return cleaned || band;
};

const formatAge = (days: number): string => {
  if (days < 1) return "<1d old";
  if (days < 60) return `${Math.round(days)}d old`;
  if (days < 365) return `${Math.round(days / 30)}mo old`;
  return `${(days / 365).toFixed(1)}y old`;
};

const stripMarkdown = (text: string): string =>
  text
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[*_`#>~[\]()]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

export const summarizeGcnExtraction = (
  summary: ActivityGcnExtractionSummary | null | undefined,
): string => {
  if (!summary) return "Circex note";
  const {
    n_photometry,
    n_detections,
    redshift,
    classification,
    bandpasses,
    ra,
    dec,
    n_references,
    subject,
  } = summary;
  const parts: string[] = [];

  if (n_photometry > 0) {
    const limits = n_photometry - n_detections;
    const counts = [
      n_detections > 0 ? `${n_detections} det` : null,
      limits > 0 ? `${limits} lim` : null,
    ].filter(Boolean);
    if (counts.length) parts.push(counts.join(", "));
    if (bandpasses?.length) {
      parts.push(
        bandpasses.length > 3
          ? `${bandpasses.slice(0, 3).join(", ")} +${bandpasses.length - 3}`
          : bandpasses.join(", "),
      );
    }
  }
  if (classification) parts.push(classification);
  if (redshift !== null && redshift !== undefined)
    parts.push(`z = ${redshift}`);
  if (parts.length === 0 && subject) return subject;
  if (parts.length === 0 && ra !== null && dec !== null) {
    parts.push(`position ${ra.toFixed(3)}, ${dec.toFixed(3)}`);
  }
  if (parts.length === 0 && n_references > 0) {
    parts.push(
      `follows up ${n_references} circular${n_references > 1 ? "s" : ""}`,
    );
  }
  return parts.length > 0 ? parts.join(" · ") : "Circex note";
};

export const gcnTagAccent = (tag: string): ClassAccent => {
  const t = tag.toLowerCase();
  if (
    t.includes("gw") ||
    t.includes("lvc") ||
    t.includes("bns") ||
    t.includes("nsbh") ||
    t.includes("bbh")
  ) {
    return {
      fg: "#a855f7",
      bg: "rgba(168, 85, 247, 0.14)",
      border: "rgba(168, 85, 247, 0.45)",
    };
  }
  if (
    t.includes("kilonova") ||
    t.includes("xrf") ||
    t.includes("neutrino") ||
    t.includes("icecube")
  ) {
    return {
      fg: "#f59e0b",
      bg: "rgba(245, 158, 11, 0.14)",
      border: "rgba(245, 158, 11, 0.45)",
    };
  }
  if (t.includes("grb") || t.includes("swift") || t.includes("fermi")) {
    return {
      fg: "#0ea5e9",
      bg: "rgba(14, 165, 233, 0.14)",
      border: "rgba(14, 165, 233, 0.42)",
    };
  }
  return {
    fg: "#6366f1",
    bg: "rgba(99, 102, 241, 0.12)",
    border: "rgba(99, 102, 241, 0.38)",
  };
};

const ASTRO_PRONUNCIATIONS: readonly [RegExp, string][] = [
  [/\bSLSN\b/g, "superluminous supernova"],
  [/\bSN\s*Ia\b/gi, "Type 1 A supernova"],
  [/\bSN\s*Ib\b/gi, "Type 1 B supernova"],
  [/\bSN\s*Ic\b/gi, "Type 1 C supernova"],
  [/\bSN\s*IIP\b/gi, "Type 2 P supernova"],
  [/\bSN\s*IIn\b/gi, "Type 2 N supernova"],
  [/\bSN\s*II\b/gi, "Type 2 supernova"],
  [/\bTDE\b/g, "tidal disruption event"],
  [/\bCV\b/g, "cataclysmic variable"],
  [/\bAGN\b/g, "active galactic nucleus"],
  [/\bQSO\b/g, "quasar"],
  [/\bGRB\b/g, "gamma ray burst"],
  [/\bXRF\b/g, "X ray flash"],
  [/\bGW\b/g, "gravitational wave"],
  [/\bBNS\b/g, "binary neutron star"],
  [/\bNSBH\b/g, "neutron star black hole"],
  [/\bBBH\b/g, "binary black hole"],
  [/\bSEDM\b/g, "S E D Machine"],
  [/\bLRIS\b/g, "L R I S"],
  [/\bDBSP\b/g, "D B S P"],
  [/\bGCN\b/g, "G C N"],
];

const formatSourceIdForSpeech = (id: string): string => {
  // Long survey IDs like ZTF26aaqrstu read much better as "Z T F 26, ending in r s t u".
  const ztf = /^ZTF(\d{2})([a-z]{5,})$/i.exec(id);
  if (ztf) {
    const tail = ztf[2]!.slice(-4).split("").join(" ");
    return `Z T F ${ztf[1]}, ending in ${tail}`;
  }
  return id
    .replace(/^ZTF/i, "Z T F ")
    .replace(/^AT(\d{4})/i, "A T $1 ")
    .replace(/^SN(\d{4})/i, "supernova $1 ");
};

export const formatForSpeech = (text: string): string => {
  let out = text;
  for (const [pattern, replacement] of ASTRO_PRONUNCIATIONS) {
    out = out.replace(pattern, replacement);
  }
  return out.replace(/\s+/g, " ").trim();
};

const NOVELTY_VOICES = new Set([
  "albert",
  "bad news",
  "bahh",
  "bells",
  "boing",
  "bubbles",
  "cellos",
  "fred",
  "good news",
  "jester",
  "organ",
  "ralph",
  "superstar",
  "trinoids",
  "whisper",
  "wobble",
  "zarvox",
]);

const PREFERRED_VOICE_NAMES = [
  "google us english",
  "google uk english female",
  "google uk english male",
  "ava",
  "zoe",
  "samantha",
  "allison",
  "daniel",
  "karen",
  "moira",
  "siri",
];

const scoreVoice = (voice: SpeechSynthesisVoice): number => {
  const name = voice.name.toLowerCase();
  const lang = (voice.lang || "").toLowerCase();
  if (!lang.startsWith("en")) return -100;
  let score = lang.startsWith("en-us") ? 15 : 10;
  if (NOVELTY_VOICES.has(name)) score -= 50;
  if (name.includes("natural")) score += 100;
  if (name.includes("neural") || name.includes("online")) score += 85;
  if (name.includes("premium") || name.includes("enhanced")) score += 80;
  if (name.includes("google us english")) score += 90;
  else if (name.includes("google uk english")) score += 82;
  const prefIdx = PREFERRED_VOICE_NAMES.findIndex((p) => name.includes(p));
  if (prefIdx !== -1) score += 70 - prefIdx * 3;
  if (voice.default) score += 5;
  return score;
};

export const getEnglishVoices = (): SpeechSynthesisVoice[] => {
  if (
    typeof window === "undefined" ||
    typeof window.speechSynthesis === "undefined"
  ) {
    return [];
  }
  return window.speechSynthesis
    .getVoices()
    .filter((v) => (v.lang || "").toLowerCase().startsWith("en"))
    .sort((a, b) => scoreVoice(b) - scoreVoice(a));
};

export const pickBestVoice = (
  preferredName?: string | null,
): SpeechSynthesisVoice | null => {
  const voices = getEnglishVoices();
  if (!voices.length) return null;
  if (preferredName) {
    const exact = voices.find((v) => v.name === preferredName);
    if (exact) return exact;
  }
  return voices[0] ?? null;
};

export const speakBriefing = (
  text: string,
  options: {
    voiceName?: string | null | undefined;
    rate?: number;
    onStart?: () => void;
    onEnd?: () => void;
  } = {},
) => {
  if (
    typeof window === "undefined" ||
    typeof window.speechSynthesis === "undefined" ||
    !text.trim()
  ) {
    return;
  }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(formatForSpeech(text));
  const voice = pickBestVoice(options.voiceName);
  if (voice) {
    utterance.voice = voice;
    utterance.lang = voice.lang;
  } else {
    utterance.lang = "en-US";
  }
  utterance.rate = options.rate ?? 1.05;
  if (options.onStart) utterance.onstart = options.onStart;
  if (options.onEnd) {
    utterance.onend = options.onEnd;
    utterance.onerror = options.onEnd;
  }
  window.speechSynthesis.speak(utterance);
};

export const buildNarrationText = (
  items: ActivityItem[],
  obj: ActivityObj | undefined,
): string => {
  const newest = items[0];
  if (!newest) return "";
  if (newest.gcn) {
    const gcn = newest.gcn;
    const label =
      gcn.aliases[0] ||
      `GCN event ${dayjs.utc(gcn.dateobs).format("YYMMDD HH:mm")} UTC`;
    const tags = gcn.tags.length
      ? `tagged ${gcn.tags.slice(0, 3).join(", ")}`
      : "";
    if (newest.kind === "gcn_extractions") {
      const circ = gcn.circular_id ? `circular ${gcn.circular_id}` : "note";
      const note = summarizeGcnExtraction(gcn.extraction);
      return formatForSpeech(
        [`Circex ${circ} for ${label}`, tags, note].filter(Boolean).join(". "),
      );
    }
    const firstNote = gcn.extractions?.[0]
      ? `Latest Circex note: ${summarizeGcnExtraction(gcn.extractions[0].summary)}`
      : "";
    return formatForSpeech(
      [label, tags, gcn.summary ? stripMarkdown(gcn.summary) : "", firstNote]
        .filter(Boolean)
        .join(". "),
    );
  }
  if (newest.astronote) {
    const note = newest.astronote;
    const matched = note.matched_objs[0]?.obj_id
      ? `Matches tracked source ${formatSourceIdForSpeech(note.matched_objs[0].obj_id)}`
      : "";
    const byline = note.authors ? `By ${note.authors}` : "";
    const body = note.abstract ? stripMarkdown(note.abstract) : "";
    return formatForSpeech(
      [`TNS AstroNote ${note.astronote_id}`, note.title, matched, byline, body]
        .filter(Boolean)
        .join(". "),
    );
  }
  const parts: string[] = [];
  if (newest.obj_id) {
    parts.push(formatSourceIdForSpeech(newest.obj_id));
  }
  if (obj?.classification?.name) {
    parts.push(`classified ${obj.classification.name}`);
  }
  if (obj?.ml_disagreement && obj.ml_disagreement.classes.length >= 2) {
    const [c1, c2] = obj.ml_disagreement.classes;
    parts.push(`ML models disagree between ${c1} and ${c2}`);
  }
  if (obj?.redshift != null) {
    parts.push(`at redshift ${obj.redshift.toFixed(3)}`);
  }
  const stats = obj ? photometrySummary(obj.photometry) : null;
  if (stats) {
    const trend =
      stats.deltaMag == null
        ? ""
        : stats.deltaMag > 0
          ? `, brightening ${stats.deltaMag.toFixed(1)} magnitudes`
          : `, fading ${Math.abs(stats.deltaMag).toFixed(1)} magnitudes`;
    parts.push(
      `${shortBand(stats.latestBand)} band ${stats.latestMag.toFixed(1)} magnitude${trend}`,
    );
  }
  const lead = parts.join(", ");

  const comment = items.find((i) => i.kind === "comments" && i.detail);
  const tailParts: string[] = [];
  if (comment?.detail) {
    const who =
      comment.author?.first_name || comment.author?.username || "Someone";
    const body = stripMarkdown(comment.detail).slice(0, 150);
    if (body) tailParts.push(`${who} commented: ${body}`);
  } else if (newest.kind === "spectra") {
    tailParts.push(
      newest.detail
        ? `New ${newest.detail} spectrum uploaded.`
        : "New spectrum uploaded.",
    );
  } else if (newest.kind === "followup_requests" && newest.detail) {
    tailParts.push(`Follow-up request: ${newest.detail}.`);
  } else if (obj?.summary) {
    const firstSentence = stripMarkdown(obj.summary).split(/(?<=[.!?])\s+/)[0];
    if (firstSentence) tailParts.push(firstSentence.slice(0, 160));
  }

  return formatForSpeech(
    [lead ? `${lead}.` : "", ...tailParts].filter(Boolean).join(" "),
  );
};

const THUMB_LABELS: Record<string, string> = {
  new: "New",
  ref: "Ref",
  sub: "Sub",
  ps1: "PS1",
  ls: "Legacy",
  sdss: "SDSS",
};

const COLOR_THUMB_TYPES = new Set(["ps1", "ls", "sdss"]);

interface BlinkingCutoutProps {
  objId: string;
  newThumb: ActivityThumbnail;
  refThumb: ActivityThumbnail;
  subThumb?: ActivityThumbnail | undefined;
  active: boolean;
  height: number;
}

const BlinkingCutout = ({
  objId,
  newThumb,
  refThumb,
  subThumb,
  active,
  height,
}: BlinkingCutoutProps) => {
  const [phase, setPhase] = useState(0);
  const frames = useMemo(
    () => (subThumb ? [newThumb, refThumb, subThumb] : [newThumb, refThumb]),
    [newThumb, refThumb, subThumb],
  );

  useEffect(() => {
    if (!active) return undefined;
    const timer = window.setInterval(() => {
      setPhase((prev) => (prev + 1) % frames.length);
    }, 650);
    return () => window.clearInterval(timer);
  }, [active, frames.length]);

  const current = active ? frames[phase % frames.length]! : newThumb;

  return (
    <Box
      component={RouterLink}
      to={`/source/${objId}`}
      data-testid={`blinkingCutout_${objId}`}
      sx={{
        position: "relative",
        height,
        borderRadius: 1.5,
        overflow: "hidden",
        bgcolor: "#090b10",
        display: "block",
        border: 1,
        borderColor: active ? "primary.main" : "divider",
        transition: "border-color 0.2s ease",
      }}
    >
      <img
        src={current.public_url}
        alt={`${objId} ${current.type}`}
        loading="lazy"
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          display: "block",
          filter: current.is_grayscale ? "grayscale(100%)" : undefined,
        }}
      />
      <Box
        sx={{
          position: "absolute",
          top: 6,
          left: 6,
          display: "inline-flex",
          alignItems: "center",
          gap: 0.5,
          px: 0.75,
          py: 0.2,
          borderRadius: 999,
          bgcolor: "rgba(0, 0, 0, 0.72)",
          color: "#fff",
          fontSize: "0.65rem",
          fontWeight: 700,
          letterSpacing: "0.04em",
          textTransform: "uppercase",
        }}
      >
        {active && (
          <Box
            component="span"
            sx={{
              width: 6,
              height: 6,
              borderRadius: "50%",
              bgcolor: current.type === "new" ? "#22c55e" : "#38bdf8",
            }}
          />
        )}
        <span>
          {active ? "Blink · " : ""}
          {THUMB_LABELS[current.type] ?? current.type}
        </span>
      </Box>
    </Box>
  );
};

interface RichLightCurveProps {
  points: [number, number, string][];
  colors: Record<string, string>;
  height: number;
}

const RichLightCurve = ({ points, colors, height }: RichLightCurveProps) => {
  const [today] = useState(() => Date.now() / 86400000 + 40587);
  const mjds = points.map(([mjd]) => mjd);
  const mags = points.map(([, mag]) => mag);
  const [x0, x1] = [Math.min(...mjds), Math.max(...mjds)];
  const [y0, y1] = [Math.min(...mags), Math.max(...mags)];
  const x = (mjd: number) =>
    x1 > x0 ? 28 + (162 * (mjd - x0)) / (x1 - x0) : 109;
  const y = (mag: number) =>
    y1 > y0 ? 12 + (68 * (mag - y0)) / (y1 - y0) : 46;
  const ago = (mjd: number) => Math.round(today - mjd).toLocaleString();
  const bands = [...new Set(points.map(([, , b]) => b))].slice(0, 4);
  const last = points[points.length - 1];

  return (
    <Box
      sx={{
        position: "relative",
        height,
        borderRadius: 1.5,
        border: 1,
        borderColor: "divider",
        bgcolor: "action.hover",
        color: "text.secondary",
        overflow: "hidden",
      }}
    >
      <Box
        sx={{
          position: "absolute",
          top: 5,
          right: 8,
          display: "flex",
          gap: 0.75,
          zIndex: 1,
        }}
      >
        {bands.map((band) => (
          <Box
            key={band}
            sx={{
              display: "inline-flex",
              alignItems: "center",
              gap: 0.35,
              fontSize: "0.65rem",
              fontWeight: 600,
              color: "text.secondary",
            }}
          >
            <Box
              component="span"
              sx={{
                width: 7,
                height: 7,
                borderRadius: "50%",
                bgcolor: colors[band] ?? "#888",
              }}
            />
            <span>{shortBand(band)}</span>
          </Box>
        ))}
      </Box>
      <svg
        viewBox="0 0 200 100"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ display: "block" }}
      >
        {(y1 > y0 ? [y0, (y0 + y1) / 2, y1] : [y0]).map((mag) => (
          <line
            key={mag}
            x1={25}
            x2={194}
            y1={y(mag)}
            y2={y(mag)}
            stroke="currentColor"
            strokeOpacity={0.18}
            strokeDasharray="2 2"
            strokeWidth={0.6}
          />
        ))}
        <path
          d="M25 8 V84 H194"
          fill="none"
          stroke="currentColor"
          strokeOpacity={0.45}
          strokeWidth={0.7}
        />
        <g fill="currentColor" fontSize={6.5}>
          <text x={22} y={y(y0) + 2} textAnchor="end">
            {y0.toFixed(1)}
          </text>
          {y1 > y0 && (
            <text x={22} y={y(y1) + 2} textAnchor="end">
              {y1.toFixed(1)}
            </text>
          )}
          {ago(x0) === ago(x1) ? (
            <text x={109} y={94} textAnchor="middle">
              {ago(x0)}d ago
            </text>
          ) : (
            <>
              <text x={26} y={94}>
                {ago(x0)}d ago
              </text>
              <text x={193} y={94} textAnchor="end">
                {ago(x1)}d ago
              </text>
            </>
          )}
        </g>
        {points.map(([mjd, mag, band], index) => (
          <circle
            key={index}
            cx={x(mjd)}
            cy={y(mag)}
            r={2.5}
            fill={colors[band] ?? "#888"}
            fillOpacity={0.9}
          />
        ))}
        {last && (
          <circle
            cx={x(last[0])}
            cy={y(last[1])}
            r={5}
            fill="none"
            stroke={colors[last[2]] ?? "#888"}
            strokeOpacity={0.55}
            strokeWidth={1}
          />
        )}
      </svg>
    </Box>
  );
};

const REFERENCE_LINES: readonly [string, number][] = [
  ["Hβ", 4861],
  ["[OIII]", 5007],
  ["Hα", 6563],
];

interface SpectrumSparklineProps {
  spectrum: ActivitySpectrum;
  redshift?: number | null | undefined;
  height: number;
}

export const SpectrumSparkline = ({
  spectrum,
  redshift,
  height,
}: SpectrumSparklineProps) => {
  const gradId = useId();
  const pts = spectrum.points;
  if (pts.length < 2) return null;
  const w0 = pts[0]![0];
  const w1 = pts[pts.length - 1]![0];
  const x = (w: number) => (w1 > w0 ? 12 + (226 * (w - w0)) / (w1 - w0) : 125);
  const y = (f: number) => 80 - f * 66;
  const linePath = pts
    .map(
      ([w, f], idx) =>
        `${idx === 0 ? "M" : "L"}${x(w).toFixed(1)} ${y(f).toFixed(1)}`,
    )
    .join(" ");
  const areaPath = `${linePath} L${x(w1).toFixed(1)} 84 L${x(w0).toFixed(1)} 84 Z`;

  const z = redshift != null && Number.isFinite(redshift) ? redshift : null;
  const visibleLines =
    z !== null
      ? REFERENCE_LINES.map(([label, rest]) => ({
          label,
          obs: rest * (1 + z),
        })).filter(({ obs }) => obs > w0 + 100 && obs < w1 - 100)
      : [];

  return (
    <Box
      data-testid="spectrumSparkline"
      sx={{
        position: "relative",
        height,
        borderRadius: 1.5,
        border: 1,
        borderColor: "divider",
        bgcolor: "action.hover",
        color: "text.secondary",
        overflow: "hidden",
      }}
    >
      <Box
        sx={{
          position: "absolute",
          top: 6,
          left: 8,
          display: "inline-flex",
          alignItems: "center",
          gap: 0.5,
          px: 0.75,
          py: 0.2,
          borderRadius: 999,
          bgcolor: "rgba(14, 165, 233, 0.16)",
          color: "#0284c7",
          fontSize: "0.68rem",
          fontWeight: 700,
          zIndex: 1,
        }}
      >
        <span>
          Spectrum{spectrum.instrument ? ` · ${spectrum.instrument}` : ""}
        </span>
      </Box>
      <svg
        viewBox="0 0 250 100"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ display: "block" }}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#0ea5e9" stopOpacity="0.35" />
            <stop offset="100%" stopColor="#0ea5e9" stopOpacity="0.02" />
          </linearGradient>
        </defs>
        {visibleLines.map(({ label, obs }) => (
          <g key={label}>
            <line
              x1={x(obs)}
              x2={x(obs)}
              y1={14}
              y2={84}
              stroke="#f59e0b"
              strokeOpacity={0.55}
              strokeDasharray="2 2"
              strokeWidth={0.8}
            />
            <text
              x={x(obs) + 2}
              y={22}
              fill="#f59e0b"
              fontSize={6.5}
              fontWeight={600}
            >
              {label}
            </text>
          </g>
        ))}
        <path d={areaPath} fill={`url(#${gradId})`} />
        <path
          d={linePath}
          fill="none"
          stroke="#0ea5e9"
          strokeWidth={1.35}
          strokeLinejoin="round"
        />
        <g fill="currentColor" fontSize={6.5}>
          <text x={12} y={95}>
            {Math.round(w0)} Å
          </text>
          <text x={125} y={95} textAnchor="middle">
            {Math.round((w0 + w1) / 2)} Å
          </text>
          <text x={238} y={95} textAnchor="end">
            {Math.round(w1)} Å
          </text>
        </g>
      </svg>
    </Box>
  );
};

interface QuickStatsRibbonProps {
  obj: ActivityObj;
  highlightClass?: string | null | undefined;
}

export const QuickStatsRibbon = ({
  obj,
  highlightClass,
}: QuickStatsRibbonProps) => {
  const clsName = highlightClass || obj.classification?.name || null;
  const clsProb =
    !highlightClass && obj.classification?.probability != null
      ? Math.round(obj.classification.probability * 100)
      : null;
  const stats = photometrySummary(obj.photometry);
  const accent = clsName ? classificationAccent(clsName) : null;
  const dis = obj.ml_disagreement ?? null;

  const hasChips = Boolean(
    clsName || dis || obj.redshift != null || stats || obj.observable_tonight,
  );
  if (!hasChips && !obj.summary) return null;

  const disLabel = dis
    ? dis.scores.length >= 2
      ? `Models disagree: ${dis.scores[0]!.classification} ${Math.round(dis.scores[0]!.probability * 100)}% vs ${dis.scores[1]!.classification} ${Math.round(dis.scores[1]!.probability * 100)}%`
      : `Models disagree: ${dis.classes.slice(0, 2).join(" vs ")}`
    : null;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75, mt: 0.75 }}>
      {hasChips && (
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 0.75,
          }}
        >
          {clsName && accent && (
            <Chip
              size="small"
              label={clsProb != null ? `${clsName} · ${clsProb}%` : clsName}
              sx={{
                height: 22,
                fontSize: "0.72rem",
                fontWeight: 700,
                color: accent.fg,
                bgcolor: accent.bg,
                border: 1,
                borderColor: accent.border,
              }}
            />
          )}
          {dis && disLabel && (
            <Tooltip
              title={
                dis.needs_human
                  ? "ML classifiers disagree on incompatible taxonomy branches — needs a human eye"
                  : "ML classifiers disagree on incompatible taxonomy branches"
              }
            >
              <Chip
                size="small"
                data-testid="mlDisagreementChip"
                icon={
                  <CompareArrowsIcon sx={{ fontSize: 14, color: "#f59e0b" }} />
                }
                label={disLabel}
                sx={{
                  height: 22,
                  fontSize: "0.7rem",
                  fontWeight: 700,
                  color: "#d97706",
                  bgcolor: "rgba(245, 158, 11, 0.14)",
                  border: 1,
                  borderColor: "rgba(245, 158, 11, 0.45)",
                }}
              />
            </Tooltip>
          )}
          {obj.observable_tonight && (
            <Tooltip title="Transits near midnight tonight (declination ≥ -30°)">
              <Chip
                size="small"
                data-testid="observableTonightChip"
                icon={<BedtimeIcon sx={{ fontSize: 13, color: "#6366f1" }} />}
                label="Up tonight"
                sx={{
                  height: 22,
                  fontSize: "0.68rem",
                  fontWeight: 600,
                  color: "#6366f1",
                  bgcolor: "rgba(99, 102, 241, 0.1)",
                  border: 1,
                  borderColor: "rgba(99, 102, 241, 0.3)",
                }}
              />
            </Tooltip>
          )}
          {obj.redshift != null && (
            <Chip
              size="small"
              variant="outlined"
              label={`z = ${obj.redshift.toFixed(3)}`}
              sx={{ height: 22, fontSize: "0.72rem", fontWeight: 600 }}
            />
          )}
          {stats && (
            <Chip
              size="small"
              variant="outlined"
              icon={
                stats.deltaMag != null ? (
                  stats.deltaMag > 0 ? (
                    <TrendingUpIcon sx={{ fontSize: 14, color: "#22c55e" }} />
                  ) : (
                    <TrendingDownIcon
                      sx={{ fontSize: 14, color: "text.secondary" }}
                    />
                  )
                ) : undefined
              }
              label={
                stats.deltaMag != null
                  ? `${shortBand(stats.latestBand)} = ${stats.latestMag.toFixed(1)} (${stats.deltaMag > 0 ? "+" : "-"}${Math.abs(stats.deltaMag).toFixed(1)} mag)`
                  : `${shortBand(stats.latestBand)} = ${stats.latestMag.toFixed(1)}`
              }
              sx={{ height: 22, fontSize: "0.72rem", fontWeight: 500 }}
            />
          )}
          {stats && (
            <Typography variant="caption" color="textSecondary">
              {formatAge(stats.ageDays)}
            </Typography>
          )}
        </Box>
      )}
      {obj.summary && (
        <Tooltip title={obj.summary} enterDelay={400}>
          <Box
            sx={{
              display: "flex",
              alignItems: "flex-start",
              gap: 0.5,
              color: "text.secondary",
            }}
          >
            <AutoAwesomeIcon
              sx={{
                fontSize: 14,
                mt: 0.3,
                flexShrink: 0,
                color: "primary.main",
              }}
            />
            <Typography
              variant="caption"
              color="textSecondary"
              sx={{
                display: "-webkit-box",
                WebkitLineClamp: 2,
                WebkitBoxOrient: "vertical",
                overflow: "hidden",
                lineHeight: 1.4,
              }}
            >
              {obj.summary}
            </Typography>
          </Box>
        </Tooltip>
      )}
    </Box>
  );
};

interface RichMediaProps {
  objId: string;
  obj: ActivityObj;
  colors: Record<string, string>;
  primaryKind: ActivityKind;
  focused: boolean;
  reelsMode?: boolean;
  onDoubleTapHighlight?: (() => void) | undefined;
}

export const RichMedia = ({
  objId,
  obj,
  colors,
  primaryKind,
  focused,
  reelsMode = false,
  onDoubleTapHighlight,
}: RichMediaProps) => {
  const [burst, setBurst] = useState(false);
  const newThumb = obj.thumbnails.find((t) => t.type === "new");
  const refThumb = obj.thumbnails.find((t) => t.type === "ref");
  const subThumb = obj.thumbnails.find((t) => t.type === "sub");
  const colorThumb = obj.thumbnails.find((t) => COLOR_THUMB_TYPES.has(t.type));
  const fallbackThumb = obj.thumbnails[0];
  const hasPhot = obj.photometry.length > 0;
  const hasSpectrum =
    primaryKind === "spectra" && Boolean(obj.spectrum?.points.length);

  if (!obj.thumbnails.length && !hasPhot && !hasSpectrum) return null;

  const tileHeight = reelsMode ? 210 : 148;
  const specHeight = reelsMode ? 175 : 132;

  const handleDoubleClick = (event: React.MouseEvent) => {
    if (!onDoubleTapHighlight) return;
    event.preventDefault();
    onDoubleTapHighlight();
    setBurst(true);
    window.setTimeout(() => setBurst(false), 650);
  };

  return (
    <Box
      onDoubleClick={handleDoubleClick}
      sx={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        gap: 1,
        mt: 1,
      }}
    >
      {burst && (
        <Box
          sx={{
            position: "absolute",
            inset: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            pointerEvents: "none",
            zIndex: 5,
            "@keyframes highlightPop": {
              "0%": { transform: "scale(0.4)", opacity: 0 },
              "35%": { transform: "scale(1.25)", opacity: 1 },
              "100%": { transform: "scale(1.6)", opacity: 0 },
            },
            animation: "highlightPop 0.65s ease-out forwards",
          }}
        >
          <FlareIcon
            sx={{
              fontSize: 64,
              color: "#f59e0b",
              filter: "drop-shadow(0 4px 16px rgba(245, 158, 11, 0.7))",
            }}
          />
        </Box>
      )}
      {hasSpectrum && obj.spectrum && (
        <SpectrumSparkline
          spectrum={obj.spectrum}
          redshift={obj.redshift}
          height={specHeight}
        />
      )}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: hasPhot
            ? {
                xs: "repeat(2, minmax(0, 1fr))",
                sm:
                  colorThumb && newThumb && refThumb
                    ? "1fr 1fr 1.85fr"
                    : "1fr 1.85fr",
              }
            : {
                xs: "repeat(2, minmax(0, 1fr))",
                sm: "repeat(3, minmax(0, 1fr))",
              },
          gap: 1,
        }}
      >
        {colorThumb && (
          <Box
            component={RouterLink}
            to={`/source/${objId}`}
            sx={{
              position: "relative",
              height: tileHeight,
              borderRadius: 1.5,
              overflow: "hidden",
              bgcolor: "#090b10",
              display: "block",
              border: 1,
              borderColor: "divider",
            }}
          >
            <img
              src={colorThumb.public_url}
              alt={`${objId} ${colorThumb.type}`}
              loading="lazy"
              style={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                display: "block",
              }}
            />
            <Box
              sx={{
                position: "absolute",
                top: 6,
                left: 6,
                px: 0.75,
                py: 0.2,
                borderRadius: 999,
                bgcolor: "rgba(0, 0, 0, 0.72)",
                color: "#fff",
                fontSize: "0.65rem",
                fontWeight: 700,
                textTransform: "uppercase",
              }}
            >
              {THUMB_LABELS[colorThumb.type] ?? colorThumb.type}
            </Box>
          </Box>
        )}
        {newThumb && refThumb ? (
          <BlinkingCutout
            objId={objId}
            newThumb={newThumb}
            refThumb={refThumb}
            subThumb={subThumb}
            active={focused}
            height={tileHeight}
          />
        ) : (
          !colorThumb &&
          fallbackThumb && (
            <Box
              component={RouterLink}
              to={`/source/${objId}`}
              sx={{
                position: "relative",
                height: tileHeight,
                borderRadius: 1.5,
                overflow: "hidden",
                bgcolor: "#090b10",
                display: "block",
                border: 1,
                borderColor: "divider",
              }}
            >
              <img
                src={fallbackThumb.public_url}
                alt={`${objId} ${fallbackThumb.type}`}
                loading="lazy"
                style={{
                  width: "100%",
                  height: "100%",
                  objectFit: "cover",
                  display: "block",
                  filter: fallbackThumb.is_grayscale
                    ? "grayscale(100%)"
                    : undefined,
                }}
              />
            </Box>
          )
        )}
        {hasPhot && (
          <Box
            sx={{
              gridColumn: { xs: "1 / -1", sm: "auto" },
            }}
          >
            <RichLightCurve
              points={obj.photometry}
              colors={colors}
              height={tileHeight}
            />
          </Box>
        )}
      </Box>
    </Box>
  );
};

interface GcnCardBodyProps {
  kind: ActivityKind;
  gcn: ActivityGcn;
  compact?: boolean;
}

export const GcnCardBody = ({
  kind,
  gcn,
  compact = false,
}: GcnCardBodyProps) => {
  const dateobs = dayjs.utc(gcn.dateobs);
  const label = gcn.aliases[0] || dateobs.format("YYMMDD HH:mm:ss UTC");
  const isExtraction = kind === "gcn_extractions";

  return (
    <Box
      data-testid="gcnCardBody"
      sx={{
        mt: compact ? 0.5 : 1,
        p: compact ? 1 : 1.25,
        borderRadius: 1.5,
        bgcolor: "rgba(99, 102, 241, 0.06)",
        border: 1,
        borderColor: "rgba(99, 102, 241, 0.22)",
        display: "flex",
        flexDirection: "column",
        gap: 0.75,
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 0.75,
        }}
      >
        <Chip
          size="small"
          icon={<PublicIcon sx={{ fontSize: 14, color: "#8b5cf6" }} />}
          label={
            isExtraction
              ? `${gcn.origin ? gcn.origin.toUpperCase() : "CIRCEX"}${gcn.circular_id ? ` · GCN ${gcn.circular_id}` : ""}`
              : "GCN EVENT"
          }
          sx={{
            height: 22,
            fontSize: "0.68rem",
            fontWeight: 700,
            color: "#8b5cf6",
            bgcolor: "rgba(139, 92, 246, 0.14)",
            border: 1,
            borderColor: "rgba(139, 92, 246, 0.4)",
          }}
        />
        <Link
          component={RouterLink}
          to={`/gcn_events/${gcn.dateobs}`}
          sx={{ fontWeight: 700, fontSize: compact ? "0.82rem" : "0.9rem" }}
        >
          {label}
        </Link>
        {gcn.aliases.length > 1 && (
          <Typography variant="caption" color="textSecondary">
            ({gcn.aliases.slice(1, 3).join(", ")})
          </Typography>
        )}
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ ml: "auto", fontVariantNumeric: "tabular-nums" }}
        >
          {dateobs.format("YYYY-MM-DD HH:mm:ss")} UTC
        </Typography>
      </Box>

      {gcn.tags.length > 0 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
          {gcn.tags.slice(0, 6).map((tag) => {
            const accent = gcnTagAccent(tag);
            return (
              <Chip
                key={tag}
                size="small"
                label={tag}
                sx={{
                  height: 20,
                  fontSize: "0.68rem",
                  fontWeight: 600,
                  color: accent.fg,
                  bgcolor: accent.bg,
                  border: 1,
                  borderColor: accent.border,
                }}
              />
            );
          })}
        </Box>
      )}

      {isExtraction && gcn.extraction && (
        <Box
          sx={{
            display: "flex",
            alignItems: "baseline",
            flexWrap: "wrap",
            gap: 0.75,
          }}
        >
          {gcn.circular_id && (
            <Link
              href={`https://gcn.nasa.gov/circulars/${gcn.circular_id}`}
              target="_blank"
              rel="noreferrer"
              sx={{ fontSize: "0.8rem", fontWeight: 700, whiteSpace: "nowrap" }}
            >
              GCN {gcn.circular_id}
            </Link>
          )}
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {summarizeGcnExtraction(gcn.extraction)}
          </Typography>
        </Box>
      )}

      {gcn.summary && !compact && (
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{
            display: "-webkit-box",
            WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
            lineHeight: 1.45,
          }}
        >
          {gcn.summary}
        </Typography>
      )}

      {!isExtraction && gcn.extractions && gcn.extractions.length > 0 && (
        <Box
          component="ul"
          sx={{
            listStyle: "none",
            m: 0,
            pl: 1.25,
            borderLeft: 2,
            borderColor: "rgba(139, 92, 246, 0.35)",
            display: "flex",
            flexDirection: "column",
            gap: 0.35,
          }}
        >
          {gcn.extractions.slice(0, compact ? 2 : 3).map((note) => (
            <Typography
              key={note.id}
              component="li"
              variant="caption"
              color="textSecondary"
              sx={{ display: "flex", gap: 0.75, alignItems: "baseline" }}
            >
              {note.circular_id && (
                <Link
                  href={`https://gcn.nasa.gov/circulars/${note.circular_id}`}
                  target="_blank"
                  rel="noreferrer"
                  sx={{ fontWeight: 700, whiteSpace: "nowrap" }}
                >
                  GCN {note.circular_id}
                </Link>
              )}
              <span>{summarizeGcnExtraction(note.summary)}</span>
            </Typography>
          ))}
        </Box>
      )}
    </Box>
  );
};

interface AstroNoteCardBodyProps {
  astronote: ActivityAstroNote;
  compact?: boolean;
}

export const AstroNoteCardBody = ({
  astronote,
  compact = false,
}: AstroNoteCardBodyProps) => {
  const released = dayjs.utc(astronote.released_at);
  const matchedByBare = new Map<string, string>();
  for (const m of astronote.matched_objs) {
    const bare = (m.tns_name || "")
      .replace(/^(?:AT|SN|TDE)\s*/i, "")
      .toLowerCase();
    if (bare) matchedByBare.set(bare, m.obj_id);
  }

  return (
    <Box
      data-testid="astroNoteCardBody"
      sx={{
        mt: compact ? 0.5 : 1,
        p: compact ? 1 : 1.25,
        borderRadius: 1.5,
        bgcolor: "rgba(16, 185, 129, 0.06)",
        border: 1,
        borderColor: "rgba(16, 185, 129, 0.24)",
        display: "flex",
        flexDirection: "column",
        gap: 0.75,
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 0.75,
        }}
      >
        <Chip
          size="small"
          component="a"
          href={astronote.url}
          target="_blank"
          rel="noreferrer"
          clickable
          icon={<ArticleIcon sx={{ fontSize: 14, color: "#10b981" }} />}
          label={`TNS AN ${astronote.astronote_id}`}
          sx={{
            height: 22,
            fontSize: "0.68rem",
            fontWeight: 700,
            color: "#059669",
            bgcolor: "rgba(16, 185, 129, 0.14)",
            border: 1,
            borderColor: "rgba(16, 185, 129, 0.4)",
          }}
        />
        {astronote.note_type && (
          <Chip
            size="small"
            label={astronote.note_type}
            sx={{
              height: 20,
              fontSize: "0.66rem",
              fontWeight: 600,
              color: "#0ea5e9",
              bgcolor: "rgba(14, 165, 233, 0.1)",
              border: 1,
              borderColor: "rgba(14, 165, 233, 0.3)",
            }}
          />
        )}
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ ml: "auto", fontVariantNumeric: "tabular-nums" }}
        >
          {released.format("YYYY-MM-DD HH:mm")} UTC
        </Typography>
      </Box>

      <Link
        href={astronote.url}
        target="_blank"
        rel="noreferrer"
        underline="hover"
        sx={{
          fontWeight: 700,
          fontSize: compact ? "0.82rem" : "0.92rem",
          lineHeight: 1.35,
          color: "text.primary",
          display: "inline-flex",
          alignItems: "center",
          gap: 0.5,
        }}
      >
        <span>{astronote.title}</span>
        <OpenInNewIcon
          sx={{ fontSize: 13, color: "text.secondary", flexShrink: 0 }}
        />
      </Link>

      {astronote.authors && (
        <Typography variant="caption" color="textSecondary" noWrap={compact}>
          {astronote.authors}
        </Typography>
      )}

      {astronote.abstract && (
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{
            display: "-webkit-box",
            WebkitLineClamp: compact ? 2 : 3,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
            lineHeight: 1.45,
          }}
        >
          {astronote.abstract}
        </Typography>
      )}

      {(astronote.matched_objs.length > 0 ||
        astronote.related_tns_names.length > 0 ||
        (!compact && astronote.keywords.length > 0)) && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, pt: 0.25 }}>
          {astronote.matched_objs.slice(0, compact ? 2 : 5).map((m) => (
            <Chip
              key={`matched-${m.obj_id}`}
              size="small"
              component={RouterLink}
              to={`/source/${m.obj_id}`}
              clickable
              data-testid={`astroNoteMatchedObj_${m.obj_id}`}
              label={`${m.obj_id}${m.tns_name ? ` (${m.tns_name})` : ""}`}
              sx={{
                height: 22,
                fontSize: "0.68rem",
                fontWeight: 700,
                color: "#059669",
                bgcolor: "rgba(16, 185, 129, 0.16)",
                border: 1,
                borderColor: "rgba(16, 185, 129, 0.45)",
              }}
            />
          ))}
          {astronote.related_tns_names
            .filter((name) => !matchedByBare.has(name.toLowerCase()))
            .slice(0, compact ? 2 : 4)
            .map((name) => (
              <Chip
                key={`tns-${name}`}
                size="small"
                component="a"
                href={`https://www.wis-tns.org/object/${name}`}
                target="_blank"
                rel="noreferrer"
                clickable
                label={`TNS ${name}`}
                variant="outlined"
                sx={{ height: 22, fontSize: "0.68rem" }}
              />
            ))}
          {!compact &&
            astronote.keywords.slice(0, 4).map((kw) => (
              <Chip
                key={`kw-${kw}`}
                size="small"
                label={kw}
                sx={{
                  height: 20,
                  fontSize: "0.65rem",
                  bgcolor: "action.hover",
                  color: "text.secondary",
                }}
              />
            ))}
        </Box>
      )}
    </Box>
  );
};
