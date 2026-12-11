import Papa from "papaparse";

export const XRAY_ORIGIN = "X-ray photometry/";
const instruments = ["Chandra ACIS", "Chandra HRC"] as const;
export const XRAY_INSTRUMENTS = instruments;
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
export type XrayInstrument = (typeof instruments)[number];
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
    !/^[a-zA-Z0-9][a-zA-Z0-9 .()+/-]{0,79}$/.test(instrument) ||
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

export function xrayTraces(datasets: XrayDataset[], quantity: XrayQuantity) {
  const series = new Map<string, { detections: Epoch[]; limits: Epoch[] }>();
  for (const dataset of datasets) {
    if (dataset.quantity !== quantity) continue;
    for (const epoch of dataset.epochs) {
      const name = `${dataset.instrument} · ${epoch.energy_min}–${epoch.energy_max} keV`;
      const band = series.get(name) ?? { detections: [], limits: [] };
      (epoch.value === null ? band.limits : band.detections).push(epoch);
      series.set(name, band);
    }
  }

  return Array.from(series).flatMap(([name, { detections, limits }], index) => {
    const colors = [
      "#357bd1",
      "#da7b20",
      "#269362",
      "#b35db5",
      "#ba5050",
      "#2e8d91",
    ];
    const color = colors[index % colors.length];
    return [
      { epochs: detections, limit: false },
      { epochs: limits, limit: true },
    ]
      .filter(({ epochs }) => epochs.length)
      .map(({ epochs, limit }) => ({
        name: limit ? `${name} (upper limits)` : name,
        type: "scatter",
        mode: "markers",
        x: epochs.map(({ mjd }) => mjd),
        y: epochs.map(({ value, upper_limit }) => value ?? upper_limit),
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
              array: epochs.map(({ error_plus }) => error_plus ?? undefined),
              arrayminus: epochs.map(
                ({ error_minus }) => error_minus ?? undefined,
              ),
              visible: true,
            },
        text: epochs.map(({ obsid }) =>
          obsid === null ? "" : `<br>ObsID ${obsid}`,
        ),
        hovertemplate: `MJD %{x:.5f}<br>${limit ? "Upper limit" : XRAY_QUANTITIES[quantity].label} %{y:.4g} ${XRAY_QUANTITIES[quantity].unit}%{text}<extra>%{fullData.name}</extra>`,
      }));
  });
}
