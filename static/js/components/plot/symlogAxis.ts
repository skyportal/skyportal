// Symmetric log (symlog) helpers for plotting spectra with both bright emission
// lines and negative flux values on a single continuous y-axis split at 0:
//   T(y) = sign(y) * log10(1 + |y| / linthresh)
// Linear for |y| << linthresh, base-10 logarithmic for |y| >> linthresh.

export function symlogForward(y: number, linthresh: number): number {
  if (!Number.isFinite(y)) return y;
  const L = linthresh > 0 && Number.isFinite(linthresh) ? linthresh : 1;
  return Math.sign(y) * Math.log10(1 + Math.abs(y) / L);
}

export function symlogInverse(u: number, linthresh: number): number {
  if (!Number.isFinite(u)) return u;
  const L = linthresh > 0 && Number.isFinite(linthresh) ? linthresh : 1;
  return Math.sign(u) * L * (10 ** Math.abs(u) - 1);
}

// Pick a clean power-of-10 linear threshold near the continuum/noise scale so
// noise near 0 stays linear while bright emission lines compress logarithmically.
export function computeSymlogLinthresh(fluxes: number[]): number {
  const absPositive: number[] = [];
  for (let i = 0; i < fluxes.length; i += 1) {
    const v = fluxes[i];
    if (v != null && Number.isFinite(v) && v !== 0) {
      absPositive.push(Math.abs(v));
    }
  }
  if (absPositive.length === 0) return 1;
  absPositive.sort((a, b) => a - b);
  const maxAbs = absPositive[absPositive.length - 1]!;
  const p25 = absPositive[Math.floor(absPositive.length * 0.25)]!;
  // Cap linthresh to at most 5 decades below the peak so zero-dominated spectra
  // do not blow up tiny numerical residuals.
  const scale = Math.max(p25, maxAbs * 1e-5);
  return 10 ** Math.floor(Math.log10(scale));
}

export function computeSymlogRange(
  minFlux: number,
  maxFlux: number,
  linthresh: number,
): [number, number] {
  const low = symlogForward(Math.min(0, minFlux), linthresh);
  const high = symlogForward(Math.max(0, maxFlux), linthresh);
  if (!Number.isFinite(low) || !Number.isFinite(high) || high <= low) {
    return [-1, 1];
  }
  const pad = (high - low) * 0.05;
  return [minFlux < 0 ? low - pad : low - pad * 0.4, high + pad];
}

export function formatSymlogTick(value: number): string {
  if (value === 0 || Math.abs(value) < 1e-300) return "0";
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const exp = Math.floor(Math.log10(abs) + 1e-12);
  if (exp >= -2 && exp <= 3) {
    return String(Number(value.toPrecision(4)));
  }
  const mantissa = Math.round((abs / 10 ** exp) * 100) / 100;
  if (Math.abs(mantissa - 1) < 1e-6) {
    return `${sign}10<sup>${exp}</sup>`;
  }
  return `${sign}${mantissa}\u00d710<sup>${exp}</sup>`;
}

function niceLinearTicks(minVal: number, maxVal: number, target = 6): number[] {
  const span = maxVal - minVal;
  if (!(span > 0) || !Number.isFinite(span)) return [];
  const rawStep = span / target;
  const pow = 10 ** Math.floor(Math.log10(rawStep));
  const norm = rawStep / pow;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * pow;
  const start = Math.ceil(minVal / step - 1e-9);
  const end = Math.floor(maxVal / step + 1e-9);
  const out: number[] = [];
  for (let i = start; i <= end; i += 1) {
    const v = i * step;
    out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  }
  return out;
}

export interface SymlogTicks {
  tickvals: number[];
  ticktext: string[];
}

export function buildSymlogTicks(
  uMin: number,
  uMax: number,
  linthresh: number,
): SymlogTicks {
  const L = linthresh > 0 && Number.isFinite(linthresh) ? linthresh : 1;
  const lo = Math.min(uMin, uMax);
  const hi = Math.max(uMin, uMax);
  const span = hi - lo;
  if (!(span > 0) || !Number.isFinite(span)) {
    return { tickvals: [0], ticktext: ["0"] };
  }

  const fMin = symlogInverse(lo, L);
  const fMax = symlogInverse(hi, L);
  const minExp = Math.round(Math.log10(L));
  const maxPosExp =
    fMax > L ? Math.min(Math.ceil(Math.log10(fMax)), 308) : minExp;
  const maxNegExp =
    fMin < -L ? Math.min(Math.ceil(Math.log10(-fMin)), 308) : minExp;

  // Priority 0: zero; Priority 1: exact powers of 10 >= L; Priority 2: 2/5 sub-ticks.
  const candidates: Array<{ u: number; val: number; priority: number }> = [];
  const pushIfInRange = (val: number, priority: number) => {
    const u = symlogForward(val, L);
    if (u >= lo - 1e-9 && u <= hi + 1e-9) {
      candidates.push({ u, val, priority });
    }
  };

  pushIfInRange(0, 0);
  for (let k = minExp; k <= maxPosExp; k += 1) {
    pushIfInRange(10 ** k, 1);
  }
  for (let k = minExp; k <= maxNegExp; k += 1) {
    pushIfInRange(-(10 ** k), 1);
  }

  // If zoomed in so fewer than 5 major ticks are visible, add 2x/5x sub-ticks
  // or linear ticks inside the linear zone around 0.
  if (candidates.length < 5) {
    if (Math.abs(fMin) <= 2 * L && Math.abs(fMax) <= 2 * L) {
      for (const v of niceLinearTicks(fMin, fMax, 6)) {
        pushIfInRange(v, v === 0 ? 0 : 2);
      }
    } else {
      for (let k = minExp; k <= maxPosExp; k += 1) {
        pushIfInRange(2 * 10 ** k, 2);
        pushIfInRange(5 * 10 ** k, 2);
      }
      for (let k = minExp; k <= maxNegExp; k += 1) {
        pushIfInRange(-2 * 10 ** k, 2);
        pushIfInRange(-5 * 10 ** k, 2);
      }
    }
  }

  // Keep ticks spaced apart in transformed coordinates, preserving higher-priority
  // ticks (0 first, then powers of 10, then sub-ticks).
  const minGap = span / 14;
  candidates.sort(
    (a, b) => a.priority - b.priority || Math.abs(a.u) - Math.abs(b.u),
  );
  const accepted: Array<{ u: number; val: number }> = [];
  for (const cand of candidates) {
    if (accepted.every((a) => Math.abs(a.u - cand.u) >= minGap)) {
      accepted.push({ u: cand.u, val: cand.val });
    }
  }
  accepted.sort((a, b) => a.u - b.u);

  return {
    tickvals: accepted.map((t) => t.u),
    ticktext: accepted.map((t) => formatSymlogTick(t.val)),
  };
}
