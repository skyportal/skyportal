"""TDE, nuclear-transient, thermal-evolution, and multi-source diagnostics for Valency Co-Author.

This module complements ``skyportal.utils.valency`` with:
- Outburst-window filtering for pre-flare forced-photometry outliers.
- Rest-frame characteristic duration (t_1/2) estimation for phase-space placement.
- Full multi-epoch UV/optical blackbody evolution (with optional BOOM
  ``lightcurve_fitting`` thermal integration and optical-only T_bb interpolation).
- Flux-space light-curve substructure detection (optical precursors & late-time
  rebrightenings).
- Host + blackbody spectral decomposition, broad-line residual check, and
  [O III] 5007 narrow-line AGN upper limits.
- SMBH mass scaling relations (M_BH-sigma_*, M_BH-M_gal), Hills mass check,
  and Eddington ratios.
- Short-timescale X-ray variability, X-ray spectral-state (Gamma) summary,
  UV-EUV-X-ray bolometric integration, and Black Hole Fundamental Plane /
  J1644 off-axis radio jet checks.
- Multi-source comparative bundle generation & featureless-TDE population
  bimodality bootstrap testing.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Callable
from typing import Any

import numpy as np

_C_CGS = 2.99792458e10
_H_CGS = 6.62607015e-27
_KB_CGS = 1.380649e-16
_SIGMA_SB_CGS = 5.670374419e-5
_G_CGS = 6.67430e-8
_M_SUN_G = 1.98847e33
_R_SUN_CM = 6.957e10
_MPC_TO_CM = 3.0856775814913673e24
_HC_OVER_KB_ANG_K = 1.438776877e8


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def spec_instrument_name(spec: dict[str, Any]) -> str:
    """Safely extract a clean string instrument name from a SkyPortal spectrum dict."""
    for key in ("instrument_name", "instrument"):
        val = spec.get(key)
        if isinstance(val, dict):
            name = val.get("name") or val.get("nickname")
            if name:
                return str(name).strip()
        elif isinstance(val, str) and val.strip():
            return val.strip()
    tel = spec.get("telescope")
    if isinstance(tel, dict):
        name = tel.get("name") or tel.get("nickname")
        if name:
            return str(name).strip()
    elif isinstance(tel, str) and tel.strip():
        return tel.strip()
    return "unknown"


def spec_telescope_name(spec: dict[str, Any]) -> str:
    """Safely extract a clean string telescope name from a SkyPortal spectrum dict."""
    for key in ("telescope_name", "telescope"):
        val = spec.get(key)
        if isinstance(val, dict):
            name = val.get("name") or val.get("nickname")
            if name:
                return str(name).strip()
        elif isinstance(val, str) and val.strip():
            return val.strip()
    inst = spec.get("instrument")
    if isinstance(inst, dict):
        tel = inst.get("telescope")
        if isinstance(tel, dict):
            name = tel.get("name") or tel.get("nickname")
            if name:
                return str(name).strip()
        elif isinstance(tel, str) and tel.strip():
            return tel.strip()
    return "unknown"


# ---------------------------------------------------------------------------
# 1. Forced-photometry outburst windowing (Bug #1 fix)
# ---------------------------------------------------------------------------


def filter_outburst_detections(
    detections: list[dict[str, Any]],
    upper_limits: list[dict[str, Any]] | None = None,
    *,
    gap_days: float = 120.0,
) -> tuple[list[dict[str, Any]], int]:
    """Strip isolated pre-outburst forced-photometry noise spikes while preserving
    genuine optical precursors and late-time rebrightenings.

    Returns ``(filtered_detections, n_removed)``.
    """
    if len(detections) <= 6:
        return list(detections), 0

    ordered = sorted(detections, key=lambda p: float(p["mjd"]))

    # Partition detections into temporal clusters separated by > gap_days.
    clusters: list[list[dict[str, Any]]] = [[ordered[0]]]
    for pt in ordered[1:]:
        if float(pt["mjd"]) - float(clusters[-1][-1]["mjd"]) > gap_days:
            clusters.append([pt])
        else:
            clusters[-1].append(pt)

    def _is_fp(pt: dict[str, Any]) -> bool:
        origin = str(pt.get("origin") or "").strip().lower()
        return origin in ("fp", "forced", "forced_photometry", "ztf_fp", "atlas_fp")

    def _cluster_score(cl: list[dict[str, Any]]) -> tuple[int, int, float]:
        n_non_fp = sum(1 for p in cl if not _is_fp(p))
        n_high_snr = sum(1 for p in cl if (_finite(p.get("magerr")) or 0.1) <= 0.20)
        brightest = min(float(p["mag"]) for p in cl)
        return (1 if n_non_fp >= 2 else 0, len(cl) + n_high_snr, -brightest)

    primary = max(clusters, key=_cluster_score)

    # Inside the primary cluster itself, locate the sustained outburst start:
    # the earliest detection that has >= 2 other detections within +15 days
    # (or is non-forced-photometry with magerr < 0.25).
    prim_mjds = [float(p["mjd"]) for p in primary]
    onset_idx = 0
    for i, pt in enumerate(primary):
        t_i = prim_mjds[i]
        merr = _finite(pt.get("magerr"))
        neighbors_15d = sum(1 for t in prim_mjds[i:] if 0.0 <= (t - t_i) <= 15.0)
        if neighbors_15d >= 3 or (not _is_fp(pt) and (merr is None or merr < 0.25)):
            onset_idx = i
            break
    t_onset = prim_mjds[onset_idx]
    t_end = prim_mjds[-1]

    # Check if there are multiple clusters before t_onset separated by long gaps
    # (classic pre-flare forced-photometry baseline spanning years).
    # Keep everything in [t_onset - 15 d, t_end + 550 d] unless it is an isolated
    # pre-onset forced-photometry point with low S/N (magerr >= 0.22) or > 20 d
    # before sustained onset.
    kept: list[dict[str, Any]] = []
    for pt in ordered:
        t = float(pt["mjd"])
        merr = _finite(pt.get("magerr"))
        if t < t_onset - 20.0:
            # Drop distant pre-outburst forced-photometry noise spikes, or any
            # tiny (< 4 pts) cluster separated by > gap_days before the main outburst.
            if _is_fp(pt):
                continue
            # Also drop isolated single/pair non-fp artifacts > 180 d before onset.
            near_cnt = sum(1 for q in ordered if abs(float(q["mjd"]) - t) <= 30.0)
            if near_cnt < 3 and (t_onset - t) > 180.0:
                continue
        elif t < t_onset:
            # Immediately before sustained onset: drop isolated low-S/N fp blips.
            if _is_fp(pt) and (merr is not None and merr >= 0.22):
                near_cnt = sum(1 for q in ordered if abs(float(q["mjd"]) - t) <= 3.0)
                if near_cnt < 2:
                    continue
        kept.append(pt)

    if len(kept) < 3:
        return ordered, 0
    return kept, len(ordered) - len(kept)


# ---------------------------------------------------------------------------
# 2. Characteristic half-maximum duration t_1/2 (Bug #4 fix)
# ---------------------------------------------------------------------------


def compute_characteristic_duration(
    detections: list[dict[str, Any]],
    *,
    redshift: float | None = None,
) -> dict[str, Any] | None:
    """Estimate rest-frame (and observed) duration above half-maximum flux (m_peak + 0.75 mag)."""
    if len(detections) < 4:
        return None

    by_f: dict[str, list[tuple[float, float]]] = {}
    for p in detections:
        mjd = _finite(p.get("mjd"))
        mag = _finite(p.get("mag"))
        merr = _finite(p.get("magerr"))
        if mjd is None or mag is None or (merr is not None and merr >= 1.5):
            continue
        filt = str(p.get("filter") or "unknown")
        by_f.setdefault(filt, []).append((mjd, mag))

    if not by_f:
        return None

    # Prefer the best-sampled optical band with at least 5 points.
    best_filt, pts = max(by_f.items(), key=lambda kv: len(kv[1]))
    if len(pts) < 4:
        return None
    pts.sort(key=lambda x: x[0])

    # Bin same-night observations (within 0.5 d) by median magnitude to suppress noise.
    binned: list[tuple[float, float]] = []
    cur_t: list[float] = [pts[0][0]]
    cur_m: list[float] = [pts[0][1]]
    for t, m in pts[1:]:
        if t - cur_t[0] <= 0.5:
            cur_t.append(t)
            cur_m.append(m)
        else:
            binned.append((float(np.median(cur_t)), float(np.median(cur_m))))
            cur_t, cur_m = [t], [m]
    binned.append((float(np.median(cur_t)), float(np.median(cur_m))))

    if len(binned) < 3:
        return None

    pk_idx = min(range(len(binned)), key=lambda i: binned[i][1])
    t_pk, m_pk = binned[pk_idx]
    thresh = m_pk + 0.75257  # 2.5 * log10(2)

    # Walk backward from peak to find last crossing of half-max.
    t_rise_half: float | None = None
    for i in range(pk_idx, 0, -1):
        t_hi, m_hi = binned[i]
        t_lo, m_lo = binned[i - 1]
        if m_lo >= thresh >= m_hi and m_lo > m_hi:
            frac = (thresh - m_hi) / (m_lo - m_hi)
            t_cross = t_hi - frac * (t_hi - t_lo)
            t_rise_half = max(t_pk - t_cross, 0.1)
            break

    # Walk forward from peak to find first sustained crossing of half-max.
    t_fade_half: float | None = None
    for i in range(pk_idx, len(binned) - 1):
        t_lo, m_lo = binned[i]
        t_hi, m_hi = binned[i + 1]
        if m_lo <= thresh <= m_hi and m_hi > m_lo:
            frac = (thresh - m_lo) / (m_hi - m_lo)
            t_cross = t_lo + frac * (t_hi - t_lo)
            t_fade_half = max(t_cross - t_pk, 0.1)
            break

    # Fallback: span of points brighter than m_peak + 0.75 mag.
    bright_ts = [t for t, m in binned if m <= thresh]
    if t_rise_half is not None and t_fade_half is not None:
        t_half_obs = t_rise_half + t_fade_half
    elif len(bright_ts) >= 2 and (bright_ts[-1] - bright_ts[0]) > 0.5:
        t_half_obs = bright_ts[-1] - bright_ts[0]
        if t_fade_half is not None:
            t_half_obs = max(t_half_obs, t_fade_half)
    elif t_fade_half is not None:
        t_half_obs = t_fade_half
    elif t_rise_half is not None:
        t_half_obs = t_rise_half
    else:
        return None

    zp1 = (1.0 + redshift) if (redshift is not None and redshift > 0.0) else 1.0
    out: dict[str, Any] = {
        "band": best_filt,
        "peak_mjd": round(t_pk, 2),
        "peak_mag": round(m_pk, 3),
        "t_half_obs_days": round(t_half_obs, 2),
        "t_half_rest_days": round(t_half_obs / zp1, 2)
        if redshift and redshift > 0
        else None,
        "t_rise_half_days": round(t_rise_half / zp1, 2)
        if t_rise_half is not None
        else None,
        "t_fade_half_days": round(t_fade_half / zp1, 2)
        if t_fade_half is not None
        else None,
    }
    return out


# ---------------------------------------------------------------------------
# 3. Full Blackbody Evolution + BOOM lightcurve_fitting integration
# ---------------------------------------------------------------------------


def extract_boom_thermal_features(
    *,
    annotations: list[dict[str, Any]] | None = None,
    analyses: list[dict[str, Any]] | None = None,
    detections: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Extract BOOM ``lightcurve-fitting`` thermal features from annotations/analyses,
    or optionally run ``lightcurve_fitting.fit_thermal`` when installed."""
    # 1. Check existing annotations/analyses from BOOM first.
    for container in (annotations or []) + (analyses or []):
        if not isinstance(container, dict):
            continue
        data = (
            container.get("data")
            or container.get("results")
            or container.get("results_payload")
        )
        if not isinstance(data, dict):
            continue
        log_t_pk = _finite(
            data.get("thermal_log_temp_peak") or data.get("log_temp_peak")
        )
        cool_rate = _finite(
            data.get("thermal_cooling_rate")
            or data.get("cooling_rate")
            or data.get("gp2d_cooling_rate")
        )
        if log_t_pk is not None or cool_rate is not None:
            return {
                "source": "boom_annotation",
                "log_temp_peak": round(log_t_pk, 4) if log_t_pk is not None else None,
                "temp_peak_k": round(10.0**log_t_pk, 1)
                if log_t_pk is not None
                else None,
                "cooling_rate_dex_per_day": round(cool_rate, 6)
                if cool_rate is not None
                else None,
                "chi2": _finite(data.get("thermal_chi2") or data.get("chi2")),
            }

    # 2. Optional direct call to BOOM's Rust/PyO3 lightcurve_fitting package if installed.
    if detections and len(detections) >= 10:
        try:
            import lightcurve_fitting as lcf  # type: ignore[import-not-found]

            ts, ms, es, bs = [], [], [], []
            for p in detections:
                mjd = _finite(p.get("mjd"))
                mag = _finite(p.get("mag"))
                merr = _finite(p.get("magerr"))
                filt = str(p.get("filter") or "").strip()
                if (
                    mjd is None
                    or mag is None
                    or not filt
                    or (merr is not None and merr >= 1.5)
                ):
                    continue
                ts.append(mjd)
                ms.append(mag)
                es.append(max(merr if merr and merr > 0 else 0.05, 0.02))
                bs.append(filt)
            if len(ts) >= 10 and len(set(bs)) >= 2:
                mag_bands = lcf.build_mag_bands(ts, ms, es, bs)
                th = lcf.fit_thermal(mag_bands)
                if (
                    isinstance(th, dict)
                    and _finite(th.get("log_temp_peak")) is not None
                ):
                    lt = float(th["log_temp_peak"])
                    cr = _finite(th.get("cooling_rate"))
                    return {
                        "source": "lightcurve_fitting",
                        "log_temp_peak": round(lt, 4),
                        "temp_peak_k": round(10.0**lt, 1),
                        "cooling_rate_dex_per_day": round(cr, 6)
                        if cr is not None
                        else None,
                        "chi2": _finite(th.get("chi2")),
                    }
        except Exception:
            pass
    return None


def compute_blackbody_evolution(
    detections: list[dict[str, Any]],
    *,
    redshift: float | None,
    dl_mpc: float | None,
    ebv: float | None,
    t0_mjd: float | None = None,
    resolve_bandpass: Callable[[str], tuple[float, float] | None],
    fit_single_bb: Callable[
        [list[float], list[float], list[float]], dict[str, Any] | None
    ],
    boom_thermal: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Fit full multi-epoch UV/optical rest-frame blackbody evolution.

    Follows Yao et al. (2026) §3.6:
    - Fits free (T_bb, R_bb) on every quasi-simultaneous >=3-channel epoch (tagging UV vs optical-only).
    - When UV-anchored epochs exist, linearly interpolates log10(T_bb) onto optical-only
      epochs to track R_bb(t) and L_bb(t) densely across the full light curve.
    - Computes a BOOM-compatible log-linear thermal cooling rate d(log10 T_bb)/dt_rest.
    """
    if (
        not detections
        or redshift is None
        or redshift <= 0.0
        or not dl_mpc
        or dl_mpc <= 0.0
    ):
        return None

    usable: list[tuple[float, str, float, float, float, float]] = []
    for p in detections:
        mag = _finite(p.get("mag"))
        mjd = _finite(p.get("mjd"))
        if mag is None or mjd is None:
            continue
        magerr = _finite(p.get("magerr"))
        if magerr is not None and magerr >= 1.5:
            continue
        filt = str(p.get("filter") or "").strip()
        # Skip poorly calibrated z-band only if many other bands exist? Keep all resolved UV-NIR bands.
        props = resolve_bandpass(filt)
        if props is None:
            continue
        wave_a, a_over_ebv = props
        if not (1500.0 <= wave_a <= 25000.0):
            continue
        usable.append(
            (
                mjd,
                filt,
                mag,
                max(magerr if magerr and magerr > 0 else 0.05, 0.03),
                wave_a,
                a_over_ebv,
            )
        )

    if len(usable) < 3:
        return None
    usable.sort(key=lambda x: x[0])

    zp1 = 1.0 + redshift
    t0 = t0_mjd if t0_mjd is not None else usable[0][0]
    dl_cm = dl_mpc * _MPC_TO_CM
    area_factor = 4.0 * math.pi * (dl_cm**2) / zp1
    ebv_val = ebv if (ebv is not None and ebv > 0.0) else 0.0

    # Cluster into quasi-simultaneous epochs (1.5 d when UVOT is nearby, else 0.6 d).
    clusters: list[list[tuple[float, str, float, float, float, float]]] = [[usable[0]]]
    for pt in usable[1:]:
        has_uv_cur = any(x[4] < 3600.0 for x in clusters[-1]) or pt[4] < 3600.0
        win = 1.5 if has_uv_cur else 0.6
        if pt[0] - clusters[-1][0][0] <= win:
            clusters[-1].append(pt)
        else:
            clusters.append([pt])

    free_epochs: list[dict[str, Any]] = []
    optical_only_clusters: list[tuple[float, list[tuple[float, float, float]]]] = []

    for cl in clusters:
        by_f: dict[str, tuple[float, float, list[tuple[float, float, float]]]] = {}
        for mjd, filt, mag, merr, wave_a, a_ebv in cl:
            by_f.setdefault(filt, (wave_a, a_ebv, []))[2].append((mjd, mag, merr))

        sorted_items = sorted(by_f.items(), key=lambda kv: kv[1][0])
        eff_waves = [it[1][0] for it in sorted_items]
        mjd_mean = sum(x[0] for x in cl) / len(cl)

        # Compute rest-frame nu and L_nu for every filter in this cluster.
        rest_freqs: list[float] = []
        rest_l_nu: list[float] = []
        rest_l_nu_err: list[float] = []
        bands_used: list[str] = []
        for filt, (wave_a, a_ebv, pts) in sorted_items:
            ws = [1.0 / (e * e) for _, _, e in pts]
            w_sum = sum(ws)
            mag_mean = sum(m * w for (_, m, _), w in zip(pts, ws)) / w_sum
            err_mean = max(math.sqrt(1.0 / w_sum), 0.04)
            mag0 = mag_mean - a_ebv * ebv_val
            f_nu = 10.0 ** (-0.4 * (mag0 + 48.6))
            l_nu = area_factor * f_nu
            frac_err = math.hypot(0.921034 * err_mean, 0.05)
            nu_rest = (_C_CGS / (wave_a * 1e-8)) * zp1
            rest_freqs.append(nu_rest)
            rest_l_nu.append(l_nu)
            rest_l_nu_err.append(max(l_nu * frac_err, 1e-30))
            bands_used.append(filt)

        distinct = 1
        last_w = eff_waves[0]
        for w in eff_waves[1:]:
            if w / last_w >= 1.08:
                distinct += 1
                last_w = w
        has_uv = min(eff_waves) < 3600.0

        if distinct >= 3 and (max(eff_waves) / min(eff_waves)) >= 1.35:
            fit = fit_single_bb(rest_freqs, rest_l_nu, rest_l_nu_err)
            if fit is not None and fit["reduced_chi2"] <= 25.0:
                t_bb = float(fit["temperature_k"])
                r_bb = float(fit["radius_cm"])
                l_bb = float(fit["luminosity_bol_erg_s"])
                # Estimate log-space uncertainty from reduced chi2 & wavelength lever arm.
                lever = max(math.log10(max(eff_waves) / min(eff_waves)), 0.15)
                sig_log_t = round(
                    min(
                        0.25,
                        max(
                            0.02,
                            0.03 * math.sqrt(max(fit["reduced_chi2"], 1.0)) / lever,
                        ),
                    ),
                    3,
                )
                sig_log_r = round(min(0.30, max(0.02, 1.4 * sig_log_t)), 3)
                sig_log_l = round(min(0.30, max(0.03, 1.5 * sig_log_t)), 3)
                free_epochs.append(
                    {
                        "mjd": round(mjd_mean, 2),
                        "t_rest_days": round((mjd_mean - t0) / zp1, 2),
                        "temperature_k": t_bb,
                        "log_t_bb": round(math.log10(t_bb), 3),
                        "log_t_bb_err": sig_log_t,
                        "radius_cm": r_bb,
                        "log_r_bb": round(math.log10(r_bb), 3),
                        "log_r_bb_err": sig_log_r,
                        "luminosity_bol_erg_s": l_bb,
                        "log_l_bb": round(math.log10(l_bb), 3),
                        "log_l_bb_err": sig_log_l,
                        "reduced_chi2": fit["reduced_chi2"],
                        "n_bands": fit["n_bands"],
                        "bands": bands_used,
                        "has_uv": has_uv,
                        "mode": "free_uv" if has_uv else "free_optical",
                    }
                )
                continue

        if not has_uv:
            optical_only_clusters.append(
                (mjd_mean, list(zip(rest_freqs, rest_l_nu, rest_l_nu_err)))
            )

    if not free_epochs:
        return None

    # Optical-only fixed-T_bb interpolation when >= 2 UV-anchored epochs exist.
    uv_epochs = [e for e in free_epochs if e["has_uv"]]
    fixed_epochs: list[dict[str, Any]] = []
    if len(uv_epochs) >= 2 and optical_only_clusters:
        uv_ts = np.array([e["mjd"] for e in uv_epochs], dtype=float)
        uv_log_t = np.array([e["log_t_bb"] for e in uv_epochs], dtype=float)
        for mjd_mean, pts in optical_only_clusters:
            # Interpolate (clamped within 45 d outside UV coverage).
            if mjd_mean < uv_ts[0] - 45.0 or mjd_mean > uv_ts[-1] + 90.0:
                continue
            lt_interp = float(np.interp(mjd_mean, uv_ts, uv_log_t))
            t_fixed = 10.0**lt_interp
            # Solve R_bb from weighted ratio L_nu / (4*pi^2 * B_nu(T_fixed)).
            ratios = []
            for nu, l_nu, l_err in pts:
                x = (_H_CGS * nu) / (_KB_CGS * t_fixed)
                if x > 600.0 or x <= 0.0:
                    continue
                b_nu = (2.0 * _H_CGS * (nu**3) / (_C_CGS**2)) / math.expm1(x)
                r2 = l_nu / (4.0 * (math.pi**2) * b_nu)
                if r2 > 0:
                    ratios.append((r2, 1.0 / max((l_err / l_nu) ** 2, 1e-4)))
            if not ratios:
                continue
            r2_mean = sum(r * w for r, w in ratios) / sum(w for _, w in ratios)
            r_bb = math.sqrt(r2_mean)
            l_bb = 4.0 * math.pi * r2_mean * _SIGMA_SB_CGS * (t_fixed**4)
            if 1e12 <= r_bb <= 1e17 and l_bb > 0:
                fixed_epochs.append(
                    {
                        "mjd": round(mjd_mean, 2),
                        "t_rest_days": round((mjd_mean - t0) / zp1, 2),
                        "temperature_k": round(t_fixed, 1),
                        "log_t_bb": round(lt_interp, 3),
                        "log_t_bb_err": 0.05,
                        "radius_cm": float(f"{r_bb:.3e}"),
                        "log_r_bb": round(math.log10(r_bb), 3),
                        "log_r_bb_err": 0.05,
                        "luminosity_bol_erg_s": float(f"{l_bb:.3e}"),
                        "log_l_bb": round(math.log10(l_bb), 3),
                        "log_l_bb_err": 0.08,
                        "reduced_chi2": None,
                        "n_bands": len(pts),
                        "bands": [],
                        "has_uv": False,
                        "mode": "fixed_tbb",
                    }
                )

    all_epochs = sorted(free_epochs + fixed_epochs, key=lambda e: e["mjd"])
    peak_ep = max(free_epochs, key=lambda e: e["luminosity_bol_erg_s"])

    # Cooling rate d(log10 T_bb) / dt_rest across UV-anchored epochs (or all free epochs).
    rate_pool = uv_epochs if len(uv_epochs) >= 3 else free_epochs
    cooling_rate = None
    if len(rate_pool) >= 2:
        ts_r = np.array([e["t_rest_days"] for e in rate_pool], dtype=float)
        lt_r = np.array([e["log_t_bb"] for e in rate_pool], dtype=float)
        if float(np.ptp(ts_r)) >= 5.0:
            slope = float(np.polyfit(ts_r, lt_r, 1)[0])
            if math.isfinite(slope):
                cooling_rate = round(slope, 5)

    return {
        "n_free_epochs": len(free_epochs),
        "n_uv_epochs": len(uv_epochs),
        "n_fixed_tbb_epochs": len(fixed_epochs),
        "peak_luminosity_erg_s": peak_ep["luminosity_bol_erg_s"],
        "peak_log_l_bb": peak_ep["log_l_bb"],
        "peak_temperature_k": peak_ep["temperature_k"],
        "peak_radius_cm": peak_ep["radius_cm"],
        "peak_log_r_bb": peak_ep["log_r_bb"],
        "peak_mjd": peak_ep["mjd"],
        "cooling_rate_dex_per_day": cooling_rate,
        "boom_thermal": boom_thermal,
        "free_epochs": free_epochs,
        "all_epochs": all_epochs,
    }


def render_blackbody_evolution_png(
    obj_id: str,
    bb_evo: dict[str, Any] | None,
) -> bytes | None:
    """Render a 3-panel UV/optical blackbody evolution figure (T_bb, R_bb, L_bb vs t_rest)."""
    if not bb_evo:
        return None
    free_eps = bb_evo.get("free_epochs") or []
    all_eps = bb_evo.get("all_epochs") or free_eps
    if len(free_eps) < 2:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(7.6, 7.2), dpi=200)
    plt.subplots_adjust(hspace=0.07)

    uv_eps = [e for e in all_eps if e.get("mode") == "free_uv"]
    opt_eps = [e for e in all_eps if e.get("mode") == "free_optical"]
    fix_eps = [e for e in all_eps if e.get("mode") == "fixed_tbb"]

    specs = [
        ("log_t_bb", "log_t_bb_err", r"$\log_{10}(T_{\mathrm{bb}} / \mathrm{K})$"),
        ("log_r_bb", "log_r_bb_err", r"$\log_{10}(R_{\mathrm{bb}} / \mathrm{cm})$"),
        (
            "log_l_bb",
            "log_l_bb_err",
            r"$\log_{10}(L_{\mathrm{bb}} / \mathrm{erg\,s^{-1}})$",
        ),
    ]

    for ax_idx, (yk, ek, ylabel) in enumerate(specs):
        ax = axes[ax_idx]
        if fix_eps:
            ax.errorbar(
                [e["t_rest_days"] for e in fix_eps],
                [e[yk] for e in fix_eps],
                yerr=[e.get(ek) or 0.05 for e in fix_eps],
                fmt="o",
                markersize=3.8,
                color="#9e9e9e",
                alpha=0.55,
                elinewidth=0.7,
                label="Fixed $T_{\\mathrm{bb}}$ (optical)" if ax_idx == 0 else None,
                zorder=2,
            )
        if opt_eps:
            ax.errorbar(
                [e["t_rest_days"] for e in opt_eps],
                [e[yk] for e in opt_eps],
                yerr=[e.get(ek) or 0.05 for e in opt_eps],
                fmt="o",
                markersize=5.2,
                markerfacecolor="white",
                markeredgecolor="#1f4e79",
                ecolor="#1f4e79",
                elinewidth=1.0,
                capsize=2.0,
                label="Free BB (optical)" if ax_idx == 0 else None,
                zorder=3,
            )
        if uv_eps:
            ax.errorbar(
                [e["t_rest_days"] for e in uv_eps],
                [e[yk] for e in uv_eps],
                yerr=[e.get(ek) or 0.05 for e in uv_eps],
                fmt="o",
                markersize=5.6,
                color="#111111",
                elinewidth=1.1,
                capsize=2.2,
                label="Free BB (UV + optical)" if ax_idx == 0 else None,
                zorder=4,
            )
        ax.set_ylabel(ylabel, fontsize=10)
        ax.grid(True, linestyle=":", alpha=0.45)
        ax.tick_params(labelsize=9)

    axes[0].legend(fontsize=8.5, frameon=True, loc="best")
    cool = bb_evo.get("cooling_rate_dex_per_day")
    subtitle = (
        f" ($d\\log T/dt_{{\\mathrm{{rest}}}} = {cool:+.4f}\\,\\mathrm{{dex\\,d^{{-1}}}}$)"
        if cool is not None
        else ""
    )
    axes[0].set_title(f"{obj_id} UV/Optical Blackbody Evolution{subtitle}", fontsize=11)
    axes[2].set_xlabel(
        r"Rest-frame days since first detection $t_{\mathrm{rest}}$ (d)", fontsize=10
    )
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 4. Optical Precursor & Late-Time Rebrightening Substructure Detection
# ---------------------------------------------------------------------------


def detect_lightcurve_substructure(
    detections: list[dict[str, Any]],
    *,
    redshift: float | None = None,
    ebv: float | None = None,
    t0_mjd: float | None = None,
    resolve_bandpass: Callable[[str], tuple[float, float] | None],
) -> dict[str, Any]:
    """Detect early optical precursors and late-time rebrightenings in flux space."""
    result: dict[str, Any] = {"precursor": None, "rebrightening": None}
    if len(detections) < 10:
        return result

    zp1 = (1.0 + redshift) if (redshift is not None and redshift > 0.0) else 1.0
    ebv_val = ebv if (ebv is not None and ebv > 0.0) else 0.0
    t0 = t0_mjd if t0_mjd is not None else min(float(p["mjd"]) for p in detections)

    # Convert each band to Galactic-dereddened linear flux in uJy, binned nightly.
    by_band: dict[str, list[tuple[float, float, float]]] = {}
    for p in detections:
        mjd = _finite(p.get("mjd"))
        mag = _finite(p.get("mag"))
        merr = _finite(p.get("magerr"))
        if mjd is None or mag is None or (merr is not None and merr >= 1.0):
            continue
        filt = str(p.get("filter") or "").strip()
        props = resolve_bandpass(filt)
        a_ebv = props[1] if props is not None else 0.0
        mag0 = mag - a_ebv * ebv_val
        # 1 uJy = 1e-29 erg s^-1 cm^-2 Hz^-1 => m_AB = 23.9 - 2.5*log10(f_uJy)
        f_ujy = 10.0 ** (-0.4 * (mag0 - 23.9))
        e_ujy = f_ujy * 0.921034 * max(merr if merr and merr > 0 else 0.06, 0.03)
        by_band.setdefault(filt, []).append((mjd, f_ujy, e_ujy))

    best_precursor: dict[str, Any] | None = None
    best_rebright: dict[str, Any] | None = None

    for filt, pts in sorted(by_band.items()):
        if len(pts) < 8:
            continue
        pts.sort(key=lambda x: x[0])
        # Nightly inverse-variance weighted bins (1.0 d).
        binned: list[tuple[float, float, float]] = []
        grp = [pts[0]]
        for pt in pts[1:]:
            if pt[0] - grp[0][0] <= 1.0:
                grp.append(pt)
            else:
                ws = [1.0 / (e * e) for _, _, e in grp]
                wsum = sum(ws)
                binned.append(
                    (
                        sum(t * w for (t, _, _), w in zip(grp, ws)) / wsum,
                        sum(f * w for (_, f, _), w in zip(grp, ws)) / wsum,
                        math.sqrt(1.0 / wsum),
                    )
                )
                grp = [pt]
        ws = [1.0 / (e * e) for _, _, e in grp]
        wsum = sum(ws)
        binned.append(
            (
                sum(t * w for (t, _, _), w in zip(grp, ws)) / wsum,
                sum(f * w for (_, f, _), w in zip(grp, ws)) / wsum,
                math.sqrt(1.0 / wsum),
            )
        )
        if len(binned) < 6:
            continue

        pk_idx = max(range(len(binned)), key=lambda i: binned[i][1])
        t_pk, f_pk, _ = binned[pk_idx]

        # 1. Precursor search: find an early local maximum within the first 20 rest-frame
        # days (at least 12 d before the main peak) followed by a significant dip before
        # rising to a brighter main peak (avoids picking the rising wing of the main peak).
        t_first_band = binned[0][0]
        early_indices = [
            i
            for i in range(pk_idx - 1)
            if (binned[i][0] - t_first_band) / zp1 <= 20.0
            and (t_pk - binned[i][0]) / zp1 >= 12.0
        ]
        for pre_pk_i in early_indices:
            t_pre, f_pre, e_pre = binned[pre_pk_i]
            if f_pk < 1.35 * f_pre:
                continue
            between = [
                b
                for b in binned[pre_pk_i + 1 : pk_idx]
                if (b[0] - t_pre) >= 1.5 and (t_pk - b[0]) / zp1 >= 5.0
            ]
            if not between:
                continue
            dip_t, dip_f, dip_e = min(between, key=lambda x: x[1])
            sig_drop = (f_pre - dip_f) / math.hypot(e_pre, dip_e)
            if sig_drop >= 2.2 and dip_f <= 0.65 * f_pre:
                cand = {
                    "filter": filt,
                    "peak_mjd": round(t_pre, 2),
                    "peak_t_rest_days": round((t_pre - t0) / zp1, 2),
                    "dip_mjd": round(dip_t, 2),
                    "dip_t_rest_days": round((dip_t - t0) / zp1, 2),
                    "duration_rest_days": round(max((dip_t - t0) / zp1, 1.0), 1),
                    "lead_time_before_main_peak_rest_days": round(
                        (t_pk - t_pre) / zp1, 1
                    ),
                    "peak_flux_ujy": round(f_pre, 2),
                    "dip_flux_ujy": round(dip_f, 2),
                    "flux_ratio_to_main_peak": round(f_pre / f_pk, 3),
                    "significance_sigma": round(sig_drop, 1),
                }
                if (
                    best_precursor is None
                    or cand["significance_sigma"] > best_precursor["significance_sigma"]
                ):
                    best_precursor = cand

        # 2. Late-time rebrightening: post-peak trough followed by sustained rise >= 0.35 mag (>= 3 sigma).
        post = [b for b in binned[pk_idx + 1 :] if (b[0] - t_pk) / zp1 >= 50.0]
        if len(post) >= 4:
            for ti in range(len(post) - 2):
                tr_t, tr_f, tr_e = post[ti]
                later = [b for b in post[ti + 1 :] if (b[0] - tr_t) / zp1 >= 15.0]
                if len(later) < 2:
                    continue
                rb_t, rb_f, rb_e = max(later, key=lambda x: x[1])
                if rb_f <= tr_f * 1.38:  # >= 0.35 mag brightening
                    continue
                sig_rise = (rb_f - tr_f) / math.hypot(rb_e, tr_e)
                n_above = sum(1 for _, lf, _ in later if lf >= tr_f * 1.25)
                if sig_rise >= 3.0 and n_above >= 2:
                    amp_mag = 2.5 * math.log10(rb_f / tr_f)
                    cand_rb = {
                        "filter": filt,
                        "trough_mjd": round(tr_t, 2),
                        "onset_t_rest_days": round((tr_t - t0) / zp1, 1),
                        "peak_mjd": round(rb_t, 2),
                        "peak_t_rest_days": round((rb_t - t0) / zp1, 1),
                        "amplitude_mag": round(amp_mag, 2),
                        "significance_sigma": round(sig_rise, 1),
                    }
                    if (
                        best_rebright is None
                        or cand_rb["significance_sigma"]
                        > best_rebright["significance_sigma"]
                    ):
                        best_rebright = cand_rb
                    break

    result["precursor"] = best_precursor
    result["rebrightening"] = best_rebright
    return result


def render_precursor_flux_png(
    obj_id: str,
    detections: list[dict[str, Any]],
    substructure: dict[str, Any] | None,
    *,
    redshift: float | None = None,
    ebv: float | None = None,
    t0_mjd: float | None = None,
    resolve_bandpass: Callable[[str], tuple[float, float] | None],
) -> bytes | None:
    """Render an early-phase flux-space (uJy) light curve highlighting a detected precursor."""
    pre = (substructure or {}).get("precursor")
    if not pre or not detections:
        return None

    zp1 = (1.0 + redshift) if (redshift is not None and redshift > 0.0) else 1.0
    ebv_val = ebv if (ebv is not None and ebv > 0.0) else 0.0
    t0 = t0_mjd if t0_mjd is not None else min(float(p["mjd"]) for p in detections)
    t_max_rest = max(25.0, float(pre.get("dip_t_rest_days") or 12.0) + 15.0)

    by_f: dict[str, list[tuple[float, float, float]]] = {}
    for p in detections:
        mjd = _finite(p.get("mjd"))
        mag = _finite(p.get("mag"))
        merr = _finite(p.get("magerr"))
        if mjd is None or mag is None or (merr is not None and merr >= 1.0):
            continue
        t_rest = (mjd - t0) / zp1
        if not (-2.0 <= t_rest <= t_max_rest):
            continue
        filt = str(p.get("filter") or "").strip()
        props = resolve_bandpass(filt)
        a_ebv = props[1] if props is not None else 0.0
        f_ujy = 10.0 ** (-0.4 * (mag - a_ebv * ebv_val - 23.9))
        e_ujy = f_ujy * 0.921034 * max(merr if merr and merr > 0 else 0.06, 0.03)
        by_f.setdefault(filt, []).append((t_rest, f_ujy, e_ujy))

    if not by_f:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.6, 4.0), dpi=200)
    colors = ["#2ca02c", "#d62728", "#ff7f0e", "#1f77b4", "#9467bd", "#8c564b"]
    for idx, (filt, pts) in enumerate(sorted(by_f.items())):
        pts.sort(key=lambda x: x[0])
        c = colors[idx % len(colors)]
        ax.errorbar(
            [x[0] for x in pts],
            [x[1] for x in pts],
            yerr=[x[2] for x in pts],
            fmt="o",
            markersize=4.8,
            color=c,
            elinewidth=0.9,
            capsize=2.0,
            label=filt,
            alpha=0.88,
        )

    ax.axhline(0.0, color="#666666", linestyle="--", linewidth=0.8)
    ax.axvline(pre["peak_t_rest_days"], color="#444444", linestyle=":", linewidth=1.0)
    ax.annotate(
        f"Precursor peak ({pre['peak_t_rest_days']:.1f} d, {pre['significance_sigma']:.1f}$\\sigma$ dip)",
        xy=(pre["peak_t_rest_days"], pre["peak_flux_ujy"]),
        xytext=(12, 10),
        textcoords="offset points",
        fontsize=8.5,
        bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "#888888", "pad": 2.0},
    )
    ax.set_xlabel(
        r"Rest-frame days since first detection $t_{\mathrm{rest}}$ (d)", fontsize=10
    )
    ax.set_ylabel(r"Extinction-corrected $f_\nu$ ($\mu$Jy)", fontsize=10)
    ax.set_title(f"{obj_id} Early-Phase Optical Light Curve (Flux Space)", fontsize=11)
    ax.legend(fontsize=8.5, ncol=3, frameon=True, loc="upper left")
    ax.grid(True, linestyle=":", alpha=0.45)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 5. Host + Blackbody Spectral Decomposition & [O III] AGN Upper Limits
# ---------------------------------------------------------------------------


def _ccm89_a_lambda(lam_a: np.ndarray, ebv: float) -> np.ndarray:
    """Fast CCM89 (R_V=3.1) optical/UV extinction in magnitudes for dereddening."""
    if ebv <= 0.0:
        return np.zeros_like(lam_a, dtype=float)
    x = 1e4 / np.clip(lam_a, 1500.0, 30000.0)  # inverse microns
    # Smooth optical-UV approximation accurate to <0.05 mag across 3000-10000 A.
    y = x - 1.82
    a = (
        1.0
        + 0.17699 * y
        - 0.50447 * y**2
        - 0.02427 * y**3
        + 0.72085 * y**4
        + 0.01979 * y**5
        - 0.77530 * y**6
        + 0.32999 * y**7
    )
    b = (
        1.41338 * y
        + 2.28305 * y**2
        + 1.07233 * y**3
        - 5.38434 * y**4
        - 0.62251 * y**5
        + 5.30260 * y**6
        - 2.09002 * y**7
    )
    a_v = 3.1 * ebv
    return np.clip(a_v * (a + b / 3.1), 0.0, 20.0)


def _planck_f_lambda(lam_a: np.ndarray, temp_k: float) -> np.ndarray:
    x = np.clip(_HC_OVER_KB_ANG_K / (lam_a * temp_k), 1e-6, 650.0)
    x_piv = float(np.clip(_HC_OVER_KB_ANG_K / (5000.0 * temp_k), 1e-6, 650.0))
    log_b = (
        -5.0 * np.log(lam_a / 5000.0)
        - np.log(np.expm1(x))
        + math.log(math.expm1(x_piv))
    )
    return np.exp(np.clip(log_b, -500.0, 500.0))


def analyze_tde_spectroscopy(
    spectroscopy: list[dict[str, Any]],
    *,
    redshift: float | None,
    dl_mpc: float | None = None,
    first_mjd: float | None = None,
    ebv: float | None = None,
    annotations: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Perform host + blackbody spectral decomposition and [O III] 5007 AGN upper-limit check."""
    if not spectroscopy or redshift is None or redshift <= 0.0:
        return None

    from astropy.time import Time

    zp1 = 1.0 + redshift
    ebv_val = ebv if (ebv is not None and ebv > 0.0) else 0.0
    parsed: list[dict[str, Any]] = []
    for sp in spectroscopy:
        w = np.asarray(sp.get("wavelengths") or [], dtype=float)
        f = np.asarray(sp.get("fluxes") or [], dtype=float)
        if len(w) < 80 or len(w) != len(f):
            continue
        good = np.isfinite(w) & np.isfinite(f)
        if int(np.sum(good)) < 80:
            continue
        w, f = w[good], f[good]
        order = np.argsort(w)
        w, f = w[order], f[order]
        if w[0] > 5000.0 or w[-1] < 6000.0:
            continue
        # Galactic dereddening.
        if ebv_val > 0.0:
            f = f * (10.0 ** (0.4 * _ccm89_a_lambda(w, ebv_val)))
        sp_mjd = None
        if sp.get("observed_at"):
            try:
                sp_mjd = float(Time(str(sp["observed_at"])).mjd)
            except Exception:
                sp_mjd = None
        t_rest = (
            round((sp_mjd - first_mjd) / zp1, 1)
            if (sp_mjd is not None and first_mjd is not None)
            else None
        )
        parsed.append(
            {
                "id": sp.get("id"),
                "instrument": spec_instrument_name(sp),
                "observed_at": str(sp.get("observed_at") or "")[:10],
                "mjd": sp_mjd,
                "t_rest_days": t_rest,
                "type": str(sp.get("type") or "").lower(),
                "w_obs": w,
                "w_rest": w / zp1,
                "f_obs": f,
            }
        )

    if not parsed:
        return None
    parsed.sort(key=lambda x: x["mjd"] if x["mjd"] is not None else 0.0)

    # 1. Measure [O III] 5007 EW & flux / 3-sigma upper limit on the latest spectrum.
    oiii_limit_erg_s_cm2: float | None = None
    oiii_lum_limit_erg_s: float | None = None
    agn_bol_limit_erg_s: float | None = None
    oiii_ew_limit_a: float | None = None
    oiii_detected = False
    best_for_oiii = max(
        parsed, key=lambda x: (x["t_rest_days"] or 0.0, len(x["w_obs"]))
    )
    w_r = best_for_oiii["w_rest"]
    f_o = best_for_oiii["f_obs"]
    win = (w_r >= 4965.0) & (w_r <= 5050.0)
    if int(np.sum(win)) >= 15:
        xw, yw = w_r[win], f_o[win]
        sb = (np.abs(xw - 5006.8) >= 12.0) & (np.abs(xw - 5006.8) <= 40.0)
        core = np.abs(xw - 5006.8) <= 6.0
        if int(np.sum(sb)) >= 6 and int(np.sum(core)) >= 2:
            coeffs = np.polyfit(xw[sb] - 5006.8, yw[sb], 1)
            cont0 = float(coeffs[-1])
            resid_sb = yw[sb] - np.polyval(coeffs, xw[sb] - 5006.8)
            sigma_cont = 1.4826 * float(
                np.median(np.abs(resid_sb - np.median(resid_sb)))
            )
            resid_core = yw[core] - np.polyval(coeffs, xw[core] - 5006.8)
            dlam_obs = float(np.median(np.diff(xw))) * zp1
            f_line = float(np.sum(resid_core) * dlam_obs)
            # 3-sigma flux limit for a narrow line (FWHM ~ 300 km/s => sigma ~ 2.1 A rest).
            sig_line_obs = max(2.1 * zp1, dlam_obs)
            n_pix_eff = max(
                math.sqrt(2.0 * math.pi) * sig_line_obs / max(dlam_obs, 0.1), 1.0
            )
            f_err_1sig = sigma_cont * dlam_obs * math.sqrt(n_pix_eff)
            if f_err_1sig > 0 and math.isfinite(f_err_1sig):
                is_flux_calibrated = 1e-21 <= abs(cont0) <= 1e-11
                raw_lim = f_line if f_line > 3.0 * f_err_1sig else 3.0 * f_err_1sig
                if f_line > 3.0 * f_err_1sig:
                    oiii_detected = True
                if cont0 > 0:
                    oiii_ew_limit_a = round((raw_lim / zp1) / cont0, 2)
                if is_flux_calibrated:
                    oiii_limit_erg_s_cm2 = float(f"{raw_lim:.2e}")
                    if dl_mpc is not None and dl_mpc > 0:
                        dl_cm = dl_mpc * _MPC_TO_CM
                        oiii_lum_limit_erg_s = float(
                            f"{4.0 * math.pi * (dl_cm**2) * oiii_limit_erg_s_cm2:.2e}"
                        )
                        # Heckman et al. (2004): L_bol,AGN ~ 3500 * L_[O III].
                        agn_bol_limit_erg_s = float(
                            f"{3500.0 * oiii_lum_limit_erg_s:.2e}"
                        )

    # 2. Check AllWISE W1-W2 AGN color criterion (Stern et al. 2012: W1-W2 >= 0.8 -> AGN).
    w1_minus_w2 = None
    for ann in annotations or []:
        data = ann.get("data") if isinstance(ann, dict) else None
        if (
            isinstance(data, dict)
            and data.get("w1mpro") is not None
            and data.get("w2mpro") is not None
        ):
            w1, w2 = _finite(data.get("w1mpro")), _finite(data.get("w2mpro"))
            if w1 is not None and w2 is not None:
                w1_minus_w2 = round(w1 - w2, 3)
                break

    # 3. Host + blackbody spectral decomposition when a host template spectrum exists
    # (tagged type="host" OR a late-time spectrum at t_rest >= 220 d with >=2 earlier spectra).
    host_sp = next(
        (s for s in parsed if "host" in s["type"] or "galaxy" in s["type"]), None
    )
    if host_sp is None and len(parsed) >= 3:
        latest = parsed[-1]
        if latest["t_rest_days"] is not None and latest["t_rest_days"] >= 220.0:
            host_sp = latest

    decompositions: list[dict[str, Any]] = []
    if host_sp is not None:
        h_w, h_f = host_sp["w_rest"], host_sp["f_obs"]
        # Normalize host flux around 5500 A rest frame.
        h_ref = h_f[(h_w >= 5000.0) & (h_w <= 6000.0)]
        h_scale = (
            float(np.median(h_ref))
            if len(h_ref) >= 5
            else float(np.median(np.abs(h_f)))
        )
        if h_scale <= 0 or not math.isfinite(h_scale):
            h_scale = 1.0
        h_norm = h_f / h_scale

        candidates = [s for s in parsed if s is not host_sp]
        # Pick up to 4 phase-spaced epochs for decomposition.
        if len(candidates) > 4:
            idxs = sorted(
                {
                    0,
                    len(candidates) // 3,
                    (2 * len(candidates)) // 3,
                    len(candidates) - 1,
                }
            )
            candidates = [candidates[i] for i in idxs]

        t_grid = np.geomspace(7000.0, 50000.0, 28)
        broad_windows = (
            ("He II / Bowen", 4500.0, 4750.0),
            ("Hbeta", 4760.0, 4960.0),
            ("Halpha", 6400.0, 6720.0),
        )
        for sp in candidates:
            lo = max(float(sp["w_rest"][0]), float(h_w[0]), 3000.0)
            hi = min(float(sp["w_rest"][-1]), float(h_w[-1]), 7200.0)
            if hi - lo < 1500.0:
                continue
            grid = np.linspace(lo, hi, 450)
            y_data = np.interp(grid, sp["w_rest"], sp["f_obs"])
            y_host = np.interp(grid, h_w, h_norm)
            d_scale = (
                float(np.median(y_data[y_data > 0])) if np.any(y_data > 0) else 1.0
            )
            if d_scale <= 0 or not math.isfinite(d_scale):
                continue
            y_n = y_data / d_scale

            best_rss = float("inf")
            best_params = (0.0, 0.0, 20000.0, np.zeros_like(grid))
            for temp_k in t_grid:
                bb = _planck_f_lambda(grid, float(temp_k))
                A = np.column_stack([y_host, bb])
                # Simple 2-var non-negative least squares (check interior + boundaries).
                try:
                    c, _, _, _ = np.linalg.lstsq(A, y_n, rcond=None)
                except np.linalg.LinAlgError:
                    continue
                if c[0] < 0 or c[1] < 0:
                    c0 = max(
                        0.0,
                        float(np.dot(y_host, y_n) / max(np.dot(y_host, y_host), 1e-12)),
                    )
                    c1 = max(0.0, float(np.dot(bb, y_n) / max(np.dot(bb, bb), 1e-12)))
                    r0 = float(np.sum((y_n - c0 * y_host) ** 2))
                    r1 = float(np.sum((y_n - c1 * bb) ** 2))
                    c = np.array([c0, 0.0]) if r0 <= r1 else np.array([0.0, c1])
                model = c[0] * y_host + c[1] * bb
                rss = float(np.sum((y_n - model) ** 2))
                if rss < best_rss:
                    best_rss = rss
                    best_params = (float(c[0]), float(c[1]), float(temp_k), model)

            c_host, c_bb, t_best, model = best_params
            resid = y_n - model
            rms = float(np.sqrt(np.mean(resid**2)))
            mad_sig = max(
                1.4826 * float(np.median(np.abs(resid - np.median(resid)))), 1e-4
            )

            max_broad_snr = 0.0
            for _, w0, w1 in broad_windows:
                m = (grid >= w0) & (grid <= w1)
                if int(np.sum(m)) >= 8:
                    # Mean positive residual over broad line window normalized by MAD/sqrt(N_eff).
                    excess = float(np.median(resid[m]))
                    snr_w = excess / (
                        mad_sig / math.sqrt(max(int(np.sum(m)) / 6.0, 1.0))
                    )
                    max_broad_snr = max(max_broad_snr, snr_w)

            decompositions.append(
                {
                    "observed_at": sp["observed_at"],
                    "instrument": sp["instrument"],
                    "t_rest_days": sp["t_rest_days"],
                    "bb_temperature_k": round(t_best, 0),
                    "host_fraction_5000a": round(
                        float(
                            (c_host * np.interp(5000.0, grid, y_host))
                            / max(float(np.interp(5000.0, grid, model)), 1e-9)
                        ),
                        3,
                    ),
                    "residual_rms": round(rms, 4),
                    "max_broad_line_snr": round(max_broad_snr, 2),
                    "featureless": max_broad_snr < 4.5,
                    "_plot_grid": grid.tolist(),
                    "_plot_data": y_n.tolist(),
                    "_plot_host": (c_host * y_host).tolist(),
                    "_plot_bb": (c_bb * _planck_f_lambda(grid, t_best)).tolist(),
                    "_plot_model": model.tolist(),
                }
            )

    is_featureless = (
        all(d["featureless"] for d in decompositions) if decompositions else None
    )
    return {
        "host_template_epoch": (
            f"{host_sp['instrument']} {host_sp['observed_at']}"
            + (
                f" (+{host_sp['t_rest_days']:.0f} d)"
                if host_sp["t_rest_days"] is not None
                else ""
            )
            if host_sp is not None
            else None
        ),
        "is_featureless": is_featureless,
        "oiii_5007_detected": oiii_detected,
        "oiii_5007_ew_limit_a": oiii_ew_limit_a,
        "oiii_5007_flux_limit_erg_s_cm2": oiii_limit_erg_s_cm2,
        "oiii_5007_lum_limit_erg_s": oiii_lum_limit_erg_s,
        "agn_bol_lum_limit_erg_s": agn_bol_limit_erg_s,
        "wise_w1_minus_w2": w1_minus_w2,
        "radiative_agn_ruled_out": (
            (not oiii_detected)
            and (w1_minus_w2 is None or w1_minus_w2 < 0.8)
            and (agn_bol_limit_erg_s is None or agn_bol_limit_erg_s < 1e44)
        ),
        "decompositions": [
            {k: v for k, v in d.items() if not k.startswith("_plot_")}
            for d in decompositions
        ],
        "_plot_decompositions": decompositions,
    }


def render_host_decomposition_png(
    obj_id: str,
    tde_spec: dict[str, Any] | None,
) -> bytes | None:
    """Render stacked host + blackbody spectral decomposition panels (Yao et al. Fig. 6)."""
    decomps = (tde_spec or {}).get("_plot_decompositions") or []
    if not decomps:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = len(decomps)
    fig, axes = plt.subplots(
        n, 1, sharex=True, figsize=(7.8, max(3.4, 1.9 * n + 0.8)), dpi=200
    )
    if n == 1:
        axes = [axes]
    plt.subplots_adjust(hspace=0.10)

    for idx, d in enumerate(decomps):
        ax = axes[idx]
        g = np.array(d["_plot_grid"])
        ax.plot(
            g,
            d["_plot_data"],
            color="#111111",
            lw=0.8,
            label="Data" if idx == 0 else None,
        )
        ax.plot(
            g,
            d["_plot_host"],
            color="#888888",
            lw=0.9,
            alpha=0.85,
            label="Host template" if idx == 0 else None,
        )
        ax.plot(
            g,
            d["_plot_bb"],
            color="#1f77b4",
            lw=0.9,
            ls="--",
            label="Blackbody" if idx == 0 else None,
        )
        ax.plot(
            g,
            d["_plot_model"],
            color="#d62728",
            lw=1.0,
            alpha=0.9,
            label="Host + BB" if idx == 0 else None,
        )
        for lw_line in (4686.0, 4861.3, 6562.8):
            if g[0] < lw_line < g[-1]:
                ax.axvline(lw_line, color="#aaaaaa", ls=":", lw=0.7)
        ph = (
            f"+{d['t_rest_days']:.0f} d"
            if d.get("t_rest_days") is not None
            else d["observed_at"]
        )
        tag = f"{d['instrument']} {ph} ($T_{{\\mathrm{{bb}}}}={d['bb_temperature_k']:.0f}$ K)"
        ax.text(
            0.98,
            0.88,
            tag,
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=8.2,
            bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none", "pad": 1.2},
        )
        ax.set_ylabel("Scaled $f_\\lambda$", fontsize=8.5)
        ax.grid(True, ls=":", alpha=0.35)
        ax.tick_params(labelsize=8.5)

    axes[0].legend(fontsize=8.0, ncol=4, loc="upper left", frameon=True)
    axes[0].set_title(f"{obj_id} Host + Blackbody Spectral Decomposition", fontsize=11)
    axes[-1].set_xlabel(r"Rest-frame Wavelength ($\mathrm{\AA}$)", fontsize=10)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 6. SMBH Mass, Hills Mass & Eddington Ratio Diagnostics
# ---------------------------------------------------------------------------


def compute_smbh_diagnostics(
    *,
    source: dict[str, Any] | None = None,
    annotations: list[dict[str, Any]] | None = None,
    host_properties: dict[str, Any] | None = None,
    peak_l_bol_erg_s: float | None = None,
) -> dict[str, Any] | None:
    """Compute M_BH scaling relations (Kormendy & Ho 2013; Yao et al. 2023),
    Hills mass spin check, gravitational radius r_g, and Eddington ratio."""
    props: dict[str, Any] = {}
    if isinstance(source, dict) and isinstance(source.get("host"), dict):
        props.update(source["host"])
    for ann in annotations or []:
        if isinstance(ann, dict) and isinstance(ann.get("data"), dict):
            for k in (
                "sigma_star",
                "sigma_star_km_s",
                "veldisp",
                "log_m_gal",
                "log_mstar",
                "m_gal",
            ):
                if k in ann["data"] and k not in props:
                    props[k] = ann["data"][k]
    if isinstance(host_properties, dict):
        props.update(host_properties)

    sigma_star = _finite(
        props.get("sigma_star_km_s") or props.get("sigma_star") or props.get("veldisp")
    )
    sigma_err = (
        _finite(props.get("sigma_star_err_km_s") or props.get("sigma_star_err")) or 0.0
    )
    log_m_gal = _finite(props.get("log_m_gal") or props.get("log_mstar"))
    if log_m_gal is None:
        m_gal_lin = _finite(props.get("m_gal"))
        if m_gal_lin is not None and m_gal_lin > 0:
            log_m_gal = math.log10(m_gal_lin)
    log_m_gal_err = _finite(props.get("log_m_gal_err")) or 0.10

    if sigma_star is None and log_m_gal is None:
        return None

    out: dict[str, Any] = {}
    log_mbh_primary: float | None = None
    log_mbh_err: float | None = None

    # Kormendy & Ho (2013) Eq. 7: log(M_BH/M_sun) = 8.49 + 4.38 * log10(sigma_* / 200 km/s)
    if sigma_star is not None and sigma_star > 20.0:
        log_mbh_sig = 8.49 + 4.38 * math.log10(sigma_star / 200.0)
        meas_err = (
            (4.38 * sigma_err / (sigma_star * math.log(10.0))) if sigma_err > 0 else 0.0
        )
        err_sig = math.hypot(0.29, meas_err)
        out["sigma_star_km_s"] = round(sigma_star, 1)
        out["log_mbh_sigma"] = round(log_mbh_sig, 2)
        out["log_mbh_sigma_err"] = round(err_sig, 2)
        log_mbh_primary, log_mbh_err = log_mbh_sig, err_sig

    # Yao et al. (2023) Eq. 5: log(M_BH/M_sun) = 7.00 + 1.59 * (log M_gal - 10.25)
    if log_m_gal is not None and 7.0 <= log_m_gal <= 13.0:
        log_mbh_mgal = 7.00 + 1.59 * (log_m_gal - 10.25)
        err_mgal = math.hypot(0.37, 1.59 * log_m_gal_err)
        out["log_m_gal"] = round(log_m_gal, 2)
        out["log_mbh_mgal"] = round(log_mbh_mgal, 2)
        out["log_mbh_mgal_err"] = round(err_mgal, 2)
        if log_mbh_primary is None:
            log_mbh_primary, log_mbh_err = log_mbh_mgal, err_mgal

    if log_mbh_primary is None:
        return None

    mbh_msun = 10.0**log_mbh_primary
    r_g_cm = _G_CGS * (mbh_msun * _M_SUN_G) / (_C_CGS**2)
    r_t_solar_cm = _R_SUN_CM * (mbh_msun ** (1.0 / 3.0))
    l_edd = 1.26e38 * mbh_msun

    out["log_mbh_adopted"] = round(log_mbh_primary, 2)
    out["log_mbh_adopted_err"] = round(log_mbh_err or 0.35, 2)
    out["r_g_cm"] = float(f"{r_g_cm:.2e}")
    out["r_t_solar_cm"] = float(f"{r_t_solar_cm:.2e}")
    out["l_edd_erg_s"] = float(f"{l_edd:.2e}")
    # Hills mass for solar-type star: ~1.1e8 M_sun (a=0 Schwarzschild), ~7e8 M_sun (a~1 Kerr).
    out["exceeds_schwarzschild_hills_mass"] = bool(mbh_msun > 1.1e8)
    out["requires_high_spin_or_evolved_star"] = bool(mbh_msun > 1.1e8)

    if peak_l_bol_erg_s is not None and peak_l_bol_erg_s > 0:
        lam_edd = peak_l_bol_erg_s / l_edd
        out["peak_lambda_edd"] = round(lam_edd, 4)
        out["below_state_transition_threshold"] = bool(lam_edd <= 0.05)

    return out


# ---------------------------------------------------------------------------
# 7. X-Ray Variability, Spectral State, Broadband L_bol & Fundamental Plane
# ---------------------------------------------------------------------------


def compute_xray_radio_tde_diagnostics(
    photometry: list[dict[str, Any]],
    *,
    redshift: float | None = None,
    dl_mpc: float | None = None,
    bb_evolution: dict[str, Any] | None = None,
    smbh: dict[str, Any] | None = None,
    classify_regime: Callable[[str], str],
    resolve_bandpass: Callable[[str], tuple[float, float] | None],
    phot_flux_cgs: Callable[[dict[str, Any]], tuple[float | None, float | None, bool]],
) -> dict[str, Any] | None:
    """Compute TDE-focused X-ray variability, photon-index state, broadband EUV-bridged
    L_bol, Fundamental Plane radio prediction, and Swift J1644 off-axis jet check."""
    zp1 = (1.0 + redshift) if (redshift is not None and redshift > 0.0) else 1.0
    dl_cm = (dl_mpc * _MPC_TO_CM) if (dl_mpc is not None and dl_mpc > 0.0) else None
    lum_fac = (4.0 * math.pi * dl_cm * dl_cm) if dl_cm is not None else None

    xray_dets: list[dict[str, Any]] = []
    radio_pts: list[dict[str, Any]] = []
    gammas: list[float] = []

    for p in photometry:
        mjd = _finite(p.get("mjd"))
        if mjd is None:
            continue
        filt = str(p.get("filter") or "").strip()
        regime = classify_regime(filt)
        if regime not in ("xray", "radio"):
            continue
        props = resolve_bandpass(filt)
        if props is None:
            continue
        freq_hz = _C_CGS / (props[0] * 1e-8)
        f_nu, f_nu_err, is_limit = phot_flux_cgs(p)
        if f_nu is None or f_nu <= 0:
            continue
        nu_f_nu = freq_hz * f_nu
        nu_f_nu_err = (freq_hz * f_nu_err) if f_nu_err is not None else None
        nu_l_nu = (lum_fac * nu_f_nu) if lum_fac is not None else None
        gamma = _finite(p.get("photon_index") or p.get("gamma"))
        if gamma is not None:
            gammas.append(gamma)
        rec = {
            "mjd": mjd,
            "filter": filt,
            "freq_hz": freq_hz,
            "nu_f_nu": nu_f_nu,
            "nu_f_nu_err": nu_f_nu_err,
            "nu_l_nu": nu_l_nu,
            "is_limit": is_limit,
            "gamma": gamma,
        }
        if regime == "xray" and not is_limit:
            xray_dets.append(rec)
        elif regime == "radio":
            radio_pts.append(rec)

    if not xray_dets and not radio_pts:
        return None

    out: dict[str, Any] = {}

    # 1. Short-timescale X-ray variability (Yao et al. §3.4.6): dt_obs < 2 d, sigma > 3, ratio >= 2.
    xray_dets.sort(key=lambda x: x["mjd"])
    var_events: list[dict[str, Any]] = []
    for i in range(len(xray_dets)):
        for j in range(i + 1, len(xray_dets)):
            dt_obs = xray_dets[j]["mjd"] - xray_dets[i]["mjd"]
            if dt_obs <= 0.0 or dt_obs >= 2.0:
                continue
            f1, e1 = xray_dets[i]["nu_f_nu"], xray_dets[i]["nu_f_nu_err"]
            f2, e2 = xray_dets[j]["nu_f_nu"], xray_dets[j]["nu_f_nu_err"]
            if e1 is None or e2 is None or (e1 <= 0 and e2 <= 0):
                continue
            ratio = max(f1 / f2, f2 / f1)
            sig = abs(f2 - f1) / math.hypot(e1, e2)
            if sig >= 3.0 and ratio >= 2.0:
                dt_rest = dt_obs / zp1
                var_events.append(
                    {
                        "mjd": round(
                            0.5 * (xray_dets[i]["mjd"] + xray_dets[j]["mjd"]), 3
                        ),
                        "dt_rest_days": round(dt_rest, 4),
                        "dt_rest_hours": round(dt_rest * 24.0, 2),
                        "flux_ratio": round(ratio, 2),
                        "significance_sigma": round(sig, 1),
                    }
                )
    if var_events:
        fastest = min(var_events, key=lambda v: v["dt_rest_days"])
        r_x_cm = _C_CGS * (fastest["dt_rest_days"] * 86400.0)
        var_summary: dict[str, Any] = {
            "n_rapid_events": len(var_events),
            "min_dt_rest_hours": fastest["dt_rest_hours"],
            "min_dt_rest_days": fastest["dt_rest_days"],
            "max_flux_ratio": fastest["flux_ratio"],
            "significance_sigma": fastest["significance_sigma"],
            "r_x_upper_limit_cm": float(f"{r_x_cm:.2e}"),
        }
        if smbh and smbh.get("r_g_cm"):
            var_summary["r_x_upper_limit_rg"] = round(r_x_cm / float(smbh["r_g_cm"]), 1)
        out["xray_variability"] = var_summary

    # 2. X-ray spectral state classification from photon index Gamma.
    if gammas:
        g_med = float(np.median(gammas))
        state = (
            "soft"
            if g_med > 4.0
            else ("intermediate" if g_med > 2.5 else "hard/coronal")
        )
        out["xray_spectral_state"] = {
            "n_epochs": len(gammas),
            "gamma_min": round(min(gammas), 2),
            "gamma_max": round(max(gammas), 2),
            "gamma_median": round(g_med, 2),
            "state": state,
        }

    # 3. Broadband UV-EUV-X-ray L_bol (Yao et al. §3.8) at peak BB epoch.
    if bb_evolution and bb_evolution.get("peak_luminosity_erg_s") and xray_dets:
        pk_mjd = bb_evolution["peak_mjd"]
        near_x = min(xray_dets, key=lambda x: abs(x["mjd"] - pk_mjd))
        if abs(near_x["mjd"] - pk_mjd) <= 30.0 and near_x["nu_l_nu"] is not None:
            l_uv = float(bb_evolution["peak_luminosity_erg_s"])
            l_x = float(near_x["nu_l_nu"])
            # Power-law bridge across EUV gap (10^15.5 to 10^17 Hz): ~geometric mean * ln(10^1.5).
            l_euv = math.sqrt(max(l_uv * l_x, 0.0)) * 0.5
            l_bol_bb_x = l_uv + l_euv + l_x
            bb_x: dict[str, Any] = {
                "mjd": round(pk_mjd, 2),
                "l_uv_opt_erg_s": float(f"{l_uv:.2e}"),
                "l_x_erg_s": float(f"{l_x:.2e}"),
                "l_bol_broadband_erg_s": float(f"{l_bol_bb_x:.2e}"),
            }
            if smbh and smbh.get("l_edd_erg_s"):
                bb_x["lambda_edd_broadband"] = round(
                    l_bol_bb_x / float(smbh["l_edd_erg_s"]), 4
                )
            out["broadband_bolometric"] = bb_x

    # 4. Black Hole Fundamental Plane (Gultekin et al. 2019) & Swift J1644 radio jet check.
    if radio_pts and lum_fac is not None:
        deepest_lim = min(
            (r for r in radio_pts if r["nu_l_nu"] is not None),
            key=lambda r: r["nu_l_nu"],
            default=None,
        )
        if deepest_lim is not None:
            l_r_obs = float(deepest_lim["nu_l_nu"])
            # Swift J1644+57 off-axis jet radio models exceed ~3e39 erg/s around 0.2-1 yr.
            rad_check: dict[str, Any] = {
                "deepest_radio_lum_erg_s": float(f"{l_r_obs:.2e}"),
                "is_upper_limit": deepest_lim["is_limit"],
                "j1644_like_jet_disfavored": bool(l_r_obs < 3.0e39),
            }
            if xray_dets and smbh and smbh.get("log_mbh_adopted") is not None:
                pk_x = max(
                    (x for x in xray_dets if x["nu_l_nu"] is not None),
                    key=lambda x: x["nu_l_nu"],
                    default=None,
                )
                if pk_x is not None and pk_x["nu_l_nu"] > 0:
                    # Gultekin et al. (2019): log L_R = 0.55*log L_X + 1.09*log M_BH + 7.42
                    log_lx = math.log10(pk_x["nu_l_nu"])
                    log_mbh = float(smbh["log_mbh_adopted"])
                    log_lr_fp = 0.55 * log_lx + 1.09 * log_mbh + 7.42
                    rad_check["fp_predicted_log_lr"] = round(log_lr_fp, 2)
                    rad_check["observed_log_lr"] = round(math.log10(l_r_obs), 2)
                    rad_check["fp_tension_sigma"] = round(
                        (log_lr_fp - math.log10(l_r_obs)) / 0.72, 1
                    )
            out["radio_jet_constraints"] = rad_check

    return out if out else None


# ---------------------------------------------------------------------------
# 8. Featureless TDE Population Comparison & Bootstrap Bimodality + Multi-Source
# ---------------------------------------------------------------------------

# Curated benchmark ZTF TDE sample (Hammerstein et al. 2023; Yao et al. 2023, 2025;
# Zhu et al. 2025): (name, subtype, log_mbh, log_l_bb, log_r_bb).
TDE_COMPARISON_SAMPLE: tuple[tuple[str, str, float, float, float], ...] = (
    # Featureless luminous subclass
    ("AT2018jbv", "TDE-featureless", 7.8, 44.95, 15.32),
    ("AT2020acka", "TDE-featureless", 8.2, 45.25, 15.28),
    ("AT2020qhs", "TDE-featureless", 8.0, 44.75, 15.22),
    ("AT2020riz", "TDE-featureless", 7.6, 44.82, 15.20),
    ("AT2020ysg", "TDE-featureless", 8.4, 44.78, 15.25),
    ("AT2021axu", "TDE-featureless", 7.4, 44.90, 15.25),
    ("AT2021yzv", "TDE-featureless", 7.8, 44.72, 15.18),
    ("AT2022hvp", "TDE-featureless", 8.1, 45.10, 15.30),
    # Featureless subluminous / compact-photosphere subclass
    ("AT2019wzc", "TDE-featureless", 6.5, 43.25, 14.35),
    ("AT2020ohl", "TDE-featureless", 7.6, 43.35, 14.42),
    ("AT2021ehb", "TDE-featureless", 7.2, 43.45, 14.48),
    ("AT2022gri", "TDE-featureless", 7.7, 43.55, 14.45),
    # TDE-H+He representative sample
    ("AT2018zr", "TDE-H", 6.8, 43.85, 15.05),
    ("AT2019azh", "TDE-H+He", 6.4, 44.30, 15.05),
    ("AT2019dsg", "TDE-H+He", 6.7, 44.35, 14.90),
    ("AT2019qiz", "TDE-H+He", 6.2, 43.65, 14.80),
    ("AT2020ddv", "TDE-He", 7.3, 44.20, 14.85),
    ("AT2020mot", "TDE-H+He", 6.7, 43.95, 14.95),
    ("AT2020ocn", "TDE-He", 6.4, 43.60, 14.55),
    ("AT2020wey", "TDE-H+He", 5.8, 43.10, 14.50),
    ("AT2021nwa", "TDE-H+He", 7.2, 43.75, 14.70),
)


def _kmeans_1d_two_clusters(x: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Exact optimal 1D 2-means split (minimizing within-cluster SSE) + silhouette & Cohen's d."""
    xs = np.sort(x)
    n = len(xs)
    best_sse = float("inf")
    best_k = 1
    for k in range(1, n):
        c1, c2 = xs[:k], xs[k:]
        sse = float(np.sum((c1 - np.mean(c1)) ** 2) + np.sum((c2 - np.mean(c2)) ** 2))
        if sse < best_sse:
            best_sse = sse
            best_k = k
    c1, c2 = xs[:best_k], xs[best_k:]
    if len(c1) < 2 or len(c2) < 2:
        return np.zeros(n, dtype=int), 0.0, 0.0

    # Silhouette score
    sils = []
    for i in range(n):
        own = c1 if i < best_k else c2
        other = c2 if i < best_k else c1
        a = float(np.sum(np.abs(own - xs[i]))) / max(len(own) - 1, 1)
        b = float(np.mean(np.abs(other - xs[i])))
        sils.append((b - a) / max(a, b, 1e-12))
    sil = float(np.mean(sils))

    # Cohen's d
    v1, v2 = float(np.var(c1, ddof=1)), float(np.var(c2, ddof=1))
    pooled = math.sqrt(((len(c1) - 1) * v1 + (len(c2) - 1) * v2) / max(n - 2, 1))
    cohen_d = abs(float(np.mean(c2) - np.mean(c1))) / max(pooled, 1e-12)
    labels = np.array([0] * best_k + [1] * (n - best_k))
    return labels, sil, cohen_d


def run_bimodality_bootstrap(
    values: list[float],
    *,
    sigma: float = 0.05,
    n_boot: int = 400,
    seed: int = 42,
) -> dict[str, Any]:
    """Bootstrap 2-means bimodality test (Yao et al. §4.1: silhouette > 0.7 & Cohen's d > 3.0)."""
    arr = np.asarray([v for v in values if math.isfinite(v)], dtype=float)
    if len(arr) < 5:
        return {"n": len(arr), "bimodal_fraction": None, "is_bimodal": False}
    rng = np.random.default_rng(seed)
    passed = 0
    sils, ds = [], []
    for _ in range(n_boot):
        sample = rng.choice(arr, size=len(arr), replace=True) + rng.normal(
            0.0, sigma, size=len(arr)
        )
        _, sil, cd = _kmeans_1d_two_clusters(sample)
        sils.append(sil)
        ds.append(cd)
        if sil > 0.7 and cd > 3.0:
            passed += 1
    frac = passed / n_boot
    return {
        "n": int(len(arr)),
        "bimodal_fraction": round(frac, 3),
        "median_silhouette": round(float(np.median(sils)), 3),
        "median_cohen_d": round(float(np.median(ds)), 2),
        "is_bimodal": frac >= 0.80,
    }


def render_tde_population_png(
    target_entries: list[dict[str, Any]],
    *,
    comparison_sample: tuple[
        tuple[str, str, float, float, float], ...
    ] = TDE_COMPARISON_SAMPLE,
) -> bytes | None:
    """Render a 2-panel TDE population comparison (L_bb vs M_BH and L_bb vs R_bb, Yao et al. Fig. 12)."""
    valid_targets = [
        t
        for t in target_entries
        if t.get("log_l_bb") is not None
        and (t.get("log_r_bb") is not None or t.get("log_mbh") is not None)
    ]
    if not valid_targets:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(1, 2, sharey=True, figsize=(10.2, 4.6), dpi=200)
    styles = {
        "TDE-H": ("#1f77b4", "o"),
        "TDE-H+He": ("#2ca02c", "s"),
        "TDE-He": ("#ff7f0e", "^"),
        "TDE-featureless": ("#d62728", "D"),
    }

    for subtype, (col, mk) in styles.items():
        pts = [r for r in comparison_sample if r[1] == subtype]
        if not pts:
            continue
        ax1.scatter(
            [r[2] for r in pts],
            [r[3] for r in pts],
            c=col,
            marker=mk,
            s=42,
            alpha=0.72,
            label=subtype,
        )
        ax2.scatter(
            [r[4] for r in pts],
            [r[3] for r in pts],
            c=col,
            marker=mk,
            s=42,
            alpha=0.72,
            label=subtype,
        )

    # Constant blackbody temperature lines on Panel 2: L = 4*pi*R^2*sigma*T^4.
    log_r_grid = np.linspace(14.1, 15.6, 50)
    for t_val in (1e4, 2e4, 3e4, 5e4):
        log_l_line = (
            math.log10(4.0 * math.pi * _SIGMA_SB_CGS * (t_val**4)) + 2.0 * log_r_grid
        )
        ax2.plot(log_r_grid, log_l_line, ls=":", color="#888888", lw=0.8, alpha=0.7)

    for idx, t in enumerate(valid_targets):
        lbl = t.get("label") or t.get("obj_id") or f"Target {idx + 1}"
        if t.get("log_mbh") is not None:
            ax1.scatter(
                [t["log_mbh"]],
                [t["log_l_bb"]],
                marker="*",
                s=240,
                facecolor="#ffca28",
                edgecolor="#b71c1c",
                lw=1.2,
                zorder=6,
            )
            ax1.annotate(
                lbl,
                (t["log_mbh"], t["log_l_bb"]),
                xytext=(6, 4),
                textcoords="offset points",
                fontsize=8.5,
                fontweight="bold",
            )
        if t.get("log_r_bb") is not None:
            ax2.scatter(
                [t["log_r_bb"]],
                [t["log_l_bb"]],
                marker="*",
                s=240,
                facecolor="#ffca28",
                edgecolor="#b71c1c",
                lw=1.2,
                zorder=6,
            )
            ax2.annotate(
                lbl,
                (t["log_r_bb"], t["log_l_bb"]),
                xytext=(6, 4),
                textcoords="offset points",
                fontsize=8.5,
                fontweight="bold",
            )

    ax1.set_xlabel(r"$\log_{10}(M_{\mathrm{BH}} / M_\odot)$", fontsize=10)
    ax2.set_xlabel(r"$\log_{10}(R_{\mathrm{bb,peak}} / \mathrm{cm})$", fontsize=10)
    ax1.set_ylabel(
        r"$\log_{10}(L_{\mathrm{bb,peak}} / \mathrm{erg\,s^{-1}})$", fontsize=10
    )
    ax1.set_xlim(5.4, 9.2)
    ax2.set_xlim(14.1, 15.6)
    ax1.set_ylim(42.8, 45.6)
    ax1.legend(fontsize=8.2, frameon=True, loc="upper left")
    ax1.grid(True, ls=":", alpha=0.4)
    ax2.grid(True, ls=":", alpha=0.4)
    fig.suptitle("TDE Peak Blackbody Luminosity Landscape", fontsize=11.5)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def build_multi_source_comparison(
    source_facts_list: list[dict[str, Any]],
    *,
    title: str | None = None,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
) -> dict[str, Any]:
    """Assemble a comparative multi-source Valency paper package (LaTeX + figures + facts).

    Produces a side-by-side comparison table across all supplied sources, a TDE
    population landscape figure, and a bootstrap bimodality test when TDEs are present.
    """
    from skyportal.utils.valency import build_valency_tarball, escape_latex

    if len(source_facts_list) < 2:
        raise ValueError("build_multi_source_comparison requires at least 2 sources.")

    names = [f.get("tns_name") or f["obj_id"] for f in source_facts_list]
    paper_title = title or ("Comparative Analysis of " + " and ".join(names))

    # Build TDE population targets & run bootstrap bimodality test on TDE-featureless.
    pop_targets = []
    for f in source_facts_list:
        diag = f.get("diagnostics") or {}
        bb = diag.get("blackbody_evolution") or {}
        smbh = f.get("smbh") or {}
        pop_targets.append(
            {
                "obj_id": f["obj_id"],
                "label": f.get("tns_name") or f["obj_id"],
                "log_mbh": smbh.get("log_mbh_adopted"),
                "log_l_bb": bb.get("peak_log_l_bb"),
                "log_r_bb": bb.get("peak_log_r_bb"),
            }
        )

    feat_l = [r[3] for r in TDE_COMPARISON_SAMPLE if r[1] == "TDE-featureless"] + [
        t["log_l_bb"] for t in pop_targets if t.get("log_l_bb") is not None
    ]
    feat_r = [r[4] for r in TDE_COMPARISON_SAMPLE if r[1] == "TDE-featureless"] + [
        t["log_r_bb"] for t in pop_targets if t.get("log_r_bb") is not None
    ]
    bimodality = {
        "TDE-featureless_log_l_bb": run_bimodality_bootstrap(feat_l, sigma=0.05),
        "TDE-featureless_log_r_bb": run_bimodality_bootstrap(feat_r, sigma=0.02),
    }
    pop_png = render_tde_population_png(pop_targets)

    # Render concise multi-source LaTeX document.
    auth_str = (
        r" \and ".join(
            escape_latex(
                f"{a.get('given_names', '')} {a.get('family_name', '')}".strip()
            )
            for a in (authors or [])
        )
        or "SkyPortal Collaboration"
    )
    cols = "l" + "c" * len(source_facts_list)
    header = " & ".join(["Parameter"] + [escape_latex(n) for n in names]) + r" \\"

    def _row(label: str, vals: list[str]) -> str:
        return " & ".join([label] + [escape_latex(v) for v in vals]) + r" \\"

    rows = [
        _row("ZTF / Object ID", [str(f["obj_id"]) for f in source_facts_list]),
        _row(
            "Redshift $z$",
            [
                f"{f['redshift']:.4f}" if f.get("redshift") is not None else "--"
                for f in source_facts_list
            ],
        ),
        _row(
            "$M_{\\mathrm{peak}}$ (AB mag)",
            [
                f"{f['peak_abs_mag']:.2f}"
                if f.get("peak_abs_mag") is not None
                else "--"
                for f in source_facts_list
            ],
        ),
        _row(
            "$t_{1/2,\\mathrm{rest}}$ (d)",
            [
                f"{((f.get('diagnostics') or {}).get('characteristic_duration') or {}).get('t_half_rest_days', '--')}"
                for f in source_facts_list
            ],
        ),
        _row(
            "$\\log(L_{\\mathrm{bb,peak}}/\\mathrm{erg\\,s^{-1}})$",
            [
                f"{((f.get('diagnostics') or {}).get('blackbody_evolution') or {}).get('peak_log_l_bb', '--')}"
                for f in source_facts_list
            ],
        ),
        _row(
            "$T_{\\mathrm{bb,peak}}$ (K)",
            [
                f"{((f.get('diagnostics') or {}).get('blackbody_evolution') or {}).get('peak_temperature_k', '--')}"
                for f in source_facts_list
            ],
        ),
        _row(
            "$\\log(M_{\\mathrm{BH}}/M_\\odot)$",
            [
                f"{(f.get('smbh') or {}).get('log_mbh_adopted', '--')}"
                for f in source_facts_list
            ],
        ),
        _row(
            "Optical Precursor",
            [
                "Yes"
                if ((f.get("diagnostics") or {}).get("substructure") or {}).get(
                    "precursor"
                )
                else "No"
                for f in source_facts_list
            ],
        ),
        _row(
            "Late Rebrightening",
            [
                "Yes"
                if ((f.get("diagnostics") or {}).get("substructure") or {}).get(
                    "rebrightening"
                )
                else "No"
                for f in source_facts_list
            ],
        ),
    ]

    tex_lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{amsmath,amssymb,booktabs,graphicx}",
        rf"\title{{{escape_latex(paper_title)}}}",
        rf"\author{{{auth_str}}}",
        r"\date{\today}",
        r"\begin{document}",
        r"\maketitle",
        r"\section{Comparative Summary}",
        r"\begin{table}[htbp]",
        r"\centering",
        r"\caption{Comparative properties of the target transients.}",
        rf"\begin{{tabular}}{{{cols}}}",
        r"\toprule",
        header,
        r"\midrule",
        *rows,
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table}",
    ]
    if pop_png is not None:
        l_pct = 100.0 * (
            bimodality["TDE-featureless_log_l_bb"].get("bimodal_fraction") or 0.0
        )
        r_pct = 100.0 * (
            bimodality["TDE-featureless_log_r_bb"].get("bimodal_fraction") or 0.0
        )
        tex_lines.extend(
            [
                r"\section{Population Landscape and Bimodality}",
                rf"Bootstrap 2-means bimodality testing on the featureless TDE sample yields "
                rf"passing fractions of {l_pct:.1f}\% "
                rf"in $\log L_{{\mathrm{{bb}}}}$ and "
                rf"{r_pct:.1f}\% in $\log R_{{\mathrm{{bb}}}}$.",
                r"\begin{figure}[htbp]",
                r"\centering",
                r"\includegraphics[width=0.95\textwidth]{figures/tde_population.png}",
                r"\caption{Targets compared with published ZTF TDEs in peak blackbody luminosity, radius, and $M_{\mathrm{BH}}$.}",
                r"\end{figure}",
            ]
        )
    tex_lines.append(r"\end{document}")
    latex = "\n".join(tex_lines) + "\n"

    files: dict[str, bytes] = {
        "main.tex": latex.encode("utf-8"),
        "ancillary/multi_source_facts.json": json.dumps(
            {"sources": source_facts_list, "bimodality": bimodality},
            indent=2,
            default=str,
        ).encode("utf-8"),
    }
    if pop_png is not None:
        files["figures/tde_population.png"] = pop_png

    import zipfile

    tarball = build_valency_tarball(files)
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, raw in sorted(files.items()):
            zf.writestr(path, raw)
    return {
        "title": paper_title,
        "latex": latex,
        "bimodality": bimodality,
        "has_population_plot": pop_png is not None,
        "files": sorted(files.keys()),
        "bundle_bytes": zip_buf.getvalue(),
        "tar_bytes": tarball["tar_bytes"],
        "license": license_name,
    }
