import { gcnLabel } from "./ExternalDetails";
import { userLabel } from "../../utils/format";
import type { ActivityItem, ActivityObj } from "../../ducks/users";

const ASTRO_PRONUNCIATIONS: readonly [RegExp, string][] = [
  [/\bSLSN\b/g, "superluminous supernova"],
  [/\bSN\s*Ia\b/gi, "Type 1 A supernova"],
  [/\bSN\s*Ib\b/gi, "Type 1 B supernova"],
  [/\bSN\s*Ic\b/gi, "Type 1 C supernova"],
  [/\bSN\s*IIP\b/gi, "Type 2 P supernova"],
  [/\bSN\s*IIn\b/gi, "Type 2 N supernova"],
  [/\bSN\s*II\b/gi, "Type 2 supernova"],
  [/\bTDE\b/g, "tidal disruption event"],
  [/\bFBOT\b/g, "fast blue optical transient"],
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
  [/\bTNS\b/g, "T N S"],
];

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

const VERBS: Record<string, string> = {
  sources_saved: "saved",
  classifications: "classified",
  comments: "commented on",
  annotations: "annotated",
  spectra: "uploaded a spectrum for",
  followup_requests: "requested follow-up on",
};

const stripMarkdownAndUrls = (text: string): string =>
  text
    .replace(/https?:\/\/\S+/g, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[`*_#>~]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const firstSentences = (text: string, maxChars = 180): string => {
  const clean = stripMarkdownAndUrls(text);
  if (!clean) return "";
  if (clean.length <= maxChars) return clean;
  const slice = clean.slice(0, maxChars);
  const stop = Math.max(slice.lastIndexOf(". "), slice.lastIndexOf("! "));
  return stop > 50 ? slice.slice(0, stop + 1) : `${slice.trim()}...`;
};

export const NEURAL_VOICES = [
  "coral",
  "nova",
  "sage",
  "alloy",
  "onyx",
] as const;

const formatSourceIdForSpeech = (id: string): string => {
  if (/^\d{8,}$/.test(id)) {
    return "this LSST transient";
  }
  const ztf = /^ZTF(\d{2})([a-z]{5,})$/i.exec(id);
  if (ztf) {
    return "this ZTF transient";
  }
  const tns = /^(?:AT|SN)?(\d{4})([a-z]{2,5})$/i.exec(id);
  if (tns) {
    const prefix = id.toUpperCase().startsWith("SN") ? "supernova" : "A T";
    return `${prefix} ${tns[1]} ${tns[2]!.split("").join(" ")}`;
  }
  return id
    .replace(/^ZTF/i, "Z T F ")
    .replace(/^AT(\d{4})/i, "A T $1 ")
    .replace(/^SN(\d{4})/i, "supernova $1 ");
};

export const formatForSpeech = (text: string): string => {
  let out = stripMarkdownAndUrls(text)
    .replace(/\b\d{8,}\b/g, "this LSST source")
    .replace(/\bZTF\d{2}[a-z]{5,}\b/gi, "this ZTF source");
  for (const [pattern, replacement] of ASTRO_PRONUNCIATIONS) {
    out = out.replace(pattern, replacement);
  }
  return out.replace(/\s+/g, " ").trim();
};

export const fetchBriefingAudio = async (
  text: string,
  options: {
    voice?: string | null | undefined;
    speed?: number;
    signal?: AbortSignal;
  } = {},
): Promise<string | null> => {
  try {
    const response = await fetch("/api/newsfeed/briefing/audio", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice: options.voice || undefined,
        speed: options.speed ?? 1.0,
      }),
      signal: options.signal ?? null,
    });
    if (!response.ok) return null;
    const contentType = response.headers.get("content-type") || "";
    if (!contentType.includes("audio")) return null;
    const blob = await response.blob();
    if (!blob.size) return null;
    return URL.createObjectURL(blob);
  } catch {
    return null;
  }
};

export const isSpeechSupported = (): boolean =>
  typeof window !== "undefined" &&
  typeof window.speechSynthesis !== "undefined" &&
  typeof window.SpeechSynthesisUtterance !== "undefined";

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
  if (!isSpeechSupported()) return [];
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
    onEnd?: () => void;
  } = {},
) => {
  if (!isSpeechSupported() || !text.trim()) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(formatForSpeech(text));
  const voice = pickBestVoice(options.voiceName);
  if (voice) {
    utterance.voice = voice;
    utterance.lang = voice.lang;
  }
  utterance.rate = options.rate ?? 1.05;
  if (options.onEnd) {
    utterance.onend = options.onEnd;
    utterance.onerror = options.onEnd;
  }
  window.speechSynthesis.speak(utterance);
};

export const briefingLabel = (
  item: ActivityItem,
  obj: ActivityObj | undefined,
): string => {
  if (item.astronote) {
    return `AstroNote ${item.astronote.astronote_id}`;
  }
  if (item.gcn) {
    const label = gcnLabel(item.gcn);
    return item.kind === "gcn_extractions" && item.gcn.circular_id
      ? `GCN ${item.gcn.circular_id} · ${label}`
      : label;
  }
  if (item.obj_id) {
    return obj?.classification?.name
      ? `${item.obj_id} (${obj.classification.name})`
      : item.obj_id;
  }
  return "Feed item";
};

export const buildItemNarration = (
  item: ActivityItem,
  obj: ActivityObj | undefined,
): string => {
  if (item.astronote) {
    const { astronote_id: anId, title, abstract: abs } = item.astronote;
    const excerpt = abs ? firstSentences(abs, 160) : "";
    return formatForSpeech(
      [`TNS AstroNote ${anId}`, title, excerpt].filter(Boolean).join(". "),
    );
  }

  if (item.gcn) {
    const label = gcnLabel(item.gcn);
    const tags = item.gcn.tags.slice(0, 2).join(", ");
    if (item.kind === "gcn_extractions") {
      const circ = item.gcn.circular_id
        ? `GCN circular ${item.gcn.circular_id}`
        : "GCN circular";
      const lead = item.gcn.subject || item.detail || "";
      const body = item.gcn.body ? firstSentences(item.gcn.body, 140) : "";
      return formatForSpeech(
        [`${circ} for ${label}`, lead, body].filter(Boolean).join(". "),
      );
    }
    const summary = item.gcn.summary
      ? firstSentences(item.gcn.summary, 160)
      : "";
    const latestNote = item.gcn.extractions?.[0]?.detail
      ? `Latest note: ${item.gcn.extractions[0].detail}`
      : "";
    return formatForSpeech(
      [
        `GCN event ${label}`,
        tags ? `tagged ${tags}` : "",
        summary || latestNote,
      ]
        .filter(Boolean)
        .join(". "),
    );
  }

  const parts: string[] = [];
  if (item.obj_id) {
    parts.push(formatSourceIdForSpeech(item.obj_id));
  }
  if (obj?.classification?.name) {
    parts.push(`classified ${obj.classification.name}`);
  }
  if (obj?.redshift != null) {
    parts.push(`at redshift ${obj.redshift.toFixed(3)}`);
  }
  const lead = parts.join(", ");

  const tail: string[] = [];
  const verb = VERBS[item.kind];
  const actor = item.author ? userLabel(item.author) : "";
  if (actor && verb) {
    tail.push(`${actor} ${verb} this source.`);
  }
  if (item.reason) {
    tail.push(`${item.reason}.`);
  }
  if (item.detail && item.kind !== "sources_saved") {
    const snippet = firstSentences(item.detail, 150);
    if (snippet) tail.push(snippet);
  }

  return formatForSpeech([lead ? `${lead}.` : "", ...tail].join(" "));
};
