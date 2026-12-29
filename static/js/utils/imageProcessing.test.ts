import { describe, expect, it } from "bun:test";

import { bytes2imgdata, edgePadding, orientNorthUp } from "./imageProcessing";

const header = (cards: string[]) => {
  const text = [...cards, "END"].map((c) => c.padEnd(80)).join("");
  return new TextEncoder().encode(
    text.padEnd(Math.ceil(text.length / 2880) * 2880),
  );
};

const imageData = (values: number[]) => {
  const bytes = new Uint8Array(Math.ceil((values.length * 4) / 2880) * 2880);
  const view = new DataView(bytes.buffer);
  values.forEach((v, i) => view.setFloat32(i * 4, v, false));
  return bytes;
};

const imageCards = [
  "BITPIX  =                  -32",
  "NAXIS   =                    2",
  "NAXIS1  =                    2",
  "NAXIS2  =                    2",
];

const concat = (...parts: Uint8Array[]) => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.length;
  }
  return out;
};

describe("bytes2imgdata", () => {
  it("reads an image in the primary HDU", () => {
    const fits = concat(
      header(["SIMPLE  =                    T", ...imageCards]),
      imageData([1, 2, 3, 4]),
    );
    const { data, naxis1, naxis2 } = bytes2imgdata(fits);
    expect([naxis1, naxis2]).toEqual([2, 2]);
    expect(Array.from(data)).toEqual([1, 2, 3, 4]);
  });

  it("reads an image extension after an empty primary HDU", () => {
    const fits = concat(
      header([
        "SIMPLE  =                    T",
        "BITPIX  =                    8",
        "NAXIS   =                    0",
      ]),
      header(["XTENSION= 'IMAGE   '", ...imageCards]),
      imageData([1, 2, 3, 4]),
    );
    const { data, naxis1, naxis2 } = bytes2imgdata(fits);
    expect([naxis1, naxis2]).toEqual([2, 2]);
    expect(Array.from(data)).toEqual([1, 2, 3, 4]);
  });

  it("reads a CD matrix written with D exponents", () => {
    const fits = concat(
      header([
        "SIMPLE  =                    T",
        ...imageCards,
        "CD1_1   =     -1.0000000000D-05",
        "CD1_2   =                  0.0",
        "CD2_1   =                  0.0",
        "CD2_2   =      1.0000000000D-05",
      ]),
      imageData([1, 2, 3, 4]),
    );
    expect(bytes2imgdata(fits).cd).toEqual([-1e-5, 0, 0, 1e-5]);
  });

  it("reads the CD matrix from the image header", () => {
    const fits = concat(
      header([
        "SIMPLE  =                    T",
        ...imageCards,
        "CD1_1   = -1.9897029527906E-05 / Coordinate transformation",
        "CD1_2   =  2.1358675546214E-05",
        "CD2_1   =  2.2648631796576E-05",
        "CD2_2   =  1.9108881142275E-05",
      ]),
      imageData([1, 2, 3, 4]),
    );
    expect(bytes2imgdata(fits).cd).toEqual([
      -1.9897029527906e-5, 2.1358675546214e-5, 2.2648631796576e-5,
      1.9108881142275e-5,
    ]);
  });
});

describe("edgePadding", () => {
  // A stamp of `width` x `height` with one bright pixel.
  const stamp = (width: number, height: number, x: number, y: number) => {
    const values = new Array(width * height).fill(0);
    values[y * width + x] = 100;
    return concat(
      header([
        "SIMPLE  =                    T",
        "BITPIX  =                  -32",
        "NAXIS   =                    2",
        `NAXIS1  = ${String(width).padStart(20)}`,
        `NAXIS2  = ${String(height).padStart(20)}`,
      ]),
      imageData(values),
    );
  };

  it("puts the detection of a clipped stamp back at the centre", () => {
    [
      [48, 63, 31, 31],
      [48, 63, 16, 31],
      [63, 46, 31, 14],
      [50, 46, 31, 14],
      [50, 46, 18, 31],
    ].forEach(([width, height, x, y]) => {
      const fits = stamp(width, height, x, y);
      const image = bytes2imgdata(fits, edgePadding(fits, "ZTF"));
      expect([image.naxis1, image.naxis2]).toEqual([63, 63]);
      expect(image.data[31 * 63 + 31]).toBe(100);
      expect(image.data.filter((v: number) => !Number.isNaN(v)).length).toBe(
        width * height,
      );
    });
  });

  it("leaves whole stamps and surveys with no fixed size alone", () => {
    expect(edgePadding(stamp(63, 63, 31, 31), "ZTF")).toBeNull();
    expect(edgePadding(stamp(48, 63, 31, 31), "LSST")).toBeNull();
    expect(edgePadding(stamp(63, 63, 31, 31), "ROMAN")).toBeNull();
    expect(edgePadding(undefined, "ZTF")).toBeNull();
  });
});

// A real Roman CD matrix (skewed, non-square pixels) and a plain 47 deg roll.
const ROMAN_CD = [
  -1.9897029527906e-5, 2.1358675546214e-5, 2.2648631796576e-5,
  1.9108881142275e-5,
];
const rollCD = (deg: number) => {
  const t = (deg * Math.PI) / 180;
  const s = 0.106 / 3600;
  return [-s * Math.cos(t), s * Math.sin(t), s * Math.sin(t), s * Math.cos(t)];
};

describe("orientNorthUp", () => {
  for (const [label, cd] of [
    ["47 deg roll", rollCD(47)],
    ["Roman CD", ROMAN_CD],
    [
      "mirrored Roman CD",
      [-ROMAN_CD[0], ROMAN_CD[1], -ROMAN_CD[2], ROMAN_CD[3]],
    ],
  ] as [string, number[]][]) {
    it(`puts North up and East left for a ${label}`, () => {
      const [a, b, c, d] = cd;
      const det = a * d - b * c;
      const scale = Math.sqrt(Math.abs(det));
      const size = 129;
      const image = new Float32Array(size * size);
      // a star `n` output pixels North and `e` East of the centre
      const place = (n: number, e: number, flux: number) => {
        const xi = e * scale;
        const eta = n * scale;
        const x = Math.round(64 + (d * xi - b * eta) / det);
        const y = Math.round(64 + (-c * xi + a * eta) / det);
        image[y * size + x] = flux;
      };
      place(20, 0, 10);
      place(0, 10, 5);

      const { data, size: side } = orientNorthUp(image, size, cd);
      expect(side).toBe(91);
      const brightest = (img: Float32Array) => {
        let best = 0;
        img.forEach((v, i) => {
          if (v > img[best]) best = i;
        });
        return [best % side, Math.floor(best / side)];
      };
      const [nx, ny] = brightest(data);
      expect(Math.abs(nx - 45)).toBeLessThanOrEqual(1);
      expect(Math.abs(ny - 65)).toBeLessThanOrEqual(1);
      for (let j = ny - 3; j <= ny + 3; j++)
        for (let i = nx - 3; i <= nx + 3; i++) data[j * side + i] = 0;
      const [ex, ey] = brightest(data);
      expect(Math.abs(ex - 35)).toBeLessThanOrEqual(1);
      expect(Math.abs(ey - 45)).toBeLessThanOrEqual(1);
    });
  }
});
