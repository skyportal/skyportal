import { describe, expect, it } from "bun:test";

import {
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

    const [detection, limit] = xrayTraces([original], "energy_flux");
    expect(detection?.y).toEqual([-2e-14]);
    expect(detection?.error_y).toMatchObject({
      array: [3e-14],
      arrayminus: [1e-14],
    });
    expect(detection?.text).toEqual(["<br>ObsID 28400"]);
    expect(limit?.y).toEqual([1.2e-14]);
    expect(limit?.marker.symbol).toBe("triangle-down-open");
  });

  it("plots different bands and instruments separately and selects a single quantity", () => {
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
      xrayTraces([acis, hrc], "count_rate").map(({ name }) => name),
    ).toEqual(["Chandra ACIS · 0.5–7 keV", "Chandra ACIS · 2–7 keV"]);
    expect(xrayTraces([acis, hrc], "photon_flux")).toHaveLength(2);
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
