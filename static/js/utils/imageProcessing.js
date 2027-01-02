import * as pako from "pako";

const NAXIS1_BYTES = new TextEncoder().encode("NAXIS1  =");
const NAXIS2_BYTES = new TextEncoder().encode("NAXIS2  =");
const NAXIS1_BYTES_LEN = NAXIS1_BYTES.length;
const NAXIS2_BYTES_LEN = NAXIS2_BYTES.length;
const FITS_BLOCK_LEN = 2880;
const FITS_CARD_LEN = 80;
const END_CARD_BYTES = new TextEncoder().encode("END     ");
const SPACE_BYTES = new TextEncoder().encode(" ");
const SPACE_BYTE = SPACE_BYTES[0];
const BRIGHT_STAR_RATIO = 5;

// Side, in pixels, of a survey's full stamp. One taken near a chip edge comes
// clipped, which leaves the detection off-centre. Matches STAMP_SIZE on the
// server.
const STAMP_SIZE = { ztf: 63 };

function bone(n) {
  const points = [
    { index: 0, rgb: [0, 0, 0] },
    { index: 0.376, rgb: [84, 84, 116] },
    { index: 0.753, rgb: [169, 200, 200] },
    { index: 1, rgb: [255, 255, 255] },
  ];

  const lookup = [];
  for (let i = 0; i < n; i++) {
    const x = i / (n - 1);
    let j = 0;
    while (points[j + 1].index < x) {
      j++;
    }
    const x0 = points[j].index;
    const x1 = points[j + 1].index;
    const y0 = points[j].rgb;
    const y1 = points[j + 1].rgb;
    const t = (x - x0) / (x1 - x0);
    const y = [
      Math.round(y0[0] + t * (y1[0] - y0[0])),
      Math.round(y0[1] + t * (y1[1] - y0[1])),
      Math.round(y0[2] + t * (y1[2] - y0[2])),
      255,
    ];
    lookup.push(y);
  }
  return lookup;
}

const bone_cm = bone(256);

function isEqualArray(a, b) {
  if (a.length != b.length) {
    return false;
  }
  for (let i = 0; i < a.length; i++) {
    if (a[i] != b[i]) {
      return false;
    }
  }
  return true;
}

function bytesToFloats(data) {
  const floats = new Float32Array(data.length / 4);
  for (let i = 0; i < data.length; i += 4) {
    floats[i / 4] = new DataView(
      data.buffer,
      data.byteOffset + i,
      4,
    ).getFloat32(0, false);
  }
  return floats;
}

function headerHasCard(header, keyBytes) {
  for (let i = 0; i + FITS_CARD_LEN <= header.length; i += FITS_CARD_LEN) {
    if (isEqualArray(header.subarray(i, i + keyBytes.length), keyBytes)) {
      return true;
    }
  }
  return false;
}

function readCardNumber(header, key) {
  const keyBytes = new TextEncoder().encode(`${key.padEnd(8)}=`);
  for (let i = 0; i + FITS_CARD_LEN <= header.length; i += FITS_CARD_LEN) {
    if (isEqualArray(header.subarray(i, i + keyBytes.length), keyBytes)) {
      const card = new TextDecoder().decode(
        header.subarray(i + keyBytes.length, i + FITS_CARD_LEN),
      );
      // FITS allows a D exponent for doubles, which parseFloat stops at
      const value = parseFloat(card.split("/")[0].replace(/d/i, "E"));
      return Number.isFinite(value) ? value : null;
    }
  }
  return null;
}

function readCDMatrix(header) {
  const cd = ["CD1_1", "CD1_2", "CD2_1", "CD2_2"].map((k) =>
    readCardNumber(header, k),
  );
  if (cd.some((v) => v === null)) return null;
  return cd[0] * cd[3] - cd[1] * cd[2] !== 0 ? cd : null;
}

// Resample a square image (rows in FITS order, y up) through its CD matrix so
// North is up, East left and pixels square on the sky, cropped to the largest
// centred square with data at any roll. Matches north_up on the server.
export function orientNorthUp(data, size, cd) {
  const [a, b, c, d] = cd;
  const det = a * d - b * c;
  const scale = Math.sqrt(Math.abs(det));
  // inverse CD, scaled so one output pixel is one `scale` step on the sky
  const [m00, m01, m10, m11] = [d, -b, -c, a].map((v) => (v / det) * scale);
  const side = Math.floor(size / Math.SQRT2);
  const center = (size - 1) / 2;
  const offset = (side - 1) / 2;
  const out = new Float32Array(side * side);
  for (let v = 0; v < side; v++) {
    for (let u = 0; u < side; u++) {
      // output +u is West, +v is North
      const west = u - offset;
      const north = v - offset;
      const x = center - m00 * west + m01 * north;
      const y = center - m10 * west + m11 * north;
      const x0 = Math.floor(x);
      const y0 = Math.floor(y);
      if (x0 < 0 || y0 < 0 || x0 + 1 >= size || y0 + 1 >= size) {
        out[v * side + u] = NaN;
        continue;
      }
      const dx = x - x0;
      const dy = y - y0;
      const at = (i, j) => data[j * size + i];
      out[v * side + u] =
        (1 - dx) * (1 - dy) * at(x0, y0) +
        dx * (1 - dy) * at(x0 + 1, y0) +
        (1 - dx) * dy * at(x0, y0 + 1) +
        dx * dy * at(x0 + 1, y0 + 1);
    }
  }
  return { data: out, size: side };
}

function fitsHeaderLength(bytes) {
  for (let i = 0; i + FITS_CARD_LEN <= bytes.length; i += FITS_CARD_LEN) {
    if (
      isEqualArray(bytes.slice(i, i + END_CARD_BYTES.length), END_CARD_BYTES)
    ) {
      return Math.ceil((i + FITS_CARD_LEN) / FITS_BLOCK_LEN) * FITS_BLOCK_LEN;
    }
  }
  return FITS_BLOCK_LEN;
}

// A cutout payload (base64 or binary) as bytes, or null if it is neither.
function toByteArray(payload) {
  if (typeof payload === "string") {
    return Uint8Array.from(atob(payload), (char) => char.charCodeAt(0));
  }
  if (payload instanceof Uint8Array) return payload;
  if (payload instanceof ArrayBuffer) return new Uint8Array(payload);
  return null;
}

// The image as stored in the FITS payload, unpadded.
function readImage(bytes) {
  let decompressedCutout;
  try {
    const compressedCutoutArray =
      bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    decompressedCutout = pako.inflate(compressedCutoutArray);
  } catch (e) {
    console.warn("Failed to decompress cutout, assuming uncompressed data", e);
    decompressedCutout =
      bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  }

  // Roman leaves the primary HDU empty (no NAXIS1, no data) and puts the
  // image in an extension, so skip any header without one.
  let headerLen = fitsHeaderLength(decompressedCutout);
  while (
    headerLen < decompressedCutout.length &&
    !headerHasCard(decompressedCutout.subarray(0, headerLen), NAXIS1_BYTES)
  ) {
    decompressedCutout = decompressedCutout.subarray(headerLen);
    headerLen = fitsHeaderLength(decompressedCutout);
  }
  const subset = decompressedCutout.slice(0, headerLen);

  let naxis1_key_start = 0;
  let naxis1_val_start = 0;
  let naxis1_val_end = 0;

  for (let i = 0; i < headerLen - NAXIS1_BYTES_LEN; i++) {
    if (isEqualArray(subset.slice(i, i + NAXIS1_BYTES_LEN), NAXIS1_BYTES)) {
      naxis1_key_start = i;
      break;
    }
  }

  if (naxis1_key_start === 0) {
    console.error("NAXIS1 key not found in FITS header");
    return { data: new Float32Array(), naxis1: 0, naxis2: 0, rotpa: null };
  }

  for (let i = naxis1_key_start + NAXIS1_BYTES_LEN; i < headerLen; i++) {
    if (subset[i] !== SPACE_BYTE) {
      naxis1_val_start = i;
      break;
    }
  }

  if (naxis1_val_start === 0) {
    console.error("NAXIS1 value start not found in FITS header");
    return { data: new Float32Array(), naxis1: 0, naxis2: 0, rotpa: null };
  }

  for (let i = naxis1_val_start; i < headerLen; i++) {
    if (subset[i] === SPACE_BYTE) {
      naxis1_val_end = i;
      break;
    }
  }

  const naxis1_val = subset.slice(naxis1_val_start, naxis1_val_end);
  const naxis1_val_str = new TextDecoder().decode(naxis1_val);
  const naxis1 = parseInt(naxis1_val_str, 10);

  let naxis2_key_start = naxis1_val_end;
  let naxis2_val_start = 0;
  let naxis2_val_end = 0;
  for (let i = naxis2_key_start; i < headerLen - NAXIS2_BYTES_LEN; i++) {
    if (isEqualArray(subset.slice(i, i + NAXIS2_BYTES_LEN), NAXIS2_BYTES)) {
      naxis2_key_start = i;
      break;
    }
  }
  if (naxis2_key_start === 0) {
    console.error("NAXIS2 key not found in FITS header");
    return { data: new Float32Array(), naxis1: 0, naxis2: 0, rotpa: null };
  }
  for (let i = naxis2_key_start + NAXIS2_BYTES_LEN; i < headerLen; i++) {
    if (subset[i] !== SPACE_BYTE) {
      naxis2_val_start = i;
      break;
    }
  }
  if (naxis2_val_start === 0) {
    console.error("NAXIS2 value start not found in FITS header");
    return { data: new Float32Array(), naxis1: 0, naxis2: 0, rotpa: null };
  }
  for (let i = naxis2_val_start; i < headerLen; i++) {
    if (subset[i] === SPACE_BYTE) {
      naxis2_val_end = i;
      break;
    }
  }

  const naxis2_val = subset.slice(naxis2_val_start, naxis2_val_end);
  const naxis2_val_str = new TextDecoder().decode(naxis2_val);
  const naxis2 = parseInt(naxis2_val_str, 10);

  // We now look for ROTPA   =     40.6698912392206 , if it exists
  let rotpa_key_start = naxis2_val_end;
  let rotpa_val_start = 0;
  let rotpa_val_end = 0;
  const ROTPA_BYTES = new TextEncoder().encode("ROTPA   =");
  const ROTPA_BYTES_LEN = ROTPA_BYTES.length;
  for (let i = rotpa_key_start; i < headerLen - ROTPA_BYTES_LEN; i++) {
    if (isEqualArray(subset.slice(i, i + ROTPA_BYTES_LEN), ROTPA_BYTES)) {
      rotpa_key_start = i;
      break;
    }
  }
  if (rotpa_key_start !== 0) {
    for (let i = rotpa_key_start + ROTPA_BYTES_LEN; i < headerLen; i++) {
      if (subset[i] !== SPACE_BYTE) {
        rotpa_val_start = i;
        break;
      }
    }
    if (rotpa_val_start !== 0) {
      for (let i = rotpa_val_start; i < headerLen; i++) {
        if (subset[i] === SPACE_BYTE || subset[i] === 47 /* '/' */) {
          rotpa_val_end = i;
          break;
        }
      }
    }
  }
  let rotpa = null;
  if (rotpa_val_start !== 0 && rotpa_val_end !== 0) {
    const rotpa_val = subset.slice(rotpa_val_start, rotpa_val_end);
    const rotpa_val_str = new TextDecoder().decode(rotpa_val);
    const rotpa_float = parseFloat(rotpa_val_str);
    rotpa = !isNaN(rotpa_float) ? rotpa_float : null;
  }

  let data = decompressedCutout.slice(
    headerLen,
    naxis1 * naxis2 * 4 + headerLen,
  );
  if (data instanceof Uint8Array) {
    data = bytesToFloats(data);
  }

  return { data, naxis1, naxis2, rotpa, cd: readCDMatrix(subset) };
}

// Decode a cutout into a square image, placed by `padding` (see edgePadding)
// or centred. Added pixels are NaN, so they do not affect the stretch.
export function bytes2imgdata(bytes, padding) {
  const image = readImage(bytes);
  const { naxis1, naxis2 } = image;
  // An image clipped differently from the difference image is centred instead.
  const placed =
    padding &&
    padding.left + naxis1 <= padding.size &&
    padding.bottom + naxis2 <= padding.size;
  const size = placed ? padding.size : Math.max(naxis1, naxis2);
  if (naxis1 === size && naxis2 === size) return image;

  const left = placed ? padding.left : Math.ceil((size - naxis1) / 2);
  const bottom = placed ? padding.bottom : Math.ceil((size - naxis2) / 2);
  const data = new Float32Array(size * size).fill(NaN);
  for (let y = 0; y < naxis2; y++) {
    data.set(
      image.data.subarray(y * naxis1, (y + 1) * naxis1),
      (y + bottom) * size + left,
    );
  }
  return { ...image, data, naxis1: size, naxis2: size };
}

// Where a stamp clipped at a chip edge goes in the full one for the detection
// to be back at the centre, or null if the stamp is whole. Nothing says which
// edge was clipped, so the difference image picks the side that puts signal at
// the centre. Matches edge_padding on the server.
export function edgePadding(difference, survey) {
  const size = STAMP_SIZE[(survey || "").toLowerCase()];
  const bytes = toByteArray(difference);
  if (!size || !bytes) return null;
  const { data, naxis1, naxis2 } = readImage(bytes);
  if (!naxis1 || !naxis2 || naxis1 > size || naxis2 > size) return null;
  if (naxis1 === size && naxis2 === size) return null;

  const sorted = data.filter((value) => isFinite(value)).sort();
  const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
  const half = Math.floor(size / 2);
  const flux = ({ left, bottom }) => {
    let sum = 0;
    for (let y = half - bottom - 1; y <= half - bottom + 1; y++) {
      for (let x = half - left - 1; x <= half - left + 1; x++) {
        if (x < 0 || y < 0 || x >= naxis1 || y >= naxis2) continue;
        const value = data[y * naxis1 + x];
        if (isFinite(value)) sum += Math.abs(value - median);
      }
    }
    return sum;
  };

  const options = [0, size - naxis2].flatMap((bottom) =>
    [0, size - naxis1].map((left) => ({ size, left, bottom })),
  );
  return options.reduce((best, option) =>
    flux(option) > flux(best) ? option : best,
  );
}

function cleanupImage(image) {
  const new_img = Array.from(image).map((value) =>
    Math.abs(value) > 1e20 ? NaN : value,
  );
  const filtered = new_img.filter((val) => !isNaN(val));
  const sorted = filtered.sort((a, b) => a - b);
  const median = sorted[Math.floor(filtered.length / 2)] ?? 0;
  return new_img.map((value) => (isNaN(value) ? median : value));
}

function ensureFinite(image) {
  return image.map((value) => (isFinite(value) ? value : 0));
}

function centralPixels(image, size) {
  const r = Math.max(Math.floor(size / 8), 1);
  const c = Math.floor(size / 2);
  const pixels = [];
  for (let i = c - r; i <= c + r; i++) {
    pixels.push(...image.slice(i * size + c - r, i * size + c + r + 1));
  }
  return pixels;
}

function hasBrightStar(image, size) {
  const median = [...image].sort((a, b) => a - b)[Math.floor(image.length / 2)];
  const centralPeak = Math.max(
    ...centralPixels(image, size).map((value) => Math.abs(value - median)),
  );
  return Math.max(...image) - median > BRIGHT_STAR_RATIO * centralPeak;
}

function normalizeImage(
  image,
  method = "minmax",
  lower_percentile = 0.01,
  upper_percentile = 1,
  min_upper = 0,
) {
  if (method === "minmax") {
    const max = Math.max(...image);
    const min = Math.min(...image);
    const range = max - min;
    if (range === 0) {
      return image.map(() => 0.5);
    }
    return image.map((value) => (value - min) / range);
  } else if (method === "asymmetric_percentile") {
    const sorted = [...image].sort((a, b) => a - b);
    const lower =
      lower_percentile > 0
        ? sorted[Math.floor(lower_percentile * sorted.length)]
        : 0;
    const upper = Math.max(
      min_upper,
      upper_percentile < 1
        ? sorted[Math.floor(upper_percentile * sorted.length)]
        : 1,
    );
    const range = upper - lower;
    if (range === 0) {
      return image.map(() => 0.5);
    }
    const clipped = image.map((value) =>
      Math.max(lower, Math.min(upper, value)),
    );
    return clipped.map((value) => (value - lower) / range);
  }
  throw new Error("Unknown normalization method");
}

function stretchImage(image, cutoutType, method = null, alpha = 1000.0) {
  if (method === null) {
    method = cutoutType === "difference" ? "linear" : "log";
  }
  if (method === "linear") {
    return image;
  }
  if (method === "log") {
    return image.map(
      (value) => Math.log(alpha * value + 1) / Math.log(alpha + 1),
    );
  }
  if (method === "asinh") {
    return image.map((value) => Math.asinh(value));
  }
  if (method === "sqrt") {
    return image.map((value) => Math.sqrt(value));
  }
  throw new Error("Unknown stretch method");
}

function applyColorMap(image, colorMap = "gray") {
  const rgba_image = new Array(image.length);
  if (colorMap === "gray") {
    for (let i = 0; i < image.length; i++) {
      rgba_image[i] = [image[i], image[i], image[i], 255];
    }
  } else if (colorMap === "bone") {
    for (let i = 0; i < image.length; i++) {
      rgba_image[i] = bone_cm[image[i]];
    }
  } else {
    throw new Error("Invalid color map");
  }
  return rgba_image;
}

export function bytes2image(
  bytes,
  survey,
  type = "science",
  colorMap = "gray",
  rotated = true,
  padding,
) {
  const byteArray = toByteArray(bytes);
  if (!byteArray) return null;
  const decoded = bytes2imgdata(byteArray, padding);
  let { naxis1, naxis2 } = decoded;
  const { rotpa, cd } = decoded;
  let data = Array.from(decoded.data);

  const northUp =
    ["roman", "jwst"].includes(survey.toLowerCase()) && rotated && cd;
  if (northUp) {
    // Fill masked pixels first, or the interpolation spreads them.
    data = cleanupImage(data);
    const oriented = orientNorthUp(data, Math.max(naxis1, naxis2), cd);
    data = Array.from(oriented.data);
    naxis1 = naxis2 = oriented.size;
  }

  const NAXIS_STANDARD = Math.max(naxis1, naxis2);
  data = cleanupImage(data);
  data = normalizeImage(data, "minmax");
  const brightStar = hasBrightStar(data, NAXIS_STANDARD);
  if (type !== "difference") {
    const alpha = survey.toLowerCase() === "lsst" ? 10.0 : 1000.0;
    data = stretchImage(data, type, "log", alpha);
  }
  data = normalizeImage(
    data,
    "asymmetric_percentile",
    0.01,
    brightStar ? 0.995 : 1,
    Math.max(...centralPixels(data, NAXIS_STANDARD)),
  );
  data = ensureFinite(data);
  data = data.map((value) =>
    Math.round(Math.max(0, Math.min(255, value * 255))),
  );

  let colored = applyColorMap(data, colorMap);

  // if rotpa is defined, rotate the image accordingly. When we rotate, we rotate around the center of the image
  // and add black pixels for the areas that are outside the original image
  // if (rotpa !== null) {
  //   const angleRad = (rotpa * Math.PI) / 180;
  //   const cosAngle = Math.cos(angleRad);
  //   const sinAngle = Math.sin(angleRad);
  //   const centerX = NAXIS_STANDARD / 2;
  //   const centerY = NAXIS_STANDARD / 2;

  //   const rotatedImage = new Array(NAXIS_STANDARD * NAXIS_STANDARD).fill([0, 0, 0, 255]);

  //   for (let y = 0; y < NAXIS_STANDARD; y++) {
  //     for (let x = 0; x < NAXIS_STANDARD; x++) {
  //       const xCentered = x - centerX;
  //       const yCentered = y - centerY;

  //       const originalX = Math.round(cosAngle * xCentered + sinAngle * yCentered + centerX);
  //       const originalY = Math.round(-sinAngle * xCentered + cosAngle * yCentered + centerY);

  //       if (originalX >= 0 && originalX < NAXIS_STANDARD && originalY >= 0 && originalY < NAXIS_STANDARD) {
  //         const originalIndex = originalY * NAXIS_STANDARD + originalX;
  //         const rotatedIndex = y * NAXIS_STANDARD + x;
  //         rotatedImage[rotatedIndex] = colored[originalIndex];
  //       }
  //     }
  //   }
  //   colored.splice(0, colored.length, ...rotatedImage);
  // }
  // same as above (rotate if rotpa is defined), but create a new colored array
  // that is big enough for the rotated image without cropping
  // so, we want to compute what the new size should be
  // then we create a new array of that size, and we copy the rotated pixels into it
  if (rotpa !== null && rotated) {
    const angleRad = (rotpa * Math.PI) / 180;
    const cosAngle = Math.cos(angleRad);
    const sinAngle = Math.sin(angleRad);
    const centerX = NAXIS_STANDARD / 2;
    const centerY = NAXIS_STANDARD / 2;

    // compute new image size
    const corners = [
      { x: 0 - centerX, y: 0 - centerY },
      { x: NAXIS_STANDARD - centerX, y: 0 - centerY },
      { x: 0 - centerX, y: NAXIS_STANDARD - centerY },
      { x: NAXIS_STANDARD - centerX, y: NAXIS_STANDARD - centerY },
    ];
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const corner of corners) {
      const rotatedX = cosAngle * corner.x + sinAngle * corner.y;
      const rotatedY = -sinAngle * corner.x + cosAngle * corner.y;
      minX = Math.min(minX, rotatedX);
      maxX = Math.max(maxX, rotatedX);
      minY = Math.min(minY, rotatedY);
      maxY = Math.max(maxY, rotatedY);
    }
    const newWidth = Math.ceil(maxX - minX);
    const newHeight = Math.ceil(maxY - minY);
    const newCenterX = newWidth / 2;
    const newCenterY = newHeight / 2;

    const rotatedImage = Array.from({ length: newWidth * newHeight }, () => [
      0, 0, 0, 0,
    ]);

    // Use backward mapping (inverse transform) to avoid gaps
    for (let newY = 0; newY < newHeight; newY++) {
      for (let newX = 0; newX < newWidth; newX++) {
        const xCentered = newX - newCenterX;
        const yCentered = newY - newCenterY;

        // Apply inverse rotation (clockwise)
        const originalX = cosAngle * xCentered + sinAngle * yCentered + centerX;
        const originalY =
          -sinAngle * xCentered + cosAngle * yCentered + centerY;

        // Use bilinear interpolation for better quality
        const x0 = Math.floor(originalX);
        const y0 = Math.floor(originalY);
        const x1 = x0 + 1;
        const y1 = y0 + 1;

        if (x0 >= 0 && x1 < NAXIS_STANDARD && y0 >= 0 && y1 < NAXIS_STANDARD) {
          const dx = originalX - x0;
          const dy = originalY - y0;

          const p00 = colored[y0 * NAXIS_STANDARD + x0];
          const p10 = colored[y0 * NAXIS_STANDARD + x1];
          const p01 = colored[y1 * NAXIS_STANDARD + x0];
          const p11 = colored[y1 * NAXIS_STANDARD + x1];

          const rotatedIndex = newY * newWidth + newX;
          rotatedImage[rotatedIndex] = [
            Math.round(
              (1 - dx) * (1 - dy) * p00[0] +
                dx * (1 - dy) * p10[0] +
                (1 - dx) * dy * p01[0] +
                dx * dy * p11[0],
            ),
            Math.round(
              (1 - dx) * (1 - dy) * p00[1] +
                dx * (1 - dy) * p10[1] +
                (1 - dx) * dy * p01[1] +
                dx * dy * p11[1],
            ),
            Math.round(
              (1 - dx) * (1 - dy) * p00[2] +
                dx * (1 - dy) * p10[2] +
                (1 - dx) * dy * p01[2] +
                dx * dy * p11[2],
            ),
            255,
          ];
        }
      }
    }
    colored = rotatedImage;
    naxis1 = newWidth;
    naxis2 = newHeight;
  }

  // rows are in FITS order (y up), so flip them to draw North at the top
  const finalWidth = rotpa !== null ? naxis1 : NAXIS_STANDARD;
  const finalHeight = rotpa !== null ? naxis2 : NAXIS_STANDARD;
  if (survey.toLowerCase() === "lsst" || northUp) {
    const finalImage = new Array(finalWidth * finalHeight);
    for (let y = 0; y < finalHeight; y++) {
      for (let x = 0; x < finalWidth; x++) {
        const originalIndex = y * finalWidth + x;
        const flippedIndex = (finalHeight - 1 - y) * finalWidth + x;
        finalImage[flippedIndex] = colored[originalIndex];
      }
    }
    colored.splice(0, colored.length, ...finalImage);
  }

  if (typeof document !== "undefined") {
    const canvas = document.createElement("canvas");
    canvas.width = finalWidth;
    canvas.height = finalHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const imageData = ctx.createImageData(finalWidth, finalHeight);
    for (let i = 0; i < finalHeight; i++) {
      for (let j = 0; j < finalWidth; j++) {
        const pixelValue = colored[i * finalWidth + j];
        const pixelIndex = (i * finalWidth + j) * 4;
        imageData.data[pixelIndex] = pixelValue[0];
        imageData.data[pixelIndex + 1] = pixelValue[1];
        imageData.data[pixelIndex + 2] = pixelValue[2];
        imageData.data[pixelIndex + 3] = pixelValue[3];
      }
    }
    ctx.putImageData(imageData, 0, 0);
    return canvas.toDataURL();
  } else {
    return null;
  }
}
