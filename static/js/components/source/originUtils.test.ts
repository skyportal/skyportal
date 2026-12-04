import { classifyOrigin, deriveOriginCredits } from "./originUtils";

describe("classifyOrigin", () => {
  it("recognizes external marshals and TOM instances", () => {
    expect(classifyOrigin("Astro-COLIBRI").category).toBe("marshal");
    expect(classifyOrigin("YSE-PZ").category).toBe("marshal");
    expect(classifyOrigin("TOM Toolkit").category).toBe("marshal");
    expect(classifyOrigin("SAGUARO TOM").category).toBe("marshal");
    expect(classifyOrigin("Hermes").category).toBe("marshal");
    expect(classifyOrigin("TNS").category).toBe("marshal");
  });

  it("recognizes alert brokers, alerts, and surveys", () => {
    expect(classifyOrigin("BOOM").category).toBe("broker");
    expect(classifyOrigin("Lasair").category).toBe("broker");
    expect(classifyOrigin("Fink").category).toBe("broker");
    expect(classifyOrigin("GCN").category).toBe("alert");
    expect(classifyOrigin("ATel #17000").category).toBe("alert");
    expect(classifyOrigin("ZTF").category).toBe("survey");
    expect(classifyOrigin("LSST").category).toBe("survey");
    expect(classifyOrigin("SIMBAD").category).toBe("survey");
  });

  it("falls back to custom for unrecognized origins", () => {
    expect(classifyOrigin("My Observatory Pipeline")).toEqual({
      category: "custom",
      categoryLabel: "Origin",
    });
  });
});

describe("deriveOriginCredits", () => {
  it("deduplicates broker found_by credits while preserving order", () => {
    const credits = deriveOriginCredits(
      [
        {
          broker: "Lasair",
          filter: "bright_sne",
          url: "https://lasair.lsst.ac.uk/objects/123/",
          filter_id: 1,
          broker_id: 2,
        },
        {
          broker: "Lasair",
          filter: "bright_sne",
          url: "https://lasair.lsst.ac.uk/objects/123/",
          filter_id: 1,
          broker_id: 2,
        },
        {
          broker: "BOOM",
          filter: "RCF Deep",
          url: null,
          filter_id: 3,
          broker_id: 4,
        },
      ],
      [],
      [],
    );

    expect(credits).toHaveLength(2);
    expect(credits[0]).toMatchObject({
      provider: "Lasair",
      filter: "bright_sne",
      url: "https://lasair.lsst.ac.uk/objects/123/",
      filterId: 1,
      brokerId: 2,
      kind: "broker",
    });
    expect(credits[1]).toMatchObject({
      provider: "BOOM",
      filter: "RCF Deep",
      url: null,
      filterId: 3,
      brokerId: 4,
      kind: "broker",
    });
  });

  it("includes non-broker candidate filters using their stream name and skips already-credited filters", () => {
    const credits = deriveOriginCredits(
      [
        {
          broker: "BOOM",
          filter: "RCF Deep",
          url: null,
          filter_id: 10,
          broker_id: 1,
        },
      ],
      [
        { filter: { id: 10, name: "RCF Deep", stream_id: 1, broker_id: 1 } },
        {
          filter: {
            id: 11,
            name: "Kowalski Legacy",
            stream_id: 2,
            broker_id: null,
          },
        },
        {
          filter: {
            id: 11,
            name: "Kowalski Legacy",
            stream_id: 2,
            broker_id: null,
          },
        },
      ],
      [
        { id: 1, name: "ZTF Public" },
        { id: 2, name: "ZTF Partnership" },
      ],
    );

    expect(credits).toHaveLength(2);
    expect(credits[0]).toMatchObject({
      provider: "BOOM",
      filter: "RCF Deep",
      kind: "broker",
    });
    expect(credits[1]).toMatchObject({
      provider: "ZTF Partnership",
      filter: "Kowalski Legacy",
      filterId: 11,
      kind: "stream",
    });
  });
});
