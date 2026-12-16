import { describe, expect, it } from "bun:test";

import {
  isXrayInstrument,
  parseXrayCsv,
  readXrayDataset,
  xrayTraces,
  type XrayDataset,
} from "./xrayPhotometry";

const header =
  "mjd,energy_min,energy_max,value,error_minus,error_plus,upper_limit,obsid\n";

describe("X-ray photometry", () => {
  it("keeps signed values, asymmetric errors, upper limits, and ObsIDs", () => {
    const epochs = parseXrayCsv(
      `${
        header
      }60620.25,0.5,7,-2e-14,1e-14,3e-14,,28400\n60631.72,0.5,7,,,,1.2e-14,28401\n`,
    );
    const original: XrayDataset = {
      version: 1,
      instrument: "Chandra ACIS",
      quantity: "energy_flux",
      epochs,
    };
    const loaded = readXrayDataset(
      "X-ray photometry/test",
      JSON.parse(JSON.stringify(original)),
    );
    expect(loaded).toEqual(original);
    expect(readXrayDataset("unrelated", original)).toBeNull();
    expect(
      readXrayDataset("X-ray photometry/test", {
        ...original,
        quantity: "constructor",
      }),
    ).toBeNull();

    const [detection, limit] = xrayTraces([original], "energy_flux").traces;
    expect(detection?.y).toEqual([-2e-14]);
    expect(detection?.error_y).toMatchObject({
      array: [3e-14],
      arrayminus: [1e-14],
    });
    expect(detection?.text).toEqual(["<br>Chandra ACIS<br>ObsID 28400"]);
    expect(limit?.y).toEqual([1.2e-14]);
    expect(limit?.marker.symbol).toBe("triangle-down-open");
  });

  it("plots each band separately and selects a single quantity", () => {
    const epochs = parseXrayCsv(
      "mjd,energy_min,energy_max,value\n60620,0.5,7,2\n60621,2,7,3",
    );
    const acis: XrayDataset = {
      version: 1,
      instrument: "Chandra ACIS",
      quantity: "count_rate",
      epochs,
    };
    const hrc: XrayDataset = {
      ...acis,
      instrument: "Chandra HRC",
      quantity: "photon_flux",
    };
    expect(
      xrayTraces([acis, hrc], "count_rate").traces.map(({ name }) => name),
    ).toEqual(["0.5–7 keV", "2–7 keV"]);
    expect(xrayTraces([acis, hrc], "photon_flux").traces).toHaveLength(2);
  });

  it("names traces by band, merges facilities, and orders bands by energy", () => {
    const chandra: XrayDataset = {
      version: 1,
      instrument: "Chandra ACIS",
      quantity: "energy_flux",
      epochs: parseXrayCsv(
        "mjd,energy_min,energy_max,value\n60620,0.3,30,4\n60621,0.3,10,2",
      ),
    };
    const joint: XrayDataset = {
      ...chandra,
      instrument: "Chandra+NuSTAR",
      epochs: parseXrayCsv("mjd,energy_min,energy_max,value\n60640,0.3,30,1"),
    };
    expect(isXrayInstrument("Chandra+NuSTAR")).toBe(true);
    expect(isXrayInstrument("<b>Chandra</b>")).toBe(false);
    expect(readXrayDataset("X-ray photometry/joint", joint)?.instrument).toBe(
      "Chandra+NuSTAR",
    );

    const { traces } = xrayTraces([chandra, joint], "energy_flux");
    expect(traces.map(({ name }) => name)).toEqual([
      "0.3–10 keV",
      "0.3–30 keV",
    ]);
    expect(traces[1]?.x).toEqual([60620, 60640]);
    expect(traces[1]?.text).toEqual(["<br>Chandra ACIS", "<br>Chandra+NuSTAR"]);
  });

  it("plots seconds since T0 and leaves out points a log axis cannot show", () => {
    const dataset: XrayDataset = {
      version: 1,
      instrument: "Swift XRT",
      quantity: "energy_flux",
      epochs: parseXrayCsv(
        `${header}59999.5,0.3,10,3,,,,\n60001,0.3,10,-1,,,,\n60002,0.3,10,5,1,1,,\n60010,0.3,10,,,,2,`,
      ),
    };
    const { traces, hidden } = xrayTraces([dataset], "energy_flux", {
      t0: 60000,
      logFlux: true,
    });
    expect(hidden).toBe(2);
    const [detection, limit] = traces;
    expect(detection?.x).toEqual([2 * 86400]);
    expect(detection?.customdata).toEqual([2]);
    expect(detection?.text).toEqual(["<br>MJD 60002.00000<br>Swift XRT"]);
    expect(detection?.hovertemplate).toStartWith("T - T0 %{x:.4g} s");
    expect(limit?.x).toEqual([10 * 86400]);
    expect(limit?.y).toEqual([2]);

    const linear = xrayTraces([dataset], "energy_flux");
    expect(linear.hidden).toBe(0);
    expect(linear.traces[0]?.x).toEqual([59999.5, 60001, 60002]);
  });

  it("rejects ambiguous rows and invalid bounds or uncertainties", () => {
    expect(() => parseXrayCsv(`${header}60620,0.5,7,2,,,3,`)).toThrow("either");
    expect(() => parseXrayCsv(`${header}60620,7,0.5,2,,,,`)).toThrow(
      "Energy bounds",
    );
    expect(() => parseXrayCsv(`${header}60620,0.5,7,2,1,,,`)).toThrow("both");
    expect(() => parseXrayCsv(`${header}60620,0.5,7,Infinity,,,,`)).toThrow(
      "finite number",
    );
  });
});
