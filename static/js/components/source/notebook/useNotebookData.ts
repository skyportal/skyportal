import { useCallback, useEffect, useState } from "react";

import { GET } from "../../../API";
import { useAppDispatch } from "../../../types/hooks";
import {
  analysisSummary,
  encodeSnapshot,
  type SourceNotebookData,
} from "./sourceNotebook";

const FETCH_NOTEBOOK_DATA = "skyportal/FETCH_SOURCE_NOTEBOOK_DATA";

export interface PreparedNotebook {
  data: SourceNotebookData;
  snapshot: string;
  savedAt: string;
}

/** A source's data as the signed-in user sees it, packed for its notebook. */
export const useNotebookData = (objId: string, enabled = true) => {
  const dispatch = useAppDispatch();
  const [prepared, setPrepared] = useState<PreparedNotebook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [request, setRequest] = useState(0);

  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    setPrepared(null);
    setError(null);

    const get = async (path: string, params?: Record<string, unknown>) => {
      const result: any = await dispatch(
        GET(`/api/${path}`, FETCH_NOTEBOOK_DATA, params),
      );
      if (result.status !== "success") {
        throw new Error(result.message ?? `Could not load ${path}`);
      }
      return result.data;
    };

    (async () => {
      try {
        const source = `sources/${objId}`;
        const [src, photometry, spectra, annotations, analyses] =
          await Promise.all([
            get(source),
            get(`${source}/photometry`, { format: "both" }),
            get(`${source}/spectra`),
            get(`${source}/annotations`),
            get("obj/analysis", { objID: objId }),
          ]);
        const data = {
          source: src,
          photometry,
          spectra: spectra.spectra,
          annotations,
          analyses: analyses.map(analysisSummary),
        };
        const snapshot = await encodeSnapshot(data);
        const savedAt = `${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC`;
        if (!cancelled) setPrepared({ data, snapshot, savedAt });
      } catch (e: any) {
        if (!cancelled) setError(e.message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [enabled, objId, dispatch, request]);

  const reload = useCallback(() => setRequest((n) => n + 1), []);
  return { prepared, error, reload };
};

const count = (n: number, noun: string, plural = `${noun}s`) =>
  `${n} ${n === 1 ? noun : plural}`;

export const dataSummary = ({ data }: PreparedNotebook) =>
  `${[
    count(data.photometry.length, "photometry point"),
    count(data.spectra.length, "spectrum", "spectra"),
    count(data.annotations.length, "annotation"),
  ].join(", ")  } and ${count(data.analyses?.length ?? 0, "analysis run")}`;
