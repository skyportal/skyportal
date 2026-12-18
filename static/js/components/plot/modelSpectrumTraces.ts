// Best-fit model/template spectrum from a spectral-classification analysis
// (e.g. SNID-SAGE, NGSF): [[wavelength, flux], ...].
export type ModelSpectrumPoints = number[][];

// "09/12/26 14:32" from an ISO timestamp; the time is what separates two
// spectra taken with the same instrument on the same night.
export const formatObservedAt = (value?: string | null): string => {
  if (!value) return "";
  const [date = "", rest = ""] = String(value).split(/[T ]/);
  // Anything that is not an ISO date comes back untouched rather than being
  // sliced into nonsense.
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return String(value);
  const [year, month, day] = date.split("-") as [string, string, string];
  const time = rest.slice(0, 5);
  const stamp = `${month}/${day}/${year.slice(-2)}`;
  return time ? `${stamp} ${time}` : stamp;
};

const minuteOf = (value?: string | null) =>
  value ? String(value).replace(" ", "T").slice(0, 16) : undefined;

// Matches a fit to the plotted spectrum it was made against; services report
// the spectrum by instrument and observation time, not by id.
export const spectrumKey = (
  instrument?: string | null,
  observedAt?: string | null,
): string | undefined => {
  const minute = minuteOf(observedAt);
  return minute ? `${instrument || ""}|${minute}` : undefined;
};

// Not every service reports the instrument, so the observation time alone
// finds the spectrum when it is missing.
export const findSourceSpectrum = (source: any, spectra: any[]) => {
  const minute = minuteOf(source.observed_at);
  if (!minute) return undefined;
  return spectra.find(
    (s) =>
      minuteOf(s.observed_at) === minute &&
      (!source.instrument_name || s.instrument_name === source.instrument_name),
  );
};

/** Name a fit by the spectrum it was made against, not just by its service.
 *
 * Several runs of one service on one object all carry that service's name, so
 * the spectrum is what tells them apart; a service that does not report which
 * spectrum it used falls back to when the fit ran.
 */
export const describeFit = (
  analysis: any,
  spectra: any[] = [],
): ModelSpectrumFit => {
  const service =
    analysis.analysis_parameters?.source ||
    analysis.model_name ||
    analysis.analysis_service_name ||
    `analysis ${analysis.id}`;
  const reported = analysis.model_spectrum_source || {};
  const source = findSourceSpectrum(reported, spectra) || reported;
  const spectrum = source.observed_at
    ? `${source.instrument_name || "spectrum"} ${formatObservedAt(source.observed_at)}`
    : formatObservedAt(analysis.created_at);
  return {
    id: analysis.id,
    label: spectrum ? `${service} \u00b7 ${spectrum}` : service,
    service,
    spectrum,
    sortKey: `${source.observed_at || analysis.created_at || ""}|${service}`,
    sourceKey: spectrumKey(source.instrument_name, source.observed_at),
    summary: analysis.model_spectrum_summary,
    model_spectrum: analysis.model_spectrum,
  };
};

export interface ModelSpectrumFit {
  id?: number | string;
  label?: string;
  service?: string; // the analysis service that produced the fit
  spectrum?: string; // the spectrum it was fitted against, or its run time
  sortKey?: string;
  sourceKey?: string | undefined; // spectrumKey of the fitted spectrum, when reported
  summary?: string; // classification headline (type/subtype/z/quality) for the hover
  dash?: string; // Plotly line dash, to distinguish overlaid models
  width?: number;
  model_spectrum: ModelSpectrumPoints;
}

// |median flux|, used to put a model on the plot's per-spectrum normalized scale.
export const medianAbs = (ys: number[]): number => {
  const finite = ys.filter((y) => Number.isFinite(y));
  if (!finite.length) return 1;
  const sorted = [...finite].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const m =
    sorted.length % 2 ? sorted[mid]! : (sorted[mid - 1]! + sorted[mid]!) / 2;
  return Math.abs(m) || 1;
};

// Y-axis title of the spectrum plot: raw fluxes carry their units when all the
// plotted spectra share them.
export const fluxAxisTitle = (
  spectra: any[],
  raw: boolean,
  symlog = false,
): string => {
  const units = raw ? new Set(spectra.map((s) => s.units || "")) : null;
  const only = units && units.size === 1 ? [...units][0] : "";
  if (only && symlog) return `Flux (${only}, symlog)`;
  if (only) return `Flux (${only})`;
  return symlog ? "Flux (symlog)" : "Flux";
};

// Build a Plotly line trace per model fit to overlay a best-fit template spectrum
// on the (median-normalized) spectrum plot. The model is normalized the same way
// (by |median flux|) so it lines up with the data; a color per entry keeps
// multiple overlays distinguishable.
export function buildModelSpectrumTraces(
  fits: ModelSpectrumFit[],
  colorOf: (i: number) => string,
  // Raw-flux mode: the flux that the model's normalized median is scaled back
  // to, so it sits on the spectrum it was fitted against.
  scaleOf?: (fit: ModelSpectrumFit) => number,
  // Symlog mode: maps flux into display coordinates while hover keeps true flux.
  yTransform?: (y: number) => number,
): any[] {
  if (!Array.isArray(fits)) return [];
  const traces: any[] = [];
  fits.forEach((fit, fi) => {
    const pts = fit?.model_spectrum;
    if (!Array.isArray(pts) || pts.length === 0) return;
    const xs = pts.map((p) => p[0]);
    const ysRaw = pts.map((p) => p[1]!);
    const norm = medianAbs(ysRaw);
    const scale = scaleOf ? scaleOf(fit) : 1;
    const ys = ysRaw.map((y) =>
      Number.isFinite(y) ? (y / norm) * scale : null,
    );
    const plottedY = yTransform
      ? ys.map((y) => (y === null ? null : yTransform(y)))
      : ys;
    const title = fit.label ? `Fit: ${fit.label}` : "Model spectrum";
    // Classification headline is constant across the trace, so bake it into the hover.
    const summaryLine = fit.summary ? `${fit.summary}<br>` : "";
    const fluxFormat = scaleOf ? ".4g" : ".3f";
    traces.push({
      mode: "lines",
      type: "scatter",
      dataType: "ModelSpectrum",
      modelId: fit.id ?? fi,
      x: xs,
      y: plottedY,
      ...(yTransform ? { customdata: ys } : {}),
      name: title,
      legendgroup: `modelspectrum-${fit.id ?? fi}`,
      // The fit picker below the plot is the legend; a long fit name here
      // would widen the legend and squeeze the plot.
      showlegend: false,
      line: {
        width: fit.width || 1.5,
        color: colorOf(fi),
        dash: fit.dash || "solid",
      },
      hoverlabel: { align: "left" },
      hovertemplate: `<b>${title}</b><br>${summaryLine}%{x:.1f} &#8491;<br>model flux %{${yTransform ? "customdata" : "y"}:${fluxFormat}}<extra></extra>`,
      visible: true,
    });
  });
  return traces;
}
