import Papa from "papaparse";

export const XRAY_ORIGIN = "X-ray photometry/";
// Offered in the upload form; any label that passes isXrayInstrument is accepted.
export const XRAY_INSTRUMENT_SUGGESTIONS = [
  "Chandra ACIS",
  "Chandra HRC",
  "NuSTAR",
  "Swift XRT",
  "XMM-Newton EPIC",
];
const instrumentPattern = /^[a-zA-Z0-9][a-zA-Z0-9 .()+/-]{0,79}$/;
export const isXrayInstrument = (label: string) =>
  instrumentPattern.test(label);
export const XRAY_QUANTITIES = {
  energy_flux: { label: "Energy flux", unit: "erg cm⁻² s⁻¹" },
  unabsorbed_energy_flux: {
    label: "Unabsorbed energy flux",
    unit: "erg cm⁻² s⁻¹",
  },
  photon_flux: { label: "Photon flux", unit: "photons cm⁻² s⁻¹" },
  count_rate: { label: "Count rate", unit: "counts s⁻¹" },
} as const;

export type XrayQuantity = keyof typeof XRAY_QUANTITIES;
type Epoch = {
  mjd: number;
  energy_min: number;
  energy_max: number;
  value: number | null;
  error_minus: number | null;
  error_plus: number | null;
  upper_limit: number | null;
  obsid: number | null;
};
export type XrayDataset = {
  version: 1;
  instrument: string;
  quantity: XrayQuantity;
  reference?: string;
  epochs: Epoch[];
};

const requiredFields = ["mjd", "energy_min", "energy_max"];
export const XRAY_CSV_FIELDS = [
  ...requiredFields,
  "value",
  "error_minus",
  "error_plus",
  "upper_limit",
  "obsid",
];

function parseEpoch(row: Record<string, unknown>): Epoch {
  const number = (field: string) => {
    const raw = row[field];
    if (raw == null || raw === "") return null;
    const value =
      typeof raw === "string" && raw.trim() !== "" ? Number(raw) : raw;
    if (typeof value !== "number" || !Number.isFinite(value)) {
      throw new Error(`${field} must be a finite number.`);
    }
    return value;
  };
  const mjd = number("mjd");
  const energy_min = number("energy_min");
  const energy_max = number("energy_max");
  const value = number("value");
  const error_minus = number("error_minus");
  const error_plus = number("error_plus");
  const upper_limit = number("upper_limit");
  const obsid = number("obsid");

  if (mjd === null) throw new Error("mjd is required.");
  if (
    energy_min === null ||
    energy_max === null ||
    energy_min <= 0 ||
    energy_max <= energy_min
  ) {
    throw new Error(
      "Energy bounds in keV must satisfy 0 < energy_min < energy_max.",
    );
  }
  if ((value === null) === (upper_limit === null)) {
    throw new Error("Enter either a value or an upper_limit.");
  }
  if (
    (error_minus === null) !== (error_plus === null) ||
    (error_minus !== null && (error_minus < 0 || value === null)) ||
    (error_plus !== null && error_plus < 0)
  ) {
    throw new Error(
      "Supply both nonnegative errors for a measurement, or leave both blank.",
    );
  }
  if (upper_limit !== null && upper_limit <= 0) {
    throw new Error("upper_limit must be positive.");
  }
  if (obsid !== null && (!Number.isSafeInteger(obsid) || obsid <= 0)) {
    throw new Error("obsid must be a positive integer.");
  }

  return {
    mjd,
    energy_min,
    energy_max,
    value,
    error_minus,
    error_plus,
    upper_limit,
    obsid,
  };
}

export function parseXrayCsv(csv: string) {
  const { data, errors, meta } = Papa.parse(csv, {
    header: true,
    skipEmptyLines: "greedy",
    transformHeader: (field: string) => field.trim().toLowerCase(),
    transform: (field: string) => field.trim(),
  });
  const parseError = errors[0];
  if (parseError) throw new Error(parseError.message);
  const fields = meta.fields ?? [];
  if (meta.renamedHeaders && Object.keys(meta.renamedHeaders).length > 0) {
    throw new Error("Column names must be unique.");
  }
  if (
    !requiredFields.every((field) => fields.includes(field)) ||
    !(fields.includes("value") || fields.includes("upper_limit"))
  ) {
    throw new Error(
      "Include mjd, energy_min, energy_max, and a value or upper_limit column.",
    );
  }
  if (!data.length) throw new Error("The CSV contains no measurements.");
  return (data as Record<string, string>[]).map((row, index) => {
    try {
      return parseEpoch(row);
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Invalid data.";
      throw new Error(`Measurement ${index + 1}. ${reason}`);
    }
  });
}

export function readXrayDataset(
  origin: unknown,
  data: unknown,
): XrayDataset | null {
  if (
    typeof origin !== "string" ||
    !origin.startsWith(XRAY_ORIGIN) ||
    data === null ||
    typeof data !== "object"
  )
    return null;

  const { version, instrument, quantity, reference, epochs } =
    data as Partial<XrayDataset>;
  if (
    version !== 1 ||
    typeof instrument !== "string" ||
    !isXrayInstrument(instrument) ||
    !quantity ||
    !Object.prototype.hasOwnProperty.call(XRAY_QUANTITIES, quantity) ||
    !Array.isArray(epochs) ||
    !epochs.length
  )
    return null;
  try {
    return {
      version,
      instrument,
      quantity,
      ...(typeof reference === "string" &&
      /^https:\/\/doi\.org\/10\.\d+\/[\w.\/-]+$/.test(reference)
        ? { reference }
        : {}),
      epochs: epochs.map(parseEpoch),
    };
  } catch {
    return null;
  }
}

const colors = [
  "#357bd1",
  "#da7b20",
  "#269362",
  "#b35db5",
  "#ba5050",
  "#2e8d91",
];

type PlotOptions = {
  // When set, x is seconds since this MJD, for a log time axis.
  t0?: number | null;
  logFlux?: boolean;
};

type Point = Epoch & { x: number; y: number; instrument: string };

// One series per energy band, whatever facility measured it; points a log axis
// cannot show are left out and counted in `hidden`.
export function xrayTraces(
  datasets: XrayDataset[],
  quantity: XrayQuantity,
  { t0 = null, logFlux = false }: PlotOptions = {},
) {
  const bands = new Map<
    string,
    { energy: [number, number]; points: Point[] }
  >();
  let hidden = 0;
  for (const dataset of datasets) {
    if (dataset.quantity !== quantity) continue;
    for (const epoch of dataset.epochs) {
      const x = t0 === null ? epoch.mjd : (epoch.mjd - t0) * 86400;
      // parseEpoch guarantees exactly one of value and upper_limit.
      const y = (epoch.value ?? epoch.upper_limit) as number;
      if ((t0 !== null && x <= 0) || (logFlux && y <= 0)) {
        hidden += 1;
        continue;
      }
      const name = `${epoch.energy_min}–${epoch.energy_max} keV`;
      const band = bands.get(name) ?? {
        energy: [epoch.energy_min, epoch.energy_max],
        points: [],
      };
      band.points.push({ ...epoch, x, y, instrument: dataset.instrument });
      bands.set(name, band);
    }
  }

  const { label, unit } = XRAY_QUANTITIES[quantity];
  const xHover =
    t0 === null ? "MJD %{x:.5f}" : "T - T0 %{x:.4g} s (%{customdata:.3g} d)";
  const traces = Array.from(bands)
    .sort(
      ([, a], [, b]) => a.energy[0] - b.energy[0] || a.energy[1] - b.energy[1],
    )
    .flatMap(([name, { points }], index) => {
      const color = colors[index % colors.length];
      return [false, true]
        .map((limit) => ({
          limit,
          points: points.filter(({ value }) => (value === null) === limit),
        }))
        .filter(({ points: group }) => group.length)
        .map(({ limit, points: group }) => ({
          name: limit ? `${name} (upper limits)` : name,
          type: "scatter",
          mode: "markers",
          x: group.map(({ x }) => x),
          y: group.map(({ y }) => y),
          customdata: group.map(({ x }) => x / 86400),
          marker: {
            color,
            size: 8,
            symbol: limit ? "triangle-down-open" : "circle",
          },
          error_y: limit
            ? undefined
            : {
                type: "data",
                symmetric: false,
                array: group.map(({ error_plus }) => error_plus ?? undefined),
                arrayminus: group.map(
                  ({ error_minus }) => error_minus ?? undefined,
                ),
                visible: true,
              },
          text: group.map(
            ({ mjd, instrument, obsid }) =>
              `${t0 === null ? "" : `<br>MJD ${mjd.toFixed(5)}`}<br>${instrument}${
                obsid === null ? "" : `<br>ObsID ${obsid}`
              }`,
          ),
          hovertemplate: `${xHover}<br>${limit ? "Upper limit" : label} %{y:.4g} ${unit}%{text}<extra>%{fullData.name}</extra>`,
        }));
    });
  return { traces, hidden };
}
