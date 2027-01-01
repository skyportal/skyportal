import { describe, it, expect } from "bun:test";

import { buildSchema, formParameters } from "./analysisSchema";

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

describe("buildSchema", () => {
  it("accepts boolean required: true and preserves 0 and false defaults", () => {
    const service = {
      optional_analysis_parameters: {
        offset: { type: "number", default: 0, required: true },
        verbose: { type: "boolean", default: false, required: true },
        optional_flag: { type: "boolean", default: false, required: false },
      },
    };
    const { schema } = buildSchema(service, undefined);
    expect(schema.properties.offset.default).toBe(0);
    expect(schema.properties.verbose.default).toBe(false);
    expect(schema.required).toContain("offset");
    expect(schema.required).toContain("verbose");
    expect(schema.required).not.toContain("optional_flag");
  });

  it("prefills redshift and t0 from sourceDefaults only when no explicit default exists", () => {
    const service = {
      optional_analysis_parameters: {
        redshift: { type: "number" },
        t0: { type: "number" },
      },
    };
    const { schema } = buildSchema(service, undefined, {
      redshift: 0.042,
      t0: 60123.5,
    });
    expect(schema.properties.redshift.default).toBe(0.042);
    expect(schema.properties.t0.default).toBe(60123.5);

    const withExplicit = {
      optional_analysis_parameters: {
        redshift: { type: "number", default: 0 },
        t0: { type: "string" },
      },
    };
    const { schema: explicitSchema } = buildSchema(withExplicit, undefined, {
      redshift: 0.042,
      t0: 60123.5,
    });
    expect(explicitSchema.properties.redshift.default).toBe(0);
    expect(explicitSchema.properties.t0.default).toBe("60123.5");
  });
});
