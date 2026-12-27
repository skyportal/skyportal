import { useEffect, useState } from "react";

import { bytes2image, edgePadding } from "../../utils/imageProcessing";

export interface AlertCutouts {
  new?: string | null;
  ref?: string | null;
  sub?: string | null;
}

const useAlertCutouts = (
  brokerId: number,
  candid: string | number,
  survey: string,
) => {
  const [cutouts, setCutouts] = useState<AlertCutouts | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    // Reset to the loading state on every candid change so switching alerts in
    // the dropdown re-fetches cleanly (otherwise a stale/empty payload can stick
    // and the cutouts never reappear).
    setCutouts(null);
    setError(null);
    if (candid == null || candid === "") {
      setCutouts({});
      return;
    }
    const qs = survey ? `?survey=${encodeURIComponent(survey)}` : "";
    fetch(`/api/brokers/${brokerId}/alerts/${candid}/cutouts${qs}`, {
      credentials: "include",
    })
      .then((r) => r.json())
      .then((json) => {
        if (!alive) return;
        if (json.status !== "success" || !json.data) {
          setError(json.message || "No cutouts for this alert.");
          return;
        }
        const d = json.data;
        // Most brokers return gzipped FITS (decoded here); some (e.g. Fink)
        // return a ready-to-display image as a data: URL, used as-is.
        const isImage = (c: unknown): c is string =>
          typeof c === "string" && c.startsWith("data:");
        const padding = isImage(d.cutoutDifference)
          ? null
          : edgePadding(d.cutoutDifference, survey);
        const toImg = (c: unknown, kind: string) =>
          isImage(c)
            ? c
            : (bytes2image(c, survey, kind, "bone", true, padding) ?? null);
        const images = {
          new: toImg(d.cutoutScience, "science"),
          ref: toImg(d.cutoutTemplate, "template"),
          sub: toImg(d.cutoutDifference, "difference"),
        };
        if (Object.values(images).some(Boolean)) setCutouts(images);
        else setError("No cutouts for this alert.");
      })
      .catch(() => alive && setError("Could not reach the server."));
    return () => {
      alive = false;
    };
  }, [brokerId, candid, survey]);

  return { cutouts, error };
};

export default useAlertCutouts;
