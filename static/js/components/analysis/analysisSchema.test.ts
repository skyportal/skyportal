import { describe, it, expect } from "bun:test";

import { formParameters } from "./analysisSchema";

const roman = {
  name: "ROMAN_SLITLESS_OSG",
  optional_analysis_parameters: {
    wrapper: ["roman_slitless"],
    elements: ["PRISM,GRISM", "PRISM", "GRISM"],
    bin_nm: { type: "number", title: "Bin width (nm)", default: 25 },
    obs_ids: { type: "string", title: "Only these exposures" },
    trigger_time: { type: "number" },
  },
};

const snid = {
  name: "SNID_OSG",
  optional_analysis_parameters: {
    wrapper: ["snid"],
    free_redshift: ["False", "True"],
    n_results: { type: "number", default: 5 },
  },
};

describe("formParameters", () => {
  it("fills what the form would send untouched, fixed wrapper included", () => {
    expect(formParameters(roman)).toEqual({
      wrapper: "roman_slitless",
      elements: "PRISM,GRISM",
      bin_nm: 25,
    });
  });

  it("puts chosen values over the defaults", () => {
    expect(
      formParameters(roman, { elements: "PRISM", obs_ids: "r1", bin_nm: 10 }),
    ).toEqual({
      wrapper: "roman_slitless",
      elements: "PRISM",
      bin_nm: 10,
      obs_ids: "r1",
    });
  });

  it("turns a True/False option into the boolean the form sends", () => {
    expect(formParameters(snid, { free_redshift: "True" })).toEqual({
      wrapper: "snid",
      free_redshift: true,
      n_results: 5,
    });
    expect(formParameters(snid, { free_redshift: false }).free_redshift).toBe(
      false,
    );
  });

  it("matches a listed option given as another type", () => {
    const alma = { optional_analysis_parameters: { aperture: ["1.0", "2.0"] } };
    expect(formParameters(alma, { aperture: 2.0 }).aperture).toBe("2.0");
  });
});
