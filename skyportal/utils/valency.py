"""Draft, package, and submit public GCN-style analyses to Valency Hub (CLI API v1)."""

from __future__ import annotations

import csv
import functools
import gzip
import hashlib
import io
import json
import math
import re
import tarfile
import time
import zipfile
from abc import ABC, abstractmethod
from datetime import UTC, datetime, timezone
from typing import Any
from urllib.parse import urlparse

import astropy.units as u
import requests
from astropy.coordinates import SkyCoord
from astropy.time import Time

from baselayer.log import make_log

from .assistant import chat_payload
from .astronotes import extract_tns_astronote_context
from .atels import extract_atel_context
from .cosmology import establish_cosmology
from .curated_references import (
    format_curated_reference_block,
    merge_literature_references,
    prune_and_renumber_references,
    select_curated_references,
)
from .gcn_circulars import compute_localization_offset
from .photometry import is_forced_photometry
from .publication_text import normalize_ascii_typography
from .transient_diagnostics import (
    TDE_COMPARISON_SAMPLE,
    _extinction_a_over_ebv,
    analyze_late_emission_profiles,
    analyze_transient_spectroscopy,
    compute_blackbody_evolution,
    compute_characteristic_duration,
    compute_radio_ssa_evolution,
    compute_smbh_diagnostics,
    compute_xray_radio_diagnostics,
    detect_lightcurve_substructure,
    extract_boom_thermal_features,
    filter_outburst_detections,
    render_blackbody_evolution_png,
    render_host_decomposition_png,
    render_late_emission_profiles_png,
    render_precursor_flux_png,
    render_tde_population_png,
    render_uv_spectrum_png,
    run_bimodality_bootstrap,
    select_optical_and_uv_spectra,
    spec_instrument_name,
    spec_telescope_name,
)

log = make_log("valency")


_SN_FBOT_CLASS_TOKENS = frozenset(
    {
        "fbot",
        "lfbot",
        "sn",
        "supernova",
        "ia",
        "ib",
        "ic",
        "ii",
        "iin",
        "iib",
        "iip",
        "iil",
        "ibn",
        "icn",
    }
)
_TDE_NUCLEAR_CLASS_TOKENS = frozenset({"tde", "tidal", "agn", "nuclear"})
_COMMENT_GCN_CIRCULAR_RE = re.compile(
    r"(?:gcn\.nasa\.gov/circulars/|gcn\s*(?:circular)?\s*#?)\s*(\d{4,6})\b",
    re.IGNORECASE,
)
_COMMENT_GRB_NAME_RE = re.compile(r"\bGRB\s*(\d{6}[A-Z])\b")


def _run_diagnostic(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        log(f"Valency diagnostic {fn.__name__} skipped: {exc}")
        return None


VALENCY_HUB_URL = "https://hub.valency.io"
VALENCY_SUBMIT_URL = "https://hub.valency.io/submit"
VALENCY_TOKENS_URL = "https://hub.valency.io/account/settings#access-tokens"
VALENCY_WORK_URL_BASE = "https://hub.valency.io/works"
VALENCY_CLI_USER_AGENT = "valency-cli/0.1.0"

VALENCY_DEFAULT_PRIMARY_FIELD = "physics-and-astronomy"
VALENCY_PRIMARY_SUBJECT = "Physics & Astronomy"
VALENCY_LICENSES = ("CC-BY-4.0", "CC-BY-SA-4.0")
_LICENSE_ALIASES = {
    "CC BY 4.0": "CC-BY-4.0",
    "CC-BY-4.0": "CC-BY-4.0",
    "CC BY-SA 4.0": "CC-BY-SA-4.0",
    "CC-BY-SA-4.0": "CC-BY-SA-4.0",
}

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024  # Valency Hub CLI v1 50 MiB archive cap
MAX_ARCHIVE_ENTRIES = 1000

# Allowed ancillary hosts enforced by Valency Hub CLI v1.
ALLOWED_ANCILLARY_HOSTS = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "gitlab.com",
        "codeberg.org",
        "huggingface.co",
        "zenodo.org",
        "figshare.com",
        "osf.io",
        "datadryad.org",
        "dataverse.harvard.edu",
        "archive.softwareheritage.org",
    }
)

# NISO CRediT roles exposed by Valency Hub's Machine Contribution Statement.
CREDIT_ROLES = (
    "Conceptualization",
    "Data curation",
    "Formal Analysis",
    "Investigation",
    "Methodology",
    "Software",
    "Validation",
    "Visualization",
    "Writing — original draft",
    "Writing — review & editing",
)
DEFAULT_AI_CREDIT_ROLES = ["Writing — original draft", "Formal Analysis"]

# Valency permanent work IDs omit 0, 1, i, l, o: vlnc:W_<8 chars>[_vN].
_VALENCY_ID_RE = re.compile(
    r"(?:https?://hub\.valency\.io/works/|vlnc:)?(W_[2-9a-hjkmnp-z]{8})(?:_v(\d+))?(?:/)?$"
)
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_SUBMISSION_URL_RE = re.compile(
    r"^https://hub\.valency\.io/submit/continue/([0-9a-f-]{36})/?$", re.IGNORECASE
)

SECTION_ORDER = (
    ("discovery_and_observations", "Introduction and Discovery"),
    ("photometry_and_spectroscopy", "Observations and Data Analysis"),
    ("interpretation", "Physical Interpretation"),
    ("followup_recommendations", "Follow-up Recommendations and Conclusions"),
)

DRAFT_SYSTEM_PROMPT = """You are an astrophysicist writing a concise, \
publication-ready, AstroNote / Research-Note / GCN-style paper on an \
astronomical transient for Valency Hub.

Rules:
- Ground every numerical value, coordinate, date, magnitude, decay rate, \
power-law index, spectral index, blackbody temperature/radius/luminosity, \
color, host offset, instrument, redshift, classification, model fit, and \
literature reference strictly in the Verified Facts, Analysis Outputs, and \
Related Literature provided below. Never invent or extrapolate measurements, \
distances, or citations.
- Write in crisp scientific paper prose (like a TNS AstroNote, ApJL Research \
Note, or GCN analysis), referring naturally to the summary tables and figures \
(discovery/host cutout, multi-band light curve and color evolution, optical \
spectra, and luminosity-timescale phase-space diagram when present). Do not \
tediously list every row of a table in prose; synthesize the physical story instead.
- Safe inline LaTeX math (e.g., $z = 1.193$, $\\nu L_\\nu$, $T_{\\mathrm{BB}}$, \
$M_{\\mathrm{AB}}$, $F_\\nu \\propto t^{-\\alpha}$) is encouraged where natural; \
never emit raw TeX macros outside math mode.
- Provide genuine astrophysical interpretation: analyze what the peak \
luminosity (nu*L_nu), rest-frame timescale, rise constraints, post-peak \
decline rates, power-law decay index (alpha, F_nu propto t^-alpha) and any \
detected broken power-law jet break (alpha_1 -> alpha_2 at t_break, \
inferred jet opening angle theta_jet, or late-time SN rebrightening excess), \
prompt gamma-ray energetics and Amati-plane position (E_gamma,iso, L_gamma,iso, \
E_p,i, T_90) when linked to a GRB/GCN event, extinction-corrected colors, \
optical spectral index (beta, F_nu propto nu^-beta), rest-frame blackbody SED \
fits (T_BB, R_BB, L_bol), multi-wavelength radio/sub-mm (GHz flux densities, \
spectral index, synchrotron equipartition R_eq/E_eq) and X-ray (L_X, decay \
index, X-ray-to-optical ratio) constraints when present, host galaxy offset \
and catalog context, spectroscopy, and any included Fritz classifier/model \
outputs (e.g., FLARE, ORACLE, FLEET, NGSF, SNID-SAGE, Fiesta, Redback \
afterglow/Arnett/joint fits, MOSFiT, skybot) imply physically.
- If an automated fitter carries a plausibility caveat (e.g., unphysical ejecta \
mass, high chi2/dof, or a supernova model applied to an AGN/CV/TDE candidate), \
explicitly note that caveat and treat the fit with appropriate scientific skepticism \
rather than citing it uncritically.
- When Related Literature entries are provided as [1], [2], ..., weave relevant \
context and physical-analog comparisons into the Introduction and Physical \
Interpretation using matching bracketed citations [1], [2] (never invent \
citation numbers or papers not listed).
- Clearly separate verified observations from physical hypotheses and explicit \
caveats (e.g., host extinction, K-corrections, short baseline, missing \
spectroscopy, or classifier disagreements).
- In follow-up recommendations, give concrete, phase-appropriate guidance \
(wavelengths, cadence, or spectroscopic goals) tied to open physical questions.
- Keep the abstract concise and high-level (3-5 sentences): focus on the \
discovery context, headline physical findings (with cleanly rounded numbers, \
e.g. $z \\approx 1.19$, $M \\approx -25.8$, $T_{\\mathrm{BB}} \\sim 2.4 \\times 10^4\\,\\mathrm{K}$), \
and astrophysical interpretation. Do not pack exact ICRS coordinates, exact \
detection/upper-limit counts, full instrument lists, or multi-decimal baselines \
into the abstract — reserve those observational inventory details for \
"Observations and Data Analysis" and the summary tables.
- Return a single valid JSON object (no surrounding commentary) with keys:
  - "title": concise scientific paper title naming the object (and TNS/GCN ID if known)
  - "abstract": 3-5 sentence high-level publication abstract summarizing the event, headline physical results, and interpretation (no raw data-inventory lists)
  - "sections": object with string values for:
      "discovery_and_observations",
      "photometry_and_spectroscopy",
      "interpretation",
      "followup_recommendations"
  - "keywords": array of 3-6 short astronomy keywords
  - "version_notes": one-sentence note for v1 (e.g. initial public report)
"""


def normalize_license(value: str | None) -> str:
    """Normalize license names to Valency CLI v1 SPDX identifiers (CC-BY-4.0)."""
    cleaned = (value or "CC-BY-4.0").strip()
    if cleaned in _LICENSE_ALIASES:
        return _LICENSE_ALIASES[cleaned]
    raise ValueError(
        f"Unsupported license {value!r}; expected one of {VALENCY_LICENSES}."
    )


def parse_valency_work_ref(ref: str) -> dict[str, Any]:
    """Parse a Valency Hub work ID, vlnc: permalink, UUID, or submission/work URL."""
    cleaned = (ref or "").strip()
    if match := _VALENCY_ID_RE.match(cleaned):
        work_id = match.group(1)
        version = int(match.group(2)) if match.group(2) else None
        suffix = f"{work_id}_v{version}" if version is not None else work_id
        return {
            "work_id": work_id,
            "version": version,
            "permalink_id": f"vlnc:{suffix}",
            "url": f"{VALENCY_WORK_URL_BASE}/{suffix}",
        }
    if match := _SUBMISSION_URL_RE.match(cleaned):
        sub_id = match.group(1).lower()
        return {
            "work_id": sub_id,
            "version": None,
            "permalink_id": f"valency-draft:{sub_id}",
            "url": f"{VALENCY_HUB_URL}/submit/continue/{sub_id}",
        }
    if _UUID_RE.match(cleaned):
        uid = cleaned.lower()
        return {
            "work_id": uid,
            "version": None,
            "permalink_id": f"valency-work:{uid}",
            "url": f"{VALENCY_HUB_URL}/works/{uid}",
        }
    raise ValueError(
        "Invalid Valency work reference. Expected W_v57sv5av, vlnc:W_v57sv5av_v1, "
        "a work UUID, or a hub.valency.io work/submission URL."
    )


def _validate_hub_url(hub_url: str) -> str:
    """Enforce HTTPS (plain HTTP allowed only on localhost, matching valency-cli)."""
    parsed = urlparse((hub_url or VALENCY_HUB_URL).strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host:
        return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    if parsed.scheme == "http" and host in ("localhost", "127.0.0.1", "::1"):
        return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    raise ValueError(
        f"Valency Hub URL must use https:// (got {hub_url!r}). "
        "Plain http:// is permitted only for localhost."
    )


def _mjd_to_iso(mjd: float | None) -> str | None:
    if mjd is None:
        return None
    try:
        val = float(mjd)
        if not math.isfinite(val):
            return None
        return Time(val, format="mjd", scale="utc").iso[:19] + " UTC"
    except Exception:
        return None


def _finite(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _format_coords(ra: float | None, dec: float | None) -> dict[str, str | None]:
    if ra is None or dec is None:
        return {"hms": None, "dms": None, "sexagesimal": None}
    coord = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
    hms = coord.ra.to_string(unit=u.hourangle, sep=":", precision=2, pad=True)
    dms = coord.dec.to_string(
        unit=u.deg, sep=":", precision=1, alwayssign=True, pad=True
    )
    return {"hms": hms, "dms": dms, "sexagesimal": f"{hms} {dms}"}


# Fallback R_V = 3.1 Milky Way extinction ratios A_lambda / E(B-V) and
# effective wavelengths (Angstrom) used only if a filter cannot be resolved
# via SkyPortal's sncosmo bandpass registry / cached bandpass_wavelengths.
_MW_A_OVER_EBV = {
    "uvw2": 8.376,
    "uvm2": 9.247,
    "uvw1": 6.634,
    "u": 4.239,
    "b": 3.626,
    "v": 3.103,
    "g": 3.303,
    "r": 2.285,
    "i": 1.698,
    "z": 1.263,
    "y": 1.080,
    "j": 0.842,
    "h": 0.521,
    "k": 0.329,
    "ks": 0.329,
}
_BAND_EFF_WAVELENGTH_A = {
    "uvw2": 2030.0,
    "uvm2": 2231.0,
    "uvw1": 2634.0,
    "u": 3543.0,
    "b": 4392.0,
    "v": 5489.0,
    "g": 4770.0,
    "r": 6231.0,
    "i": 7625.0,
    "z": 9134.0,
    "y": 9633.0,
    "j": 12410.0,
    "h": 16514.0,
    "k": 21656.0,
    "ks": 21656.0,
}

# Physical constants in CGS for rest-frame Planck blackbody fitting.
_C_CGS = 2.99792458e10
_H_CGS = 6.62607015e-27
_KB_CGS = 1.380649e-16
_SIGMA_SB_CGS = 5.670374419e-5
_MPC_TO_CM = 3.085677581e24

# Valid UV-optical-NIR/MIR wavelength range (Angstrom) for thermal blackbody SED fitting.
_SED_MIN_WAVE_A = 1000.0
_SED_MAX_WAVE_A = 50000.0

# High-energy and radio regime boundaries (Angstrom), matching SkyPortal's
# config.yaml.defaults additional_bandpasses and photometry.py color mapping.
_XRAY_MAX_WAVE_A = 200.0
_RADIO_MIN_WAVE_A = 3.0e5

_RADIO_FREQ_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(MHz|GHz)\b", re.IGNORECASE)
_XRAY_FALLBACK_WAVE_A: dict[str, float] = {
    "swiftxrt": 31.0,
    "nicerxti": 21.0,
    "epwxt": 14.0,
    "epfxt": 21.0,
    "svommxt": 13.0,
    "chandra": 12.4,
    "xmm": 12.4,
    "nustar": 2.1,
    "maxigsc": 3.3,
    "swiftbat": 0.45,
    "svomeclairs": 1.6,
    "fermigbm": 0.78,
    "konus": 0.31,
}
_PHOT_ZP_AB_UJY = 23.9  # SkyPortal Photometry AB zero point for flux in uJy

_CACHED_SNCOSMO_WAVELENGTHS: dict[str, float] | None = None
_SNCOSMO_CUSTOM_REGISTERED = False


def _ensure_sncosmo_wavelength_cache() -> dict[str, float]:
    """Lazily load SkyPortal's cached sncosmo bandpass effective wavelengths."""
    global _CACHED_SNCOSMO_WAVELENGTHS, _SNCOSMO_CUSTOM_REGISTERED
    if not _SNCOSMO_CUSTOM_REGISTERED:
        _SNCOSMO_CUSTOM_REGISTERED = True
        try:
            # Importing skyportal.enum_types registers SkyPortal's custom sncosmo bandpasses.
            from .. import enum_types as _enum_types
        except Exception:
            pass
    if _CACHED_SNCOSMO_WAVELENGTHS is None:
        try:
            from .bandpass_wavelengths import load as load_bandpass_wavelengths

            _CACHED_SNCOSMO_WAVELENGTHS = load_bandpass_wavelengths()
        except Exception:
            _CACHED_SNCOSMO_WAVELENGTHS = {}
    return _CACHED_SNCOSMO_WAVELENGTHS


@functools.lru_cache(maxsize=512)
def resolve_bandpass_properties(filter_name: str) -> tuple[float, float] | None:
    """Resolve (wave_eff_angstrom, A_lambda_over_EBV) using SkyPortal's sncosmo bandpasses.

    Queries SkyPortal's cached ``bandpass_wavelengths`` and ``sncosmo.get_bandpass``
    first, paired with ``dust_extinction`` G23 (matching ``skyportal.utils.extinction``).
    Falls back to a minimal broad-band lookup only when ``sncosmo`` data files are
    unavailable or the filter is not registered in ``sncosmo``.
    """
    raw = (filter_name or "").strip()
    if not raw:
        return None

    wave_eff: float | None = None
    cached = _ensure_sncosmo_wavelength_cache()
    if raw in cached:
        wave_eff = float(cached[raw])
    elif raw.lower() in cached:
        wave_eff = float(cached[raw.lower()])

    if wave_eff is None:
        try:
            import sncosmo

            for candidate in (raw, raw.lower()):
                try:
                    bp = sncosmo.get_bandpass(candidate)
                    w = _finite(bp.wave_eff)
                    if w is not None and w > 0.0:
                        wave_eff = w
                        break
                except Exception:
                    continue
        except Exception:
            wave_eff = None

    if wave_eff is not None and wave_eff > 0.0:
        a_over_ebv = _extinction_a_over_ebv(wave_eff)
        return wave_eff, a_over_ebv

    # Offline / unregistered fallback for radio frequency-named filters (e.g. radio-15GHz, sma-230GHz).
    freq_match = _RADIO_FREQ_RE.search(raw)
    if freq_match:
        freq_val = float(freq_match.group(1))
        unit = freq_match.group(2).lower()
        freq_hz = freq_val * (1e9 if unit == "ghz" else 1e6)
        if freq_hz > 0.0:
            return (_C_CGS / freq_hz) * 1e8, 0.0

    # Offline / unregistered fallback for high-energy X-ray/gamma-ray filters.
    raw_l = raw.lower()
    for xkey, xwave in _XRAY_FALLBACK_WAVE_A.items():
        if raw_l == xkey or raw_l.startswith(xkey):
            return xwave, 0.0

    # Offline / unregistered fallback for standard broad UV/optical/NIR aliases.
    fallback_band = _canonical_sed_band(raw)
    if fallback_band is not None:
        w = _BAND_EFF_WAVELENGTH_A[fallback_band]
        a_val = _extinction_a_over_ebv(w) or _MW_A_OVER_EBV[fallback_band]
        return w, a_val
    return None


def classify_filter_regime(filter_name: str) -> str:
    """Classify a SkyPortal bandpass into 'xray', 'radio', or 'optical' (UV/Opt/NIR)."""
    raw = (filter_name or "").strip()
    if not raw:
        return "optical"
    if _RADIO_FREQ_RE.search(raw):
        return "radio"
    props = resolve_bandpass_properties(raw)
    if props is not None:
        wave_a = props[0]
        if wave_a < _XRAY_MAX_WAVE_A:
            return "xray"
        if wave_a >= _RADIO_MIN_WAVE_A:
            return "radio"
        return "optical"
    raw_l = raw.lower()
    if any(raw_l == k or raw_l.startswith(k) for k in _XRAY_FALLBACK_WAVE_A):
        return "xray"
    return "optical"


def _phot_flux_cgs(
    pt: dict[str, Any],
) -> tuple[float | None, float | None, bool]:
    """Convert a SkyPortal photometry point to (f_nu_cgs, f_nu_err_cgs, is_limit).

    Accepts standard AB magnitudes (`mag`/`magerr`/`limiting_mag`) as well as
    optional flux fields (`flux`/`fluxerr` in uJy, or `flux_mjy`/`fluxerr_mjy`).
    """
    mag = _finite(pt.get("mag"))
    if mag is not None:
        f_nu = 10.0 ** (-0.4 * (mag + 48.6))
        merr = _finite(pt.get("magerr"))
        err = (
            f_nu * 0.921034 * merr if (merr is not None and 0.0 < merr <= 2.0) else None
        )
        return f_nu, err, False

    flux_mjy = _finite(pt.get("flux_mjy"))
    if flux_mjy is not None and flux_mjy > 0.0:
        f_nu = flux_mjy * 1e-26
        ferr_mjy = _finite(pt.get("fluxerr_mjy"))
        err = ferr_mjy * 1e-26 if (ferr_mjy is not None and ferr_mjy > 0.0) else None
        return f_nu, err, False

    flux_ujy = _finite(pt.get("flux"))
    if flux_ujy is not None and flux_ujy > 0.0:
        f_nu = flux_ujy * 1e-29
        ferr_ujy = _finite(pt.get("fluxerr"))
        err = ferr_ujy * 1e-29 if (ferr_ujy is not None and ferr_ujy > 0.0) else None
        return f_nu, err, False

    lim_mag = _finite(pt.get("limiting_mag"))
    if lim_mag is not None:
        return 10.0 ** (-0.4 * (lim_mag + 48.6)), None, True

    return None, None, False


def _compute_multiwavelength_diagnostics(
    photometry: list[dict[str, Any]],
    *,
    redshift: float | None,
    dl_mpc: float | None,
    opt_peak_lum_erg_s: float | None,
) -> dict[str, Any]:
    """Compute radio/sub-mm (mJy, GHz, spectral index, equipartition) and X-ray diagnostics."""
    radio_pts: list[dict[str, Any]] = []
    xray_pts: list[dict[str, Any]] = []
    dl_cm = (dl_mpc * _MPC_TO_CM) if (dl_mpc is not None and dl_mpc > 0.0) else None
    lum_fac = (4.0 * math.pi * dl_cm * dl_cm) if dl_cm is not None else None

    for p in photometry:
        mjd = _finite(p.get("mjd"))
        if mjd is None:
            continue
        filt = str(p.get("filter") or "").strip()
        regime = classify_filter_regime(filt)
        if regime not in ("radio", "xray"):
            continue
        props = resolve_bandpass_properties(filt)
        if props is None:
            continue
        wave_a = props[0]
        freq_hz = _C_CGS / (wave_a * 1e-8)
        f_nu, f_nu_err, is_limit = _phot_flux_cgs(p)
        if f_nu is None or f_nu <= 0.0:
            continue
        nu_f_nu = freq_hz * f_nu
        nu_l_nu = (lum_fac * nu_f_nu) if lum_fac is not None else None
        rec = {
            "mjd": round(mjd, 4),
            "filter": filt,
            "regime": regime,
            "instrument": p.get("instrument_name") or "unknown",
            "freq_hz": freq_hz,
            "freq_ghz": round(freq_hz / 1e9, 3),
            "energy_kev": round(12.3984 / wave_a, 3) if wave_a > 0 else None,
            "f_nu_cgs": f_nu,
            "f_nu_err_cgs": f_nu_err,
            "flux_mjy": f_nu * 1e26,
            "fluxerr_mjy": (f_nu_err * 1e26) if f_nu_err is not None else None,
            "nu_f_nu_erg_s_cm2": nu_f_nu,
            "nu_l_nu_erg_s": nu_l_nu,
            "is_limit": is_limit,
        }
        if regime == "radio":
            radio_pts.append(rec)
        else:
            xray_pts.append(rec)

    radio_pts.sort(key=lambda r: r["mjd"])
    xray_pts.sort(key=lambda r: r["mjd"])

    mw: dict[str, Any] = {
        "has_radio": bool(radio_pts),
        "has_xray": bool(xray_pts),
        "radio_bands": [],
        "radio_spectral_index": None,
        "radio_equipartition": None,
        "xray_bands": [],
        "xray_decay_alpha": None,
        "xray_to_optical_ratio": None,
        "n_radio_detections": sum(1 for r in radio_pts if not r["is_limit"]),
        "n_radio_limits": sum(1 for r in radio_pts if r["is_limit"]),
        "n_xray_detections": sum(1 for r in xray_pts if not r["is_limit"]),
        "n_xray_limits": sum(1 for r in xray_pts if r["is_limit"]),
    }

    # Radio per-band summaries
    radio_dets = [r for r in radio_pts if not r["is_limit"]]
    if radio_dets:
        by_rf: dict[str, list[dict[str, Any]]] = {}
        for r in radio_dets:
            by_rf.setdefault(r["filter"], []).append(r)
        for filt, pts in sorted(by_rf.items(), key=lambda kv: kv[1][0]["freq_hz"]):
            peak = max(pts, key=lambda x: x["flux_mjy"])
            latest = pts[-1]
            entry: dict[str, Any] = {
                "filter": filt,
                "freq_ghz": peak["freq_ghz"],
                "n_detections": len(pts),
                "peak_flux_mjy": round(peak["flux_mjy"], 4),
                "peak_mjd": peak["mjd"],
                "latest_flux_mjy": round(latest["flux_mjy"], 4),
                "latest_mjd": latest["mjd"],
            }
            if peak["nu_l_nu_erg_s"] is not None:
                entry["peak_nu_l_nu_erg_s"] = float(f"{peak['nu_l_nu_erg_s']:.2e}")
            mw["radio_bands"].append(entry)

        # Quasi-simultaneous multi-frequency radio spectral index (F_nu propto nu^beta)
        # and Barniol Duran, Nakar & Piran (2013) synchrotron equipartition estimate.
        best_cluster: list[dict[str, Any]] = []
        for anchor in radio_dets:
            cluster = [r for r in radio_dets if abs(r["mjd"] - anchor["mjd"]) <= 2.0]
            freqs = {r["freq_ghz"] for r in cluster}
            if len(freqs) > len({r["freq_ghz"] for r in best_cluster}):
                best_cluster = cluster
        if len({r["freq_ghz"] for r in best_cluster}) >= 2:
            by_ghz: dict[float, list[dict[str, Any]]] = {}
            for r in best_cluster:
                by_ghz.setdefault(r["freq_ghz"], []).append(r)
            sed_pts = sorted(
                (
                    ghz,
                    sum(p["flux_mjy"] for p in pts) / len(pts),
                    sum(p["mjd"] for p in pts) / len(pts),
                )
                for ghz, pts in by_ghz.items()
            )
            lo_f, lo_s, mjd_ref = sed_pts[0]
            hi_f, hi_s, _ = sed_pts[-1]
            if hi_f > lo_f and lo_s > 0 and hi_s > 0:
                beta_rad = math.log10(hi_s / lo_s) / math.log10(hi_f / lo_f)
                mw["radio_spectral_index"] = {
                    "mjd": round(mjd_ref, 2),
                    "low_ghz": lo_f,
                    "high_ghz": hi_f,
                    "beta_radio": round(beta_rad, 2),
                }
            # Equipartition R_eq and E_eq at the observed spectral peak (Gamma ~ 1 minimal).
            if redshift is not None and redshift > 0.0 and dl_cm is not None:
                peak_ghz, peak_mjy, pk_mjd = max(sed_pts, key=lambda x: x[1])
                if peak_ghz > 0 and peak_mjy > 0:
                    d_l28 = dl_cm / 1e28
                    nu_10 = peak_ghz / 10.0
                    # Barniol Duran, Nakar & Piran (2013) Eq. (21) & (25) for Newtonian/minimal Gamma=1:
                    # R_eq ~ 1e17 * F_mJy^(8/17) * d_L28^(16/17) * nu_10^(-1) * (1+z)^(-25/17) cm
                    # E_eq ~ 1.3e48 * F_mJy^(20/17) * d_L28^(40/17) * nu_10^(-1) * (1+z)^(-37/17) erg
                    r_eq = (
                        1.0e17
                        * (peak_mjy ** (8.0 / 17.0))
                        * (d_l28 ** (16.0 / 17.0))
                        * (nu_10**-1.0)
                        * ((1.0 + redshift) ** (-25.0 / 17.0))
                    )
                    e_eq = (
                        1.3e48
                        * (peak_mjy ** (20.0 / 17.0))
                        * (d_l28 ** (40.0 / 17.0))
                        * (nu_10**-1.0)
                        * ((1.0 + redshift) ** (-37.0 / 17.0))
                    )
                    mw["radio_equipartition"] = {
                        "mjd": round(pk_mjd, 2),
                        "peak_freq_ghz": peak_ghz,
                        "peak_flux_mjy": round(peak_mjy, 4),
                        "r_eq_cm": float(f"{r_eq:.2e}"),
                        "e_eq_erg": float(f"{e_eq:.2e}"),
                    }

    # X-ray per-band summaries
    xray_dets = [r for r in xray_pts if not r["is_limit"]]
    if xray_dets:
        by_xf: dict[str, list[dict[str, Any]]] = {}
        for r in xray_dets:
            by_xf.setdefault(r["filter"], []).append(r)
        peak_lx_overall: float | None = None
        for filt, pts in sorted(by_xf.items(), key=lambda kv: kv[1][0]["freq_hz"]):
            peak = max(pts, key=lambda x: x["nu_f_nu_erg_s_cm2"])
            latest = pts[-1]
            entry = {
                "filter": filt,
                "energy_kev": peak["energy_kev"],
                "n_detections": len(pts),
                "peak_nu_f_nu_erg_s_cm2": float(f"{peak['nu_f_nu_erg_s_cm2']:.2e}"),
                "peak_mjd": peak["mjd"],
                "latest_nu_f_nu_erg_s_cm2": float(f"{latest['nu_f_nu_erg_s_cm2']:.2e}"),
                "latest_mjd": latest["mjd"],
            }
            if peak["nu_l_nu_erg_s"] is not None:
                entry["peak_nu_l_nu_erg_s"] = float(f"{peak['nu_l_nu_erg_s']:.2e}")
                if peak_lx_overall is None or peak["nu_l_nu_erg_s"] > peak_lx_overall:
                    peak_lx_overall = peak["nu_l_nu_erg_s"]
            mw["xray_bands"].append(entry)

        if (
            peak_lx_overall is not None
            and opt_peak_lum_erg_s
            and opt_peak_lum_erg_s > 0
        ):
            mw["xray_to_optical_ratio"] = round(peak_lx_overall / opt_peak_lum_erg_s, 2)

        if len(xray_dets) >= 3:
            t0_x = xray_dets[0]["mjd"] - 0.5
            x_mag_pts = [
                (r["mjd"], -2.5 * math.log10(r["f_nu_cgs"]) - 48.6) for r in xray_dets
            ]
            alpha_x = _fit_powerlaw_alpha(x_mag_pts, t0_x)
            if alpha_x is not None:
                mw["xray_decay_alpha"] = alpha_x

    return mw


def _canonical_band(filt: str) -> str | None:
    """Map survey filter names to broad optical bands (g, r, i) for color pairs."""
    lower = (filt or "").lower()
    for band in ("g", "r", "i"):
        if (
            lower == band
            or lower.endswith(f"::{band}")
            or lower
            in (
                f"ztf{band}",
                f"sdss{band}",
                f"lsst{band}",
            )
        ):
            return band
    return None


def _canonical_sed_band(filt: str) -> str | None:
    """Fallback broad-band mapper used only when sncosmo cannot resolve a filter."""
    lower = (filt or "").lower().strip()
    if not lower:
        return None
    for uv in ("uvw2", "uvm2", "uvw1"):
        if uv in lower:
            return uv
    for band in ("u", "b", "v", "g", "r", "i", "z", "y", "j", "h", "ks", "k"):
        if (
            lower == band
            or lower.endswith(f"::{band}")
            or lower
            in (
                f"ztf{band}",
                f"sdss{band}",
                f"lsst{band}",
                f"bessell{band}",
                f"ps1{band}",
                f"des{band}",
                f"2mass{band}",
            )
        ):
            return band
    return None


def _planck_b_nu(nu_hz: float, temp_k: float) -> float:
    """Specific intensity B_nu (erg s^-1 cm^-2 Hz^-1 sr^-1)."""
    x = (_H_CGS * nu_hz) / (_KB_CGS * temp_k)
    if x > 700.0:
        return 0.0
    ex = math.expm1(x)
    if ex <= 0.0:
        return 0.0
    return (2.0 * _H_CGS * (nu_hz**3) / (_C_CGS**2)) / ex


def _fit_single_blackbody(
    rest_freqs: list[float],
    rest_l_nu: list[float],
    rest_l_nu_err: list[float],
) -> dict[str, Any] | None:
    """Fit 2-parameter Planck blackbody L_nu = 4*pi^2*R^2*B_nu(T) to rest-frame SED."""
    n = len(rest_freqs)
    if n < 3:
        return None

    def _eval_temp(temp_k: float) -> tuple[float, float]:
        b_vals = [_planck_b_nu(nu, temp_k) for nu in rest_freqs]
        # Optimal scale s = 4 * pi^2 * R^2 minimizing weighted squared residual.
        num = 0.0
        den = 0.0
        for bv, lv, err in zip(b_vals, rest_l_nu, rest_l_nu_err):
            w = 1.0 / (err * err)
            num += w * bv * lv
            den += w * bv * bv
        if den <= 0.0 or num <= 0.0:
            return float("inf"), 0.0
        scale = num / den
        chi2 = sum(
            ((lv - scale * bv) / err) ** 2
            for bv, lv, err in zip(b_vals, rest_l_nu, rest_l_nu_err)
        )
        return chi2, scale

    # Coarse log-spaced temperature grid [2500 K, 100000 K] followed by local refinement.
    log_lo = math.log10(2500.0)
    log_hi = math.log10(100000.0)
    n_grid = 80
    best_t = 10000.0
    best_chi2 = float("inf")
    best_scale = 0.0
    for idx in range(n_grid):
        temp = 10.0 ** (log_lo + (log_hi - log_lo) * idx / (n_grid - 1))
        chi2, scale = _eval_temp(temp)
        if chi2 < best_chi2:
            best_chi2 = chi2
            best_t = temp
            best_scale = scale

    if not math.isfinite(best_chi2) or best_scale <= 0.0:
        return None

    # Golden-section refinement around the coarse optimum.
    a = max(2500.0, best_t / 1.25)
    b = min(100000.0, best_t * 1.25)
    phi = (math.sqrt(5.0) - 1.0) / 2.0
    c = b - phi * (b - a)
    d = a + phi * (b - a)
    fc, sc = _eval_temp(c)
    fd, sd = _eval_temp(d)
    for _ in range(28):
        if fc < fd:
            b, d, fd, sd = d, c, fc, sc
            c = b - phi * (b - a)
            fc, sc = _eval_temp(c)
        else:
            a, c, fc, sc = c, d, fd, sd
            d = a + phi * (b - a)
            fd, sd = _eval_temp(d)
    if fc < fd:
        best_t, best_chi2, best_scale = c, fc, sc
    else:
        best_t, best_chi2, best_scale = d, fd, sd

    # Avoid reporting degenerate hits pegged at grid boundaries.
    if best_t <= 2550.0 or best_t >= 99000.0 or best_scale <= 0.0:
        return None

    radius_cm = math.sqrt(best_scale / (4.0 * math.pi * math.pi))
    l_bol = 4.0 * math.pi * (radius_cm**2) * _SIGMA_SB_CGS * (best_t**4)
    dof = max(n - 2, 1)
    red_chi2 = best_chi2 / dof
    if not (math.isfinite(radius_cm) and math.isfinite(l_bol) and l_bol > 0.0):
        return None
    return {
        "temperature_k": round(best_t, 0),
        "radius_cm": float(f"{radius_cm:.2e}"),
        "luminosity_bol_erg_s": float(f"{l_bol:.2e}"),
        "reduced_chi2": round(red_chi2, 2),
        "n_bands": n,
    }


def _fit_blackbody_epochs(
    detections: list[dict[str, Any]],
    *,
    redshift: float | None,
    dl_mpc: float | None,
    ebv: float | None,
) -> list[dict[str, Any]]:
    """Group quasi-simultaneous (>=3 band) photometry epochs and fit rest-frame blackbodies."""
    if (
        not detections
        or redshift is None
        or redshift <= 0.0
        or not dl_mpc
        or dl_mpc <= 0.0
    ):
        return []

    usable: list[tuple[float, str, float, float, float, float]] = []
    for p in detections:
        mag = _finite(p.get("mag"))
        mjd = _finite(p.get("mjd"))
        if mag is None or mjd is None:
            continue
        magerr = _finite(p.get("magerr"))
        if magerr is not None and magerr >= 1.5:
            continue
        filt_name = str(p.get("filter") or "").strip()
        props = resolve_bandpass_properties(filt_name)
        if props is None:
            continue
        wave_eff_a, a_over_ebv = props
        if not (_SED_MIN_WAVE_A <= wave_eff_a <= _SED_MAX_WAVE_A):
            continue
        usable.append(
            (
                mjd,
                filt_name,
                mag,
                max(magerr if magerr and magerr > 0 else 0.05, 0.03),
                wave_eff_a,
                a_over_ebv,
            )
        )

    if len(usable) < 3:
        return []
    usable.sort(key=lambda x: x[0])

    # Cluster into quasi-simultaneous epochs (<= 0.25 day window).
    clusters: list[list[tuple[float, str, float, float, float, float]]] = []
    current: list[tuple[float, str, float, float, float, float]] = [usable[0]]
    for pt in usable[1:]:
        if pt[0] - current[0][0] <= 0.25:
            current.append(pt)
        else:
            clusters.append(current)
            current = [pt]
    clusters.append(current)

    dl_cm = dl_mpc * _MPC_TO_CM
    area_factor = 4.0 * math.pi * (dl_cm**2) / (1.0 + redshift)
    ebv_val = ebv if ebv is not None and ebv > 0 else 0.0

    fits: list[dict[str, Any]] = []
    for cluster in clusters:
        # Collapse multiple points in the same filter by inverse-variance weighted mean.
        by_f: dict[str, tuple[float, float, list[tuple[float, float, float]]]] = {}
        for mjd, filt_name, mag, merr, wave_a, a_over_ebv in cluster:
            if filt_name not in by_f:
                by_f[filt_name] = (wave_a, a_over_ebv, [])
            by_f[filt_name][2].append((mjd, mag, merr))
        if len(by_f) < 3:
            continue
        # Require at least 3 distinct wavelength channels (avoid e.g. ztfg + sdssg + ps1::g only).
        sorted_items = sorted(by_f.items(), key=lambda kv: kv[1][0])
        eff_waves = [item[1][0] for item in sorted_items]
        if max(eff_waves) / min(eff_waves) < 1.35:
            continue
        distinct_channels = 1
        last_w = eff_waves[0]
        for w in eff_waves[1:]:
            if w / last_w >= 1.08:
                distinct_channels += 1
                last_w = w
        if distinct_channels < 3:
            continue

        rest_freqs: list[float] = []
        rest_l_nu: list[float] = []
        rest_l_nu_err: list[float] = []
        mjd_vals: list[float] = []
        bands_used: list[str] = []
        for filt_name, (wave_a, a_over_ebv, pts) in sorted_items:
            weights = [1.0 / (e * e) for _, _, e in pts]
            w_sum = sum(weights)
            mag_mean = sum(m * w for (_, m, _), w in zip(pts, weights)) / w_sum
            err_mean = max(math.sqrt(1.0 / w_sum), 0.04)
            mjd_vals.extend(t for t, _, _ in pts)

            a_lam = a_over_ebv * ebv_val
            mag0 = mag_mean - a_lam
            # F_nu (erg s^-1 cm^-2 Hz^-1) = 10^(-0.4 * (m_AB + 48.6))
            f_nu = 10.0 ** (-0.4 * (mag0 + 48.6))
            l_nu = area_factor * f_nu
            # Include a 5% systematic calibration floor to prevent zero-error dominance.
            frac_err = math.hypot(0.921034 * err_mean, 0.05)
            nu_obs = _C_CGS / (wave_a * 1e-8)
            rest_freqs.append(nu_obs * (1.0 + redshift))
            rest_l_nu.append(l_nu)
            rest_l_nu_err.append(max(l_nu * frac_err, 1e-30))
            bands_used.append(filt_name)

        fit = _fit_single_blackbody(rest_freqs, rest_l_nu, rest_l_nu_err)
        if fit is not None and fit["reduced_chi2"] <= 25.0:
            fit["mjd"] = round(sum(mjd_vals) / len(mjd_vals), 2)
            fit["bands"] = bands_used
            fits.append(fit)

    if len(fits) <= 4:
        return fits
    # Select up to 4 representative epochs spanning the timeline (earliest, 1/3, 2/3, latest).
    indices = sorted({0, len(fits) // 3, (2 * len(fits)) // 3, len(fits) - 1})
    return [fits[i] for i in indices]


def _fit_powerlaw_alpha(pts: list[tuple[float, float]], t0: float) -> float | None:
    """Fit F_nu propto (t - t0)^(-alpha) via OLS on m = c + 2.5*alpha*log10(t - t0)."""
    xs = []
    ys = []
    for t, m in pts:
        dt = t - t0
        if dt > 0.05:
            xs.append(2.5 * math.log10(dt))
            ys.append(m)
    if len(xs) < 2:
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom < 1e-6:
        return None
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return round(num / denom, 2)


def _solve_3x3(
    a: list[list[float]], b: list[float]
) -> tuple[float, float, float] | None:
    """Solve a 3x3 linear system via Gaussian elimination with partial pivoting."""
    mat = [row[:] + [rhs] for row, rhs in zip(a, b)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(mat[r][col]))
        if abs(mat[piv][col]) < 1e-12:
            return None
        if piv != col:
            mat[col], mat[piv] = mat[piv], mat[col]
        diag = mat[col][col]
        for j in range(col, 4):
            mat[col][j] /= diag
        for r in range(3):
            if r == col:
                continue
            fac = mat[r][col]
            for j in range(col, 4):
                mat[r][j] -= fac * mat[col][j]
    return mat[0][3], mat[1][3], mat[2][3]


def _fit_single_band_bpl(
    pts: list[tuple[float, float, float]],
    t0: float,
    *,
    smoothness: float = 3.0,
) -> dict[str, Any] | None:
    """Fit a smoothly broken power law vs single power law to post-peak band detections.

    Each point is ``(mjd, mag, magerr)``. Evaluates both the full post-peak series
    and (when spanning >22 days) an early/mid window (<=20 d) so a late-time SN
    bump does not obscure an earlier afterglow jet break.
    """
    clean = [
        (t - t0, m, max(e, 0.05))
        for t, m, e in pts
        if (t - t0) > 0.05 and math.isfinite(m)
    ]
    if len(clean) < 8:
        return None
    clean.sort(key=lambda x: x[0])

    windows: list[tuple[str, list[tuple[float, float, float]]]] = [("full", clean)]
    if clean[-1][0] > 22.0:
        early_win = [p for p in clean if p[0] <= 20.0]
        if len(early_win) >= 8 and early_win[-1][0] / early_win[0][0] >= 3.0:
            windows.append(("early_afterglow", early_win))

    best_overall: dict[str, Any] | None = None
    for win_name, wpts in windows:
        n = len(wpts)
        dts = [p[0] for p in wpts]
        if dts[-1] / dts[0] < 3.0:
            continue
        mags = [p[1] for p in wpts]
        ws = [1.0 / (p[2] * p[2]) for p in wpts]
        log_dts = [math.log10(dt) for dt in dts]
        u_vals = [2.5 * ld for ld in log_dts]

        # Single power-law baseline: m = c0 + alpha * u
        sw = sum(ws)
        swu = sum(w * u for w, u in zip(ws, u_vals))
        swm = sum(w * m for w, m in zip(ws, mags))
        swuu = sum(w * u * u for w, u in zip(ws, u_vals))
        swum = sum(w * u * m for w, u, m in zip(ws, u_vals, mags))
        det_spl = sw * swuu - swu * swu
        if det_spl < 1e-12:
            continue
        c0_spl = (swuu * swm - swu * swum) / det_spl
        alpha_spl = (sw * swum - swu * swm) / det_spl
        chi2_spl = sum(
            w * ((m - (c0_spl + alpha_spl * u)) ** 2)
            for w, u, m in zip(ws, u_vals, mags)
        )
        dof_bpl = max(n - 4, 1)

        # Profile over candidate break times t_b on a log-spaced grid.
        log_lo = log_dts[2] + 0.05
        log_hi = log_dts[-3] - 0.05
        if log_hi <= log_lo:
            continue
        n_grid = 28
        best_win: dict[str, Any] | None = None
        for idx in range(n_grid):
            log_tb = log_lo + (log_hi - log_lo) * idx / (n_grid - 1)
            tb = 10.0**log_tb
            n_pre = sum(1 for dt in dts if dt < tb)
            n_post = n - n_pre
            if n_pre < 3 or n_post < 3:
                continue

            # Closed-form hinge regression: m = m_b + a1*min(x,0) + a2*max(x,0)
            xs = [2.5 * (ld - log_tb) for ld in log_dts]
            f1 = [min(x, 0.0) for x in xs]
            f2 = [max(x, 0.0) for x in xs]
            s00 = sw
            s01 = sum(w * v for w, v in zip(ws, f1))
            s02 = sum(w * v for w, v in zip(ws, f2))
            s11 = sum(w * v * v for w, v in zip(ws, f1))
            s12 = sum(w * v1 * v2 for w, v1, v2 in zip(ws, f1, f2))
            s22 = sum(w * v * v for w, v in zip(ws, f2))
            r0 = swm
            r1 = sum(w * v * m for w, v, m in zip(ws, f1, mags))
            r2 = sum(w * v * m for w, v, m in zip(ws, f2, mags))
            sol = _solve_3x3(
                [[s00, s01, s02], [s01, s11, s12], [s02, s12, s22]],
                [r0, r1, r2],
            )
            if sol is None:
                continue
            mb_hinge, a1, a2 = sol
            # Require a genuine post-peak steepening jet-break signature (already
            # declining pre-break, alpha1 >= 0.05, steepening by >= 0.25).
            if not (0.05 <= a1 <= 2.5 and 0.70 <= a2 <= 4.5 and (a2 - a1) >= 0.25):
                continue

            # Evaluate smooth Beuermann (1999) curve at (a1, a2, tb) with optimal m_b.
            shape = []
            for dt in dts:
                ratio = dt / tb
                t1 = smoothness * a1 * math.log10(ratio)
                t2 = smoothness * a2 * math.log10(ratio)
                hi_t = max(t1, t2)
                log_sum = hi_t + math.log10(
                    0.5 * (10.0 ** (t1 - hi_t) + 10.0 ** (t2 - hi_t))
                )
                shape.append((2.5 / smoothness) * log_sum)
            mb_smooth = sum(w * (m - sh) for w, m, sh in zip(ws, mags, shape)) / sw
            chi2_bpl = sum(
                w * ((m - (mb_smooth + sh)) ** 2) for w, m, sh in zip(ws, mags, shape)
            )
            # Profile-likelihood Gaussian BIC difference (calibrated against intrinsic
            # scatter by flooring chi2_bpl at dof_bpl so tiny magerrs do not inflate dBIC).
            eff_bpl = max(chi2_bpl, float(dof_bpl))
            if chi2_spl <= eff_bpl:
                continue
            delta_bic = n * math.log(chi2_spl / eff_bpl) - 2.0 * math.log(n)
            if delta_bic <= 6.0:
                continue
            if best_win is None or delta_bic > best_win["delta_bic"]:
                best_win = {
                    "t_break_days": round(tb, 2),
                    "t_break_mjd": round(t0 + tb, 2),
                    "alpha1": round(a1, 2),
                    "alpha2": round(a2, 2),
                    "delta_alpha": round(a2 - a1, 2),
                    "m_break": round(mb_smooth, 2),
                    "delta_bic": round(delta_bic, 1),
                    "window": win_name,
                    "n_points": n,
                }

        if best_win is not None:
            # Check for late-time rebrightening / SN bump excess above extrapolated alpha2.
            tb = best_win["t_break_days"]
            a2 = best_win["alpha2"]
            mb = best_win["m_break"]
            late_pts = [p for p in clean if p[0] >= max(1.8 * tb, 14.0)]
            if len(late_pts) >= 3:
                residuals = [
                    (p[0], p[1] - (mb + 2.5 * a2 * math.log10(p[0] / tb)))
                    for p in late_pts
                ]
                bright_excess = [r for r in residuals if r[1] <= -0.35]
                if len(bright_excess) >= 3:
                    peak_ex = min(bright_excess, key=lambda r: r[1])
                    best_win["late_excess_mag"] = round(peak_ex[1], 2)
                    best_win["late_excess_dt_days"] = round(peak_ex[0], 1)
                    best_win["n_late_excess_points"] = len(bright_excess)
            if (
                best_overall is None
                or best_win["delta_bic"] > best_overall["delta_bic"]
            ):
                best_overall = best_win

    return best_overall


def _detect_jet_break(
    by_filter: dict[str, list[dict[str, Any]]],
    t0_ref: float,
    *,
    redshift: float | None = None,
) -> dict[str, Any] | None:
    """Detect an achromatic or per-band broken power-law jet break across optical filters."""
    per_band: list[dict[str, Any]] = []
    for filt, pts in sorted(by_filter.items()):
        good = [
            (
                float(p["mjd"]),
                float(p["mag"]),
                _finite(p.get("magerr")) or 0.08,
            )
            for p in pts
            if _finite(p.get("mjd")) is not None
            and _finite(p.get("mag")) is not None
            and (_finite(p.get("magerr")) or 0.0) < 2.0
        ]
        if len(good) < 8:
            continue
        good.sort(key=lambda x: x[0])
        peak_idx = min(range(len(good)), key=lambda i: good[i][1])
        post_pts = good[peak_idx:]
        res = _fit_single_band_bpl(post_pts, t0_ref)
        if res is not None:
            per_band.append({"filter": filt, **res})

    if not per_band:
        return None

    per_band.sort(key=lambda r: -r["delta_bic"])
    tbs = sorted(r["t_break_days"] for r in per_band)
    a1s = sorted(r["alpha1"] for r in per_band)
    a2s = sorted(r["alpha2"] for r in per_band)
    mid = len(tbs) // 2
    med_tb = tbs[mid]
    med_a1 = a1s[mid]
    med_a2 = a2s[mid]
    achromatic = len(per_band) >= 2 and all(
        (med_tb / 1.8) <= r["t_break_days"] <= (med_tb * 1.8) for r in per_band[:3]
    )

    out: dict[str, Any] = {
        "t0_mjd": round(t0_ref, 4),
        "median_t_break_days": round(med_tb, 2),
        "t_break_mjd": round(t0_ref + med_tb, 2),
        "median_alpha1": round(med_a1, 2),
        "median_alpha2": round(med_a2, 2),
        "delta_alpha": round(med_a2 - med_a1, 2),
        "achromatic": achromatic,
        "n_bands_breaking": len(per_band),
        "per_band": per_band[:4],
    }

    # Analytical on-axis jet opening angle (Sari et al. 1999) for fiducial E_{K,iso}=1e53 erg, n0=1 cm^-3:
    # t_jet = 0.26 * (1 + z) * (E_52 / n0)^(1/3) * (theta_j / 0.1 rad)^(8/3) days.
    if redshift is not None and redshift >= 0 and med_tb > 0:
        z_fac = 1.0 + redshift
        e52 = 10.0  # fiducial 1e53 erg
        theta_rad = 0.1 * (
            (med_tb / (0.26 * z_fac * (e52 ** (1.0 / 3.0)))) ** (3.0 / 8.0)
        )
        out["theta_jet_deg_fiducial"] = round(math.degrees(theta_rad), 1)

    # Summarize any late-time SN / rebrightening bump excess above the post-break power law.
    excess_bands = [r for r in per_band if r.get("late_excess_mag") is not None]
    if excess_bands:
        best_ex = min(excess_bands, key=lambda r: r["late_excess_mag"])
        out["late_rebrightening_bump"] = {
            "peak_excess_mag": best_ex["late_excess_mag"],
            "peak_dt_days": best_ex["late_excess_dt_days"],
            "n_bands": len(excess_bands),
            "filters": [r["filter"] for r in excess_bands],
        }
    return out


def _reliable_photometry_points(
    pts: list[dict[str, Any]],
    *,
    primary_max_magerr: float = 0.5,
    fallback_max_magerr: float = 2.0,
) -> list[dict[str, Any]]:
    """Filter out sentinel (e.g. magerr=99) and very low-SNR points with graceful fallback."""
    strict = [
        p
        for p in pts
        if (merr := _finite(p.get("magerr"))) is None
        or (0.0 <= merr < primary_max_magerr)
    ]
    if strict:
        return strict
    relaxed = [
        p
        for p in pts
        if (merr := _finite(p.get("magerr"))) is None
        or (0.0 <= merr < fallback_max_magerr)
    ]
    return relaxed


def _compute_lightcurve_diagnostics(
    detections: list[dict[str, Any]],
    by_filter: dict[str, list[dict[str, Any]]],
    redshift: float | None,
    peak_abs_mag: float | None,
    *,
    ebv: float | None = None,
    dl_mpc: float | None = None,
    last_nondet_mjd: float | None = None,
    trigger_mjd: float | None = None,
    afterglow: bool = False,
) -> dict[str, Any]:
    """Compute deterministic photometric evolution diagnostics for interpretation."""
    diag: dict[str, Any] = {
        "obs_baseline_days": None,
        "rest_baseline_days": None,
        "rise_upper_bound_days": None,
        "decline_rates": [],
        "jet_break": None,
        "colors": [],
        "optical_spectral_index_beta": None,
        "approx_peak_luminosity_erg_s": None,
        "blackbody_epochs": [],
    }
    if not detections:
        return diag

    first_mjd = float(detections[0]["mjd"])
    obs_span = float(detections[-1]["mjd"]) - first_mjd
    diag["obs_baseline_days"] = round(obs_span, 2)
    if redshift is not None and redshift > 0:
        diag["rest_baseline_days"] = round(obs_span / (1.0 + redshift), 2)

    if last_nondet_mjd is not None and last_nondet_mjd < first_mjd:
        diag["rise_upper_bound_days"] = round(first_mjd - last_nondet_mjd, 2)

    # Reference epoch t0 for temporal power-law fits F_nu propto (t - t0)^(-alpha):
    # anchor to a confirmed GRB/GCN trigger time when available and preceding discovery.
    if trigger_mjd is not None and 0.0 <= (first_mjd - trigger_mjd) <= 10.0:
        t0_ref = float(trigger_mjd)
    elif last_nondet_mjd is not None and 0.0 < (first_mjd - last_nondet_mjd) <= 5.0:
        t0_ref = 0.5 * (last_nondet_mjd + first_mjd)
    else:
        t0_ref = first_mjd - 0.5
    diag["t0_ref_mjd"] = t0_ref

    if peak_abs_mag is not None:
        # Approximate optical nu*L_nu (at ~6200 A) from absolute AB magnitude:
        # L_nu = 4*pi*(10 pc)^2 * 10^(-0.4*(M_AB + 48.6)), nu ~ 4.84e14 Hz.
        l_nu = 4.345e20 * (10.0 ** (-0.4 * peak_abs_mag))
        diag["approx_peak_luminosity_erg_s"] = float(f"{l_nu * 4.84e14:.2e}")

    # Post-peak decline rates (mag/day) and power-law decay indices alpha.
    rates = []
    for filt, pts in sorted(by_filter.items()):
        good = _reliable_photometry_points(
            pts, primary_max_magerr=0.5, fallback_max_magerr=2.0
        )
        if len(good) < 3:
            continue
        peak_idx = min(range(len(good)), key=lambda i: float(good[i]["mag"]))
        peak = good[peak_idx]
        peak_mjd = float(peak["mjd"])
        peak_mag = float(peak["mag"])
        post = [p for p in good[peak_idx + 1 :] if float(p["mjd"]) - peak_mjd >= 0.5]
        if not post:
            continue
        last_pt = post[-1]
        dt_total = float(last_pt["mjd"]) - peak_mjd
        dm_total = float(last_pt["mag"]) - peak_mag
        overall_alpha = _fit_powerlaw_alpha(
            [(peak_mjd, peak_mag)] + [(float(p["mjd"]), float(p["mag"])) for p in post],
            t0_ref,
        )
        entry: dict[str, Any] = {
            "filter": filt,
            "n_post_peak": len(post),
            "post_peak_days": round(dt_total, 2),
            "overall_rate_mag_per_day": round(dm_total / dt_total, 4),
        }
        if overall_alpha is not None:
            entry["overall_powerlaw_alpha"] = overall_alpha
        early_pts = [p for p in post if 0.5 <= (float(p["mjd"]) - peak_mjd) <= 15.0]
        if early_pts:
            e_pt = early_pts[-1]
            dt_early = float(e_pt["mjd"]) - peak_mjd
            entry["early_rate_mag_per_day"] = round(
                (float(e_pt["mag"]) - peak_mag) / dt_early, 4
            )
            entry["early_window_days"] = round(dt_early, 2)
            early_alpha = _fit_powerlaw_alpha(
                [(peak_mjd, peak_mag)]
                + [(float(p["mjd"]), float(p["mag"])) for p in early_pts],
                t0_ref,
            )
            if early_alpha is not None:
                entry["early_powerlaw_alpha"] = early_alpha
        rates.append(entry)
    # Keep the top 4 best-sampled post-peak bands to avoid prompt bloat.
    rates.sort(key=lambda r: -r["n_post_peak"])
    diag["decline_rates"] = rates[:4]
    if afterglow:
        diag["jet_break"] = _detect_jet_break(by_filter, t0_ref, redshift=redshift)

    # Quasi-simultaneous optical colors (g-r, r-i) within 0.25 day + optical
    # spectral index beta (F_nu propto nu^-beta) using sncosmo bandpasses & G23 extinction.
    by_broad: dict[str, list[tuple[float, float, str]]] = {}
    for p in detections:
        if (_finite(p.get("magerr")) or 0.0) >= 2.0:
            continue
        raw_filt = str(p.get("filter") or "")
        b = _canonical_band(raw_filt)
        if b:
            by_broad.setdefault(b, []).append(
                (float(p["mjd"]), float(p["mag"]), raw_filt)
            )

    colors = []
    for b1, b2 in (("g", "r"), ("r", "i")):
        pts1 = by_broad.get(b1) or []
        pts2 = by_broad.get(b2) or []
        if not pts1 or not pts2:
            continue
        pairs: list[tuple[float, float, str, str]] = []
        for t1, m1, f1 in pts1:
            nearest = min(pts2, key=lambda x: abs(x[0] - t1))
            if abs(nearest[0] - t1) <= 0.25:
                pairs.append((t1, round(m1 - nearest[1], 2), f1, nearest[2]))
        if not pairs:
            continue
        first_t, first_c, first_f1, first_f2 = pairs[0]
        last_t, last_c, last_f1, last_f2 = pairs[-1]

        def _pair_props(f1: str, f2: str) -> tuple[float, float]:
            p1 = resolve_bandpass_properties(f1) or (
                _BAND_EFF_WAVELENGTH_A[b1],
                _MW_A_OVER_EBV[b1],
            )
            p2 = resolve_bandpass_properties(f2) or (
                _BAND_EFF_WAVELENGTH_A[b2],
                _MW_A_OVER_EBV[b2],
            )
            mw_exc = (p1[1] - p2[1]) * ebv if ebv is not None else 0.0
            den = 2.5 * math.log10(p2[0] / p1[0])
            return mw_exc, den

        first_mw_excess, first_denom = _pair_props(first_f1, first_f2)
        first_c0 = round(first_c - first_mw_excess, 2)
        beta_first = round(first_c0 / first_denom, 2)
        c_entry: dict[str, Any] = {
            "color": f"{b1}-{b2}",
            "n_epochs": len(pairs),
            "first_mjd": round(first_t, 2),
            "first_mag": first_c,
            "first_mw_corrected_mag": first_c0,
            "first_spectral_index_beta": beta_first,
        }
        if last_t - first_t >= 2.0:
            last_mw_excess, last_denom = _pair_props(last_f1, last_f2)
            last_c0 = round(last_c - last_mw_excess, 2)
            c_entry["latest_mjd"] = round(last_t, 2)
            c_entry["latest_mag"] = last_c
            c_entry["latest_mw_corrected_mag"] = last_c0
            c_entry["delta_mag"] = round(last_c - first_c, 2)
            c_entry["latest_spectral_index_beta"] = round(last_c0 / last_denom, 2)
        colors.append(c_entry)
        if diag["optical_spectral_index_beta"] is None:
            diag["optical_spectral_index_beta"] = beta_first
    diag["colors"] = colors
    diag["characteristic_duration"] = _run_diagnostic(
        compute_characteristic_duration, detections, redshift=redshift
    )
    diag["blackbody_epochs"] = _fit_blackbody_epochs(
        detections, redshift=redshift, dl_mpc=dl_mpc, ebv=ebv
    )
    diag["blackbody_evolution"] = _run_diagnostic(
        compute_blackbody_evolution,
        detections,
        redshift=redshift,
        dl_mpc=dl_mpc,
        ebv=ebv,
        t0_mjd=t0_ref,
        resolve_bandpass=resolve_bandpass_properties,
        fit_single_bb=_fit_single_blackbody,
    )
    diag["substructure"] = _run_diagnostic(
        detect_lightcurve_substructure,
        detections,
        redshift=redshift,
        ebv=ebv,
        t0_mjd=t0_ref,
        resolve_bandpass=resolve_bandpass_properties,
    )
    return diag


def _fmt_param_val(val: Any) -> str | None:
    """Format a scalar fit parameter compactly for prose/tables."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if not math.isfinite(val):
            return None
        av = abs(val)
        if av == 0.0:
            return "0"
        if av >= 1e5 or av < 1e-3:
            return f"{val:.2e}"
        if av >= 100:
            return f"{val:.1f}"
        return f"{val:.3f}"
    if isinstance(val, str):
        cleaned = val.strip()
        return cleaned[:80] if cleaned else None
    return None


_MSUN_G = 1.98847e33


def _derive_sn_explosion_params(raw_params: dict[str, Any]) -> dict[str, str]:
    """Derive M_Ni (M_sun) and homologous kinetic energy E_K (erg) from Arnett/Redback params."""
    derived: dict[str, str] = {}
    mej = _finite(raw_params.get("mej") or raw_params.get("mejecta"))
    fni = _finite(raw_params.get("f_nickel") or raw_params.get("fnickel"))
    vej = _finite(raw_params.get("vej") or raw_params.get("vejecta"))
    if mej is not None and mej > 0 and fni is not None and 0 < fni <= 1.0:
        derived["M_Ni_Msun"] = f"{mej * fni:.3f}"
    if mej is not None and mej > 0 and vej is not None and vej > 0:
        # Homologous uniform-density sphere (Lyman et al. 2016): E_K = (3/10) M_ej v_ej^2.
        v_cms = vej * 1e5 if vej < 1e6 else vej
        e_k = 0.3 * (mej * _MSUN_G) * (v_cms**2)
        if math.isfinite(e_k) and e_k > 0:
            derived["E_K_erg"] = f"{e_k:.2e}"
    return derived


def summarize_analysis_results(
    service_name: str,
    results: Any,
    *,
    analysis_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract compact physical model parameters from a SkyPortal ObjAnalysis results payload."""
    rec = analysis_record if isinstance(analysis_record, dict) else {}
    if not isinstance(results, dict) or not results:
        # Fallback for Fiesta/Redback records carrying model_lightcurves/analysis_parameters
        # even when the HDF5/JSON results blob was not unpacked.
        mlcs = rec.get("model_lightcurves")
        ap = rec.get("analysis_parameters") or {}
        if isinstance(mlcs, dict) and mlcs:
            mnames = list(mlcs.keys())
            model_str = ", ".join(mnames[:6])
            params = {
                m.replace("Model", ""): f"{len(bands)} bands"
                for m, bands in list(mlcs.items())[:6]
                if isinstance(bands, dict)
            }
            return {
                "model": model_str,
                "parameters": params,
                "summary_line": "; ".join(f"{k}={v}" for k, v in params.items())[:400],
            }
        if rec.get("model_name") or ap.get("source") or ap.get("sources"):
            m = rec.get("model_name") or ap.get("source")
            if not m and isinstance(ap.get("sources"), list):
                m = ", ".join(str(s) for s in ap["sources"][:6])
            return {
                "model": str(m) if m else None,
                "parameters": {},
                "summary_line": "",
            }
        return {"model": None, "parameters": {}, "summary_line": ""}

    params: dict[str, str] = {}
    model_name: str | None = None

    # 1. Redback (source + medians + log_evidence, including single or joint afterglow+SN)
    if isinstance(results.get("medians"), dict):
        model_name = str(
            results.get("source")
            or results.get("model")
            or rec.get("model_name")
            or "redback"
        )
        preferred = (
            "f_nickel",
            "mej",
            "vej",
            "p0",
            "bp",
            "log10_E0",
            "thetaObs",
            "thetaCore",
            "alpha_1",
            "alpha_2",
            "t_break",
            "log10_mass",
            "log10_radius",
            "log10_energy",
            "t0",
        )
        meds = results["medians"]
        ordered_keys = [k for k in preferred if k in meds] + [
            k for k in meds if k not in preferred
        ]
        for k in ordered_keys[:10]:
            fv = _fmt_param_val(meds[k])
            if fv is not None:
                params[str(k)] = fv
        for dk, dv in _derive_sn_explosion_params(meds).items():
            params.setdefault(dk, dv)
        lz = _finite(results.get("log_evidence"))
        if lz is not None:
            lze = _finite(results.get("log_evidence_error"))
            params["lnZ"] = (
                f"{lz:.2f} +/- {lze:.2f}" if lze is not None else f"{lz:.2f}"
            )

    # 2. MOSFiT / Redback-bridge (model/source + posterior_medians)
    elif isinstance(results.get("posterior_medians"), dict):
        model_name = str(
            results.get("source")
            or results.get("model")
            or rec.get("model_name")
            or "mosfit"
        )
        preferred = (
            "f_nickel",
            "mej",
            "vej",
            "mejecta",
            "fnickel",
            "vejecta",
            "p0",
            "bp",
            "log10_E0",
            "thetaObs",
            "thetaCore",
            "alpha_1",
            "alpha_2",
            "t_break",
            "temperature",
            "reference_texplosion",
            "avhost",
            "nhhost",
            "kappa",
        )
        pm = results["posterior_medians"]
        ordered_keys = [k for k in preferred if k in pm] + [
            k for k in pm if k not in preferred
        ]
        for k in ordered_keys[:10]:
            fv = _fmt_param_val(pm[k])
            if fv is not None:
                params[str(k)] = fv
        for dk, dv in _derive_sn_explosion_params(pm).items():
            params.setdefault(dk, dv)
        lz = _finite(results.get("log_evidence"))
        if lz is not None:
            lze = _finite(results.get("log_evidence_error"))
            params["lnZ"] = (
                f"{lz:.2f} +/- {lze:.2f}" if lze is not None else f"{lz:.2f}"
            )

    # 3. Fiesta grouped surrogate fits (models: {ModelName: {param: val}})
    elif isinstance(results.get("models"), dict):
        fitted_models = [
            (mname, mvals)
            for mname, mvals in results["models"].items()
            if isinstance(mvals, dict) and mvals
        ]
        if fitted_models:
            # Prioritize AfterglowModel and SN/TDE models first if more than 4 exist.
            fitted_models.sort(
                key=lambda item: (
                    0 if "afterglow" in item[0].lower() else 1,
                    item[0],
                )
            )
            model_name = ", ".join(m for m, _ in fitted_models[:5])
            for mname, mvals in fitted_models[:5]:
                short_m = mname.replace("Model", "")
                bits = []
                for k, v in list(mvals.items())[:5]:
                    fv = _fmt_param_val(v)
                    if fv is not None:
                        bits.append(f"{k}={fv}")
                for dk, dv in _derive_sn_explosion_params(mvals).items():
                    bits.append(f"{dk}={dv}")
                if bits:
                    params[short_m] = ", ".join(bits)

    # 4. jax-snana / sncosmo SALT fits (PKMJD, x1, c, mB, chi_squared/ndof)
    elif "x1" in results and "c" in results:
        model_name = str(results.get("source") or results.get("model") or "SALT")
        for key in ("PKMJD", "x1", "c", "mB"):
            val = _finite(results.get(key))
            if val is None:
                continue
            err = _finite(results.get(f"{key}_err"))
            params[key] = (
                f"{val:.3f} +/- {err:.3f}" if err is not None else f"{val:.3f}"
            )
        chi2 = _finite(results.get("chi_squared"))
        ndof = _finite(results.get("ndof"))
        if chi2 is not None and ndof is not None and ndof > 0:
            params["chi2/dof"] = f"{chi2 / ndof:.2f}"

    # 5. SNID-SAGE spectral classification (classification + template_matches)
    elif (
        isinstance(results.get("classification"), dict)
        and "template_matches" in results
    ):
        cls_obj = results["classification"]
        model_name = "SNID-SAGE"
        sn_type = " ".join(
            str(x) for x in (cls_obj.get("type"), cls_obj.get("subtype")) if x
        ).strip()
        if sn_type:
            params["type"] = sn_type
        if _finite(cls_obj.get("redshift")) is not None:
            params["z"] = f"{float(cls_obj['redshift']):.4f}"
        age = _finite(cls_obj.get("age"))
        if age is not None:
            age_err = _finite(cls_obj.get("age_error"))
            params["phase_d"] = (
                f"{age:+.1f} +/- {age_err:.1f}"
                if age_err is not None
                else f"{age:+.1f}"
            )
        if cls_obj.get("match_quality"):
            params["quality"] = str(cls_obj["match_quality"])
        matches = results.get("template_matches") or []
        if matches and isinstance(matches[0], dict) and matches[0].get("template"):
            params["top_template"] = str(matches[0]["template"])

    # 6. NGSF spectral template matching (passes.*.rows[0])
    elif isinstance(results.get("passes"), dict):
        model_name = "NGSF"
        top_row = None
        for p_val in results["passes"].values():
            rows = p_val.get("rows") if isinstance(p_val, dict) else None
            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                top_row = rows[0]
                break
        if top_row:
            for src_k, dst_k in (
                ("SN", "template"),
                ("GALAXY", "host_template"),
                ("Z", "z"),
                ("Phase", "phase_d"),
                ("Frac(SN)", "frac_sn"),
            ):
                fv = _fmt_param_val(top_row.get(src_k))
                if fv is not None:
                    params[dst_k] = fv

    # 7. Probabilistic classifiers (ORACLE, FLEET, etc.)
    elif isinstance(results.get("probabilities"), dict):
        model_name = str(results.get("model") or service_name)
        if results.get("predicted"):
            params["predicted"] = str(results["predicted"])
        probs = [
            (str(k), _finite(v))
            for k, v in results["probabilities"].items()
            if _finite(v) is not None
        ]
        probs.sort(key=lambda x: -(x[1] or 0.0))
        if probs:
            params["top_classes"] = ", ".join(
                f"{k}={v:.2f}" for k, v in probs[:3] if v is not None
            )

    # 8. Generic scalar fallback for other SkyPortal fitters (PeriodFind, PyGRB, etc.)
    else:
        model_name = (
            str(results.get("model") or results.get("source"))
            if (results.get("model") or results.get("source"))
            else None
        )
        skip = {
            "resource_id",
            "n_rows_input",
            "context_error",
            "errors",
            "fixed_z_skipped_as_duplicate",
        }
        for k, v in results.items():
            if k in skip or isinstance(v, (dict, list)):
                continue
            fv = _fmt_param_val(v)
            if fv is not None:
                params[str(k)] = fv
            if len(params) >= 6:
                break

    # Enrich spectral classifiers (NGSF, SNID-SAGE, etc.) with structured P-Cygni /
    # continuum / host-line spectral_diagnostics whenever present.
    sdiag = results.get("spectral_diagnostics")
    if isinstance(sdiag, dict):
        if model_name is None:
            model_name = str(results.get("model") or service_name)
        s_sum = sdiag.get("summary") if isinstance(sdiag.get("summary"), dict) else {}
        v_phot = _finite(s_sum.get("v_phot_km_s"))
        if v_phot is not None:
            v_err = _finite(s_sum.get("v_phot_err_km_s"))
            v_line = s_sum.get("v_phot_line")
            v_txt = (
                f"{v_phot:.0f} +/- {v_err:.0f} km/s"
                if v_err is not None
                else f"{v_phot:.0f} km/s"
            )
            if v_line:
                v_txt += f" ({v_line})"
            params["v_phot"] = v_txt
        cont = (
            sdiag.get("continuum") if isinstance(sdiag.get("continuum"), dict) else {}
        )
        c_mod = s_sum.get("continuum_model") or cont.get("model")
        if c_mod:
            c_bits = [str(c_mod)]
            t_k = _finite(s_sum.get("continuum_temp_k") or cont.get("temperature_k"))
            b_lam = _finite(
                s_sum.get("powerlaw_beta_lambda") or cont.get("powerlaw_beta_lambda")
            )
            if t_k is not None:
                c_bits.append(f"T={t_k:.0f} K")
            if b_lam is not None:
                c_bits.append(f"beta_lam={b_lam:+.2f}")
            params["continuum"] = ", ".join(c_bits)
        abs_lines = sdiag.get("absorption_lines") or []
        if isinstance(abs_lines, list) and abs_lines:
            l_bits = []
            for item in abs_lines[:3]:
                if not isinstance(item, dict) or not item.get("line"):
                    continue
                vel = _finite(item.get("velocity_km_s"))
                pew = _finite(item.get("pew_a"))
                if vel is not None:
                    piece = f"{item['line']} {vel:.0f} km/s"
                    if pew is not None:
                        piece += f" (pEW={pew:.0f} A)"
                    l_bits.append(piece)
            if l_bits:
                params["abs_lines"] = ", ".join(l_bits)
        host_lines = sdiag.get("host_emission_lines") or []
        if isinstance(host_lines, list) and host_lines:
            h_names = [
                str(h["line"])
                for h in host_lines[:6]
                if isinstance(h, dict) and h.get("line")
            ]
            if h_names:
                params["host_lines"] = ", ".join(h_names)
        ebv_balmer = _finite(
            s_sum.get("balmer_ebv_host")
            if s_sum.get("balmer_ebv_host") is not None
            else sdiag.get("balmer_ebv_host")
        )
        if ebv_balmer is not None:
            params["balmer_E(B-V)_host"] = f"{ebv_balmer:.3f} mag"

    summary_line = "; ".join(f"{k}={v}" for k, v in params.items())
    return {
        "model": model_name,
        "parameters": params,
        "summary_line": summary_line[:500],
    }


def _synthesize_joint_afterglow_sn(
    analysis_summaries: list[dict[str, Any]],
    jet_break: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Synthesize joint Fiesta_OSG / Redback afterglow + supernova model outputs."""
    afterglow_fit: dict[str, Any] | None = None
    sn_fit: dict[str, Any] | None = None
    joint_fit: dict[str, Any] | None = None

    for anl in analysis_summaries:
        svc_l = str(anl.get("service_name") or "").lower()
        mod_l = str(anl.get("model") or "").lower()
        params = anl.get("parameters") or {}
        has_ag = "afterglow" in mod_l or "Afterglow" in params or "thetaObs" in params
        has_sn = any(
            tok in mod_l
            for tok in ("arnett", "magnetar", "sn", "bazin", "villar", "shock_cooling")
        ) or any(k in params for k in ("f_nickel", "mej", "M_Ni_Msun"))
        if (
            has_ag
            and has_sn
            and ("redback" in svc_l or "joint" in mod_l or "+" in mod_l)
        ):
            joint_fit = anl
        if has_ag and afterglow_fit is None:
            afterglow_fit = anl
        if (
            (
                "redback" in svc_l
                or "arnett" in mod_l
                or "magnetar" in mod_l
                or "mosfit" in svc_l
            )
            and has_sn
            and sn_fit is None
        ):
            sn_fit = anl

    if joint_fit is None and not (afterglow_fit and (sn_fit or jet_break)):
        return None

    synth: dict[str, Any] = {"mode": "joint_model" if joint_fit else "combined_fits"}
    if joint_fit is not None:
        synth["joint_service"] = joint_fit.get("service_name")
        synth["joint_model"] = joint_fit.get("model")
        synth["joint_parameters"] = joint_fit.get("parameters") or {}
    if afterglow_fit is not None:
        synth["afterglow_service"] = afterglow_fit.get("service_name")
        synth["afterglow_model"] = afterglow_fit.get("model")
        ag_params = afterglow_fit.get("parameters") or {}
        synth["afterglow_summary"] = (
            ag_params.get("Afterglow")
            or afterglow_fit.get("parameter_summary")
            or afterglow_fit.get("status_message")
        )
    if sn_fit is not None:
        synth["sn_service"] = sn_fit.get("service_name")
        synth["sn_model"] = sn_fit.get("model")
        synth["sn_parameters"] = sn_fit.get("parameters") or {}
        synth["sn_summary"] = sn_fit.get("parameter_summary") or sn_fit.get(
            "status_message"
        )
    if jet_break is not None:
        synth["bpl_t_break_days"] = jet_break.get("median_t_break_days")
        synth["bpl_alpha1"] = jet_break.get("median_alpha1")
        synth["bpl_alpha2"] = jet_break.get("median_alpha2")
        if jet_break.get("late_rebrightening_bump"):
            synth["late_sn_bump"] = jet_break["late_rebrightening_bump"]
    return synth


def _extract_model_overlays(
    analyses: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Extract per-filter model light-curve overlays from Fiesta_OSG / Redback analyses."""
    overlays: list[dict[str, Any]] = []
    for anl in analyses or []:
        svc = str(anl.get("service_name") or "Model")
        # 1. Single-model overlay (Redback / single Fiesta)
        mlc = anl.get("model_lightcurve")
        if isinstance(mlc, dict) and mlc:
            mname = str(
                anl.get("model_name") or (anl.get("results") or {}).get("source") or svc
            )
            overlays.append({"label": f"{mname} ({svc})", "curves": mlc})
        # 2. Grouped Fiesta overlays: prioritize AfterglowModel, then Bazin/Villar/TDE
        mlcs = anl.get("model_lightcurves")
        if isinstance(mlcs, dict) and mlcs:
            priority = sorted(
                mlcs.items(),
                key=lambda kv: (
                    0
                    if "afterglow" in kv[0].lower()
                    else (1 if "bazin" in kv[0].lower() else 2),
                    kv[0],
                ),
            )
            for mname, curves in priority[:2]:
                if isinstance(curves, dict) and curves:
                    overlays.append(
                        {"label": mname.replace("Model", ""), "curves": curves}
                    )
        if len(overlays) >= 2:
            break
    return overlays[:2]


_SN_MODEL_TOKENS = (
    "salt",
    "mosfit",
    "snia",
    "sn_ia",
    "slsn",
    "csm",
    "magnetar",
    "arnett",
    "sncosmo",
    "jax-snana",
    "snana",
)
_NON_SN_CLASS_TOKENS = (
    "agn",
    "qso",
    "quasar",
    "blazar",
    "cv",
    "cataclysmic",
    "nova",
    "variable",
    "star",
    "varstar",
    "tde",
    "tidal disruption",
)


def assess_analysis_plausibility(
    service_name: str,
    model_name: str | None,
    results: Any,
    *,
    classifications: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Return physical plausibility warnings for automated SkyPortal model fits."""
    warnings: list[str] = []
    if not isinstance(results, dict) or not results:
        return warnings

    # Flatten nested median/posterior dictionaries for uniform numeric inspection.
    numeric: dict[str, float] = {}
    for container in (
        results,
        results.get("medians") if isinstance(results.get("medians"), dict) else {},
        (
            results.get("posterior_medians")
            if isinstance(results.get("posterior_medians"), dict)
            else {}
        ),
    ):
        for k, v in container.items():
            fv = _finite(v)
            if fv is not None:
                numeric[str(k).lower()] = fv

    model_l = f"{service_name} {model_name or ''}".lower()

    # 1. Unphysical supernova ejecta mass or velocity.
    mejecta = numeric.get("mejecta") or numeric.get("mej") or numeric.get("m_ej")
    if mejecta is not None and mejecta > 30.0:
        warnings.append(
            f"Unusually high fitted ejecta mass (M_ej={mejecta:.1f} M_sun > 30 M_sun); "
            "treat fit with caution or check for non-supernova origin."
        )
    vejecta = numeric.get("vejecta") or numeric.get("vej") or numeric.get("v_ej")
    if vejecta is not None and vejecta > 50000.0:
        warnings.append(
            f"Extreme fitted ejecta velocity (v_ej={vejecta:.0f} km/s > 50,000 km/s)."
        )

    # 2. Poor goodness-of-fit (high reduced chi-squared).
    chi2 = numeric.get("chi_squared") or numeric.get("chi2")
    ndof = numeric.get("ndof") or numeric.get("dof")
    if chi2 is not None and ndof is not None and ndof > 0:
        red_chi2 = chi2 / ndof
        if red_chi2 > 10.0:
            warnings.append(
                f"Poor model goodness-of-fit (chi2/dof={red_chi2:.1f} > 10)."
            )
    elif numeric.get("reduced_chi2") is not None and numeric["reduced_chi2"] > 10.0:
        warnings.append(
            f"Poor model goodness-of-fit (chi2/dof={numeric['reduced_chi2']:.1f} > 10)."
        )

    # 3. Supernova-specific fitter applied to a strongly non-SN classified object.
    is_sn_fitter = any(tok in model_l for tok in _SN_MODEL_TOKENS) and not any(
        tok in model_l for tok in ("tde", "kilonova", "kn", "afterglow", "grb")
    )
    if is_sn_fitter and classifications:
        top = classifications[0]
        top_cls = str(top.get("classification") or "").lower()
        top_prob = _finite(top.get("probability"))
        if any(
            re.search(rf"\b{re.escape(tok)}\b", top_cls) for tok in _NON_SN_CLASS_TOKENS
        ) and (top_prob is None or top_prob >= 0.6):
            prob_txt = f" (p={top_prob:.2f})" if top_prob is not None else ""
            warnings.append(
                f"SN-oriented model ({model_name or service_name}) may be inapplicable to "
                f"a source classified as {top.get('classification')}{prob_txt}."
            )

    return warnings


def _extract_host_and_catalog_context(
    source: dict[str, Any],
    *,
    redshift: float | None,
    annotations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Summarize associated host galaxy and curated public catalog crossmatches."""
    ctx: dict[str, Any] = {}

    host = source.get("host")
    if isinstance(host, dict) and host:
        host_info: dict[str, Any] = {}
        if host.get("name"):
            host_info["name"] = str(host["name"])
        if host.get("catalog_name"):
            host_info["catalog"] = str(host["catalog_name"])
        if _finite(host.get("redshift")) is not None:
            host_info["redshift"] = round(float(host["redshift"]), 5)
        if _finite(host.get("distmpc")) is not None:
            host_info["dist_mpc"] = round(float(host["distmpc"]), 2)
        if _finite(host.get("magb")) is not None:
            host_info["mag_b"] = round(float(host["magb"]), 2)
        if _finite(host.get("magk")) is not None:
            host_info["mag_k"] = round(float(host["magk"]), 2)
        if host_info:
            ctx["host_galaxy"] = host_info

    host_offset_arcsec = _finite(source.get("host_offset"))
    if host_offset_arcsec is None:
        host_offset_arcsec = _finite(source.get("offset"))
        if host_offset_arcsec == 0.0 and not ctx.get("host_galaxy"):
            host_offset_arcsec = None
    if host_offset_arcsec is not None and host_offset_arcsec >= 0.0:
        ctx["host_offset_arcsec"] = round(host_offset_arcsec, 2)
        host_dist_kpc = None
        if redshift is not None and redshift > 0.0:
            try:
                cosmo = establish_cosmology()
                d_a_kpc = float(
                    cosmo.angular_diameter_distance(redshift).to_value(u.kpc)
                )
                host_dist_kpc = (
                    host_offset_arcsec * (math.pi / (180.0 * 3600.0)) * d_a_kpc
                )
            except Exception:
                host_dist_kpc = None
        if host_dist_kpc is not None:
            ctx["projected_offset_kpc"] = round(host_dist_kpc, 2)

    tns_info = source.get("tns_info")
    if isinstance(tns_info, dict) and tns_info:
        tns_ctx: dict[str, Any] = {}
        for src_k, dst_k in (
            ("type", "tns_type"),
            ("hostname", "tns_host"),
            ("host_redshift", "tns_host_z"),
            ("reporting_group", "reporting_group"),
            ("discovery_data_source", "discovery_survey"),
        ):
            val = tns_info.get(src_k)
            if isinstance(val, dict):
                val = val.get("group_name") or val.get("name")
            if val is not None and str(val).strip():
                tns_ctx[dst_k] = str(val).strip()[:120]
        if tns_ctx:
            ctx["tns_metadata"] = tns_ctx

    # Curated public catalog annotations (Legacy Survey photo-z, WISE colors, Gaia/PS1 star-galaxy score).
    catalog_highlights: list[str] = []
    seen_keys: set[str] = set()
    for ann in annotations or []:
        origin = str(ann.get("origin") or "").strip()
        if not origin or origin.startswith("valency:"):
            continue
        data = ann.get("data")
        if not isinstance(data, dict) or not data:
            continue
        origin_l = origin.lower()
        bits: list[str] = []
        # Legacy Survey / photo-z
        for zk in ("z_phot_median", "z_phot_mean", "photoz", "z_phot", "zphot"):
            zv = _finite(data.get(zk))
            if zv is not None and 0.0 <= zv <= 10.0:
                bits.append(f"photo-z={zv:.3f}")
                break
        # WISE mid-IR colors (AGN vs galaxy diagnostic)
        w1 = _finite(data.get("w1mpro") or data.get("W1") or data.get("w1"))
        w2 = _finite(data.get("w2mpro") or data.get("W2") or data.get("w2"))
        if w1 is not None and w2 is not None:
            bits.append(f"W1-W2={w1 - w2:+.2f} mag (W1={w1:.2f})")
        # PS1 / Star-galaxy score
        for sgk in ("sgscore1", "sgscore", "ps1_sgscore"):
            sg = _finite(data.get(sgk))
            if sg is not None and 0.0 <= sg <= 1.0:
                bits.append(f"SGScore={sg:.2f}")
                break
        # Gaia parallax / proper motion / G mag
        if "gaia" in origin_l:
            gmag = _finite(data.get("phot_g_mean_mag") or data.get("Gmag"))
            plx = _finite(data.get("parallax") or data.get("Plx"))
            if gmag is not None:
                bits.append(f"G={gmag:.2f} mag")
            if plx is not None:
                bits.append(f"parallax={plx:.2f} mas")
        # ORACLE / contextual host classifier annotations
        if not bits and any(
            tok in origin_l
            for tok in ("oracle", "ghost", "ls", "legacy", "wise", "ps1", "sdss")
        ):
            for k, v in list(data.items())[:4]:
                fv = _fmt_param_val(v)
                if fv is not None:
                    bits.append(f"{k}={fv}")
        if bits:
            key = f"{origin}:{','.join(bits)}"
            if key not in seen_keys:
                seen_keys.add(key)
                catalog_highlights.append(f"{origin}: {', '.join(bits[:4])}")
        if len(catalog_highlights) >= 5:
            break

    if catalog_highlights:
        ctx["catalog_crossmatches"] = catalog_highlights
    return ctx


def _flatten_nested_props(obj: Any, out: dict[str, Any], depth: int = 0) -> None:
    """Flatten nested JSONB dicts (GcnProperty / GcnEventExtraction) into lowercase keys."""
    if depth > 3 or not isinstance(obj, dict):
        return
    for k, v in obj.items():
        kl = str(k).strip().lower()
        if isinstance(v, dict):
            # Preserve scalar value/median inside structured {"value": ..., "unit": ...} dicts.
            if "value" in v and not isinstance(v["value"], (dict, list)):
                out.setdefault(kl, v["value"])
            else:
                _flatten_nested_props(v, out, depth + 1)
        elif not isinstance(v, list):
            out.setdefault(kl, v)


def _first_finite_key(props: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for k in keys:
        if k in props:
            val = _finite(props[k])
            if val is not None:
                return val
    return None


def _iso_to_mjd(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if isinstance(value, datetime):
            return float(Time(value).mjd)
        s = str(value).strip().rstrip("Z")
        if not s:
            return None
        return float(Time(s, format="isot", scale="utc").mjd)
    except Exception:
        try:
            return float(Time(str(value).strip().replace("T", " "), scale="utc").mjd)
        except Exception:
            return None


def _extract_grb_prompt_properties(
    gcn_events: list[dict[str, Any]] | None,
    classifications: list[dict[str, Any]] | None,
    *,
    redshift: float | None = None,
    dl_mpc: float | None = None,
) -> dict[str, Any] | None:
    """Extract Fermi-GBM / Swift-BAT / SVOM / EP prompt GRB properties and Amati-plane metrics."""
    events = list(gcn_events or [])
    cls_text = " ".join(
        str(c.get("classification") or "").lower() for c in (classifications or [])
    )
    is_grb_class = any(tok in cls_text for tok in ("grb", "afterglow"))

    grb_event: dict[str, Any] | None = None
    for ev in events:
        words = re.findall(
            r"[a-z0-9]+",
            " ".join(
                str(t).lower()
                for t in [*(ev.get("tags") or []), *(ev.get("aliases") or [])]
            ),
        )
        if (
            any(
                w in {"grb", "fermi", "gbm", "swift", "bat", "svom", "ep"}
                or re.fullmatch(r"(grb|ep)\d{6}[a-z]*", w)
                for w in words
            )
            or is_grb_class
        ):
            grb_event = ev
            break

    if grb_event is None:
        return None

    flat: dict[str, Any] = {}
    if isinstance(grb_event.get("properties"), dict):
        _flatten_nested_props(grb_event["properties"], flat)
    for ext in grb_event.get("extractions") or []:
        if isinstance(ext, dict) and isinstance(ext.get("data"), dict):
            _flatten_nested_props(ext["data"], flat)
    # Also allow direct top-level prompt fields on a synthetic/API gcn_event dict.
    _flatten_nested_props(grb_event, flat)

    dateobs = grb_event.get("dateobs")
    trigger_utc = (
        dateobs.isoformat()
        if isinstance(dateobs, datetime)
        else (str(dateobs) if dateobs else None)
    )
    trigger_mjd = _iso_to_mjd(dateobs)

    aliases = [str(a) for a in (grb_event.get("aliases") or []) if a]
    tags = [str(t) for t in (grb_event.get("tags") or []) if t]
    grb_name = next(
        (a for a in aliases if re.search(r"grb\s*\d{6}", a, re.IGNORECASE)),
        aliases[0] if aliases else None,
    )
    mission = None
    tag_alias_str = " ".join(tags + aliases).lower()
    for token, label in (
        ("fermi", "Fermi-GBM"),
        ("gbm", "Fermi-GBM"),
        ("swift", "Swift-BAT"),
        ("bat", "Swift-BAT"),
        ("svom", "SVOM-ECLAIRs"),
        ("ep", "Einstein Probe"),
        ("konus", "Konus-Wind"),
    ):
        if token in tag_alias_str:
            mission = label
            break

    t90_s = _first_finite_key(
        flat, ("t90", "t_90", "t90_s", "duration_t90", "duration")
    )
    fluence = _first_finite_key(
        flat,
        (
            "fluence",
            "fluence_erg_cm2",
            "energy_fluence",
            "gbm_fluence",
            "bat_fluence",
        ),
    )
    e_peak_obs = _first_finite_key(
        flat, ("e_peak", "e_peak_kev", "e_peak_obs", "epeak", "epeak_kev", "ep_obs")
    )
    e_peak_rest = _first_finite_key(
        flat, ("e_peak_rest", "e_p_i", "e_pi", "ep_rest", "e_peak_intrinsic")
    )
    e_iso = _first_finite_key(
        flat, ("e_iso", "e_gamma_iso", "e_iso_erg", "eiso", "e_gamma_iso_erg")
    )
    l_iso = _first_finite_key(
        flat, ("l_iso", "l_gamma_iso", "l_iso_erg_s", "liso", "l_peak_iso")
    )
    # Normalize log10 inputs if provided under log keys.
    if e_iso is None:
        log_e = _first_finite_key(flat, ("log_e_iso", "log10_e_iso", "log_e_gamma_iso"))
        if log_e is not None and 40.0 <= log_e <= 57.0:
            e_iso = 10.0**log_e
    if l_iso is None:
        log_l = _first_finite_key(flat, ("log_l_iso", "log10_l_iso", "log_l_gamma_iso"))
        if log_l is not None and 40.0 <= log_l <= 56.0:
            l_iso = 10.0**log_l

    # Derive rest-frame prompt energetics from observer-frame observables + redshift.
    if e_peak_rest is None and e_peak_obs is not None and e_peak_obs > 0:
        if redshift is not None and redshift >= 0:
            e_peak_rest = e_peak_obs * (1.0 + redshift)
    if (
        e_iso is None
        and fluence is not None
        and fluence > 0
        and dl_mpc is not None
        and dl_mpc > 0
        and redshift is not None
        and redshift >= 0
    ):
        dl_cm = dl_mpc * _MPC_TO_CM
        e_iso = 4.0 * math.pi * (dl_cm**2) * fluence / (1.0 + redshift)
    if (
        l_iso is None
        and e_iso is not None
        and e_iso > 0
        and t90_s is not None
        and t90_s > 0
        and redshift is not None
        and redshift >= 0
    ):
        l_iso = e_iso / (t90_s / (1.0 + redshift))

    is_subluminous: bool | None = None
    if l_iso is not None and l_iso > 0:
        is_subluminous = l_iso < 10.0**49.5
    elif e_iso is not None and e_iso > 0:
        is_subluminous = e_iso < 10.0**50.5

    amati_offset_dex: float | None = None
    amati_regime: str | None = None
    if e_iso is not None and e_iso > 0 and e_peak_rest is not None and e_peak_rest > 0:
        # Canonical Amati (2002) / Minaev & Pozanenko (2020) LGRB correlation:
        # E_{p,i} = 95 * (E_{gamma,iso} / 1e52 erg)^0.52 keV.
        ep_amati = 95.0 * ((e_iso / 1e52) ** 0.52)
        if ep_amati > 0:
            amati_offset_dex = round(math.log10(e_peak_rest / ep_amati), 2)
            if amati_offset_dex >= 0.45:
                amati_regime = "above Amati relation (off-axis / short-GRB-like)"
            elif amati_offset_dex <= -0.45:
                amati_regime = (
                    "below Amati relation (sub-luminous / shock-breakout-like)"
                )
            else:
                amati_regime = "consistent with classical LGRB Amati track"

    return {
        "grb_name": grb_name,
        "mission": mission,
        "trigger_id": grb_event.get("trigger_id"),
        "trigger_utc": trigger_utc,
        "trigger_mjd": round(trigger_mjd, 5) if trigger_mjd is not None else None,
        "tags": tags,
        "aliases": aliases,
        "t90_s": round(t90_s, 2) if t90_s is not None and t90_s > 0 else None,
        "fluence_erg_cm2": (
            float(f"{fluence:.2e}") if fluence is not None and fluence > 0 else None
        ),
        "e_peak_obs_kev": (
            round(e_peak_obs, 1) if e_peak_obs is not None and e_peak_obs > 0 else None
        ),
        "e_peak_rest_kev": (
            round(e_peak_rest, 1)
            if e_peak_rest is not None and e_peak_rest > 0
            else None
        ),
        "e_iso_erg": float(f"{e_iso:.2e}") if e_iso is not None and e_iso > 0 else None,
        "l_iso_erg_s": (
            float(f"{l_iso:.2e}") if l_iso is not None and l_iso > 0 else None
        ),
        "is_subluminous": is_subluminous,
        "amati_offset_dex": amati_offset_dex,
        "amati_regime": amati_regime,
    }


def _forced_label(point: dict[str, Any]) -> str:
    return (
        " (forced photometry, not an alert)"
        if is_forced_photometry(point.get("origin"))
        else ""
    )


def extract_source_facts(
    source: dict[str, Any],
    *,
    photometry: list[dict[str, Any]] | None = None,
    spectroscopy: list[dict[str, Any]] | None = None,
    classifications: list[dict[str, Any]] | None = None,
    gcn_events: list[dict[str, Any]] | None = None,
    analyses: list[dict[str, Any]] | None = None,
    agent_comments: list[dict[str, Any]] | None = None,
    literature: list[dict[str, Any]] | None = None,
    annotations: list[dict[str, Any]] | None = None,
    external_astronotes: list[dict[str, Any]] | None = None,
    host_properties: dict[str, Any] | None = None,
    duplicate_records: list[dict[str, Any]] | None = None,
    as_of: str | None = None,
    include_summary: bool = True,
    include_curated_references: bool = True,
    public_page_url: str | None = None,
) -> dict[str, Any]:
    """Compute verified, public-scoped facts about a source for drafting."""
    obj_id = source.get("id") or "unknown"
    ra = _finite(source.get("ra"))
    dec = _finite(source.get("dec"))
    coords = _format_coords(ra, dec)
    redshift = _finite(source.get("redshift"))
    redshift_error = _finite(source.get("redshift_error"))
    dm = _finite(source.get("dm"))
    dl_mpc = _finite(source.get("luminosity_distance"))
    ebv = _finite(source.get("ebv"))
    tns_name = source.get("tns_name") or None

    if dm is None and redshift is not None and redshift > 0:
        cosmo = establish_cosmology()
        dm = float(cosmo.distmod(redshift).value)
        if dl_mpc is None:
            dl_mpc = float(cosmo.luminosity_distance(redshift).to_value(u.Mpc))

    phot = list(photometry or [])
    optical_phot = [
        p
        for p in phot
        if classify_filter_regime(str(p.get("filter") or "")) == "optical"
    ]
    detections = [
        p
        for p in optical_phot
        if _finite(p.get("mag")) is not None and _finite(p.get("mjd")) is not None
    ]
    upper_limits = [
        p
        for p in optical_phot
        if _finite(p.get("mag")) is None
        and _finite(p.get("limiting_mag")) is not None
        and _finite(p.get("mjd")) is not None
    ]
    detections.sort(key=lambda p: float(p["mjd"]))
    upper_limits.sort(key=lambda p: float(p["mjd"]))
    detections, n_pre_outburst_filtered = _run_diagnostic(
        filter_outburst_detections, detections
    ) or (detections, 0)

    by_filter: dict[str, list[dict[str, Any]]] = {}
    instruments: set[str] = set()
    for p in phot:
        if p.get("instrument_name"):
            instruments.add(str(p["instrument_name"]))
    for p in detections:
        by_filter.setdefault(str(p.get("filter") or "unknown"), []).append(p)

    band_summaries: list[dict[str, Any]] = []
    brightest_overall: dict[str, Any] | None = None
    for filt in sorted(by_filter):
        pts = by_filter[filt]
        reliable_pts = _reliable_photometry_points(
            pts, primary_max_magerr=0.5, fallback_max_magerr=2.0
        )
        if not reliable_pts:
            continue
        brightest = min(reliable_pts, key=lambda p: float(p["mag"]))
        latest = reliable_pts[-1]
        entry = {
            "filter": filt,
            "n_detections": len(pts),
            "first_mjd": round(float(pts[0]["mjd"]), 4),
            "first_utc": _mjd_to_iso(pts[0]["mjd"]),
            "last_mjd": round(float(latest["mjd"]), 4),
            "last_utc": _mjd_to_iso(latest["mjd"]),
            "peak_mag": round(float(brightest["mag"]), 3),
            "peak_magerr": (
                round(float(brightest["magerr"]), 3)
                if _finite(brightest.get("magerr")) is not None
                else None
            ),
            "peak_mjd": round(float(brightest["mjd"]), 4),
            "peak_utc": _mjd_to_iso(brightest["mjd"]),
            "latest_mag": round(float(latest["mag"]), 3),
            "latest_magerr": (
                round(float(latest["magerr"]), 3)
                if _finite(latest.get("magerr")) is not None
                else None
            ),
        }
        band_summaries.append(entry)
        if (
            brightest_overall is None
            or entry["peak_mag"] < brightest_overall["peak_mag"]
        ):
            brightest_overall = entry

    first_det = detections[0] if detections else None
    last_det = detections[-1] if detections else None
    last_nondet_before_first = None
    if first_det is not None:
        first_mjd = float(first_det["mjd"])
        prior_limits = [u_pt for u_pt in upper_limits if float(u_pt["mjd"]) < first_mjd]
        if prior_limits:
            last_nondet_before_first = prior_limits[-1]

    peak_abs_mag = None
    if brightest_overall is not None and dm is not None:
        peak_abs_mag = round(brightest_overall["peak_mag"] - dm, 2)

    class_summaries: list[dict[str, Any]] = []
    for cls in classifications or []:
        label = cls.get("classification")
        if not label:
            continue
        class_summaries.append(
            {
                "classification": str(label),
                "probability": _finite(cls.get("probability")),
                "ml": bool(cls.get("ml")),
                "taxonomy": cls.get("taxname"),
            }
        )
    class_summaries.sort(
        key=lambda c: (
            c["ml"],
            -(c["probability"] if c["probability"] is not None else -1.0),
        )
    )

    grb_prompt = _extract_grb_prompt_properties(
        gcn_events,
        class_summaries,
        redshift=redshift,
        dl_mpc=dl_mpc,
    )

    diagnostics = _compute_lightcurve_diagnostics(
        detections,
        by_filter,
        redshift,
        peak_abs_mag,
        ebv=ebv,
        dl_mpc=dl_mpc,
        last_nondet_mjd=(
            float(last_nondet_before_first["mjd"])
            if last_nondet_before_first is not None
            else None
        ),
        trigger_mjd=grb_prompt.get("trigger_mjd") if grb_prompt else None,
        afterglow=grb_prompt is not None
        or any(
            tok in c["classification"].lower()
            for c in class_summaries
            for tok in ("grb", "afterglow")
        ),
    )

    multiwavelength = _compute_multiwavelength_diagnostics(
        phot,
        redshift=redshift,
        dl_mpc=dl_mpc,
        opt_peak_lum_erg_s=diagnostics.get("approx_peak_luminosity_erg_s"),
    )

    host_context = _extract_host_and_catalog_context(
        source, redshift=redshift, annotations=annotations
    )

    boom_thermal = _run_diagnostic(
        extract_boom_thermal_features,
        annotations=annotations,
        analyses=analyses,
        detections=detections,
    )
    if diagnostics.get("blackbody_evolution") is not None and boom_thermal is not None:
        diagnostics["blackbody_evolution"]["boom_thermal"] = boom_thermal
    diagnostics["n_pre_outburst_filtered"] = n_pre_outburst_filtered

    bb_evo = diagnostics.get("blackbody_evolution") or {}
    smbh = _run_diagnostic(
        compute_smbh_diagnostics,
        source=source,
        annotations=annotations,
        host_properties=host_properties,
        peak_l_bol_erg_s=bb_evo.get("peak_luminosity_erg_s")
        or diagnostics.get("approx_peak_luminosity_erg_s"),
    )
    xray_radio_diag = _run_diagnostic(
        compute_xray_radio_diagnostics,
        phot,
        redshift=redshift,
        dl_mpc=dl_mpc,
        bb_evolution=bb_evo or None,
        smbh=smbh,
        classify_regime=classify_filter_regime,
        resolve_bandpass=resolve_bandpass_properties,
        phot_flux_cgs=_phot_flux_cgs,
    )
    class_tokens = [
        set(re.findall(r"[a-z0-9]+", c["classification"].lower()))
        for c in class_summaries
    ]
    is_fbot_or_sn = any(toks & _SN_FBOT_CLASS_TOKENS for toks in class_tokens)
    is_tde_cls = any(toks & _TDE_NUCLEAR_CLASS_TOKENS for toks in class_tokens)
    host_off = (host_context or {}).get("host_offset_arcsec")
    is_nuclear_or_tde = is_tde_cls or (
        not is_fbot_or_sn and (host_off is None or host_off < 1.5)
    )
    host_spectroscopy = _run_diagnostic(
        analyze_transient_spectroscopy,
        list(spectroscopy or []),
        redshift=redshift,
        dl_mpc=dl_mpc,
        first_mjd=float(first_det["mjd"]) if first_det is not None else None,
        ebv=ebv,
        annotations=annotations,
        is_nuclear_or_tde=is_nuclear_or_tde,
    )
    late_emission_profiles = _run_diagnostic(
        analyze_late_emission_profiles,
        list(spectroscopy or []),
        redshift=redshift,
        first_mjd=float(first_det["mjd"]) if first_det is not None else None,
    )
    radio_ssa_evolution = _run_diagnostic(
        compute_radio_ssa_evolution,
        phot,
        redshift=redshift,
        dl_mpc=dl_mpc,
        t0_mjd=float(first_det["mjd"]) if first_det is not None else None,
        classify_regime=classify_filter_regime,
        resolve_bandpass=resolve_bandpass_properties,
        phot_flux_cgs=_phot_flux_cgs,
    )

    spec_summaries: list[dict[str, Any]] = []
    for spec in spectroscopy or []:
        waves = spec.get("wavelengths") or []
        wmin = round(float(min(waves)), 1) if waves else None
        wmax = round(float(max(waves)), 1) if waves else None
        spec_summaries.append(
            {
                "id": spec.get("id"),
                "instrument": spec_instrument_name(spec),
                "telescope": spec_telescope_name(spec),
                "observed_at": spec.get("observed_at"),
                "wavelength_min_angstrom": wmin,
                "wavelength_max_angstrom": wmax,
                "type": spec.get("type"),
                "label": spec.get("label"),
            }
        )

    gcn_summaries = [
        {
            "dateobs": (
                g["dateobs"].isoformat()
                if isinstance(g["dateobs"], datetime)
                else str(g["dateobs"])
            ),
            "tags": list(g.get("tags") or []),
            "aliases": list(g.get("aliases") or []),
            "properties": dict(g.get("properties") or {})
            if isinstance(g.get("properties"), dict)
            else {},
            "circulars": dict(g.get("circulars") or {})
            if isinstance(g.get("circulars"), dict)
            else {},
            "extractions": list(g.get("extractions") or [])[:10],
            "localizations": list(g.get("localizations") or [])[:6],
        }
        for g in (gcn_events or [])
        if g.get("dateobs")
    ]
    localization_offsets: list[dict[str, Any]] = []
    if ra is not None and dec is not None:
        seen_loc_keys: set[tuple[str, str]] = set()
        for g in gcn_summaries:
            ev_offsets = 0
            for loc in g.get("localizations") or []:
                loc_name = (
                    loc.get("localization_name")
                    if isinstance(loc, dict)
                    else str(loc or "")
                )
                if not loc_name:
                    continue
                key = (g["dateobs"], str(loc_name))
                if key in seen_loc_keys:
                    continue
                off = compute_localization_offset(str(loc_name), ra, dec)
                if off is None:
                    continue
                seen_loc_keys.add(key)
                localization_offsets.append(
                    {
                        "dateobs": g["dateobs"],
                        "aliases": list(g.get("aliases") or []),
                        **off,
                    }
                )
                ev_offsets += 1
                if ev_offsets >= 3:
                    break

    prior_gcn_circulars_map: dict[int, str] = {}
    mentioned_event_set: set[str] = set()
    for g in gcn_summaries:
        for alias in g.get("aliases") or []:
            for m in _COMMENT_GRB_NAME_RE.finditer(str(alias)):
                mentioned_event_set.add(f"GRB {m.group(1)}")
        for cid_k, subj in (g.get("circulars") or {}).items():
            try:
                cid_int = int(cid_k)
            except (TypeError, ValueError):
                continue
            subj_str = str(subj or "").strip()
            prior_gcn_circulars_map.setdefault(cid_int, subj_str)
            for m in _COMMENT_GRB_NAME_RE.finditer(subj_str):
                mentioned_event_set.add(f"GRB {m.group(1)}")
    for cmt in agent_comments or []:
        cmt_text = str(cmt.get("text") or "")
        cmt_origin = str(cmt.get("origin") or "comment")
        for m in _COMMENT_GCN_CIRCULAR_RE.finditer(cmt_text):
            try:
                cid_int = int(m.group(1))
            except ValueError:
                continue
            prior_gcn_circulars_map.setdefault(
                cid_int, f"Referenced in source comment ({cmt_origin})"
            )
        for m in _COMMENT_GRB_NAME_RE.finditer(cmt_text):
            mentioned_event_set.add(f"GRB {m.group(1)}")
    prior_gcn_circulars = [
        {"circular_id": cid, "subject": subj}
        for cid, subj in sorted(prior_gcn_circulars_map.items())
    ]
    mentioned_event_names = sorted(mentioned_event_set)

    raw_duplicates = (
        duplicate_records
        if duplicate_records is not None
        else (source.get("duplicates") or [])
    )
    duplicate_summaries: list[dict[str, Any]] = []
    seen_dup_ids: set[str] = set()
    for dup in raw_duplicates or []:
        if not isinstance(dup, dict):
            continue
        dup_id = str(dup.get("obj_id") or dup.get("id") or "").strip()
        if not dup_id or dup_id == obj_id or dup_id in seen_dup_ids:
            continue
        sep_val = _finite(dup.get("separation_arcsec"))
        if sep_val is None:
            sep_val = _finite(dup.get("separation"))
        if sep_val is not None and sep_val > 5.0:
            continue
        seen_dup_ids.add(dup_id)
        dup_z = _finite(dup.get("redshift"))
        dup_n_cls = int(dup.get("n_classifications") or 0)
        dup_n_phot = int(dup.get("n_photometry") or 0)
        dup_n_cmt = int(dup.get("n_comments") or 0)
        is_richer = bool(
            (redshift is None and dup_z is not None)
            or (not class_summaries and dup_n_cls > 0)
            or (dup_n_phot >= max(len(detections) * 2, len(detections) + 2))
            or (not (agent_comments or []) and dup_n_cmt > 0)
        )
        duplicate_summaries.append(
            {
                "obj_id": dup_id,
                "separation_arcsec": round(sep_val, 3) if sep_val is not None else None,
                "tns_name": dup.get("tns_name") or None,
                "redshift": dup_z,
                "n_classifications": dup_n_cls,
                "n_photometry": dup_n_phot,
                "n_comments": dup_n_cmt,
                "is_richer": is_richer,
            }
        )
    tns_astronote_ctx = extract_tns_astronote_context(
        source,
        comments=agent_comments,
        annotations=annotations,
        external_astronotes=external_astronotes,
    )
    prior_astronotes = tns_astronote_ctx["prior_astronotes"]
    tns_remarks = tns_astronote_ctx["tns_remarks"]
    prior_atels = extract_atel_context(
        source,
        comments=agent_comments,
        annotations=annotations,
    )

    summary_text = (source.get("summary") or "").strip() if include_summary else ""

    analysis_summaries: list[dict[str, Any]] = []
    for anl in analyses or []:
        svc_name = str(anl.get("service_name") or anl.get("name") or "Analysis Service")
        msg = (anl.get("status_message") or anl.get("summary") or "").strip()
        res_summary = summarize_analysis_results(
            svc_name, anl.get("results"), analysis_record=anl
        )
        if not msg and not res_summary["summary_line"]:
            continue
        plausibility_warnings = assess_analysis_plausibility(
            svc_name,
            res_summary["model"],
            anl.get("results"),
            classifications=class_summaries,
        )
        analysis_summaries.append(
            {
                "id": anl.get("id"),
                "service_name": svc_name,
                "analysis_type": anl.get("analysis_type"),
                "status_message": msg[:600],
                "model": res_summary["model"],
                "parameters": res_summary["parameters"],
                "parameter_summary": res_summary["summary_line"],
                "plausibility_warnings": plausibility_warnings,
                "created_at": anl.get("created_at"),
            }
        )

    joint_afterglow_sn = _synthesize_joint_afterglow_sn(
        analysis_summaries, diagnostics.get("jet_break")
    )

    agent_comment_summaries: list[dict[str, Any]] = []
    seen_superfit_specs: set[str] = set()
    for cmt in agent_comments or []:
        text = (cmt.get("text") or "").strip()
        if not text:
            continue
        # Deduplicate repetitive per-spectrum superfit bot comments (keep at most 2).
        if "matches from superfit" in text.lower():
            if len(seen_superfit_specs) >= 2:
                continue
            spec_match = re.search(r"specid\s+(\d+)", text, re.IGNORECASE)
            key = spec_match.group(1) if spec_match else text[:60]
            if key in seen_superfit_specs:
                continue
            seen_superfit_specs.add(key)
        agent_comment_summaries.append(
            {
                "origin": cmt.get("origin") or "bot",
                "created_at": cmt.get("created_at"),
                "text": text[:1500],
            }
        )

    literature_summaries: list[dict[str, Any]] = []
    for paper in (literature or [])[:10]:
        title = (paper.get("title") or "").strip()
        if not title:
            continue
        year = paper.get("year")
        if not year and paper.get("date"):
            m_yr = re.match(r"(\d{4})", str(paper["date"]))
            if m_yr:
                year = m_yr.group(1)
        authors_list = list(paper.get("authors") or [])[:4]
        if not authors_list and paper.get("first_author"):
            authors_list = [str(paper["first_author"])]
        abstract_snippet = (paper.get("abstract") or "").strip()[:320]
        literature_summaries.append(
            {
                "title": title[:260],
                "year": year,
                "bibcode": paper.get("bibcode"),
                "arxiv_id": paper.get("arxiv_id"),
                "valency_id": paper.get("valency_id"),
                "url": paper.get("url") or paper.get("valency_url"),
                "authors": authors_list,
                "abstract": abstract_snippet or None,
                "source": paper.get("source") or "valency",
            }
        )

    lines = [f"Object ID: {obj_id}"]
    if tns_name:
        lines.append(f"TNS Name: {tns_name}")
    if ra is not None and dec is not None:
        lines.append(
            f"ICRS Coordinates: RA = {ra:.6f} deg, Dec = {dec:.6f} deg "
            f"({coords['sexagesimal']})"
        )
    gal_lon = _finite(source.get("gal_lon"))
    gal_lat = _finite(source.get("gal_lat"))
    if gal_lon is not None and gal_lat is not None:
        lines.append(
            f"Galactic Coordinates: l = {gal_lon:.4f} deg, b = {gal_lat:.4f} deg"
        )
    if ebv is not None:
        lines.append(f"Galactic Extinction: E(B-V) = {ebv:.3f} mag")
    if redshift is not None:
        z_str = (
            f"z = {redshift:.5f} +/- {redshift_error:.5f}"
            if redshift_error is not None
            else f"z = {redshift:.5f}"
        )
        if dm is not None and dl_mpc is not None:
            z_str += f" (distance modulus mu = {dm:.2f} mag, d_L = {dl_mpc:.1f} Mpc)"
        lines.append(f"Redshift: {z_str}")
    else:
        lines.append("Redshift: unknown")

    if detections:
        lines.append(
            f"Photometry: {len(detections)} detections and {len(upper_limits)} upper limits "
            f"across {len(band_summaries)} filter(s) from {', '.join(sorted(instruments)) or 'unknown instrument'}."
        )
        lines.append(
            f"First detection: MJD {float(first_det['mjd']):.4f} ({_mjd_to_iso(first_det['mjd'])}), "
            f"{first_det.get('filter')} = {float(first_det['mag']):.2f} AB mag"
            f"{_forced_label(first_det)}."
        )
        lines.append(
            f"Latest detection: MJD {float(last_det['mjd']):.4f} ({_mjd_to_iso(last_det['mjd'])}), "
            f"{last_det.get('filter')} = {float(last_det['mag']):.2f} AB mag"
            f"{_forced_label(last_det)}."
        )
        if last_nondet_before_first is not None:
            dt_days = float(first_det["mjd"]) - float(last_nondet_before_first["mjd"])
            lines.append(
                f"Last non-detection prior to discovery: MJD {float(last_nondet_before_first['mjd']):.4f} "
                f"({dt_days:.2f} days prior), {last_nondet_before_first.get('filter')} > "
                f"{float(last_nondet_before_first['limiting_mag']):.2f} AB mag."
            )
        for band in band_summaries:
            err_txt = (
                f" +/- {band['peak_magerr']:.2f}"
                if band["peak_magerr"] is not None
                else ""
            )
            lines.append(
                f"Band {band['filter']}: {band['n_detections']} detections, peak "
                f"{band['peak_mag']:.2f}{err_txt} AB mag at MJD {band['peak_mjd']:.4f} "
                f"({band['peak_utc']})."
            )
        if peak_abs_mag is not None and brightest_overall is not None:
            lum_part = (
                f" (approximate optical nu*L_nu ~ {diagnostics['approx_peak_luminosity_erg_s']:.2e} erg/s)"
                if diagnostics.get("approx_peak_luminosity_erg_s")
                else ""
            )
            lines.append(
                f"Peak absolute magnitude (uncorrected for extinction/K-correction): "
                f"M_{brightest_overall['filter']} = {peak_abs_mag:.2f} AB mag{lum_part}."
            )
        if diagnostics.get("obs_baseline_days") is not None:
            rest_part = (
                f" ({diagnostics['rest_baseline_days']:.2f} d rest-frame)"
                if diagnostics.get("rest_baseline_days") is not None
                else ""
            )
            lines.append(
                f"Observed detection baseline: {diagnostics['obs_baseline_days']:.2f} d{rest_part}."
            )
        for rate in diagnostics.get("decline_rates") or []:
            alpha_part = (
                f", power-law alpha={rate['overall_powerlaw_alpha']:.2f}"
                if "overall_powerlaw_alpha" in rate
                else ""
            )
            early_alpha = (
                f", alpha={rate['early_powerlaw_alpha']:.2f}"
                if "early_powerlaw_alpha" in rate
                else ""
            )
            early_part = (
                f"; early ({rate['early_window_days']:.1f} d post-peak): "
                f"{rate['early_rate_mag_per_day']:+.3f} mag/day{early_alpha}"
                if "early_rate_mag_per_day" in rate
                else ""
            )
            lines.append(
                f"Post-peak evolution in {rate['filter']}: "
                f"{rate['overall_rate_mag_per_day']:+.3f} mag/day over {rate['post_peak_days']:.1f} d"
                f"{alpha_part}{early_part}."
            )
        jb = diagnostics.get("jet_break")
        if jb:
            achrom_txt = "achromatic " if jb.get("achromatic") else ""
            theta_txt = (
                f", fiducial on-axis opening angle theta_jet ~ {jb['theta_jet_deg_fiducial']:.1f} deg "
                "(Sari et al. 1999; E_K,iso=1e53 erg, n0=1 cm^-3)"
                if jb.get("theta_jet_deg_fiducial") is not None
                else ""
            )
            band_str = ", ".join(
                f"{b['filter']} (t_b={b['t_break_days']:.1f} d, alpha1={b['alpha1']:.2f}->{b['alpha2']:.2f}, dBIC={b['delta_bic']:.0f})"
                for b in (jb.get("per_band") or [])[:3]
            )
            lines.append(
                f"Broken power-law {achrom_txt}jet-break detection: median t_break = {jb['median_t_break_days']:.2f} d "
                f"(MJD {jb['t_break_mjd']:.2f}), alpha1 = {jb['median_alpha1']:.2f} -> alpha2 = {jb['median_alpha2']:.2f} "
                f"(delta_alpha = +{jb['delta_alpha']:.2f}){theta_txt}; bands: {band_str}."
            )
            if jb.get("late_rebrightening_bump"):
                bump = jb["late_rebrightening_bump"]
                lines.append(
                    f"Late-time rebrightening / SN bump excess above post-break power law: "
                    f"peak excess {bump['peak_excess_mag']:+.2f} mag around +{bump['peak_dt_days']:.1f} d "
                    f"across {', '.join(bump['filters'])}."
                )
        for col in diagnostics.get("colors") or []:
            beta_part = (
                f", MW-corrected ({col['color']})_0={col['first_mw_corrected_mag']:+.2f} mag, "
                f"spectral index beta={col['first_spectral_index_beta']:+.2f}"
                if "first_spectral_index_beta" in col
                else ""
            )
            if "latest_mag" in col:
                lines.append(
                    f"Quasi-simultaneous {col['color']} color: {col['first_mag']:+.2f} mag "
                    f"(MJD {col['first_mjd']}{beta_part}) evolving to {col['latest_mag']:+.2f} mag "
                    f"(MJD {col['latest_mjd']}, delta={col['delta_mag']:+.2f} mag across {col['n_epochs']} epochs)."
                )
            else:
                lines.append(
                    f"Quasi-simultaneous {col['color']} color: {col['first_mag']:+.2f} mag "
                    f"(MJD {col['first_mjd']}{beta_part})."
                )
        for bb in diagnostics.get("blackbody_epochs") or []:
            bands_txt = "/".join(bb.get("bands") or [])
            lines.append(
                f"Rest-frame blackbody SED fit at MJD {bb['mjd']:.2f} ({bands_txt}): "
                f"T_BB = {bb['temperature_k']:.0f} K, R_BB = {bb['radius_cm']:.2e} cm, "
                f"L_bol = {bb['luminosity_bol_erg_s']:.2e} erg/s (chi2/dof = {bb['reduced_chi2']:.2f})."
            )
    else:
        lines.append("Photometry: no public optical/UV/NIR detections included.")

    if multiwavelength["has_radio"] or multiwavelength["has_xray"]:
        if multiwavelength["radio_bands"]:
            lines.append(
                f"Radio / sub-mm observations: {multiwavelength['n_radio_detections']} detection(s) and "
                f"{multiwavelength['n_radio_limits']} upper limit(s) across {len(multiwavelength['radio_bands'])} band(s):"
            )
            for rb in multiwavelength["radio_bands"]:
                lum_bit = (
                    f", peak nu*L_nu = {rb['peak_nu_l_nu_erg_s']:.2e} erg/s"
                    if rb.get("peak_nu_l_nu_erg_s")
                    else ""
                )
                lines.append(
                    f"  - {rb['filter']} ({rb['freq_ghz']} GHz): {rb['n_detections']} det(s), "
                    f"peak {rb['peak_flux_mjy']:.3g} mJy at MJD {rb['peak_mjd']:.2f}{lum_bit}."
                )
        if multiwavelength.get("radio_spectral_index"):
            rs = multiwavelength["radio_spectral_index"]
            lines.append(
                f"Quasi-simultaneous radio spectral index (MJD {rs['mjd']:.2f}, "
                f"{rs['low_ghz']}--{rs['high_ghz']} GHz): beta_radio = {rs['beta_radio']:+.2f} (F_nu propto nu^beta)."
            )
        if multiwavelength.get("radio_equipartition"):
            eq = multiwavelength["radio_equipartition"]
            lines.append(
                f"Minimal synchrotron equipartition estimate (Barniol Duran et al. 2013, "
                f"peak {eq['peak_flux_mjy']:.3g} mJy at {eq['peak_freq_ghz']} GHz, MJD {eq['mjd']:.2f}): "
                f"R_eq ~ {eq['r_eq_cm']:.2e} cm, E_eq ~ {eq['e_eq_erg']:.2e} erg (Gamma=1 lower limit)."
            )
        if multiwavelength["xray_bands"]:
            lines.append(
                f"X-ray / high-energy observations: {multiwavelength['n_xray_detections']} detection(s) and "
                f"{multiwavelength['n_xray_limits']} upper limit(s):"
            )
            for xb in multiwavelength["xray_bands"]:
                lum_bit = (
                    f", peak nu*L_nu = {xb['peak_nu_l_nu_erg_s']:.2e} erg/s"
                    if xb.get("peak_nu_l_nu_erg_s")
                    else ""
                )
                lines.append(
                    f"  - {xb['filter']} (~{xb['energy_kev']} keV): {xb['n_detections']} det(s), "
                    f"peak nu*F_nu = {xb['peak_nu_f_nu_erg_s_cm2']:.2e} erg/s/cm^2 at MJD {xb['peak_mjd']:.2f}{lum_bit}."
                )
        if multiwavelength.get("xray_decay_alpha") is not None:
            lines.append(
                f"X-ray temporal power-law decay index: alpha_X = {multiwavelength['xray_decay_alpha']:.2f}."
            )
        if multiwavelength.get("xray_to_optical_ratio") is not None:
            lines.append(
                f"Peak X-ray-to-optical luminosity ratio: L_X / L_opt ~ {multiwavelength['xray_to_optical_ratio']:.2f}."
            )

    if host_context:
        host_gal = host_context.get("host_galaxy")
        if host_gal:
            hg_bits = []
            if host_gal.get("name"):
                hg_bits.append(host_gal["name"])
            if host_gal.get("catalog"):
                hg_bits.append(f"({host_gal['catalog']})")
            if host_gal.get("redshift") is not None:
                hg_bits.append(f"z_host={host_gal['redshift']:.5f}")
            if host_gal.get("dist_mpc") is not None:
                hg_bits.append(f"d={host_gal['dist_mpc']:.1f} Mpc")
            lines.append("Associated host galaxy: " + " ".join(hg_bits) + ".")
        if host_context.get("host_offset_arcsec") is not None:
            kpc_part = (
                f" ({host_context['projected_offset_kpc']:.2f} kpc projected)"
                if host_context.get("projected_offset_kpc") is not None
                else ""
            )
            lines.append(
                f"Host offset: {host_context['host_offset_arcsec']:.2f} arcsec{kpc_part}."
            )
        for cat_line in host_context.get("catalog_crossmatches") or []:
            lines.append(f"Public catalog crossmatch — {cat_line}.")

    if spec_summaries:
        lines.append(f"Spectroscopy: {len(spec_summaries)} spectrum/spectra available:")
        for sp in spec_summaries:
            wrange = (
                f", {sp['wavelength_min_angstrom']:.0f}-{sp['wavelength_max_angstrom']:.0f} A"
                if sp["wavelength_min_angstrom"] is not None
                else ""
            )
            lines.append(
                f"  - {sp['telescope']}/{sp['instrument']} on {sp['observed_at']}{wrange}"
            )
    else:
        lines.append("Spectroscopy: none included.")

    if class_summaries:
        cls_bits = []
        for c in class_summaries[:10]:
            prob = (
                f" (p={c['probability']:.2f})" if c["probability"] is not None else ""
            )
            kind = "ML" if c["ml"] else "human"
            cls_bits.append(f"{c['classification']}{prob} [{kind}]")
        lines.append("Classifications: " + "; ".join(cls_bits))
    else:
        lines.append("Classifications: none included.")

    if gcn_summaries:
        gcn_bits = []
        for g in gcn_summaries:
            alias_str = f" ({', '.join(g['aliases'])})" if g["aliases"] else ""
            tag_str = f" [{', '.join(g['tags'][:4])}]" if g["tags"] else ""
            gcn_bits.append(f"{g['dateobs']}{alias_str}{tag_str}")
        lines.append("Associated GCN events: " + "; ".join(gcn_bits))

    if localization_offsets:
        lines.append("Associated GCN point-localization offsets:")
        for lo in localization_offsets[:6]:
            status_lbl = (
                "within error radius"
                if lo["within_error_radius"]
                else f'OUTSIDE error radius by {lo["excess_arcsec"]:.2f}"'
            )
            lines.append(
                f"  - {lo['dateobs']} ({lo['localization_name']}): "
                f'offset={lo["separation_arcsec"]:.2f}" vs '
                f'r_err={lo["error_radius_arcsec"]:.2f}" ({status_lbl})'
            )

    if duplicate_summaries:
        lines.append(
            "Co-located duplicate source records in SkyPortal (verify before concluding metadata is missing):"
        )
        for dup in duplicate_summaries[:5]:
            dbits = [dup["obj_id"]]
            if dup.get("separation_arcsec") is not None:
                dbits.append(f'sep={dup["separation_arcsec"]:.2f}"')
            if dup.get("tns_name"):
                dbits.append(f"TNS={dup['tns_name']}")
            if dup.get("redshift") is not None:
                dbits.append(f"z={dup['redshift']:.4f}")
            if dup.get("n_classifications"):
                dbits.append(f"{dup['n_classifications']} classification(s)")
            if dup.get("n_photometry"):
                dbits.append(f"{dup['n_photometry']} phot")
            if dup.get("n_comments"):
                dbits.append(f"{dup['n_comments']} comment(s)")
            tag = " [RICHER RECORD]" if dup.get("is_richer") else ""
            lines.append("  - " + ", ".join(dbits) + tag)

    if as_of:
        lines.append(
            f"Historical Replay Cutoff (as_of): {as_of} "
            "(records ingested after this UTC timestamp are excluded)."
        )

    if grb_prompt:
        gp_bits = []
        if grb_prompt.get("grb_name"):
            gp_bits.append(grb_prompt["grb_name"])
        if grb_prompt.get("mission"):
            gp_bits.append(f"({grb_prompt['mission']})")
        if grb_prompt.get("trigger_utc"):
            gp_bits.append(f"T0={grb_prompt['trigger_utc']}")
        if grb_prompt.get("t90_s") is not None:
            gp_bits.append(f"T90={grb_prompt['t90_s']:.2f} s")
        if grb_prompt.get("fluence_erg_cm2") is not None:
            gp_bits.append(f"fluence={grb_prompt['fluence_erg_cm2']:.2e} erg/cm^2")
        if grb_prompt.get("e_iso_erg") is not None:
            gp_bits.append(f"E_gamma,iso={grb_prompt['e_iso_erg']:.2e} erg")
        if grb_prompt.get("l_iso_erg_s") is not None:
            gp_bits.append(f"L_gamma,iso={grb_prompt['l_iso_erg_s']:.2e} erg/s")
        if grb_prompt.get("e_peak_rest_kev") is not None:
            gp_bits.append(f"E_p,i={grb_prompt['e_peak_rest_kev']:.1f} keV")
        elif grb_prompt.get("e_peak_obs_kev") is not None:
            gp_bits.append(f"E_peak,obs={grb_prompt['e_peak_obs_kev']:.1f} keV")
        if grb_prompt.get("is_subluminous") is True:
            gp_bits.append("sub-luminous GRB regime (L_gamma,iso < 10^49.5 erg/s)")
        if grb_prompt.get("amati_offset_dex") is not None:
            gp_bits.append(
                f"Amati offset {grb_prompt['amati_offset_dex']:+.2f} dex ({grb_prompt['amati_regime']})"
            )
        if gp_bits:
            lines.append(
                "Prompt GRB / Fermi-GBM properties: " + ", ".join(gp_bits) + "."
            )

    if analysis_summaries:
        lines.append("Automated SkyPortal/Fritz model fits & analysis service results:")
        for anl in analysis_summaries:
            model_part = f" [{anl['model']}]" if anl.get("model") else ""
            param_part = (
                f" | Fitted parameters: {anl['parameter_summary']}"
                if anl.get("parameter_summary")
                else ""
            )
            caveat_part = (
                f" | PLAUSIBILITY CAVEAT: {'; '.join(anl['plausibility_warnings'])}"
                if anl.get("plausibility_warnings")
                else ""
            )
            lines.append(
                f"  - {anl['service_name']}{model_part}: {anl['status_message']}{param_part}{caveat_part}"
            )
    if joint_afterglow_sn:
        j_bits = []
        if joint_afterglow_sn.get("afterglow_service"):
            j_bits.append(
                f"Afterglow ({joint_afterglow_sn['afterglow_service']}): {joint_afterglow_sn.get('afterglow_summary') or ''}"
            )
        if joint_afterglow_sn.get("sn_service"):
            j_bits.append(
                f"SN ({joint_afterglow_sn['sn_service']}): {joint_afterglow_sn.get('sn_summary') or ''}"
            )
        if joint_afterglow_sn.get("bpl_t_break_days") is not None:
            j_bits.append(
                f"BPL jet break t_b={joint_afterglow_sn['bpl_t_break_days']:.2f} d "
                f"(alpha1={joint_afterglow_sn['bpl_alpha1']:.2f}->{joint_afterglow_sn['bpl_alpha2']:.2f})"
            )
        if j_bits:
            lines.append(
                "Joint Afterglow + Supernova model synthesis: "
                + " | ".join(j_bits)
                + "."
            )

    if agent_comment_summaries:
        lines.append("Automated agent readings / synthesis comments:")
        for cmt in agent_comment_summaries:
            lines.append(f"  - [{cmt['origin']}]: {cmt['text']}")

    if prior_gcn_circulars:
        lines.append(f"Prior GCN Circulars ({len(prior_gcn_circulars)}):")
        for circ in prior_gcn_circulars[:10]:
            lines.append(f"  - GCN {circ['circular_id']}: {circ['subject']}")
    if prior_astronotes:
        lines.append(f"Prior TNS AstroNotes ({len(prior_astronotes)}):")
        for an in prior_astronotes[:8]:
            t_bit = f" — {an['title']}" if an.get("title") else ""
            lines.append(f"  - AstroNote {an['astronote_id']}{t_bit} ({an['url']})")
    if prior_atels:
        lines.append(f"Prior Astronomer's Telegrams ({len(prior_atels)}):")
        for at in prior_atels[:8]:
            lines.append(f"  - {at['atel_label']} ({at['url']})")
    if tns_remarks:
        lines.append("TNS Remarks: " + " | ".join(tns_remarks[:3]))

    if include_curated_references:
        curated_probe = {
            "ebv": ebv,
            "diagnostics": diagnostics,
            "multiwavelength": multiwavelength,
            "grb_prompt": grb_prompt,
            "host_context": host_context,
            "smbh": smbh,
            "xray_radio_diagnostics": xray_radio_diag,
            "host_spectroscopy": host_spectroscopy,
            "radio_ssa_evolution": radio_ssa_evolution,
            "classifications": class_summaries,
            "gcn_events": gcn_summaries,
            "analyses": analysis_summaries,
            "instruments": sorted(instruments),
            "bands": band_summaries,
        }
        curated_refs = select_curated_references(curated_probe)
        literature_summaries = merge_literature_references(
            literature_summaries, curated_refs
        )

    if literature_summaries:
        ref_block = format_curated_reference_block(literature_summaries)
        if ref_block:
            lines.extend(ref_block.splitlines())

    if diagnostics.get("characteristic_duration"):
        cd = diagnostics["characteristic_duration"]
        t_lbl = (
            f"rest-frame t_1/2 = {cd['t_half_rest_days']:.1f} d"
            if cd.get("t_half_rest_days") is not None
            else f"observed t_1/2 = {cd['t_half_obs_days']:.1f} d"
        )
        lines.append(f"Characteristic half-maximum duration ({cd['band']}): {t_lbl}.")

    sub = diagnostics.get("substructure") or {}
    if sub.get("precursor"):
        pre = sub["precursor"]
        lines.append(
            f"Optical precursor detected in {pre['filter']} peaking at t_rest = +{pre['peak_t_rest_days']:.1f} d "
            f"(~{pre['lead_time_before_main_peak_rest_days']:.0f} d before main peak, "
            f"f_nu = {pre['peak_flux_ujy']:.1f} uJy, {pre['significance_sigma']:.1f} sigma dip before main flare)."
        )
    if sub.get("rebrightening"):
        rb = sub["rebrightening"]
        lines.append(
            f"Late-time optical rebrightening detected in {rb['filter']} starting near t_rest = +{rb['onset_t_rest_days']:.0f} d "
            f"and peaking at +{rb['peak_t_rest_days']:.0f} d (amplitude {rb['amplitude_mag']:.2f} mag, {rb['significance_sigma']:.1f} sigma)."
        )

    if bb_evo:
        bb_derived = []
        if bb_evo.get("cooling_rate_dex_per_day") is not None:
            bb_derived.append(
                f"cooling rate d(log T_bb)/dt_rest = {bb_evo['cooling_rate_dex_per_day']:+.4f} dex/d"
            )
        if bb_evo.get("radiated_energy_erg") is not None:
            bb_derived.append(
                f"radiated energy E_rad = {bb_evo['radiated_energy_erg']:.2e} erg"
            )
        if bb_evo.get("early_expansion_v_c") is not None:
            bb_derived.append(
                f"early photospheric velocity v_ph ~ {bb_evo['early_expansion_v_c']:.2f} c"
            )
        if bb_evo.get("contraction_powerlaw_index") is not None:
            bb_derived.append(
                f"post-peak contraction R_bb ~ t^(-{bb_evo['contraction_powerlaw_index']:.2f})"
            )
        if bb_evo.get("nir_excess"):
            nx = bb_evo["nir_excess"]
            bb_derived.append(
                f"NIR excess up to +{nx['max_excess_mag']:.2f} mag ({nx['n_epochs']} epoch(s))"
            )
        if bb_derived:
            lines.append(
                "Blackbody-evolution derived quantities: " + ", ".join(bb_derived) + "."
            )

    if smbh:
        mbh_bits = [
            f"adopted log(M_BH/M_sun) = {smbh['log_mbh_adopted']:.2f} +/- {smbh['log_mbh_adopted_err']:.2f}"
        ]
        if smbh.get("sigma_star_km_s") is not None:
            mbh_bits.append(
                f"sigma_* = {smbh['sigma_star_km_s']:.1f} km/s -> log M_BH = {smbh['log_mbh_sigma']:.2f}"
            )
        if smbh.get("log_m_gal") is not None:
            mbh_bits.append(
                f"log(M_gal/M_sun) = {smbh['log_m_gal']:.2f} -> log M_BH = {smbh['log_mbh_mgal']:.2f}"
            )
        if smbh.get("peak_lambda_edd") is not None:
            mbh_bits.append(f"peak lambda_Edd = {smbh['peak_lambda_edd']:.4f}")
        if smbh.get("exceeds_schwarzschild_hills_mass"):
            mbh_bits.append(
                "exceeds Schwarzschild Hills mass (~1.1e8 M_sun; favors high BH spin or evolved star)"
            )
        lines.append("SMBH / Eddington diagnostics: " + "; ".join(mbh_bits) + ".")

    if host_spectroscopy:
        ts_bits = []
        if host_spectroscopy.get("is_featureless") is True:
            ts_bits.append(
                f"host+blackbody decomposition ({host_spectroscopy.get('host_template_epoch')}) shows no significant broad H/He/Bowen residuals (spectroscopically featureless)"
            )
        if host_spectroscopy.get("oiii_5007_lum_limit_erg_s") is not None:
            cmp_sym = "=" if host_spectroscopy.get("oiii_5007_detected") else "<"
            ts_bits.append(
                f"L_[O III] {cmp_sym} {host_spectroscopy['oiii_5007_lum_limit_erg_s']:.2e} erg/s "
                f"(L_bol,AGN {cmp_sym} {host_spectroscopy['agn_bol_lum_limit_erg_s']:.2e} erg/s)"
            )
        if ts_bits:
            lines.append(
                "Host/AGN spectroscopic diagnostics: " + "; ".join(ts_bits) + "."
            )
        if host_spectroscopy.get("host_star_formation"):
            hsf = host_spectroscopy["host_star_formation"]
            sf_bits = [f"lines={', '.join(hsf['lines_detected'])}"]
            if hsf.get("balmer_av_mag") is not None:
                sf_bits.append(f"Balmer A_V={hsf['balmer_av_mag']:.2f} mag")
            if hsf.get("sfr_ha_msun_yr") is not None:
                sf_bits.append(f"SFR(Ha)={hsf['sfr_ha_msun_yr']:.2f} M_sun/yr")
            if hsf.get("metallicity_12_log_oh_o3n2") is not None:
                sf_bits.append(
                    f"12+log(O/H)={hsf['metallicity_12_log_oh_o3n2']:.2f} (O3N2)"
                )
            elif hsf.get("metallicity_12_log_oh_n2") is not None:
                sf_bits.append(
                    f"12+log(O/H)={hsf['metallicity_12_log_oh_n2']:.2f} (N2)"
                )
            lines.append("Star-forming host diagnostics: " + ", ".join(sf_bits) + ".")

    if late_emission_profiles:
        ep_bits = []
        for lrec in late_emission_profiles["lines"]:
            comps = ", ".join(
                f"{c['velocity_km_s']:+.0f} km/s (FWHM {c['fwhm_km_s']:.0f})"
                for c in lrec["components"]
            )
            dp_tag = (
                f" [double-peaked, dv={lrec['velocity_separation_km_s']:.0f} km/s]"
                if lrec.get("double_peaked")
                else ""
            )
            ep_bits.append(f"{lrec['line']}: {comps}{dp_tag}")
        lines.append(
            f"Late-time stacked emission velocity profiles (+{late_emission_profiles['phase_range_rest_days'][0]:.0f}--"
            f"{late_emission_profiles['phase_range_rest_days'][1]:.0f} d): "
            + "; ".join(ep_bits)
            + "."
        )

    if radio_ssa_evolution:
        slope_bit = (
            f", CSM density profile n_e ~ R^(-{radio_ssa_evolution['csm_density_slope_s']:.2f})"
            if radio_ssa_evolution.get("csm_density_slope_s") is not None
            else ""
        )
        lines.append(
            f"Multi-epoch radio SSA shock evolution ({radio_ssa_evolution['n_epochs']} epoch(s)): "
            f"median shock velocity beta_sh = {radio_ssa_evolution['median_beta_sh']:.2f} c{slope_bit}."
        )

    if xray_radio_diag:
        if xray_radio_diag.get("xray_variability"):
            xv = xray_radio_diag["xray_variability"]
            rg_bit = (
                f" (~{xv['r_x_upper_limit_rg']} r_g)"
                if xv.get("r_x_upper_limit_rg") is not None
                else ""
            )
            lines.append(
                f"Rapid X-ray variability detected: min dt_rest = {xv['min_dt_rest_hours']:.2f} hr "
                f"(flux ratio {xv['max_flux_ratio']:.1f}x, {xv['significance_sigma']:.1f} sigma), "
                f"implying R_X <= {xv['r_x_upper_limit_cm']:.2e} cm{rg_bit}."
            )
        if xray_radio_diag.get("xray_spectral_state"):
            xs = xray_radio_diag["xray_spectral_state"]
            lines.append(
                f"X-ray spectral state: {xs['state']} (photon index Gamma = {xs['gamma_min']:.2f}--{xs['gamma_max']:.2f}, median {xs['gamma_median']:.2f})."
            )
        if xray_radio_diag.get("radio_jet_constraints"):
            rc = xray_radio_diag["radio_jet_constraints"]
            fp_bit = (
                f", Fundamental Plane prediction log L_R = {rc['fp_predicted_log_lr']:.2f} (tension {rc['fp_tension_sigma']:.1f} sigma)"
                if rc.get("fp_predicted_log_lr") is not None
                else ""
            )
            lines.append(
                f"Radio jet constraints: deepest L_R = {rc['deepest_radio_lum_erg_s']:.2e} erg/s "
                f"({'J1644-like jet disfavored' if rc.get('j1644_like_jet_disfavored') else 'consistent with jetted regime'}{fp_bit})."
            )

    if summary_text:
        lines.append(f"Existing SkyPortal summary: {summary_text}")
    if public_page_url:
        lines.append(f"SkyPortal Public Source Page: {public_page_url}")

    return {
        "obj_id": obj_id,
        "tns_name": tns_name,
        "ra": round(ra, 6) if ra is not None else None,
        "dec": round(dec, 6) if dec is not None else None,
        "coords": coords,
        "gal_lon": round(gal_lon, 4) if gal_lon is not None else None,
        "gal_lat": round(gal_lat, 4) if gal_lat is not None else None,
        "ebv": round(ebv, 3) if ebv is not None else None,
        "redshift": redshift,
        "redshift_error": redshift_error,
        "dm": round(dm, 3) if dm is not None else None,
        "luminosity_distance_mpc": round(dl_mpc, 2) if dl_mpc is not None else None,
        "peak_abs_mag": peak_abs_mag,
        "diagnostics": diagnostics,
        "multiwavelength": multiwavelength,
        "grb_prompt": grb_prompt,
        "joint_afterglow_sn": joint_afterglow_sn,
        "host_context": host_context,
        "smbh": smbh,
        "xray_radio_diagnostics": xray_radio_diag,
        "host_spectroscopy": (
            {k: v for k, v in host_spectroscopy.items() if not k.startswith("_")}
            if host_spectroscopy
            else None
        ),
        "late_emission_profiles": (
            {k: v for k, v in late_emission_profiles.items() if not k.startswith("_")}
            if late_emission_profiles
            else None
        ),
        "radio_ssa_evolution": radio_ssa_evolution,
        "_plot_payloads": {
            "host_spectroscopy": host_spectroscopy,
            "late_emission_profiles": late_emission_profiles,
        },
        "n_detections": len(detections),
        "n_upper_limits": len(upper_limits),
        "instruments": sorted(instruments),
        "bands": band_summaries,
        "first_detection": (
            {
                "mjd": round(float(first_det["mjd"]), 4),
                "utc": _mjd_to_iso(first_det["mjd"]),
                "filter": first_det.get("filter"),
                "mag": round(float(first_det["mag"]), 3),
                "forced": is_forced_photometry(first_det.get("origin")),
            }
            if first_det
            else None
        ),
        "last_detection": (
            {
                "mjd": round(float(last_det["mjd"]), 4),
                "utc": _mjd_to_iso(last_det["mjd"]),
                "filter": last_det.get("filter"),
                "mag": round(float(last_det["mag"]), 3),
                "forced": is_forced_photometry(last_det.get("origin")),
            }
            if last_det
            else None
        ),
        "last_nondetection": (
            {
                "mjd": round(float(last_nondet_before_first["mjd"]), 4),
                "utc": _mjd_to_iso(last_nondet_before_first["mjd"]),
                "filter": last_nondet_before_first.get("filter"),
                "limiting_mag": round(
                    float(last_nondet_before_first["limiting_mag"]), 3
                ),
            }
            if last_nondet_before_first
            else None
        ),
        "spectroscopy": spec_summaries,
        "classifications": class_summaries,
        "gcn_events": gcn_summaries,
        "localization_offsets": localization_offsets,
        "duplicate_records": duplicate_summaries,
        "mentioned_event_names": mentioned_event_names,
        "as_of": as_of,
        "prior_gcn_circulars": prior_gcn_circulars,
        "prior_astronotes": prior_astronotes,
        "prior_atels": prior_atels,
        "tns_remarks": tns_remarks,
        "analyses": analysis_summaries,
        "agent_comments": agent_comment_summaries,
        "literature": literature_summaries,
        "existing_summary": summary_text or None,
        "public_page_url": public_page_url,
        "facts_lines": lines,
        "facts_text": "\n".join(f"- {line}" for line in lines),
    }


def build_template_draft(
    facts: dict[str, Any], *, author_notes: str | None = None
) -> dict[str, Any]:
    """Build a deterministic GCN-style draft directly from verified facts."""
    obj_id = facts["obj_id"]
    tns_part = f" ({facts['tns_name']})" if facts.get("tns_name") else ""
    primary_class = (
        facts["classifications"][0]["classification"]
        if facts.get("classifications")
        else None
    )
    title_suffix = (
        f": {primary_class} Candidate Analysis"
        if primary_class
        else ": Transient Observations and Analysis"
    )
    title = f"Public Analysis of {obj_id}{tns_part}{title_suffix}"

    coord_txt = (
        f"RA = {facts['ra']:.6f} deg, Dec = {facts['dec']:.6f} deg "
        f"({facts['coords']['sexagesimal']})"
        if facts.get("ra") is not None and facts.get("dec") is not None
        else "coordinates not reported"
    )
    first_det = facts.get("first_detection")

    abstract_parts = [
        f"We present a public time-domain analysis of {obj_id}{tns_part}."
    ]
    if facts.get("n_detections") or facts.get("spectroscopy"):
        cov_bits = []
        if facts.get("bands"):
            n_bands = len(facts["bands"])
            cov_bits.append(
                f"multi-band photometry across {n_bands} {'filter' if n_bands == 1 else 'filters'}"
            )
        if facts.get("spectroscopy"):
            n_spec = len(facts["spectroscopy"])
            cov_bits.append(
                f"{n_spec} optical {'spectrum' if n_spec == 1 else 'spectra'}"
            )
        if cov_bits:
            abstract_parts.append(
                "Using public "
                + " and ".join(cov_bits)
                + ", we characterize its photometric and physical evolution."
            )
    if facts.get("redshift") is not None:
        abstract_parts.append(
            f"At z = {facts['redshift']:.3f}"
            + (
                f", the transient reaches a peak absolute magnitude of M = {facts['peak_abs_mag']:.1f} AB mag."
                if facts.get("peak_abs_mag") is not None
                else ", its host redshift is established."
            )
        )
    if primary_class:
        abstract_parts.append(f"Current classification favors {primary_class}.")

    disc_lines = [f"{obj_id}{tns_part} is located at ICRS {coord_txt}."]
    if facts.get("gal_lon") is not None and facts.get("gal_lat") is not None:
        disc_lines.append(
            f"In Galactic coordinates, l = {facts['gal_lon']:.4f} deg, b = {facts['gal_lat']:.4f} deg"
            + (
                f" with Milky Way foreground extinction E(B-V) = {facts['ebv']:.3f} mag."
                if facts.get("ebv") is not None
                else "."
            )
        )
    if first_det:
        disc_lines.append(
            f"The earliest included detection occurred at MJD {first_det['mjd']:.4f} ({first_det['utc']}) "
            f"with {first_det['filter']} = {first_det['mag']:.2f} AB mag."
        )
    if facts.get("last_nondetection"):
        nd = facts["last_nondetection"]
        disc_lines.append(
            f"The last prior non-detection was recorded at MJD {nd['mjd']:.4f} ({nd['utc']}) "
            f"to a limit of {nd['filter']} > {nd['limiting_mag']:.2f} AB mag."
        )
    if facts.get("gcn_events"):
        events = ", ".join(g["dateobs"] for g in facts["gcn_events"])
        disc_lines.append(f"The object is associated with GCN event(s): {events}.")

    phot_lines = []
    if facts.get("bands"):
        n_det = facts["n_detections"]
        n_lim = facts["n_upper_limits"]
        n_bands = len(facts["bands"])
        phot_lines.append(
            f"We report {n_det} {'detection' if n_det == 1 else 'detections'} and "
            f"{n_lim} upper {'limit' if n_lim == 1 else 'limits'} across "
            f"{n_bands} {'filter' if n_bands == 1 else 'filters'} obtained with "
            f"{', '.join(facts['instruments']) or 'listed facilities'}."
        )
        if n_bands <= 4:
            for b in facts["bands"]:
                b_det = b["n_detections"]
                phot_lines.append(
                    f"In {b['filter']}, {b_det} {'detection reaches' if b_det == 1 else 'detections reach'} "
                    f"a brightest magnitude of {b['peak_mag']:.2f} AB mag at MJD {b['peak_mjd']:.4f} ({b['peak_utc']})."
                )
        else:
            brightest = min(facts["bands"], key=lambda b: b["peak_mag"])
            last_det = facts.get("last_detection")
            span_txt = (
                f" spanning {last_det['mjd'] - first_det['mjd']:.1f} days "
                f"(MJD {first_det['mjd']:.2f} to {last_det['mjd']:.2f})"
                if first_det and last_det and last_det["mjd"] > first_det["mjd"]
                else ""
            )
            phot_lines.append(
                f"The brightest recorded detection{span_txt} reached "
                f"{brightest['filter']} = {brightest['peak_mag']:.2f} AB mag at "
                f"MJD {brightest['peak_mjd']:.4f} ({brightest['peak_utc']}). "
                f"Full per-band detection counts and peak magnitudes are summarized in the photometry table below."
            )
    else:
        phot_lines.append("No public photometry points were included in this release.")
    if facts.get("spectroscopy"):
        spec_list = "; ".join(
            f"{s['telescope']}/{s['instrument']} ({s['observed_at']})"
            for s in facts["spectroscopy"]
        )
        phot_lines.append(f"Spectroscopic observations included: {spec_list}.")
    else:
        phot_lines.append("No public spectroscopy is included at this time.")

    interp_lines = []
    if facts.get("classifications"):
        cls_summary = ", ".join(
            c["classification"]
            + (f" (p={c['probability']:.2f})" if c["probability"] is not None else "")
            for c in facts["classifications"][:5]
        )
        interp_lines.append(f"Recorded classifications: {cls_summary}.")
    else:
        interp_lines.append("No formal classification has been recorded yet.")
    if facts.get("redshift") is not None:
        interp_lines.append(
            f"At z = {facts['redshift']:.5f}"
            + (
                f" (d_L = {facts['luminosity_distance_mpc']:.1f} Mpc, mu = {facts['dm']:.2f} mag)"
                if facts.get("luminosity_distance_mpc") is not None
                and facts.get("dm") is not None
                else ""
            )
            + (
                f", the uncorrected peak absolute magnitude is {facts['peak_abs_mag']:.2f} AB mag."
                if facts.get("peak_abs_mag") is not None
                else "."
            )
        )
    else:
        interp_lines.append(
            "The redshift and absolute luminosity remain unconstrained."
        )
    diag = facts.get("diagnostics") or {}
    if diag.get("colors"):
        col_bits = []
        for c in diag["colors"]:
            if "latest_mag" in c:
                col_bits.append(
                    f"{c['color']} = {c['first_mag']:+.2f} to {c['latest_mag']:+.2f} mag"
                )
            else:
                col_bits.append(f"{c['color']} = {c['first_mag']:+.2f} mag")
        interp_lines.append(
            "Quasi-simultaneous optical colors: " + "; ".join(col_bits) + "."
        )
    if facts.get("analyses"):
        anl_bits = [
            f"{a['service_name']} ({a['status_message']})"
            for a in facts["analyses"][:4]
        ]
        interp_lines.append("Automated analysis results: " + "; ".join(anl_bits) + ".")
    if facts.get("agent_comments"):
        first_agent = facts["agent_comments"][0]
        interp_lines.append(
            f"Automated agent synthesis ({first_agent['origin']}): {first_agent['text']}"
        )
    if facts.get("existing_summary"):
        interp_lines.append(f"Additional source context: {facts['existing_summary']}")
    if author_notes and author_notes.strip():
        interp_lines.append(author_notes.strip())

    followup_lines = []
    if not facts.get("spectroscopy"):
        followup_lines.append(
            "Prompt optical spectroscopy is encouraged to determine a spectroscopic classification and redshift."
        )
    if facts.get("bands"):
        followup_lines.append(
            "Continued multi-band photometric monitoring is recommended to constrain the color evolution and decline rate."
        )
    else:
        followup_lines.append(
            "Additional multi-band photometry and multi-wavelength follow-up are encouraged."
        )

    keywords = ["time-domain astronomy", "optical transients", obj_id]
    if primary_class:
        keywords.append(primary_class)
    if facts.get("gcn_events"):
        keywords.append("multi-messenger astronomy")

    analysis_tools = [
        {"name": a["service_name"], "roles": ["Formal Analysis"]}
        for a in (facts.get("analyses") or [])
    ]
    if facts.get("agent_comments"):
        origins = sorted(
            {str(c.get("origin") or "bot") for c in facts["agent_comments"]}
        )
        analysis_tools.append(
            {
                "name": f"SkyPortal Agent ({', '.join(origins)})",
                "roles": ["Formal Analysis"],
            }
        )
    if analysis_tools:
        tool_names = ", ".join(t["name"] for t in analysis_tools[:6])
        tpl_statement = (
            "Prose generated from structured SkyPortal templates incorporating "
            f"automated analysis outputs from {tool_names}."
        )
    else:
        tpl_statement = "No AI tools were used to write this draft (generated from structured SkyPortal templates)."

    return {
        "title": title,
        "abstract": " ".join(abstract_parts),
        "sections": {
            "discovery_and_observations": " ".join(disc_lines),
            "photometry_and_spectroscopy": " ".join(phot_lines),
            "interpretation": " ".join(interp_lines),
            "followup_recommendations": " ".join(followup_lines),
        },
        "keywords": keywords[:6],
        "version_notes": "Initial public analysis exported from SkyPortal.",
        "draft_mode": "template",
        "assistant_model": None,
        "machine_contribution": {
            "used_ai": bool(analysis_tools),
            "statement": tpl_statement,
            "tools": analysis_tools,
        },
    }


def _strip_json_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


_INVALID_JSON_ESCAPE_RE = re.compile(r'(?<!\\)\\(?!["\\/bfnrtu])')
_MATH_CTRL_REPAIR_RE = re.compile(r"\$[^$\n]{1,220}\$")
_CTRL_TO_LATEX = (
    ("\x08eta", r"\beta"),
    ("\x08ar", r"\bar"),
    ("\x08ig", r"\big"),
    ("\x0crac", r"\frac"),
    ("\x0dathrm", r"\mathrm"),
    ("\x0dho", r"\rho"),
    ("\x09heta", r"\theta"),
    ("\x09au", r"\tau"),
    ("\x09imes", r"\times"),
    ("\x09ext", r"\text"),
)


def _repair_math_control_chars(obj: Any) -> Any:
    r"""Repair LaTeX commands (e.g. \beta, \frac, \mathrm, \theta) mangled by single-escape JSON."""
    if isinstance(obj, str):

        def _fix_span(m: re.Match[str]) -> str:
            span = m.group(0)
            for bad, good in _CTRL_TO_LATEX:
                span = span.replace(bad, good)
            return span

        return _MATH_CTRL_REPAIR_RE.sub(_fix_span, obj)
    if isinstance(obj, list):
        return [_repair_math_control_chars(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _repair_math_control_chars(v) for k, v in obj.items()}
    return obj


def parse_assistant_json(raw: str) -> Any:
    """Parse an LLM JSON response, recovering single-escaped LaTeX backslashes."""
    cleaned = _strip_json_fences(raw)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        sanitized = _INVALID_JSON_ESCAPE_RE.sub(r"\\\\", cleaned)
        parsed = json.loads(sanitized)
    return _repair_math_control_chars(parsed)


def _call_assistant_endpoint(
    endpoint: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    thinking: bool = False,
    timeout: float = 120.0,
) -> str:
    headers = {"Content-Type": "application/json"}
    if endpoint.get("api_key"):
        headers["Authorization"] = f"Bearer {endpoint['api_key']}"
    payload = chat_payload(
        endpoint.get("model") or "",
        messages,
        None,
        thinking=thinking,
        temperature=endpoint.get("temperature"),
    )
    response = requests.post(
        f"{endpoint['base_url'].rstrip('/')}/chat/completions",
        headers=headers,
        json=payload,
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Assistant returned no choices")
    content = (choices[0].get("message") or {}).get("content") or ""
    if not content.strip():
        raise RuntimeError("Assistant returned an empty response")
    return content


def draft_valency_analysis(
    facts: dict[str, Any],
    assistant_cfg: dict[str, Any] | None = None,
    *,
    use_assistant: bool = True,
    author_notes: str | None = None,
    updating_work: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Draft a GCN-style analysis with SkyPortal's Assistant, or template fallback."""
    fallback_draft = build_template_draft(facts, author_notes=author_notes)
    if updating_work:
        prev_v = updating_work.get("version") or 1
        fallback_draft["version_notes"] = (
            f"Updated v{int(prev_v) + 1} analysis incorporating latest public SkyPortal observations."
        )
    cfg = assistant_cfg or {}
    base_url = cfg.get("base_url")
    if not use_assistant or not base_url:
        return fallback_draft

    user_parts = [
        f"Draft a public GCN-style research note for {facts['obj_id']} using ONLY these verified facts:",
        facts["facts_text"],
    ]
    if updating_work:
        prev_title = updating_work.get("title") or facts["obj_id"]
        prev_v = updating_work.get("version") or 1
        user_parts.append(
            f"This is a new version (v{int(prev_v) + 1}) updating an existing Valency Hub paper "
            f'("{prev_title}", work ID {updating_work.get("work_id")}). '
            "Keep continuity with the prior title where appropriate and write concise version_notes "
            "summarizing the updated observations/analysis."
        )
    if author_notes and author_notes.strip():
        user_parts.append(
            f"Author guidance / emphasis to incorporate (without inventing numbers): {author_notes.strip()}"
        )
    messages = [
        {"role": "system", "content": DRAFT_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    endpoints = [
        {
            "base_url": base_url,
            "model": cfg.get("model") or "",
            "api_key": cfg.get("api_key") or "",
            "temperature": cfg.get("temperature"),
        }
    ]
    raw_fallbacks = cfg.get("fallback")
    if isinstance(raw_fallbacks, dict):
        raw_fallbacks = [raw_fallbacks]
    if isinstance(raw_fallbacks, list):
        for fb in raw_fallbacks:
            if isinstance(fb, dict) and fb.get("base_url"):
                endpoints.append(
                    {
                        "base_url": fb["base_url"],
                        "model": fb.get("model") or "",
                        "api_key": fb.get("api_key") or "",
                        "temperature": fb.get("temperature"),
                    }
                )

    thinking = bool(cfg.get("thinking", False))
    timeout = float(cfg.get("request_timeout", 120))
    raw_content = None
    used_model = None
    last_exc: Exception | None = None
    for ep in endpoints:
        try:
            raw_content = _call_assistant_endpoint(
                ep, messages, thinking=thinking, timeout=timeout
            )
            used_model = ep.get("model") or "SkyPortal Assistant"
            break
        except Exception as exc:
            last_exc = exc

    if raw_content is None:
        raise RuntimeError(f"Assistant drafting failed: {last_exc}")

    parsed = parse_assistant_json(raw_content)
    if not isinstance(parsed, dict):
        raise RuntimeError("Assistant response was not a JSON object")

    raw_sections = (
        parsed.get("sections") if isinstance(parsed.get("sections"), dict) else {}
    )
    sections = {}
    for key, _heading in SECTION_ORDER:
        val = raw_sections.get(key)
        sections[key] = (
            val.strip()
            if isinstance(val, str) and val.strip()
            else fallback_draft["sections"][key]
        )

    keywords = parsed.get("keywords")
    if isinstance(keywords, list):
        keywords = [str(k).strip() for k in keywords if str(k).strip()][:8]
    if not keywords:
        keywords = fallback_draft["keywords"]

    title = (
        parsed.get("title").strip()
        if isinstance(parsed.get("title"), str) and parsed.get("title").strip()
        else fallback_draft["title"]
    )
    abstract = (
        parsed.get("abstract").strip()
        if isinstance(parsed.get("abstract"), str) and parsed.get("abstract").strip()
        else fallback_draft["abstract"]
    )
    version_notes = (
        parsed.get("version_notes").strip()
        if isinstance(parsed.get("version_notes"), str)
        and parsed.get("version_notes").strip()
        else fallback_draft["version_notes"]
    )

    tools: list[dict[str, Any]] = [
        {
            "name": f"SkyPortal Assistant ({used_model})",
            "roles": list(DEFAULT_AI_CREDIT_ROLES),
        }
    ]
    extra_tools = fallback_draft["machine_contribution"].get("tools") or []
    tools.extend(extra_tools)
    extra_names = [t["name"] for t in extra_tools[:5]]
    extra_clause = (
        f" incorporating automated analysis outputs from {', '.join(extra_names)}"
        if extra_names
        else ""
    )

    return {
        "title": title,
        "abstract": abstract,
        "sections": sections,
        "keywords": keywords,
        "version_notes": version_notes,
        "draft_mode": "assistant",
        "assistant_model": used_model,
        "machine_contribution": {
            "used_ai": True,
            "statement": (
                f"Initial AstroNote-style draft and interpretation generated via SkyPortal Assistant ({used_model}) "
                f"from deterministic SkyPortal data summaries{extra_clause}, then reviewed by the authors."
            ),
            "tools": tools,
        },
    }


def escape_latex(text: str) -> str:
    """Escape plain text for safe inclusion in LaTeX body/tables."""
    if not text:
        return ""
    text = normalize_ascii_typography(text)
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in str(text))


# Safe inline math spans ($...$, non-empty, no newlines, not starting/ending with space).
_INLINE_MATH_RE = re.compile(r"(?<!\\)\$([^\$\n]{1,180}?)(?<!\\)\$")
# Allowlisted LaTeX math control sequences safe for scientific typography.
_SAFE_MATH_COMMANDS = frozenset(
    {
        "alpha",
        "beta",
        "gamma",
        "delta",
        "epsilon",
        "varepsilon",
        "zeta",
        "eta",
        "theta",
        "kappa",
        "lambda",
        "mu",
        "nu",
        "xi",
        "pi",
        "rho",
        "sigma",
        "tau",
        "phi",
        "chi",
        "psi",
        "omega",
        "Gamma",
        "Delta",
        "Lambda",
        "Sigma",
        "Omega",
        "pm",
        "mp",
        "times",
        "cdot",
        "sim",
        "simeq",
        "approx",
        "propto",
        "equiv",
        "le",
        "leq",
        "ge",
        "geq",
        "ll",
        "gg",
        "neq",
        "odot",
        "oplus",
        "infty",
        "deg",
        "circ",
        "mathrm",
        "text",
        "mathbf",
        "mathcal",
        "mathit",
        "frac",
        "sqrt",
        "log",
        "ln",
        "exp",
        "sin",
        "cos",
        "tan",
        "left",
        "right",
        ",",
        ";",
        "!",
        " ",
        "AA",
        "prime",
        "bar",
        "hat",
        "tilde",
        "vec",
        "dot",
    }
)
_MATH_CMD_RE = re.compile(r"\\([A-Za-z]+|[^A-Za-z\s])")
_CITE_BRACKET_RE = re.compile(r"\[(\d+(?:\s*(?:,|-|--|–)\s*\d+)*)\]")


def _is_safe_math_expr(expr: str) -> bool:
    """Validate that an inline math expression uses only safe LaTeX math constructs."""
    s = expr.strip()
    if not s or s[0].isspace() or s[-1].isspace():
        return False
    # Reject currency-like bare numbers such as "$500" followed by another "$200" across prose.
    if (
        s[0].isdigit()
        and " " in s
        and not any(ch in s for ch in ("=", "^", "_", "\\", "<", ">", "+", "-"))
    ):
        return False
    # Reject raw TeX comment/macro-parameter chars inside math.
    if any(ch in s for ch in ("%", "#", "&")) or "^^" in s:
        return False
    # Balanced braces check.
    depth = 0
    for ch in s:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    if depth != 0:
        return False
    # Every backslash command must be in the safe math allowlist.
    for match in _MATH_CMD_RE.finditer(s):
        cmd = match.group(1)
        if cmd not in _SAFE_MATH_COMMANDS:
            return False
    return True


def _expand_citation_indices(spec: str) -> list[int]:
    """Parse '1, 3-5' or '1--3' into an ordered list of positive citation indices."""
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        range_match = re.match(r"^(\d+)\s*(?:--|-|–)\s*(\d+)$", part)
        if range_match:
            lo, hi = int(range_match.group(1)), int(range_match.group(2))
            if lo <= hi and (hi - lo) <= 15:
                out.extend(range(lo, hi + 1))
            else:
                return []
        elif part.isdigit():
            out.append(int(part))
        else:
            return []
    return out


def _escape_plain_segment(text: str) -> str:
    """Escape plain prose for LaTeX while preserving the Angstrom unit macro \\AA / Å."""
    escaped = escape_latex(text)
    escaped = re.sub(r"\\textbackslash\{\}AA(?![A-Za-z])", r"\\AA{}", escaped)
    return escaped.replace("\u00c5", r"\AA{}")


def _escape_plain_with_citations(text: str, n_literature: int) -> str:
    """Escape plain text while converting valid [1] / [1, 3] / [1-3] into \\cite{refN}."""
    if n_literature <= 0 or "[" not in text:
        return _escape_plain_segment(text)

    pieces: list[str] = []
    cursor = 0
    for match in _CITE_BRACKET_RE.finditer(text):
        indices = _expand_citation_indices(match.group(1))
        if indices and all(1 <= idx <= n_literature for idx in indices):
            pieces.append(_escape_plain_segment(text[cursor : match.start()]))
            # Deduplicate while preserving order.
            seen: set[int] = set()
            keys = []
            for idx in indices:
                if idx not in seen:
                    seen.add(idx)
                    keys.append(f"ref{idx}")
            pieces.append(r"\cite{" + ",".join(keys) + "}")
            cursor = match.end()
    pieces.append(_escape_plain_segment(text[cursor:]))
    return "".join(pieces)


def format_latex_prose(text: str, *, n_literature: int = 0) -> str:
    """Render scientific prose safely for LaTeX: preserve safe $...$ math and \\cite{refN}."""
    if not text:
        return ""
    raw = str(text)
    pieces: list[str] = []
    cursor = 0
    for match in _INLINE_MATH_RE.finditer(raw):
        inner = match.group(1)
        if not _is_safe_math_expr(inner):
            continue
        pieces.append(
            _escape_plain_with_citations(raw[cursor : match.start()], n_literature)
        )
        pieces.append(f"${inner}$")
        cursor = match.end()
    pieces.append(_escape_plain_with_citations(raw[cursor:], n_literature))
    return "".join(pieces)


_FLOAT_REF_RE = re.compile(r"\b(Table|Figure|Fig\.)\s+(\d+)\b")
_REDSHIFT_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9_])z\s*(?:=|\\approx|~|≈)\s*(\d+(?:\.\d+)?)"
)


def verify_valency_draft(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    n_tables: int = 0,
    n_figures: int = 0,
) -> dict[str, Any]:
    """Verify draft prose claims against verified facts, bibliography, and rendered floats."""
    warnings: list[str] = []
    lit = facts.get("literature") or []
    n_lit = len(lit)

    text_blocks: list[tuple[str, str]] = [
        ("abstract", str(draft.get("abstract") or ""))
    ]
    for sec_key, sec_val in (draft.get("sections") or {}).items():
        text_blocks.append((str(sec_key), str(sec_val or "")))

    full_text = "\n".join(val for _, val in text_blocks)

    # 1. Citation index verification
    checked_citations: list[int] = []
    bad_citations: set[int] = set()
    for match in _CITE_BRACKET_RE.finditer(full_text):
        indices = _expand_citation_indices(match.group(1))
        for idx in indices:
            checked_citations.append(idx)
            if idx < 1 or idx > n_lit:
                bad_citations.add(idx)
    if bad_citations:
        bad_str = ", ".join(f"[{i}]" for i in sorted(bad_citations))
        if n_lit == 0:
            warnings.append(
                f"Draft cites {bad_str}, but no bibliography entries are included."
            )
        else:
            warnings.append(
                f"Draft cites out-of-range reference(s) {bad_str} (only {n_lit} bibliography entries exist)."
            )

    # 2. Table / Figure reference verification
    checked_floats: list[str] = []
    for match in _FLOAT_REF_RE.finditer(full_text):
        kind = match.group(1)
        num = int(match.group(2))
        checked_floats.append(f"{kind} {num}")
        if kind == "Table" and n_tables > 0 and num > n_tables:
            warnings.append(
                f"Draft references Table {num}, but only {n_tables} table(s) are rendered."
            )
        elif kind in ("Figure", "Fig.") and n_figures > 0 and num > n_figures:
            warnings.append(
                f"Draft references {kind} {num}, but only {n_figures} figure(s) are rendered."
            )
        elif kind in ("Figure", "Fig.") and n_figures == 0:
            warnings.append(
                f"Draft references {kind} {num}, but no figures are included in this bundle."
            )

    # 3. Redshift consistency check (single-source reports)
    if "obj_id" in facts:
        known_z: list[float] = []
        if _finite(facts.get("redshift")) is not None:
            known_z.append(float(facts["redshift"]))
        host_gal = (facts.get("host_context") or {}).get("host_galaxy") or {}
        if _finite(host_gal.get("redshift")) is not None:
            known_z.append(float(host_gal["redshift"]))
        for anl in facts.get("analyses") or []:
            z_param = _finite((anl.get("parameters") or {}).get("z"))
            if z_param is not None:
                known_z.append(z_param)
        # Also allow photo-z values mentioned in facts_text
        for m_pz in re.finditer(
            r"photo-z\s*=\s*(\d+(?:\.\d+)?)", str(facts.get("facts_text") or "")
        ):
            known_z.append(float(m_pz.group(1)))

        claimed_z = [
            float(m.group(1))
            for m in _REDSHIFT_CLAIM_RE.finditer(full_text)
            if _finite(m.group(1)) is not None
        ]
        for cz in claimed_z:
            if not known_z:
                warnings.append(
                    f"Draft states z = {cz:g}, but no verified redshift is present in the included facts."
                )
                break
            if all(abs(cz - kz) > max(0.05, 0.05 * kz) for kz in known_z):
                warnings.append(
                    f"Draft mentions z = {cz:g}, which differs from verified redshift(s) "
                    f"({', '.join(f'{z:.4f}' for z in sorted(set(known_z)))})."
                )
                break

    # 4. Flag fitter plausibility warnings for astronomer review
    for anl in facts.get("analyses") or []:
        for pw in anl.get("plausibility_warnings") or []:
            warnings.append(f"Fitter sanity check ({anl['service_name']}): {pw}")

    # 5. Empty section check
    empty_secs = [
        k for k, v in (draft.get("sections") or {}).items() if not str(v or "").strip()
    ]
    if empty_secs:
        warnings.append(f"Empty section(s) in draft: {', '.join(empty_secs)}.")

    return {
        "passed": len(warnings) == 0,
        "warnings": warnings,
        "checked_citations": sorted(set(checked_citations)),
        "checked_floats": sorted(set(checked_floats)),
        "n_tables": n_tables,
        "n_figures": n_figures,
    }


_FILTER_COLORS: list[tuple[tuple[str, ...], str]] = [
    (("uvw2", "fuv"), "#5e3c99"),
    (("uvm2", "nuv"), "#7b3294"),
    (("uvw1",), "#9e67ab"),
    (("uvot::u", "sdssu", "bessellu", "::u"), "#386cb0"),
    (("uvot::b", "bessellb", "::b"), "#1f78b4"),
    (("ztfg", "sdssg", "ps1::g", "lsstg", "::g"), "#2ca02c"),
    (("ztfr", "sdssr", "ps1::r", "lsstr", "::r"), "#d62728"),
    (("ztfi", "sdssi", "ps1::i", "lssti", "::i"), "#e67e22"),
    (("sdssz", "ps1::z", "lsstz", "::z"), "#8c564b"),
    (("ps1::y", "lssty", "::y"), "#7f7f7f"),
]
# Keep downward triangle ("v") exclusively for upper limits.
_FILTER_MARKERS = ("o", "s", "D", "^", "P", "X", "<", ">", "h", "*")


def _filter_style(
    filt: str,
    idx: int,
    fallback_palette: list[Any],
    used_pairs: set[tuple[Any, str]],
) -> tuple[Any, str]:
    """Assign an astronomically intuitive color and unique marker for a filter."""
    lower = filt.lower()
    color = None
    for patterns, hex_color in _FILTER_COLORS:
        if any(pat in lower for pat in patterns) or (
            lower in {"u", "b", "g", "r", "i", "z", "y"}
            and any(pat.endswith(f"::{lower}") for pat in patterns)
        ):
            color = hex_color
            break
    if color is None:
        color = fallback_palette[idx % len(fallback_palette)]

    marker = _FILTER_MARKERS[idx % len(_FILTER_MARKERS)]
    for offset in range(len(_FILTER_MARKERS)):
        candidate = _FILTER_MARKERS[(idx + offset) % len(_FILTER_MARKERS)]
        if (color, candidate) not in used_pairs:
            marker = candidate
            break
    used_pairs.add((color, marker))
    return color, marker


def _extract_color_series(
    dets: list[dict[str, Any]], t0: float | None
) -> list[tuple[str, str, str, list[float], list[float], list[float]]]:
    """Build quasi-simultaneous (<= 0.25 d) g-r and r-i color tracks for plotting."""
    by_broad: dict[str, list[tuple[float, float, float]]] = {}
    for p in dets:
        merr = _finite(p.get("magerr"))
        if merr is not None and merr >= 2.0:
            continue
        b = _canonical_band(str(p.get("filter") or ""))
        if b:
            by_broad.setdefault(b, []).append(
                (float(p["mjd"]), float(p["mag"]), merr if (merr and merr > 0) else 0.0)
            )
    series: list[tuple[str, str, str, list[float], list[float], list[float]]] = []
    specs = (("g", "r", "#1f78b4", "o"), ("r", "i", "#d95f02", "s"))
    for b1, b2, color, marker in specs:
        pts1 = by_broad.get(b1) or []
        pts2 = by_broad.get(b2) or []
        if not pts1 or not pts2:
            continue
        xs: list[float] = []
        ys: list[float] = []
        yerrs: list[float] = []
        for t1, m1, e1 in pts1:
            nearest = min(pts2, key=lambda x: abs(x[0] - t1))
            if abs(nearest[0] - t1) <= 0.25:
                xs.append((t1 - t0) if t0 is not None else t1)
                ys.append(m1 - nearest[1])
                yerrs.append(min(math.hypot(e1, nearest[2]), 0.8))
        if len(xs) >= 3:
            series.append((f"{b1}-{b2}", color, marker, xs, ys, yerrs))
    return series


def render_lightcurve_png(
    obj_id: str,
    photometry: list[dict[str, Any]],
    *,
    include_color_panel: bool = True,
    model_overlays: list[dict[str, Any]] | None = None,
    jet_break: dict[str, Any] | None = None,
    t0_mjd: float | None = None,
) -> bytes | None:
    """Render a publication-style multi-band AB magnitude light curve (with optional color subpanel)."""
    optical_phot = [
        p
        for p in photometry
        if classify_filter_regime(str(p.get("filter") or "")) == "optical"
    ]
    dets = [
        p
        for p in optical_phot
        if _finite(p.get("mjd")) is not None and _finite(p.get("mag")) is not None
    ]
    lims = [
        p
        for p in optical_phot
        if _finite(p.get("mjd")) is not None
        and _finite(p.get("mag")) is None
        and _finite(p.get("limiting_mag")) is not None
    ]
    dets, _ = filter_outburst_detections(dets)
    if not dets and not lims:
        return None

    # Focus the x-axis around detections so distant archival upper limits do not
    # compress the transient light curve into a narrow strip.
    n_omitted_lims = 0
    t0_is_trigger = False
    if dets:
        det_mjds = [float(p["mjd"]) for p in dets]
        first_det_mjd = min(det_mjds)
        if t0_mjd is not None and 0.0 <= (first_det_mjd - float(t0_mjd)) <= 10.0:
            t0 = float(t0_mjd)
            t0_is_trigger = True
        else:
            t0 = first_det_mjd
        t_max = max(det_mjds)
        span = max(t_max - t0, 10.0)
        pre_window = max(30.0, 0.25 * span)
        post_window = max(30.0, 0.25 * span)

        prior_lims = [p for p in lims if float(p["mjd"]) < t0]
        latest_prior = (
            max(prior_lims, key=lambda p: float(p["mjd"])) if prior_lims else None
        )

        plotted_lims = []
        for p in lims:
            mjd = float(p["mjd"])
            in_window = (t0 - pre_window) <= mjd <= (t_max + post_window)
            is_recent_prior = p is latest_prior and (t0 - mjd) <= max(90.0, pre_window)
            if in_window or is_recent_prior:
                plotted_lims.append(p)
            else:
                n_omitted_lims += 1
    else:
        t0 = None
        plotted_lims = lims

    color_series = (
        _extract_color_series(dets, t0) if (include_color_panel and dets) else []
    )
    has_color_panel = bool(color_series)

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if has_color_panel:
        fig, (ax, ax_col) = plt.subplots(
            2,
            1,
            sharex=True,
            figsize=(8.4, 5.7),
            dpi=200,
            gridspec_kw={"height_ratios": [3.0, 1.2], "hspace": 0.06},
        )
    else:
        fig, ax = plt.subplots(figsize=(8.4, 4.5), dpi=200)
        ax_col = None
    filters = sorted({str(p.get("filter") or "unknown") for p in dets + plotted_lims})
    fallback_palette = list(plt.get_cmap("tab20").colors)

    plotted_x: list[float] = []
    y_upper_bounds: list[float] = []
    y_lower_bounds: list[float] = []
    used_pairs: set[tuple[Any, str]] = set()
    filter_colors: dict[str, Any] = {}

    for idx, filt in enumerate(filters):
        color, marker = _filter_style(filt, idx, fallback_palette, used_pairs)
        filter_colors[filt] = color
        f_dets = [p for p in dets if str(p.get("filter") or "unknown") == filt]
        f_lims = [p for p in plotted_lims if str(p.get("filter") or "unknown") == filt]

        if f_dets:
            xs = [
                (float(p["mjd"]) - t0) if t0 is not None else float(p["mjd"])
                for p in f_dets
            ]
            mags = [float(p["mag"]) for p in f_dets]
            # Suppress sentinel / non-detection uncertainties (e.g., magerr=99.0
            # or >2.0 mag, i.e. <0.5 sigma) so giant vertical bars do not slash
            # across the entire figure.
            raw_errs = [_finite(p.get("magerr")) for p in f_dets]
            valid_errs = [
                e if (e is not None and 0.0 < e <= 2.0) else 0.0 for e in raw_errs
            ]
            ax.errorbar(
                xs,
                mags,
                yerr=valid_errs,
                fmt=marker,
                markersize=5.2,
                markeredgecolor="white",
                markeredgewidth=0.45,
                elinewidth=1.0,
                capsize=2.0,
                color=color,
                label=filt,
                zorder=3,
            )
            plotted_x.extend(xs)
            for m, e in zip(mags, valid_errs):
                capped_e = min(e, 0.5)
                y_lower_bounds.append(m - capped_e)
                y_upper_bounds.append(m + capped_e)

        if f_lims:
            xs = [
                (float(p["mjd"]) - t0) if t0 is not None else float(p["mjd"])
                for p in f_lims
            ]
            lmags = [float(p["limiting_mag"]) for p in f_lims]
            ax.scatter(
                xs,
                lmags,
                marker="v",
                s=26,
                alpha=0.5,
                color=color,
                edgecolors="none",
                label=f"{filt} (limit)" if not f_dets else None,
                zorder=2,
            )
            plotted_x.extend(xs)
            y_lower_bounds.extend(lmags)
            y_upper_bounds.extend(lmags)

    # Overlay Fiesta_OSG / Redback fitted model light curves on matching bands.
    overlay_styles = ("--", "-.")
    det_counts: dict[str, int] = {}
    for p in dets:
        f_key = str(p.get("filter") or "unknown")
        det_counts[f_key] = det_counts.get(f_key, 0) + 1
    for ov_idx, overlay in enumerate((model_overlays or [])[:2]):
        curves = overlay.get("curves")
        if not isinstance(curves, dict):
            continue
        ov_label = str(overlay.get("label") or f"Model {ov_idx + 1}")
        lstyle = overlay_styles[ov_idx % len(overlay_styles)]
        labeled_overlay = False
        # Overlay on up to 3 best-sampled observed filters so plot remains readable.
        matched_bands = sorted(
            [b for b in filters if b in curves and det_counts.get(b, 0) > 0],
            key=lambda b: -det_counts.get(b, 0),
        )[:3]
        for filt in matched_bands:
            rows = curves.get(filt) or []
            pts_ov = [
                (
                    (float(r[0]) - t0) if t0 is not None else float(r[0]),
                    float(r[1]),
                    float(r[2]) if len(r) >= 4 else float(r[1]),
                    float(r[3]) if len(r) >= 4 else float(r[1]),
                )
                for r in rows
                if isinstance(r, (list, tuple))
                and len(r) >= 2
                and _finite(r[0]) is not None
                and _finite(r[1]) is not None
            ]
            if len(pts_ov) < 2:
                continue
            pts_ov.sort(key=lambda p: p[0])
            ox = [p[0] for p in pts_ov]
            oy = [p[1] for p in pts_ov]
            olo = [p[2] for p in pts_ov]
            ohi = [p[3] for p in pts_ov]
            col = filter_colors.get(filt, "#333333")
            ax.plot(
                ox,
                oy,
                linestyle=lstyle,
                linewidth=1.35,
                alpha=0.82,
                color=col,
                label=f"{ov_label} fit" if not labeled_overlay else None,
                zorder=2,
            )
            labeled_overlay = True
            if any(abs(hi - lo) > 0.02 for lo, hi in zip(olo, ohi)):
                ax.fill_between(ox, olo, ohi, color=col, alpha=0.10, zorder=1)

    if y_lower_bounds and y_upper_bounds:
        y_bright = min(y_lower_bounds) - 0.55
        y_faint = max(y_upper_bounds) + 0.65
        ax.set_ylim(y_faint, y_bright)
    else:
        ax.invert_yaxis()

    if plotted_x:
        x_min, x_max = min(plotted_x), max(plotted_x)
        x_pad = max((x_max - x_min) * 0.05, 1.0)
        ax.set_xlim(x_min - x_pad, x_max + x_pad)

    # Mark broken power-law jet break time t_b if detected.
    if (
        jet_break
        and _finite(jet_break.get("t_break_mjd")) is not None
        and t0 is not None
    ):
        tb_x = float(jet_break["t_break_mjd"]) - t0
        ax.axvline(
            tb_x,
            color="#444444",
            linestyle="--",
            linewidth=1.1,
            alpha=0.75,
            zorder=2,
        )
        ax.text(
            tb_x,
            0.97,
            rf" $t_b={jet_break['median_t_break_days']:.1f}$ d ($\alpha: {jet_break['median_alpha1']:.2f}\to{jet_break['median_alpha2']:.2f}$)",
            transform=ax.get_xaxis_transform(),
            ha="left",
            va="top",
            fontsize=7.8,
            color="#333333",
            bbox={"facecolor": "white", "alpha": 0.78, "edgecolor": "none", "pad": 1.2},
            zorder=5,
        )
        if ax_col is not None:
            ax_col.axvline(
                tb_x,
                color="#444444",
                linestyle="--",
                linewidth=0.9,
                alpha=0.6,
                zorder=2,
            )

    bottom_ax = ax_col if ax_col is not None else ax
    if t0 is not None:
        ref_lbl = "trigger" if t0_is_trigger else "first detection"
        bottom_ax.set_xlabel(f"Days since {ref_lbl} (MJD {t0:.2f})", fontsize=10)
        sec_ax = ax.secondary_xaxis(
            "top", functions=(lambda x: x + t0, lambda x: x - t0)
        )
        sec_ax.set_xlabel("MJD", fontsize=9, labelpad=4)
        sec_ax.tick_params(labelsize=8.5)
        ax.set_title(
            f"{obj_id} Multi-Band Light Curve"
            + (" and Color Evolution" if has_color_panel else ""),
            fontsize=11.5,
            pad=18,
        )
    else:
        bottom_ax.set_xlabel("MJD", fontsize=10)
        ax.set_title(f"{obj_id} Multi-Band Light Curve", fontsize=11.5, pad=10)

    ax.set_ylabel("Apparent Magnitude (AB)", fontsize=10)
    ax.tick_params(labelsize=9)
    ax.grid(True, which="major", linestyle=":", alpha=0.45)
    ax.minorticks_on()
    ax.grid(True, which="minor", linestyle=":", alpha=0.18)

    if n_omitted_lims > 0:
        ax.text(
            0.99,
            0.02,
            f"{n_omitted_lims} distant archival upper {'limit' if n_omitted_lims == 1 else 'limits'} outside window omitted",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=7.5,
            color="#555555",
            bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1.5},
        )

    ax.legend(
        frameon=False,
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        borderaxespad=0.0,
        fontsize=8.5,
        title="Filter",
        title_fontsize=9,
    )

    if ax_col is not None:
        ax_col.axhline(0.0, color="#aaaaaa", linestyle="--", linewidth=0.8, zorder=1)
        for label, color, marker, xs, ys, yerrs in color_series:
            ax_col.errorbar(
                xs,
                ys,
                yerr=yerrs,
                fmt=marker,
                markersize=4.5,
                markeredgecolor="white",
                markeredgewidth=0.4,
                elinewidth=0.9,
                capsize=1.8,
                color=color,
                label=label,
                zorder=3,
            )
        ax_col.set_ylabel("Color (mag)", fontsize=9.5)
        ax_col.tick_params(labelsize=8.5)
        ax_col.grid(True, which="major", linestyle=":", alpha=0.45)
        ax_col.minorticks_on()
        ax_col.grid(True, which="minor", linestyle=":", alpha=0.18)
        ax_col.legend(
            frameon=False,
            loc="upper left",
            bbox_to_anchor=(1.02, 1.0),
            borderaxespad=0.0,
            fontsize=8.5,
            title="Color",
            title_fontsize=9,
        )

    if not has_color_panel:
        fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


_REST_FRAME_LINES: tuple[tuple[str, float], ...] = (
    (r"Ly$\alpha$", 1215.67),
    ("C IV", 1549.0),
    ("C III]", 1908.7),
    ("Mg II", 2798.0),
    ("[O II]", 3727.0),
    (r"H$\beta$", 4861.3),
    ("[O III]", 5006.8),
    (r"H$\alpha$", 6562.8),
)


def render_spectra_png(
    obj_id: str,
    spectroscopy: list[dict[str, Any]],
    *,
    redshift: float | None = None,
    first_mjd: float | None = None,
) -> bytes | None:
    """Render stacked normalized public optical spectra as PNG bytes."""
    valid_specs = []
    for sp in spectroscopy or []:
        waves = sp.get("wavelengths") or []
        fluxes = sp.get("fluxes") or []
        if len(waves) < 10 or len(waves) != len(fluxes):
            continue
        pairs = [
            (float(w), float(f))
            for w, f in zip(waves, fluxes)
            if _finite(w) is not None and _finite(f) is not None
        ]
        if len(pairs) < 10:
            continue
        pairs.sort(key=lambda x: x[0])
        valid_specs.append((sp, pairs))

    if not valid_specs:
        return None

    valid_specs.sort(key=lambda item: str(item[0].get("observed_at") or ""))
    # Separate genuine optical spectra from FUV/NUV spectra and pick up to 4
    # phase-spaced optical epochs preferring wide-band higher-resolution spectrographs.
    valid_specs, _ = select_optical_and_uv_spectra(valid_specs, max_optical=4)

    import matplotlib
    import numpy as np

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n_specs = len(valid_specs)
    fig, ax = plt.subplots(figsize=(8.2, max(3.6, 1.55 * n_specs + 1.4)), dpi=200)
    palette = ["#1f4e79", "#b03a2e", "#1e8449", "#6c3483"]

    all_w_min: list[float] = []
    all_w_max: list[float] = []
    offset_step = 1.65

    for idx, (sp, pairs) in enumerate(valid_specs):
        w = np.array([p[0] for p in pairs], dtype=float)
        f = np.array([p[1] for p in pairs], dtype=float)
        pos = f[f > 0]
        scale = float(np.median(pos)) if len(pos) > 5 else float(np.median(np.abs(f)))
        if not math.isfinite(scale) or scale <= 0:
            scale = 1.0
        norm = f / scale
        # Clip extreme cosmic-ray/edge spikes at 2nd-98th percentiles so continuum stays readable.
        lo, hi = np.percentile(norm, [2, 98])
        if hi > lo:
            norm = np.clip(norm, lo - 0.15 * (hi - lo), hi + 0.15 * (hi - lo))
            span = max(hi - lo, 0.5)
            norm = (norm - np.median(norm)) / span

        y_offset = (n_specs - 1 - idx) * offset_step
        color = palette[idx % len(palette)]
        ax.axhline(y_offset, color="#cccccc", linestyle=":", linewidth=0.7, zorder=1)
        if len(w) > 600:
            # Show faint raw trace beneath a light rolling-median trace to suppress
            # single-pixel chip-gap/sky spikes while keeping narrow absorption lines.
            win = 7
            pad = win // 2
            padded = np.pad(norm, pad, mode="edge")
            windows = np.lib.stride_tricks.sliding_window_view(padded, win)
            smooth = np.median(windows, axis=1)
            ax.plot(
                w, norm + y_offset, color=color, linewidth=0.45, alpha=0.22, zorder=2
            )
            ax.plot(
                w, smooth + y_offset, color=color, linewidth=1.05, alpha=0.95, zorder=3
            )
        else:
            ax.plot(
                w, norm + y_offset, color=color, linewidth=0.95, alpha=0.92, zorder=3
            )

        all_w_min.append(float(w.min()))
        all_w_max.append(float(w.max()))

        obs_str = str(sp.get("observed_at") or "")[:10]
        inst = spec_instrument_name(sp)
        if inst == "unknown":
            inst = spec_telescope_name(sp)
        if inst == "unknown":
            inst = "Spectrum"
        phase_str = ""
        if first_mjd is not None and sp.get("observed_at"):
            try:
                sp_mjd = Time(str(sp["observed_at"])).mjd
                phase_str = f" ({sp_mjd - first_mjd:+.1f} d)"
            except Exception:
                phase_str = ""
        label = f"{inst}  {obs_str}{phase_str}".strip()
        ax.text(
            0.985,
            y_offset + 0.42,
            label,
            transform=ax.get_yaxis_transform(),
            ha="right",
            va="bottom",
            fontsize=8.5,
            color=color,
            fontweight="bold",
            bbox={"facecolor": "white", "alpha": 0.78, "edgecolor": "none", "pad": 1.2},
            zorder=4,
        )

    w_lo = min(all_w_min)
    w_hi = max(all_w_max)
    w_pad = (w_hi - w_lo) * 0.03
    ax.set_xlim(w_lo - w_pad, w_hi + w_pad)
    ax.set_ylim(-0.95, (n_specs - 1) * offset_step + 1.15)

    if redshift is not None and redshift > 0:
        z_fac = 1.0 + redshift
        sec_ax = ax.secondary_xaxis(
            "top", functions=(lambda x: x / z_fac, lambda x: x * z_fac)
        )
        sec_ax.set_xlabel(
            rf"Rest-Frame Wavelength ($\mathrm{{\AA}}$, $z={redshift:.4f}$)",
            fontsize=9,
            labelpad=4,
        )
        sec_ax.tick_params(labelsize=8.5)
        ax.set_title(f"{obj_id} Optical Spectroscopy", fontsize=11.5, pad=18)

        for line_name, rest_w in _REST_FRAME_LINES:
            obs_w = rest_w * z_fac
            if (w_lo + 120.0) < obs_w < (w_hi - 120.0):
                ax.axvline(
                    obs_w,
                    color="#888888",
                    linestyle="--",
                    linewidth=0.7,
                    alpha=0.55,
                    zorder=2,
                )
                ax.text(
                    obs_w,
                    (n_specs - 1) * offset_step + 1.05,
                    line_name,
                    ha="center",
                    va="top",
                    fontsize=7.5,
                    color="#555555",
                    bbox={
                        "facecolor": "white",
                        "alpha": 0.7,
                        "edgecolor": "none",
                        "pad": 0.8,
                    },
                    zorder=4,
                )
    else:
        ax.set_title(f"{obj_id} Optical Spectroscopy", fontsize=11.5, pad=10)

    ax.set_xlabel(r"Observed Wavelength ($\mathrm{\AA}$)", fontsize=10)
    ax.set_ylabel("Normalized Flux + Offset", fontsize=10)
    ax.set_yticks([])
    ax.tick_params(labelsize=9)
    ax.grid(True, axis="x", linestyle=":", alpha=0.35)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


_CUTOUT_PRIORITY: tuple[tuple[tuple[str, ...], str], ...] = (
    (("new",), "Science"),
    (("ref",), "Reference"),
    (("sub",), "Difference"),
    (("ls", "dr8", "ps1", "sdss"), "Host / Archival"),
)


def render_cutout_png(
    obj_id: str,
    thumbnails: list[dict[str, Any]],
) -> bytes | None:
    """Render a multi-panel discovery triplet + archival host cutout strip as PNG bytes."""
    import os

    if not thumbnails:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.image as mpimg
    import matplotlib.pyplot as plt

    def _load_thumb(thumb: dict[str, Any]):
        raw = thumb.get("bytes")
        if isinstance(raw, (bytes, bytearray)) and raw:
            try:
                return mpimg.imread(io.BytesIO(raw))
            except Exception:
                return None
        file_uri = thumb.get("file_uri")
        if isinstance(file_uri, str) and file_uri and os.path.isfile(file_uri):
            try:
                return mpimg.imread(file_uri)
            except Exception:
                return None
        return None

    panels: list[tuple[str, Any]] = []
    by_type: dict[str, list[dict[str, Any]]] = {}
    for th in thumbnails:
        t = str(th.get("type") or "").lower().strip()
        if t:
            by_type.setdefault(t, []).append(th)

    for type_options, default_label in _CUTOUT_PRIORITY:
        chosen_img = None
        chosen_label = default_label
        for opt in type_options:
            for candidate in by_type.get(opt, []):
                img = _load_thumb(candidate)
                if img is not None:
                    chosen_img = img
                    survey = (candidate.get("survey") or "").strip()
                    if opt in ("ls", "dr8", "ps1", "sdss"):
                        chosen_label = f"{opt.upper()} Archival"
                    elif survey:
                        chosen_label = f"{survey} {default_label}"
                    break
            if chosen_img is not None:
                break
        if chosen_img is not None:
            panels.append((chosen_label, chosen_img))

    if not panels:
        return None

    n = len(panels)
    fig, axes = plt.subplots(1, n, figsize=(2.6 * n, 2.9), dpi=200)
    if n == 1:
        axes = [axes]

    for ax, (label, img) in zip(axes, panels):
        cmap = "gray" if getattr(img, "ndim", 3) == 2 else None
        ax.imshow(img, cmap=cmap, origin="upper")
        h, w = img.shape[0], img.shape[1]
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        gap = max(min(w, h) * 0.08, 3.0)
        arm = max(min(w, h) * 0.22, 8.0)
        cross_kw = {"color": "#00e5ff", "linewidth": 1.1, "alpha": 0.9}
        ax.plot([cx - arm, cx - gap], [cy, cy], **cross_kw)
        ax.plot([cx + gap, cx + arm], [cy, cy], **cross_kw)
        ax.plot([cx, cx], [cy - arm, cy - gap], **cross_kw)
        ax.plot([cx, cx], [cy + gap, cy + arm], **cross_kw)
        ax.set_title(label, fontsize=9.5, pad=5)
        ax.set_xticks([])
        ax.set_yticks([])

    fig.suptitle(
        f"{obj_id} Discovery and Host Field Cutouts (N up, E left)",
        fontsize=10.5,
        y=0.99,
    )
    fig.tight_layout(rect=(0.0, 0.0, 1.0, 0.93))

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# Canonical optical transient population loci: (label, log10_t_center, M_center,
# width_log10_t, height_M, color) for the Luminosity-Timescale phase space diagram.
_PHASE_SPACE_LOCI: tuple[tuple[str, float, float, float, float, str], ...] = (
    ("Novae", 1.15, -8.2, 0.95, 3.2, "#8c564b"),
    ("Kilonovae", 0.50, -15.5, 0.65, 2.2, "#9467bd"),
    ("CCSN\n(II / Ib/c)", 1.68, -17.3, 0.65, 2.6, "#2ca02c"),
    ("SN Ia", 1.38, -19.2, 0.32, 1.1, "#1f77b4"),
    ("FBOTs", 0.72, -20.2, 0.55, 2.0, "#17becf"),
    ("TDEs", 1.72, -20.3, 0.55, 2.1, "#ff7f0e"),
    ("SLSNe", 1.92, -21.7, 0.52, 1.9, "#e377c2"),
    ("Jetted TDEs /\nRelativistic", 1.40, -24.5, 0.75, 2.6, "#d62728"),
)


def render_phase_space_png(
    obj_id: str,
    facts: dict[str, Any],
) -> bytes | None:
    """Render an optical transient Luminosity-Timescale phase-space diagram."""
    peak_abs_mag = _finite(facts.get("peak_abs_mag"))
    if peak_abs_mag is None:
        return None
    diag = facts.get("diagnostics") or {}
    char_dur = diag.get("characteristic_duration") or {}
    t_half_rest = _finite(char_dur.get("t_half_rest_days"))
    t_half_obs = _finite(char_dur.get("t_half_obs_days"))
    rest_span = _finite(diag.get("rest_baseline_days"))
    obs_span = _finite(diag.get("obs_baseline_days"))
    using_t_half = False
    if t_half_rest is not None and t_half_rest > 0.2:
        timescale = t_half_rest
        using_t_half = True
        x_kind = "Rest-Frame Half-Max Duration $t_{1/2}$"
    elif t_half_obs is not None and t_half_obs > 0.2:
        timescale = t_half_obs
        using_t_half = True
        x_kind = "Observed Half-Max Duration $t_{1/2}$"
    else:
        timescale = (
            rest_span if (rest_span is not None and rest_span > 0.2) else obs_span
        )
        x_kind = (
            "Characteristic Duration / Rest-Frame Baseline"
            if rest_span is not None
            else "Characteristic Duration / Observed Baseline"
        )
    if timescale is None or timescale <= 0.2:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Ellipse

    fig, ax = plt.subplots(figsize=(7.6, 5.0), dpi=200)

    for label, log_t, m_mid, w_log, h_m, color in _PHASE_SPACE_LOCI:
        ell = Ellipse(
            (log_t, m_mid),
            width=w_log,
            height=h_m,
            facecolor=color,
            edgecolor=color,
            alpha=0.17,
            linewidth=1.2,
            zorder=2,
        )
        ax.add_patch(ell)
        ell_edge = Ellipse(
            (log_t, m_mid),
            width=w_log,
            height=h_m,
            facecolor="none",
            edgecolor=color,
            alpha=0.6,
            linewidth=1.0,
            linestyle="--",
            zorder=2,
        )
        ax.add_patch(ell_edge)
        ax.text(
            log_t,
            m_mid,
            label,
            ha="center",
            va="center",
            fontsize=8.2,
            fontweight="bold",
            color=color,
            alpha=0.92,
            zorder=3,
        )

    src_log_t = math.log10(max(min(timescale, 500.0), 0.3))
    ax.scatter(
        [src_log_t],
        [peak_abs_mag],
        marker="*",
        s=320,
        facecolor="#ffca28",
        edgecolor="#b71c1c",
        linewidth=1.4,
        zorder=6,
        label=obj_id,
    )
    tns_part = f" ({facts['tns_name']})" if facts.get("tns_name") else ""
    # Pick an annotation corner offset that stays inside axes bounds and maximizes
    # clearance from all canonical transient-class ellipses.
    y_bright = min(-26.8, peak_abs_mag - 1.4)
    y_faint = max(-6.5, peak_abs_mag + 2.0)
    cand_offsets: list[tuple[int, int, str, float, float]] = [
        (-16, 22, "right", src_log_t - 0.55, peak_abs_mag - 1.5),
        (16, 22, "left", src_log_t + 0.55, peak_abs_mag - 1.5),
        (-16, -26, "right", src_log_t - 0.55, peak_abs_mag + 1.8),
        (16, -26, "left", src_log_t + 0.55, peak_abs_mag + 1.8),
    ]
    best_off = cand_offsets[0]
    best_clear = -1.0
    for dx_pt, dy_pt, ha_val, cx, cy in cand_offsets:
        if not (0.05 <= cx <= 2.85 and y_bright + 0.8 <= cy <= y_faint - 0.8):
            continue
        min_d = min(
            math.hypot((cx - lx) / max(wl, 0.3), (cy - lm) / max(hm, 1.5))
            for _, lx, lm, wl, hm, _ in _PHASE_SPACE_LOCI
        )
        if min_d > best_clear:
            best_clear = min_d
            best_off = (dx_pt, dy_pt, ha_val, cx, cy)
    x_off, y_off, ha_align = best_off[0], best_off[1], best_off[2]
    t_sym = "t_{1/2}" if using_t_half else "t"
    ax.annotate(
        f"{obj_id}{tns_part}\n$M={peak_abs_mag:.1f}$, ${t_sym}={timescale:.1f}$ d",
        xy=(src_log_t, peak_abs_mag),
        xytext=(x_off, y_off),
        textcoords="offset points",
        ha=ha_align,
        fontsize=8.3,
        fontweight="bold",
        color="#222222",
        bbox={
            "boxstyle": "round,pad=0.3",
            "facecolor": "white",
            "edgecolor": "#b71c1c",
            "alpha": 0.94,
        },
        arrowprops={"arrowstyle": "->", "color": "#b71c1c", "lw": 1.1},
        zorder=7,
    )

    # Configure log-day x-axis ticks with human-readable day values.
    tick_days = [1, 3, 10, 30, 100, 300]
    ax.set_xticks([math.log10(d) for d in tick_days])
    ax.set_xticklabels([str(d) for d in tick_days])
    ax.set_xlim(-0.2, 3.05)

    ax.set_ylim(y_faint, y_bright)

    ax.set_xlabel(f"{x_kind} (days)", fontsize=10)
    ax.set_ylabel("Peak Absolute Magnitude (AB)", fontsize=10)
    ax.set_title(
        f"{obj_id} in Optical Transient Luminosity–Timescale Phase Space", fontsize=11
    )
    ax.grid(True, linestyle=":", alpha=0.45)
    ax.tick_params(labelsize=9)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


# Reference GRB-SNe and benchmark bursts for the Amati (E_{p,i} vs E_{gamma,iso}) diagram
# (Minaev & Pozanenko 2020; Cano et al. 2017; Hinds et al. 2026 Table 1).
_AMATI_BENCHMARKS: tuple[tuple[str, float, float, str], ...] = (
    ("GRB 980425", 1.0e48, 55.0, "sublum"),
    ("GRB 031203", 1.0e50, 158.0, "sublum"),
    ("XRF 060218", 5.3e49, 4.9, "sublum"),
    ("GRB 100316D", 5.9e49, 26.0, "sublum"),
    ("GRB 171205A", 2.2e49, 125.0, "sublum"),
    ("GRB 190829A", 1.8e50, 130.0, "sublum"),
    ("GRB 030329", 1.5e52, 100.0, "classical"),
    ("GRB 130427A", 8.1e53, 1028.0, "classical"),
    ("GRB 221009A", 1.0e55, 1060.0, "classical"),
)


def render_amati_plane_png(
    obj_id: str,
    facts: dict[str, Any],
) -> bytes | None:
    """Render an Amati-plane (rest-frame E_{p,i} vs E_{gamma,iso}) diagnostic diagram for GRB counterparts."""
    grb = facts.get("grb_prompt") or {}
    e_iso = _finite(grb.get("e_iso_erg"))
    e_peak = _finite(grb.get("e_peak_rest_kev"))
    if e_iso is None or e_iso <= 0 or e_peak is None or e_peak <= 0:
        return None

    import matplotlib
    import numpy as np

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.6, 5.1), dpi=200)

    e_grid = np.logspace(47.5, 55.5, 200)
    # Classical LGRB Amati relation (Minaev & Pozanenko 2020) and +/- 2-sigma scatter (~0.45 dex).
    ep_lgrb = 95.0 * ((e_grid / 1e52) ** 0.52)
    ax.fill_between(
        e_grid,
        ep_lgrb * (10.0**-0.45),
        ep_lgrb * (10.0**0.45),
        color="#1f77b4",
        alpha=0.14,
        label=r"Classical LGRB Amati track ($\pm 2\sigma$)",
        zorder=1,
    )
    ax.plot(e_grid, ep_lgrb, color="#1f77b4", linestyle="--", linewidth=1.2, zorder=2)

    # Short GRB band (offset ~1 dex above LGRB track at lower E_iso).
    e_sgrb = np.logspace(48.5, 53.0, 80)
    ep_sgrb = 950.0 * ((e_sgrb / 1e51) ** 0.42)
    ax.fill_between(
        e_sgrb,
        ep_sgrb * (10.0**-0.35),
        ep_sgrb * (10.0**0.35),
        color="#9467bd",
        alpha=0.12,
        label="Short GRB locus",
        zorder=1,
    )

    sub_pts = [b for b in _AMATI_BENCHMARKS if b[3] == "sublum"]
    cls_pts = [b for b in _AMATI_BENCHMARKS if b[3] == "classical"]
    ax.scatter(
        [b[1] for b in sub_pts],
        [b[2] for b in sub_pts],
        marker="o",
        s=42,
        color="#d95f02",
        alpha=0.85,
        label="Sub-luminous GRB-SNe",
        zorder=3,
    )
    ax.scatter(
        [b[1] for b in cls_pts],
        [b[2] for b in cls_pts],
        marker="s",
        s=38,
        color="#1b9e77",
        alpha=0.85,
        label="Classical LGRBs",
        zorder=3,
    )
    label_offsets = {
        "GRB 171205A": (-52, 6),
        "GRB 031203": (-44, 9),
        "GRB 190829A": (-42, -13),
        "GRB 030329": (6, -10),
    }
    for name, b_e, b_ep, _ in _AMATI_BENCHMARKS:
        dx, dy = label_offsets.get(name, (5, 4))
        ax.annotate(
            name,
            xy=(b_e, b_ep),
            xytext=(dx, dy),
            textcoords="offset points",
            fontsize=7.3,
            color="#444444",
            zorder=4,
        )

    # Target event
    label_id = grb.get("grb_name") or facts.get("tns_name") or obj_id
    exp = int(math.floor(math.log10(e_iso)))
    mant = e_iso / (10.0**exp)
    ax.scatter(
        [e_iso],
        [e_peak],
        marker="*",
        s=340,
        facecolor="#ffca28",
        edgecolor="#b71c1c",
        linewidth=1.4,
        zorder=6,
        label=label_id,
    )
    ax.annotate(
        f"{label_id}\n$E_{{\\gamma,\\mathrm{{iso}}}} = {mant:.1f} \\times 10^{{{exp}}}$ erg\n$E_{{p,i}} = {e_peak:.0f}$ keV",
        xy=(e_iso, e_peak),
        xytext=(24, 24 if e_peak < 500 else -34),
        textcoords="offset points",
        fontsize=8.2,
        fontweight="bold",
        color="#222222",
        bbox={
            "boxstyle": "round,pad=0.32",
            "facecolor": "white",
            "edgecolor": "#b71c1c",
            "alpha": 0.94,
        },
        arrowprops={"arrowstyle": "->", "color": "#b71c1c", "lw": 1.1},
        zorder=7,
    )

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(min(3e47, e_iso * 0.2), max(4e55, e_iso * 5.0))
    ax.set_ylim(min(2.0, e_peak * 0.3), max(5e3, e_peak * 3.0))
    ax.set_xlabel(
        r"Isotropic-Equivalent Prompt Energy $E_{\gamma,\mathrm{iso}}$ (erg)",
        fontsize=10,
    )
    ax.set_ylabel(r"Rest-Frame Peak Energy $E_{p,i}$ (keV)", fontsize=10)
    ax.set_title(f"{label_id} ({obj_id}) in the Prompt GRB Amati Plane", fontsize=11)
    ax.grid(True, which="major", linestyle=":", alpha=0.45)
    ax.legend(
        frameon=True, facecolor="white", framealpha=0.9, fontsize=8.0, loc="lower right"
    )
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def render_multiwavelength_lc_png(
    obj_id: str,
    photometry: list[dict[str, Any]],
    *,
    redshift: float | None = None,
    dl_mpc: float | None = None,
) -> bytes | None:
    """Render a stacked multi-wavelength light curve (X-ray, Optical/UV, Radio/sub-mm)."""
    xray_pts: list[tuple[float, str, float, float | None, bool]] = []
    opt_pts: list[tuple[float, str, float, float | None, bool]] = []
    radio_pts: list[tuple[float, str, float, float | None, bool]] = []

    for p in photometry or []:
        mjd = _finite(p.get("mjd"))
        if mjd is None:
            continue
        filt = str(p.get("filter") or "").strip()
        regime = classify_filter_regime(filt)
        if regime == "optical":
            mag = _finite(p.get("mag"))
            lim = _finite(p.get("limiting_mag"))
            if mag is not None:
                merr = _finite(p.get("magerr"))
                opt_pts.append(
                    (mjd, filt, mag, merr if (merr and 0 < merr <= 2.0) else 0.0, False)
                )
            elif lim is not None:
                opt_pts.append((mjd, filt, lim, None, True))
        else:
            props = resolve_bandpass_properties(filt)
            if props is None:
                continue
            freq_hz = _C_CGS / (props[0] * 1e-8)
            f_nu, f_nu_err, is_limit = _phot_flux_cgs(p)
            if f_nu is None or f_nu <= 0.0:
                continue
            if regime == "xray":
                nu_f = freq_hz * f_nu
                nu_fe = (freq_hz * f_nu_err) if f_nu_err is not None else None
                xray_pts.append((mjd, filt, nu_f, nu_fe, is_limit))
            else:
                mjy = f_nu * 1e26
                mjy_err = (f_nu_err * 1e26) if f_nu_err is not None else None
                radio_pts.append((mjd, filt, mjy, mjy_err, is_limit))

    # Only render when actual non-optical (radio or X-ray) time-series points exist.
    if not xray_pts and not radio_pts:
        return None

    panels: list[str] = []
    if xray_pts:
        panels.append("xray")
    if opt_pts:
        panels.append("optical")
    if radio_pts:
        panels.append("radio")

    all_mjds = [pt[0] for pt in (xray_pts + opt_pts + radio_pts) if not pt[4]] or [
        pt[0] for pt in (xray_pts + opt_pts + radio_pts)
    ]
    t0 = min(all_mjds)
    t_max = max(all_mjds)
    span = max(t_max - t0, 10.0)
    x_lo = -max(5.0, 0.08 * span)
    x_hi = (t_max - t0) + max(5.0, 0.08 * span)

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n_panels = len(panels)
    fig, axes = plt.subplots(
        n_panels,
        1,
        sharex=True,
        figsize=(8.6, 2.35 * n_panels + 0.9),
        dpi=200,
        gridspec_kw={"hspace": 0.08},
    )
    if n_panels == 1:
        axes = [axes]

    dl_cm = (dl_mpc * _MPC_TO_CM) if (dl_mpc is not None and dl_mpc > 0.0) else None
    lum_fac = (4.0 * math.pi * dl_cm * dl_cm) if dl_cm is not None else None
    fallback_palette = list(plt.get_cmap("tab20").colors)

    for ax, kind in zip(axes, panels):
        if kind == "xray":
            x_filters = sorted({pt[1] for pt in xray_pts})
            for idx, filt in enumerate(x_filters):
                color = fallback_palette[(idx * 2) % len(fallback_palette)]
                dets = [pt for pt in xray_pts if pt[1] == filt and not pt[4]]
                lims = [pt for pt in xray_pts if pt[1] == filt and pt[4]]
                if dets:
                    xs = [pt[0] - t0 for pt in dets]
                    ys = [pt[2] for pt in dets]
                    yerrs = [pt[3] if pt[3] is not None else 0.0 for pt in dets]
                    ax.errorbar(
                        xs,
                        ys,
                        yerr=yerrs,
                        fmt="D",
                        markersize=5.0,
                        color=color,
                        elinewidth=1.0,
                        capsize=2.0,
                        label=filt,
                        zorder=3,
                    )
                if lims:
                    ax.scatter(
                        [pt[0] - t0 for pt in lims],
                        [pt[2] for pt in lims],
                        marker="v",
                        s=26,
                        alpha=0.55,
                        color=color,
                        label=f"{filt} (lim)" if not dets else None,
                    )
            ax.set_yscale("log")
            ax.set_ylabel(
                r"X-ray $\nu F_\nu$" + "\n" + r"($\mathrm{erg\,s^{-1}\,cm^{-2}}$)",
                fontsize=9,
            )
            if lum_fac is not None:
                sec_y = ax.secondary_yaxis(
                    "right",
                    functions=(lambda y: y * lum_fac, lambda y: y / lum_fac),
                )
                sec_y.set_ylabel(r"$\nu L_\nu$ ($\mathrm{erg\,s^{-1}}$)", fontsize=8.5)
                sec_y.tick_params(labelsize=8)
            ax.legend(
                frameon=False,
                loc="upper left",
                bbox_to_anchor=(1.13 if lum_fac else 1.02, 1.0),
                fontsize=8,
            )

        elif kind == "optical":
            opt_filters = sorted({pt[1] for pt in opt_pts})
            used_pairs: set[tuple[Any, str]] = set()
            for idx, filt in enumerate(opt_filters):
                color, marker = _filter_style(filt, idx, fallback_palette, used_pairs)
                dets = [
                    pt
                    for pt in opt_pts
                    if pt[1] == filt and not pt[4] and (x_lo <= pt[0] - t0 <= x_hi)
                ]
                lims = [
                    pt
                    for pt in opt_pts
                    if pt[1] == filt and pt[4] and (x_lo <= pt[0] - t0 <= x_hi)
                ]
                if dets:
                    ax.errorbar(
                        [pt[0] - t0 for pt in dets],
                        [pt[2] for pt in dets],
                        yerr=[pt[3] or 0.0 for pt in dets],
                        fmt=marker,
                        markersize=4.5,
                        color=color,
                        elinewidth=0.9,
                        label=filt,
                        zorder=3,
                    )
                if lims:
                    ax.scatter(
                        [pt[0] - t0 for pt in lims],
                        [pt[2] for pt in lims],
                        marker="v",
                        s=22,
                        alpha=0.45,
                        color=color,
                    )
            ax.invert_yaxis()
            ax.set_ylabel("Optical / UV\n(AB mag)", fontsize=9)
            ax.legend(
                frameon=False,
                loc="upper left",
                bbox_to_anchor=(1.13 if lum_fac else 1.02, 1.0),
                fontsize=7.8,
                ncol=2 if len(opt_filters) > 6 else 1,
            )

        elif kind == "radio":
            r_filters = sorted(
                {pt[1] for pt in radio_pts},
                key=lambda f: (resolve_bandpass_properties(f) or (1e9, 0))[0],
                reverse=True,
            )
            cmap = plt.get_cmap("viridis")
            for idx, filt in enumerate(r_filters):
                color = (
                    cmap(idx / max(len(r_filters) - 1, 1))
                    if len(r_filters) > 1
                    else "#0072b2"
                )
                dets = [pt for pt in radio_pts if pt[1] == filt and not pt[4]]
                lims = [pt for pt in radio_pts if pt[1] == filt and pt[4]]
                if dets:
                    ax.errorbar(
                        [pt[0] - t0 for pt in dets],
                        [pt[2] for pt in dets],
                        yerr=[pt[3] if pt[3] is not None else 0.0 for pt in dets],
                        fmt="s",
                        markersize=4.8,
                        color=color,
                        elinewidth=1.0,
                        capsize=2.0,
                        label=filt,
                        zorder=3,
                    )
                if lims:
                    ax.scatter(
                        [pt[0] - t0 for pt in lims],
                        [pt[2] for pt in lims],
                        marker="v",
                        s=26,
                        alpha=0.55,
                        color=color,
                        label=f"{filt} (lim)" if not dets else None,
                    )
            ax.set_yscale("log")
            ax.set_ylabel("Radio / Sub-mm\n(mJy)", fontsize=9)
            ax.legend(
                frameon=False,
                loc="upper left",
                bbox_to_anchor=(1.13 if lum_fac else 1.02, 1.0),
                fontsize=8,
            )

        ax.grid(True, which="major", linestyle=":", alpha=0.45)
        ax.tick_params(labelsize=8.5)

    axes[0].set_xlim(x_lo, x_hi)
    sec_ax = axes[0].secondary_xaxis(
        "top", functions=(lambda x: x + t0, lambda x: x - t0)
    )
    sec_ax.set_xlabel("MJD", fontsize=9, labelpad=4)
    sec_ax.tick_params(labelsize=8.5)
    axes[0].set_title(f"{obj_id} Multi-Wavelength Light Curve", fontsize=11.5, pad=18)
    axes[-1].set_xlabel(f"Days since first detection (MJD {t0:.2f})", fontsize=10)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def render_broadband_sed_png(
    obj_id: str,
    photometry: list[dict[str, Any]],
    facts: dict[str, Any],
) -> bytes | None:
    """Render a broadband nu*F_nu (and nu*L_nu) SED across radio, optical/UV, and X-ray."""
    mw = facts.get("multiwavelength") or {}
    if not (mw.get("has_radio") or mw.get("has_xray")):
        return None

    ebv = _finite(facts.get("ebv")) or 0.0
    redshift = _finite(facts.get("redshift"))
    dl_mpc = _finite(facts.get("luminosity_distance_mpc"))
    dl_cm = (dl_mpc * _MPC_TO_CM) if (dl_mpc is not None and dl_mpc > 0.0) else None
    lum_fac = (4.0 * math.pi * dl_cm * dl_cm) if dl_cm is not None else None

    # Collect peak/representative detection per unique filter across all regimes.
    by_filter: dict[str, list[tuple[float, float, float | None, bool, float, str]]] = {}
    for p in photometry or []:
        mjd = _finite(p.get("mjd"))
        if mjd is None:
            continue
        filt = str(p.get("filter") or "").strip()
        props = resolve_bandpass_properties(filt)
        if props is None:
            continue
        wave_a, a_over_ebv = props
        freq_hz = _C_CGS / (wave_a * 1e-8)
        f_nu, f_nu_err, is_limit = _phot_flux_cgs(p)
        if f_nu is None or f_nu <= 0.0:
            continue
        # Apply MW extinction correction to UV/optical/NIR points.
        regime = classify_filter_regime(filt)
        if regime == "optical" and ebv > 0.0 and a_over_ebv > 0.0:
            corr = 10.0 ** (0.4 * a_over_ebv * ebv)
            f_nu *= corr
            if f_nu_err is not None:
                f_nu_err *= corr
        nu_f = freq_hz * f_nu
        nu_fe = (freq_hz * f_nu_err) if f_nu_err is not None else None
        by_filter.setdefault(filt, []).append(
            (mjd, nu_f, nu_fe, is_limit, freq_hz, regime)
        )

    if len(by_filter) < 2:
        return None

    import matplotlib
    import numpy as np

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8.2, 4.7), dpi=200)
    regime_styles = {
        "radio": ("#0072b2", "s", "Radio / Sub-mm (peak)"),
        "optical": ("#2ca02c", "o", "Optical / UV / NIR (MW-corr. peak)"),
        "xray": ("#d62728", "D", "X-ray / High-Energy (peak)"),
    }
    labeled: set[str] = set()
    all_freqs: list[float] = []
    all_nuf: list[float] = []

    for filt, pts in by_filter.items():
        dets = [pt for pt in pts if not pt[3]]
        lims = [pt for pt in pts if pt[3]]
        regime = pts[0][5]
        color, marker, leg_label = regime_styles.get(regime, ("#555555", "o", regime))
        if dets:
            best = max(dets, key=lambda x: x[1])
            lbl = leg_label if regime not in labeled else None
            labeled.add(regime)
            ax.errorbar(
                [best[4]],
                [best[1]],
                yerr=[best[2] if best[2] is not None else 0.0],
                fmt=marker,
                markersize=6.2,
                markeredgecolor="white",
                markeredgewidth=0.5,
                color=color,
                elinewidth=1.0,
                capsize=2.2,
                label=lbl,
                zorder=4,
            )
            all_freqs.append(best[4])
            all_nuf.append(best[1])
        elif lims:
            deepest = min(lims, key=lambda x: x[1])
            ax.scatter(
                [deepest[4]],
                [deepest[1]],
                marker="v",
                s=34,
                alpha=0.55,
                color=color,
                zorder=3,
            )
            all_freqs.append(deepest[4])
            all_nuf.append(deepest[1])

    # Overlay earliest optical/UV Planck blackbody fit when available.
    bb_epochs = (facts.get("diagnostics") or {}).get("blackbody_epochs") or []
    if bb_epochs and redshift is not None and redshift > 0 and dl_cm is not None:
        bb = bb_epochs[0]
        t_bb = float(bb["temperature_k"])
        r_bb = float(bb["radius_cm"])
        nu_grid = np.logspace(13.5, 16.0, 200)
        nu_f_bb = []
        for nu_obs in nu_grid:
            nu_rest = nu_obs * (1.0 + redshift)
            b_val = _planck_b_nu(float(nu_rest), t_bb)
            # nu_obs * F_nu_obs = nu_rest * L_nu_rest / (4 * pi * d_L^2)
            l_nu = 4.0 * math.pi * math.pi * (r_bb**2) * b_val
            nu_f_bb.append((nu_rest * l_nu) / (4.0 * math.pi * dl_cm * dl_cm))
        nu_f_arr = np.array(nu_f_bb)
        mask = nu_f_arr > (min(all_nuf) * 0.05 if all_nuf else 1e-20)
        if np.any(mask):
            ax.plot(
                nu_grid[mask],
                nu_f_arr[mask],
                color="#1b7837",
                linestyle="--",
                linewidth=1.4,
                alpha=0.85,
                label=rf"Optical/UV Blackbody ($T={t_bb:,.0f}\,\mathrm{{K}}$)",
                zorder=3,
            )

    ax.set_xscale("log")
    ax.set_yscale("log")
    if all_freqs:
        ax.set_xlim(min(all_freqs) / 4.0, max(all_freqs) * 4.0)
    if all_nuf:
        ax.set_ylim(min(all_nuf) / 5.0, max(all_nuf) * 5.0)

    ax.set_xlabel(r"Observed Frequency $\nu$ (Hz)", fontsize=10)
    ax.set_ylabel(r"$\nu F_\nu$ ($\mathrm{erg\,s^{-1}\,cm^{-2}}$)", fontsize=10)
    ax.set_title(f"{obj_id} Broadband Multi-Wavelength SED", fontsize=11.5, pad=16)
    ax.grid(True, which="major", linestyle=":", alpha=0.45)
    ax.tick_params(labelsize=9)

    if lum_fac is not None:
        sec_y = ax.secondary_yaxis(
            "right", functions=(lambda y: y * lum_fac, lambda y: y / lum_fac)
        )
        sec_y.set_ylabel(r"$\nu L_\nu$ ($\mathrm{erg\,s^{-1}}$)", fontsize=9.5)
        sec_y.tick_params(labelsize=8.5)

    # Top axis showing approximate photon energy in eV.
    sec_x = ax.secondary_xaxis(
        "top",
        functions=(
            lambda nu: nu * 4.135667696e-15,
            lambda ev: ev / 4.135667696e-15,
        ),
    )
    sec_x.set_xlabel("Photon Energy (eV)", fontsize=9, labelpad=4)
    sec_x.tick_params(labelsize=8.5)

    ax.legend(
        frameon=True, facecolor="white", framealpha=0.88, fontsize=8.3, loc="best"
    )
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _normalize_person_author(
    author: dict[str, Any], *, is_first: bool = False
) -> dict[str, Any]:
    """Convert a SkyPortal author entry into Valency CLI v1 PersonV1."""
    if author.get("organization"):
        return {"kind": "organization", "organization": str(author["organization"])}

    given = (author.get("given_names") or "").strip()
    family = (author.get("family_name") or "").strip()
    full_name = (author.get("name") or "").strip()
    if not given and full_name:
        parts = full_name.split()
        if len(parts) == 1:
            given = parts[0]
        else:
            given = " ".join(parts[:-1])
            family = family or parts[-1]
    if not given:
        given = "SkyPortal"
        family = family or "Author"

    entry: dict[str, Any] = {
        "kind": "person",
        "given_names": given[:200],
    }
    if family:
        entry["family_name"] = family[:200]
    appears_as = (author.get("appears_as") or "").strip()
    if appears_as:
        entry["appears_as"] = appears_as[:200]
    if author.get("email"):
        entry["email"] = str(author["email"]).strip()[:320]
    if author.get("orcid"):
        entry["orcid"] = str(author["orcid"]).strip()[:32]
    if author.get("me") is True or (is_first and author.get("me") is None):
        entry["me"] = True

    affs = author.get("affiliations")
    if isinstance(affs, list) and affs:
        cleaned_affs = []
        for a in affs[:10]:
            if isinstance(a, dict) and a.get("name"):
                aff_obj = {"name": str(a["name"]).strip()[:500]}
                if a.get("country"):
                    aff_obj["country"] = str(a["country"]).strip()[:100]
                cleaned_affs.append(aff_obj)
            elif isinstance(a, str) and a.strip():
                cleaned_affs.append({"name": a.strip()[:500]})
        if cleaned_affs:
            entry["affiliations"] = cleaned_affs
    elif author.get("affiliation") and str(author["affiliation"]).strip():
        entry["affiliations"] = [{"name": str(author["affiliation"]).strip()[:500]}]
    return entry


def _author_display_name(person: dict[str, Any]) -> str:
    if person.get("kind") == "organization":
        return str(person.get("organization") or "Organization")
    if person.get("appears_as"):
        return str(person["appears_as"])
    return " ".join(
        p for p in (person.get("given_names"), person.get("family_name")) if p
    ).strip()


def _filter_allowed_ancillary_items(
    items: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    valid = []
    for item in items or []:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or host not in ALLOWED_ANCILLARY_HOSTS:
            continue
        valid.append(
            {
                "role": item.get("role") or "data",
                "url": url[:2048],
            }
        )
    return valid[:33]


def build_cli_v1_answers(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD,
    secondary_fields: list[str] | None = None,
    topics: list[str] | None = None,
    ai_template_id: str | None = None,
    ai_credit_roles: list[str] | None = None,
    ancillary_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a Valency Hub CLI API v1 AnswersV1 payload (contract/cli_v1.openapi.json)."""
    norm_license = normalize_license(license_name)
    raw_authors = authors or [{"name": "SkyPortal Author", "me": True}]
    cli_authors = [
        _normalize_person_author(a, is_first=(idx == 0))
        for idx, a in enumerate(raw_authors)
    ]

    fields: dict[str, Any] = {
        "primary": (primary_field or VALENCY_DEFAULT_PRIMARY_FIELD).strip()[:128]
    }
    if secondary_fields:
        fields["secondary"] = [s.strip()[:128] for s in secondary_fields if s.strip()][
            :10
        ]
    if topics:
        fields["topics"] = [t.strip()[:128] for t in topics if t.strip()][:10]

    mc = draft.get("machine_contribution") or {}
    if mc.get("used_ai") and ai_template_id:
        model_label = draft.get("assistant_model") or "SkyPortal Assistant"
        roles = [r for r in (ai_credit_roles or DEFAULT_AI_CREDIT_ROLES) if r][:20]
        ai_block: dict[str, Any] = {
            "kind": "contributors",
            "contributors": [
                {
                    "template_id": ai_template_id,
                    "credit_roles": roles or list(DEFAULT_AI_CREDIT_ROLES),
                    "attribution_level": "COLLABORATOR",
                    "display_name": f"SkyPortal Assistant ({model_label})"[:200],
                }
            ],
        }
    else:
        ai_block = {"kind": "none"}

    valid_ancillary = _filter_allowed_ancillary_items(ancillary_items)
    if valid_ancillary:
        ancillary_block: dict[str, Any] = {"answer": "yes", "items": valid_ancillary}
    else:
        ancillary_block = {"answer": "no"}

    answers: dict[str, Any] = {
        "schema_version": 1,
        "license": norm_license,
        "fields": fields,
        "authors": cli_authors,
        "ai": ai_block,
        "ancillary": ancillary_block,
        "attested": True,
        "abstract": (draft.get("abstract") or "").strip()[:10000],
        "keywords": [
            str(k).strip()[:100]
            for k in (draft.get("keywords") or [])
            if str(k).strip()
        ][:30],
    }
    if draft.get("version_notes") and str(draft["version_notes"]).strip():
        answers["version_notes"] = str(draft["version_notes"]).strip()[:2000]
    related: list[dict[str, str]] = []
    if facts.get("public_page_url"):
        related.append(
            {
                "scheme": "url",
                "value": str(facts["public_page_url"])[:2048],
            }
        )
    tns_name = (facts.get("tns_name") or "").strip()
    if tns_name:
        stem = re.sub(r"^(?:AT|SN|FRB)\s*", "", tns_name, flags=re.IGNORECASE).strip()
        if stem and re.match(r"^[0-9]{4}[A-Za-z0-9_-]+$", stem):
            related.append(
                {
                    "scheme": "url",
                    "value": f"https://www.wis-tns.org/object/{stem}",
                }
            )
    if related:
        answers["related"] = related
    return answers


def build_cli_v1_metadata(
    draft: dict[str, Any],
    answers: dict[str, Any],
    *,
    include_authors: bool = True,
) -> dict[str, Any]:
    """Build a Valency Hub CLI API v1 MetadataV1 payload for PATCH /submissions/{id}."""
    meta: dict[str, Any] = {
        "title": (draft.get("title") or "").strip()[:2000],
        "abstract": answers.get("abstract") or (draft.get("abstract") or "").strip(),
        "fields": answers["fields"],
        "keywords": answers.get("keywords") or [],
        "license": answers["license"],
    }
    if include_authors:
        meta["authors"] = answers["authors"]
    if answers.get("version_notes"):
        meta["version_notes"] = answers["version_notes"]
    if answers.get("related"):
        meta["related"] = answers["related"]
    return meta


def build_cli_v1_finalize(answers: dict[str, Any]) -> dict[str, Any]:
    """Build a Valency Hub CLI API v1 FinalizeV1 payload."""
    return {
        "ai": answers["ai"],
        "ancillary": answers["ancillary"],
        "attestation": {"basis": "author"},
    }


def _toml_str(value: str) -> str:
    return json.dumps(str(value))


def render_valency_toml(
    draft: dict[str, Any],
    answers: dict[str, Any],
    *,
    tex_path: str = "main.tex",
) -> str:
    """Render a ready-to-submit valency.toml manifest for `valency submit`."""
    lines = [
        "schema_version = 1",
        f"tex = {_toml_str(tex_path)}",
        f"license = {_toml_str(answers['license'])}",
        "attested = true",
        f"title = {_toml_str(draft['title'])}",
        f"abstract = {_toml_str(draft['abstract'])}",
    ]
    if answers.get("keywords"):
        kw_list = ", ".join(_toml_str(k) for k in answers["keywords"])
        lines.append(f"keywords = [{kw_list}]")
    if answers.get("version_notes"):
        lines.append(f"version_notes = {_toml_str(answers['version_notes'])}")

    for rel in answers.get("related") or []:
        lines.extend(
            [
                "",
                "[[related]]",
                f"scheme = {_toml_str(rel['scheme'])}",
                f"value = {_toml_str(rel['value'])}",
            ]
        )

    fields = answers["fields"]
    lines.extend(["", "[fields]", f"primary = {_toml_str(fields['primary'])}"])
    if fields.get("secondary"):
        sec = ", ".join(_toml_str(s) for s in fields["secondary"])
        lines.append(f"secondary = [{sec}]")
    if fields.get("topics"):
        tops = ", ".join(_toml_str(t) for t in fields["topics"])
        lines.append(f"topics = [{tops}]")

    for author in answers["authors"]:
        lines.extend(["", "[[authors]]"])
        if author.get("kind") == "organization":
            lines.append(f"organization = {_toml_str(author['organization'])}")
            continue
        lines.append(f"given_names = {_toml_str(author['given_names'])}")
        if author.get("family_name"):
            lines.append(f"family_name = {_toml_str(author['family_name'])}")
        if author.get("appears_as"):
            lines.append(f"appears_as = {_toml_str(author['appears_as'])}")
        if author.get("email"):
            lines.append(f"email = {_toml_str(author['email'])}")
        if author.get("orcid"):
            lines.append(f"orcid = {_toml_str(author['orcid'])}")
        if author.get("me"):
            lines.append("me = true")
        if author.get("affiliations"):
            aff_items = []
            for aff in author["affiliations"]:
                parts = [f"name = {_toml_str(aff['name'])}"]
                if aff.get("country"):
                    parts.append(f"country = {_toml_str(aff['country'])}")
                aff_items.append("{ " + ", ".join(parts) + " }")
            lines.append(f"affiliations = [{', '.join(aff_items)}]")

    ai = answers["ai"]
    lines.extend(["", "[ai]"])
    if ai.get("kind") == "contributors" and ai.get("contributors"):
        for contrib in ai["contributors"]:
            roles = ", ".join(_toml_str(r) for r in contrib["credit_roles"])
            lines.extend(
                [
                    "[[ai.contributors]]",
                    f"template_id = {_toml_str(contrib['template_id'])}",
                    f"credit_roles = [{roles}]",
                    f"attribution_level = {_toml_str(contrib.get('attribution_level', 'COLLABORATOR'))}",
                ]
            )
            if contrib.get("display_name"):
                lines.append(f"display_name = {_toml_str(contrib['display_name'])}")
    else:
        mc = draft.get("machine_contribution") or {}
        if mc.get("used_ai"):
            lines.append(
                "# AI was used to draft this manuscript; run `valency init --questions` to fill template_id."
            )
        lines.append("none = true")

    anc = answers["ancillary"]
    lines.extend(["", "[ancillary]", f"answer = {_toml_str(anc['answer'])}"])
    for item in anc.get("items") or []:
        lines.extend(
            [
                "[[ancillary.items]]",
                f"role = {_toml_str(item['role'])}",
                f"url = {_toml_str(item['url'])}",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def _latest_data_date(facts: dict[str, Any]) -> str:
    stamps = [
        facts[key]["utc"][:10]
        for key in ("last_detection", "last_nondetection")
        if facts.get(key) and facts[key].get("utc")
    ]
    stamps += [
        str(item[field])[:10]
        for key, field in (
            ("spectroscopy", "observed_at"),
            ("analyses", "created_at"),
            ("agent_comments", "created_at"),
        )
        for item in facts.get(key) or []
        if item.get(field)
    ]
    return max(stamps, default="")


def render_valency_latex(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    acknowledgments: str | None = None,
    date_utc: str | None = None,
    has_lightcurve_plot: bool = False,
    has_spectra_plot: bool = False,
    has_cutout_plot: bool = False,
    has_phase_space_plot: bool = False,
    has_amati_plot: bool = False,
    has_multiwavelength_lc: bool = False,
    has_broadband_sed: bool = False,
    has_blackbody_evolution_plot: bool = False,
    has_precursor_plot: bool = False,
    has_host_decomposition_plot: bool = False,
    has_uv_spectrum_plot: bool = False,
    has_late_emission_profiles_plot: bool = False,
    analysis_figures: list[dict[str, str]] | None = None,
) -> str:
    """Render a publication-style single-file LaTeX manuscript for Valency Hub."""
    norm_authors = [
        _normalize_person_author(a, is_first=(i == 0))
        for i, a in enumerate(authors or [{"name": "SkyPortal Collaboration"}])
    ]
    author_tex = r" \and ".join(
        escape_latex(_author_display_name(a))
        + (
            rf" \\ \small {escape_latex(', '.join(aff['name'] for aff in a['affiliations']))}"
            if a.get("affiliations")
            else ""
        )
        for a in norm_authors
    )
    resolved_date_utc = (
        date_utc.strip()
        if isinstance(date_utc, str) and date_utc.strip()
        else datetime.now(UTC).strftime("%Y-%m-%d")
    )
    keywords_tex = ", ".join(escape_latex(k) for k in (draft.get("keywords") or []))
    n_lit = len(facts.get("literature") or [])

    # Build Table 1: Key Properties & Derived Diagnostics
    prop_rows = [("Object ID", facts["obj_id"])]
    if facts.get("tns_name"):
        prop_rows.append(("TNS Designation", facts["tns_name"]))
    if facts.get("ra") is not None and facts.get("dec") is not None:
        prop_rows.append(
            (
                "ICRS (J2000)",
                f"{facts['ra']:.6f}, {facts['dec']:.6f} ({facts['coords']['sexagesimal']})",
            )
        )
    if facts.get("gal_lon") is not None and facts.get("gal_lat") is not None:
        prop_rows.append(
            ("Galactic (l, b)", f"{facts['gal_lon']:.4f}, {facts['gal_lat']:.4f} deg")
        )
    if facts.get("ebv") is not None:
        prop_rows.append(("Milky Way E(B-V)", f"{facts['ebv']:.3f} mag"))
    if facts.get("redshift") is not None:
        z_val = f"{facts['redshift']:.5f}"
        if facts.get("redshift_error") is not None:
            z_val += f" +/- {facts['redshift_error']:.5f}"
        prop_rows.append(("Redshift (z)", z_val))
    if facts.get("luminosity_distance_mpc") is not None:
        prop_rows.append(
            ("Luminosity Distance", f"{facts['luminosity_distance_mpc']:.1f} Mpc")
        )
    host_ctx = facts.get("host_context") or {}
    if host_ctx.get("host_galaxy"):
        hg = host_ctx["host_galaxy"]
        hg_str = hg.get("name") or "Associated galaxy"
        if hg.get("redshift") is not None:
            hg_str += f" (z={hg['redshift']:.4f})"
        prop_rows.append(("Host Galaxy", hg_str))
    smbh_info = facts.get("smbh") or {}
    if smbh_info.get("log_mbh_adopted") is not None:
        prop_rows.append(
            (
                "Black Hole Mass log(M_BH/M_sun)",
                f"{smbh_info['log_mbh_adopted']:.2f} +/- {smbh_info.get('log_mbh_adopted_err', 0.35):.2f}",
            )
        )
    if smbh_info.get("peak_lambda_edd") is not None:
        prop_rows.append(
            ("Peak Eddington Ratio", f"{smbh_info['peak_lambda_edd']:.4f}")
        )
    char_dur = (facts.get("diagnostics") or {}).get("characteristic_duration") or {}
    if char_dur.get("t_half_rest_days") is not None:
        prop_rows.append(
            (
                "Rest-Frame Half-Max Duration",
                f"{char_dur['t_half_rest_days']:.1f} d ({char_dur['band']})",
            )
        )
    if host_ctx.get("host_offset_arcsec") is not None:
        off_str = f"{host_ctx['host_offset_arcsec']:.2f} arcsec"
        if host_ctx.get("projected_offset_kpc") is not None:
            off_str += f" ({host_ctx['projected_offset_kpc']:.2f} kpc)"
        prop_rows.append(("Host Offset", off_str))
    if facts.get("peak_abs_mag") is not None:
        prop_rows.append(("Peak Absolute Mag (AB)", f"{facts['peak_abs_mag']:.2f} mag"))
    diag = facts.get("diagnostics") or {}
    if diag.get("approx_peak_luminosity_erg_s"):
        prop_rows.append(
            (
                "Approx. Peak Optical nu*L_nu",
                f"{diag['approx_peak_luminosity_erg_s']:.2e} erg s^-1",
            )
        )
    if diag.get("obs_baseline_days") is not None:
        base_str = f"{diag['obs_baseline_days']:.1f} d"
        if diag.get("rest_baseline_days") is not None:
            base_str += f" ({diag['rest_baseline_days']:.1f} d rest-frame)"
        prop_rows.append(("Photometric Baseline", base_str))
    if diag.get("optical_spectral_index_beta") is not None:
        prop_rows.append(
            (
                "Initial Optical Spectral Index (beta)",
                f"{diag['optical_spectral_index_beta']:+.2f}",
            )
        )
    bb_epochs = diag.get("blackbody_epochs") or []
    if bb_epochs:
        bb0 = bb_epochs[0]
        prop_rows.append(
            (
                f"Rest-Frame Blackbody (MJD {bb0['mjd']:.1f})",
                f"T={bb0['temperature_k']:.0f} K, R={bb0['radius_cm']:.2e} cm, "
                f"L_bol={bb0['luminosity_bol_erg_s']:.2e} erg s^-1",
            )
        )
    jb = diag.get("jet_break")
    if jb:
        jb_str = (
            f"t_b={jb['median_t_break_days']:.2f} d "
            f"(alpha: {jb['median_alpha1']:.2f} -> {jb['median_alpha2']:.2f})"
        )
        if jb.get("theta_jet_deg_fiducial") is not None:
            jb_str += f", theta_jet~{jb['theta_jet_deg_fiducial']:.1f} deg"
        prop_rows.append(("Broken Power-Law Jet Break", jb_str))
    grb = facts.get("grb_prompt") or {}
    if grb.get("e_iso_erg") is not None or grb.get("e_peak_rest_kev") is not None:
        gp_parts = []
        if grb.get("e_iso_erg") is not None:
            gp_parts.append(f"E_gamma,iso={grb['e_iso_erg']:.2e} erg")
        if grb.get("e_peak_rest_kev") is not None:
            gp_parts.append(f"E_p,i={grb['e_peak_rest_kev']:.0f} keV")
        if grb.get("t90_s") is not None:
            gp_parts.append(f"T90={grb['t90_s']:.1f} s")
        prop_rows.append(("Prompt GRB Energetics", ", ".join(gp_parts)))
    if facts.get("public_page_url"):
        prop_rows.append(("SkyPortal Public Page", facts["public_page_url"]))

    def _properties_table_lines() -> list[str]:
        tbl = [
            r"\begin{table}[htbp]",
            r"\centering",
            rf"\caption{{Key observational and derived properties of {escape_latex(facts['obj_id'])}.}}",
            r"\label{tab:properties}",
            r"\begin{tabular}{ll}",
            r"\toprule",
            r"Property & Value \\",
            r"\midrule",
        ]
        for k, v in prop_rows:
            tbl.append(rf"{escape_latex(k)} & {escape_latex(str(v))} \\")
        tbl.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
        return tbl

    def _photometry_table_lines() -> list[str]:
        if not facts.get("bands"):
            return []
        tbl = [
            r"\begin{table}[htbp]",
            r"\centering",
            rf"\caption{{Per-band photometric summary for {escape_latex(facts['obj_id'])}.}}",
            r"\label{tab:photometry}",
            r"\begin{tabular}{lcccc}",
            r"\toprule",
            r"Filter & $N_{\mathrm{det}}$ & First MJD & Peak Mag (AB) & Peak MJD \\",
            r"\midrule",
        ]
        for b in facts["bands"]:
            err = (
                f" $\\pm$ {b['peak_magerr']:.2f}"
                if b["peak_magerr"] is not None
                else ""
            )
            tbl.append(
                rf"{escape_latex(b['filter'])} & {b['n_detections']} & "
                rf"{b['first_mjd']:.4f} & {b['peak_mag']:.2f}{err} & {b['peak_mjd']:.4f} \\"
            )
        tbl.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
        return tbl

    def _multiwavelength_table_lines() -> list[str]:
        mw = facts.get("multiwavelength") or {}
        r_bands = mw.get("radio_bands") or []
        x_bands = mw.get("xray_bands") or []
        if not r_bands and not x_bands:
            return []
        tbl = [
            r"\begin{table}[htbp]",
            r"\centering",
            rf"\caption{{Multi-wavelength (radio/sub-mm and X-ray) observations of {escape_latex(facts['obj_id'])}.}}",
            r"\label{tab:multiwavelength}",
            r"\begin{tabular}{llcccc}",
            r"\toprule",
            r"Regime & Band & Freq. / Energy & $N_{\mathrm{det}}$ & Peak Flux & Peak $\nu L_\nu$ ($\mathrm{erg\,s^{-1}}$) \\",
            r"\midrule",
        ]
        for rb in r_bands:
            lum_s = (
                f"{rb['peak_nu_l_nu_erg_s']:.2e}"
                if rb.get("peak_nu_l_nu_erg_s") is not None
                else "--"
            )
            tbl.append(
                rf"Radio & {escape_latex(str(rb['filter']))} & {rb['freq_ghz']} GHz & "
                rf"{rb['n_detections']} & {rb['peak_flux_mjy']:.3g} mJy & {lum_s} \\"
            )
        for xb in x_bands:
            lum_s = (
                f"{xb['peak_nu_l_nu_erg_s']:.2e}"
                if xb.get("peak_nu_l_nu_erg_s") is not None
                else "--"
            )
            tbl.append(
                rf"X-ray & {escape_latex(str(xb['filter']))} & {xb['energy_kev']} keV & "
                rf"{xb['n_detections']} & {xb['peak_nu_f_nu_erg_s_cm2']:.2e} cgs & {lum_s} \\"
            )
        tbl.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
        return tbl

    def _spectroscopy_table_lines() -> list[str]:
        if not facts.get("spectroscopy"):
            return []
        tbl = [
            r"\begin{table}[htbp]",
            r"\centering",
            rf"\caption{{Public spectroscopy log for {escape_latex(facts['obj_id'])}.}}",
            r"\label{tab:spectroscopy}",
            r"\begin{tabular}{lllc}",
            r"\toprule",
            r"Telescope & Instrument & Observed (UTC) & Wavelength Range (\AA) \\",
            r"\midrule",
        ]
        for sp in facts["spectroscopy"]:
            wrange = (
                f"{sp['wavelength_min_angstrom']:.0f}--{sp['wavelength_max_angstrom']:.0f}"
                if sp["wavelength_min_angstrom"] is not None
                else "N/A"
            )
            tbl.append(
                rf"{escape_latex(str(sp['telescope']))} & {escape_latex(str(sp['instrument']))} & "
                rf"{escape_latex(str(sp['observed_at'] or 'N/A'))} & {escape_latex(wrange)} \\"
            )
        tbl.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
        return tbl

    def _analyses_table_lines() -> list[str]:
        anls = facts.get("analyses") or []
        if not anls:
            return []
        tbl = [
            r"\begin{table}[htbp]",
            r"\centering",
            rf"\caption{{Automated SkyPortal model fits and classifier outputs for {escape_latex(facts['obj_id'])}.}}",
            r"\label{tab:analyses}",
            r"\begin{tabular}{llp{7.8cm}}",
            r"\toprule",
            r"Service & Model / Type & Key Fitted Parameters / Summary \\",
            r"\midrule",
        ]
        for anl in anls[:8]:
            model_col = anl.get("model") or anl.get("analysis_type") or "--"
            detail = anl.get("parameter_summary") or anl.get("status_message") or "--"
            tbl.append(
                rf"{escape_latex(str(anl['service_name']))} & "
                rf"{escape_latex(str(model_col)[:32])} & "
                rf"{escape_latex(str(detail)[:260])} \\"
            )
        tbl.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
        return tbl

    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        r"\usepackage[hidelinks]{hyperref}",
        "",
        rf"\title{{{escape_latex(draft['title'])}}}",
        rf"\author{{{author_tex}}}",
        rf"\date{{{escape_latex(resolved_date_utc)}}}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
        r"\begin{abstract}",
        format_latex_prose(draft["abstract"], n_literature=n_lit),
        r"\end{abstract}",
        "",
    ]
    if keywords_tex:
        lines.append(rf"\noindent\textbf{{Keywords:}} {keywords_tex}")
        lines.append("")

    # Emit sections with figures & tables placed inline like a research paper.
    for key, heading in SECTION_ORDER:
        body = (draft.get("sections") or {}).get(key) or ""
        if body.strip():
            lines.append(rf"\section{{{escape_latex(heading)}}}")
            lines.append(format_latex_prose(body.strip(), n_literature=n_lit))
            lines.append("")
        if key == "discovery_and_observations":
            if has_cutout_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.92\textwidth]{figures/cutout.png}",
                        rf"\caption{{Discovery and archival host-field cutouts centered on {escape_latex(facts['obj_id'])} (crosshair marks the transient position; North is up, East is left).}}",
                        r"\label{fig:cutout}",
                        r"\end{figure}",
                        "",
                    ]
                )
            lines.extend(_properties_table_lines())
        elif key == "photometry_and_spectroscopy":
            if has_lightcurve_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.92\textwidth]{figures/lightcurve.png}",
                        rf"\caption{{Multi-band apparent magnitude light curve (and quasi-simultaneous color evolution where available) of {escape_latex(facts['obj_id'])}. Downward triangles denote non-detection upper limits.}}",
                        r"\label{fig:lightcurve}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_precursor_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.88\textwidth]{figures/precursor_flux.png}",
                        rf"\caption{{Early-phase Galactic-extinction-corrected optical flux light curve of {escape_latex(facts['obj_id'])} highlighting the detected optical precursor prior to the main outburst.}}",
                        r"\label{fig:precursor_flux}",
                        r"\end{figure}",
                        "",
                    ]
                )
            lines.extend(_photometry_table_lines())
            if has_multiwavelength_lc:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.92\textwidth]{figures/multiwavelength_lc.png}",
                        rf"\caption{{Multi-wavelength light curve of {escape_latex(facts['obj_id'])} spanning X-ray, optical/UV, and radio/sub-mm bands where available.}}",
                        r"\label{fig:multiwavelength_lc}",
                        r"\end{figure}",
                        "",
                    ]
                )
            lines.extend(_multiwavelength_table_lines())
            if has_spectra_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.92\textwidth]{figures/spectra.png}",
                        rf"\caption{{Public optical spectroscopy sequence of {escape_latex(facts['obj_id'])}, continuum-normalized and vertically offset for clarity.}}",
                        r"\label{fig:spectra}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_host_decomposition_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.90\textwidth]{figures/host_decomposition.png}",
                        rf"\caption{{Host-galaxy plus blackbody continuum decomposition of the optical spectra of {escape_latex(facts['obj_id'])}.}}",
                        r"\label{fig:host_decomposition}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_uv_spectrum_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.90\textwidth]{figures/uv_spectrum.png}",
                        rf"\caption{{Ultraviolet (and contemporaneous optical) spectroscopy of {escape_latex(facts['obj_id'])} compared with a blackbody continuum.}}",
                        r"\label{fig:uv_spectrum}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_late_emission_profiles_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.86\textwidth]{figures/late_emission_profiles.png}",
                        rf"\caption{{Late-time stacked emission-line velocity profiles around $\mathrm{{H}}\alpha$, $\mathrm{{He\,I}}$, and $\mathrm{{He\,II}}$ for {escape_latex(facts['obj_id'])}.}}",
                        r"\label{fig:late_emission_profiles}",
                        r"\end{figure}",
                        "",
                    ]
                )
            lines.extend(_spectroscopy_table_lines())
        elif key == "interpretation":
            if has_blackbody_evolution_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.88\textwidth]{figures/blackbody_evolution.png}",
                        rf"\caption{{Rest-frame UV/optical blackbody temperature ($T_{{\mathrm{{bb}}}}$), photospheric radius ($R_{{\mathrm{{bb}}}}$), and bolometric luminosity ($L_{{\mathrm{{bb}}}}$) evolution of {escape_latex(facts['obj_id'])}.}}",
                        r"\label{fig:blackbody_evolution}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_broadband_sed:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.90\textwidth]{figures/broadband_sed.png}",
                        rf"\caption{{Broadband multi-wavelength spectral energy distribution ($\nu F_\nu$ and $\nu L_\nu$) of {escape_latex(facts['obj_id'])}.}}",
                        r"\label{fig:broadband_sed}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_amati_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.86\textwidth]{figures/amati_plane.png}",
                        rf"\caption{{Prompt gamma-ray rest-frame peak energy ($E_{{p,i}}$) versus isotropic-equivalent energy ($E_{{\gamma,\mathrm{{iso}}}}$) placing {escape_latex(facts['obj_id'])} in the Amati plane alongside classical and sub-luminous GRB--SNe.}}",
                        r"\label{fig:amati_plane}",
                        r"\end{figure}",
                        "",
                    ]
                )
            if has_phase_space_plot:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.86\textwidth]{figures/phase_space.png}",
                        rf"\caption{{Optical luminosity--timescale phase-space comparison placing {escape_latex(facts['obj_id'])} alongside canonical transient populations.}}",
                        r"\label{fig:phase_space}",
                        r"\end{figure}",
                        "",
                    ]
                )
            lines.extend(_analyses_table_lines())
            for f_idx, afig in enumerate(analysis_figures or [], start=1):
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        rf"\includegraphics[width=0.92\textwidth]{{{afig['path']}}}",
                        rf"\caption{{{escape_latex(afig['caption'])}}}",
                        rf"\label{{fig:analysis_{f_idx}}}",
                        r"\end{figure}",
                        "",
                    ]
                )

    mc = draft.get("machine_contribution") or {}
    lines.append(r"\section*{Machine Contribution Statement}")
    if mc.get("used_ai") and mc.get("tools"):
        tool_bits = []
        for t in mc["tools"]:
            roles = ", ".join(t.get("roles") or DEFAULT_AI_CREDIT_ROLES)
            tool_bits.append(f"{t['name']} (CRediT roles: {roles})")
        lines.append(
            escape_latex(
                (mc.get("statement") or "")
                + " Declared tools: "
                + "; ".join(tool_bits)
                + "."
            )
        )
    else:
        lines.append(
            escape_latex(
                mc.get("statement")
                or "No AI tools were used to generate the text of this manuscript."
            )
        )
    lines.append("")

    ack_text = (
        acknowledgments.strip()
        if acknowledgments and acknowledgments.strip()
        else f"Prepared with SkyPortal and released under {normalize_license(license_name)}."
    )
    lines.extend(
        [
            r"\section*{Acknowledgments}",
            escape_latex(ack_text),
            "",
        ]
    )

    lit = facts.get("literature") or []
    if lit:
        lines.append(r"\begin{thebibliography}{9}")
        for idx, paper in enumerate(lit, start=1):
            auth = ", ".join(paper.get("authors") or []) or "Valency Bond Literature"
            yr = f" ({paper['year']})" if paper.get("year") else ""
            title = paper.get("title") or "Untitled"
            ref_id = ""
            if paper.get("arxiv_id"):
                ref_id = f" arXiv:{paper['arxiv_id']}."
            elif paper.get("bibcode"):
                ref_id = f" {paper['bibcode']}."
            elif paper.get("valency_id"):
                ref_id = f" {paper['valency_id']}."
            lines.append(
                rf"\bibitem{{ref{idx}}} {escape_latex(auth)}{escape_latex(yr)}, "
                rf"\textit{{{escape_latex(title)}}}.{escape_latex(ref_id)}"
            )
        lines.extend([r"\end{thebibliography}", ""])

    lines.extend([r"\end{document}", ""])
    return "\n".join(lines)


def _photometry_csv(photometry: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    fields = [
        "mjd",
        "filter",
        "mag",
        "magerr",
        "limiting_mag",
        "instrument_name",
        "origin",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in sorted(photometry, key=lambda p: _finite(p.get("mjd")) or 0.0):
        writer.writerow({k: row.get(k) for k in fields})
    return buf.getvalue()


def _multiwavelength_csv(
    photometry: list[dict[str, Any]], *, dl_mpc: float | None = None
) -> str | None:
    """Serialize radio/sub-mm and X-ray flux points as an ancillary CSV."""
    rows = []
    dl_cm = (dl_mpc * _MPC_TO_CM) if (dl_mpc is not None and dl_mpc > 0.0) else None
    lum_fac = (4.0 * math.pi * dl_cm * dl_cm) if dl_cm is not None else None
    for p in sorted(photometry, key=lambda x: _finite(x.get("mjd")) or 0.0):
        mjd = _finite(p.get("mjd"))
        if mjd is None:
            continue
        filt = str(p.get("filter") or "").strip()
        regime = classify_filter_regime(filt)
        if regime not in ("radio", "xray"):
            continue
        props = resolve_bandpass_properties(filt)
        if props is None:
            continue
        freq_hz = _C_CGS / (props[0] * 1e-8)
        f_nu, f_nu_err, is_limit = _phot_flux_cgs(p)
        if f_nu is None or f_nu <= 0.0:
            continue
        nu_f = freq_hz * f_nu
        rows.append(
            {
                "mjd": f"{mjd:.4f}",
                "regime": regime,
                "filter": filt,
                "freq_hz": f"{freq_hz:.4e}",
                "flux_mjy": f"{f_nu * 1e26:.5e}",
                "fluxerr_mjy": (
                    f"{f_nu_err * 1e26:.5e}" if f_nu_err is not None else ""
                ),
                "nu_f_nu_erg_s_cm2": f"{nu_f:.4e}",
                "nu_l_nu_erg_s": (
                    f"{lum_fac * nu_f:.4e}" if lum_fac is not None else ""
                ),
                "is_upper_limit": str(is_limit).lower(),
                "instrument_name": p.get("instrument_name") or "",
            }
        )
    if not rows:
        return None
    buf = io.StringIO()
    fields = list(rows[0].keys())
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _spectrum_csv(spec: dict[str, Any]) -> str | None:
    """Serialize a 1D optical spectrum (wavelength, flux, optional errors) as CSV."""
    waves = spec.get("wavelengths") or []
    fluxes = spec.get("fluxes") or []
    errors = spec.get("errors") or []
    if len(waves) < 5 or len(waves) != len(fluxes):
        return None
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["wavelength_angstrom", "flux", "fluxerr"])
    has_err = len(errors) == len(waves)
    for i, (w, f) in enumerate(zip(waves, fluxes)):
        wf = _finite(w)
        ff = _finite(f)
        if wf is None or ff is None:
            continue
        ef = _finite(errors[i]) if has_err else None
        writer.writerow(
            [f"{wf:.3f}", f"{ff:.6e}", f"{ef:.6e}" if ef is not None else ""]
        )
    return buf.getvalue()


def build_valency_tarball(files: dict[str, bytes]) -> dict[str, Any]:
    """Pack manuscript files into a deterministic .tar.gz matching Valency CLI v1."""
    if not files:
        raise ValueError("Cannot build an empty Valency archive.")
    if len(files) > MAX_ARCHIVE_ENTRIES:
        raise ValueError(
            f"Archive has {len(files)} entries, exceeding Valency's {MAX_ARCHIVE_ENTRIES}-entry limit."
        )

    manifest = []
    tar_buf = io.BytesIO()
    with (
        gzip.GzipFile(filename="", mode="wb", fileobj=tar_buf, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf,
    ):
        for path in sorted(files):
            if (
                path == "valency.toml"
                or path.startswith("/")
                or ".." in path.split("/")
            ):
                continue
            raw = files[path]
            manifest.append(
                {
                    "path": path,
                    "size": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
            info = tarfile.TarInfo(name=path)
            info.size = len(raw)
            info.mtime = 0
            info.mode = 0o644
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tf.addfile(info, io.BytesIO(raw))

    if not manifest:
        raise ValueError("No uploadable files remained for the Valency archive.")
    tar_bytes = tar_buf.getvalue()
    if len(tar_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError(
            f"Valency archive is {len(tar_bytes)} bytes, exceeding the 50 MiB limit."
        )
    return {
        "tar_bytes": tar_bytes,
        "size": len(tar_bytes),
        "sha256": hashlib.sha256(tar_bytes).hexdigest(),
        "manifest": manifest,
    }


def build_valency_bundle(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    photometry: list[dict[str, Any]] | None = None,
    spectroscopy: list[dict[str, Any]] | None = None,
    thumbnails: list[dict[str, Any]] | None = None,
    analyses: list[dict[str, Any]] | None = None,
    analysis_plots: list[dict[str, Any]] | None = None,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD,
    secondary_fields: list[str] | None = None,
    topics: list[str] | None = None,
    ai_template_id: str | None = None,
    ai_credit_roles: list[str] | None = None,
    ancillary_items: list[dict[str, Any]] | None = None,
    acknowledgments: str | None = None,
    date_utc: str | None = None,
    include_lightcurve_plot: bool = True,
    include_color_panel: bool = True,
    include_cutout_plot: bool = True,
    include_phase_space_plot: bool = True,
    submit_url: str = VALENCY_SUBMIT_URL,
) -> dict[str, Any]:
    """Package LaTeX manuscript, figures, ancillary data, valency.toml, and CLI v1 tarball."""
    norm_license = normalize_license(license_name)
    phot = list(photometry or [])
    specs = list(spectroscopy or [])
    model_overlays = _extract_model_overlays(analyses)
    grb_prompt = facts.get("grb_prompt") or {}
    jet_break = (facts.get("diagnostics") or {}).get("jet_break")
    plot_bytes = (
        render_lightcurve_png(
            facts["obj_id"],
            phot,
            include_color_panel=include_color_panel,
            model_overlays=model_overlays,
            jet_break=jet_break,
            t0_mjd=grb_prompt.get("trigger_mjd"),
        )
        if include_lightcurve_plot
        else None
    )
    first_mjd = (
        facts["first_detection"]["mjd"] if facts.get("first_detection") else None
    )
    spectra_plot_bytes = (
        render_spectra_png(
            facts["obj_id"],
            specs,
            redshift=facts.get("redshift"),
            first_mjd=first_mjd,
        )
        if specs
        else None
    )
    cutout_plot_bytes = (
        render_cutout_png(facts["obj_id"], thumbnails or [])
        if include_cutout_plot and thumbnails
        else None
    )
    amati_plot_bytes = render_amati_plane_png(facts["obj_id"], facts)
    phase_space_plot_bytes = (
        render_phase_space_png(facts["obj_id"], facts)
        if include_phase_space_plot
        else None
    )
    mw_lc_bytes = (
        render_multiwavelength_lc_png(
            facts["obj_id"],
            phot,
            redshift=facts.get("redshift"),
            dl_mpc=facts.get("luminosity_distance_mpc"),
        )
        if include_lightcurve_plot
        else None
    )
    broadband_sed_bytes = (
        render_broadband_sed_png(facts["obj_id"], phot, facts)
        if include_lightcurve_plot
        else None
    )
    diag = facts.get("diagnostics") or {}
    bb_evo_bytes = (
        render_blackbody_evolution_png(facts["obj_id"], diag.get("blackbody_evolution"))
        if include_lightcurve_plot
        else None
    )
    optical_dets = [
        p
        for p in phot
        if classify_filter_regime(str(p.get("filter") or "")) == "optical"
        and _finite(p.get("mjd")) is not None
        and _finite(p.get("mag")) is not None
    ]
    optical_dets, _ = filter_outburst_detections(optical_dets)
    precursor_plot_bytes = (
        render_precursor_flux_png(
            facts["obj_id"],
            optical_dets,
            diag.get("substructure"),
            redshift=facts.get("redshift"),
            ebv=facts.get("ebv"),
            t0_mjd=(
                diag["t0_ref_mjd"] if diag.get("t0_ref_mjd") is not None else first_mjd
            ),
            resolve_bandpass=resolve_bandpass_properties,
        )
        if include_lightcurve_plot
        else None
    )
    plot_payloads = facts.get("_plot_payloads") or {}
    host_spec_full = plot_payloads.get("host_spectroscopy") if specs else None
    host_decomp_bytes = (
        render_host_decomposition_png(facts["obj_id"], host_spec_full)
        if host_spec_full
        else None
    )
    uv_spec_bytes = (
        render_uv_spectrum_png(
            facts["obj_id"],
            specs,
            redshift=facts.get("redshift"),
            ebv=facts.get("ebv"),
            bb_evolution=diag.get("blackbody_evolution"),
        )
        if specs
        else None
    )
    late_em_full = plot_payloads.get("late_emission_profiles") if specs else None
    late_em_bytes = (
        render_late_emission_profiles_png(facts["obj_id"], late_em_full)
        if late_em_full
        else None
    )

    analysis_figures: list[dict[str, str]] = []
    analysis_figure_bytes: dict[str, bytes] = {}
    for idx, aplot in enumerate((analysis_plots or [])[:3], start=1):
        raw_bytes = aplot.get("bytes")
        if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
            continue
        if len(raw_bytes) > 4 * 1024 * 1024:
            continue
        fmt = str(aplot.get("format") or "png").lower().lstrip(".")
        if fmt == "jpeg":
            fmt = "jpg"
        if fmt not in ("png", "jpg"):
            continue
        svc = str(aplot.get("service_name") or f"analysis_{idx}")
        slug = re.sub(r"[^a-z0-9]+", "_", svc.lower()).strip("_")[:32] or f"fit_{idx}"
        fig_path = f"figures/analysis_{idx}_{slug}.{fmt}"
        caption = str(
            aplot.get("caption")
            or f"SkyPortal {svc} model fit output for {facts['obj_id']}."
        )
        analysis_figure_bytes[fig_path] = bytes(raw_bytes)
        analysis_figures.append({"path": fig_path, "caption": caption})

    # Prune unused Tier-2 canonical references while preserving all cited refs,
    # dynamic literature hits, and Tier-1 method citations actually used.
    render_draft = draft
    render_facts = facts
    lit_in = facts.get("literature") or []
    if any(p.get("source") == "curated_class" for p in lit_in):
        render_draft, pruned_lit = prune_and_renumber_references(
            draft, lit_in, keep_method_refs=True
        )
        # Also retain any explicitly supplied dynamic literature hits when no
        # inline citations were written yet (e.g. template fallback drafts).
        if not any(
            p.get("source") not in ("curated_method", "curated_class")
            for p in pruned_lit
        ):
            dyn_hits = [
                p
                for p in lit_in
                if p.get("source") not in ("curated_method", "curated_class")
            ]
            if dyn_hits:
                pruned_lit = merge_literature_references(dyn_hits, pruned_lit)
        render_facts = {**facts, "literature": pruned_lit}

    latex = render_valency_latex(
        render_draft,
        render_facts,
        authors=authors,
        license_name=norm_license,
        acknowledgments=acknowledgments,
        date_utc=date_utc,
        has_lightcurve_plot=plot_bytes is not None,
        has_spectra_plot=spectra_plot_bytes is not None,
        has_cutout_plot=cutout_plot_bytes is not None,
        has_phase_space_plot=phase_space_plot_bytes is not None,
        has_amati_plot=amati_plot_bytes is not None,
        has_multiwavelength_lc=mw_lc_bytes is not None,
        has_broadband_sed=broadband_sed_bytes is not None,
        has_blackbody_evolution_plot=bb_evo_bytes is not None,
        has_precursor_plot=precursor_plot_bytes is not None,
        has_host_decomposition_plot=host_decomp_bytes is not None,
        has_uv_spectrum_plot=uv_spec_bytes is not None,
        has_late_emission_profiles_plot=late_em_bytes is not None,
        analysis_figures=analysis_figures,
    )
    mw_info = facts.get("multiwavelength") or {}
    has_mw_table = bool(mw_info.get("radio_bands") or mw_info.get("xray_bands"))
    n_tables = (
        1
        + (1 if facts.get("bands") else 0)
        + (1 if has_mw_table else 0)
        + (1 if facts.get("spectroscopy") else 0)
        + (1 if facts.get("analyses") else 0)
    )
    n_figures = (
        int(cutout_plot_bytes is not None)
        + int(plot_bytes is not None)
        + int(precursor_plot_bytes is not None)
        + int(mw_lc_bytes is not None)
        + int(spectra_plot_bytes is not None)
        + int(host_decomp_bytes is not None)
        + int(uv_spec_bytes is not None)
        + int(late_em_bytes is not None)
        + int(bb_evo_bytes is not None)
        + int(broadband_sed_bytes is not None)
        + int(amati_plot_bytes is not None)
        + int(phase_space_plot_bytes is not None)
        + len(analysis_figures)
    )
    verification = verify_valency_draft(
        render_draft, render_facts, n_tables=n_tables, n_figures=n_figures
    )
    answers = build_cli_v1_answers(
        draft,
        facts,
        authors=authors,
        license_name=norm_license,
        primary_field=primary_field,
        secondary_fields=secondary_fields,
        topics=topics,
        ai_template_id=ai_template_id,
        ai_credit_roles=ai_credit_roles,
        ancillary_items=ancillary_items,
    )
    valency_toml = render_valency_toml(draft, answers, tex_path="main.tex")

    manuscript_files: dict[str, bytes] = {
        "main.tex": latex.encode("utf-8"),
        "ancillary/facts.json": json.dumps(
            {k: v for k, v in facts.items() if not k.startswith("_")},
            indent=2,
            default=str,
        ).encode("utf-8"),
    }
    if phot:
        manuscript_files["ancillary/photometry.csv"] = _photometry_csv(phot).encode(
            "utf-8"
        )
        mw_csv = _multiwavelength_csv(phot, dl_mpc=facts.get("luminosity_distance_mpc"))
        if mw_csv:
            manuscript_files["ancillary/multiwavelength.csv"] = mw_csv.encode("utf-8")
    for sp_idx, sp in enumerate(specs[:6], start=1):
        sp_csv = _spectrum_csv(sp)
        if sp_csv:
            sp_id = re.sub(r"[^A-Za-z0-9_-]+", "_", str(sp.get("id") or sp_idx))
            manuscript_files[f"ancillary/spectrum_{sp_id}.csv"] = sp_csv.encode("utf-8")
    if facts.get("analyses"):
        manuscript_files["ancillary/analyses.json"] = json.dumps(
            facts["analyses"], indent=2, default=str
        ).encode("utf-8")
    if cutout_plot_bytes is not None:
        manuscript_files["figures/cutout.png"] = cutout_plot_bytes
    if plot_bytes is not None:
        manuscript_files["figures/lightcurve.png"] = plot_bytes
    if precursor_plot_bytes is not None:
        manuscript_files["figures/precursor_flux.png"] = precursor_plot_bytes
    if mw_lc_bytes is not None:
        manuscript_files["figures/multiwavelength_lc.png"] = mw_lc_bytes
    if spectra_plot_bytes is not None:
        manuscript_files["figures/spectra.png"] = spectra_plot_bytes
    if host_decomp_bytes is not None:
        manuscript_files["figures/host_decomposition.png"] = host_decomp_bytes
    if uv_spec_bytes is not None:
        manuscript_files["figures/uv_spectrum.png"] = uv_spec_bytes
    if late_em_bytes is not None:
        manuscript_files["figures/late_emission_profiles.png"] = late_em_bytes
    if bb_evo_bytes is not None:
        manuscript_files["figures/blackbody_evolution.png"] = bb_evo_bytes
    if broadband_sed_bytes is not None:
        manuscript_files["figures/broadband_sed.png"] = broadband_sed_bytes
    if amati_plot_bytes is not None:
        manuscript_files["figures/amati_plane.png"] = amati_plot_bytes
    if phase_space_plot_bytes is not None:
        manuscript_files["figures/phase_space.png"] = phase_space_plot_bytes
    for fig_path, fig_bytes in analysis_figure_bytes.items():
        manuscript_files[fig_path] = fig_bytes

    tarball = build_valency_tarball(manuscript_files)

    metadata = {
        "submit_url": submit_url,
        "title": draft["title"],
        "abstract": draft["abstract"],
        "authors": answers["authors"],
        "license": norm_license,
        "primary_subject": VALENCY_PRIMARY_SUBJECT,
        "fields": answers["fields"],
        "keywords": answers["keywords"],
        "version_notes": answers.get("version_notes")
        or "Initial public analysis exported from SkyPortal.",
        "machine_contribution": draft.get("machine_contribution")
        or {"used_ai": False, "statement": "", "tools": []},
        "ancillary_files": sorted(
            p for p in manuscript_files if p.startswith("ancillary/")
        ),
        "archive_sha256": tarball["sha256"],
        "source_obj_id": facts["obj_id"],
        "generated_at_utc": datetime.now(UTC).isoformat(),
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("valency.toml", valency_toml.encode("utf-8"))
        zf.writestr(
            "valency_metadata.json", json.dumps(metadata, indent=2).encode("utf-8")
        )
        for path, raw in sorted(manuscript_files.items()):
            zf.writestr(path, raw)

    bundle_bytes = zip_buf.getvalue()
    if len(bundle_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError(
            f"Valency ZIP bundle is {len(bundle_bytes)} bytes, exceeding the 50 MiB limit."
        )

    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", facts["obj_id"])
    return {
        "filename": f"valency_{safe_id}.zip",
        "dir_name": f"valency_{safe_id}",
        "bundle_bytes": bundle_bytes,
        "size_bytes": len(bundle_bytes),
        "tarball": tarball,
        "latex": latex,
        "valency_toml": valency_toml,
        "answers": answers,
        "metadata": metadata,
        "verification": verification,
        "n_tables": n_tables,
        "n_figures": n_figures,
        "has_lightcurve_plot": plot_bytes is not None,
        "has_spectra_plot": spectra_plot_bytes is not None,
        "has_cutout_plot": cutout_plot_bytes is not None,
        "has_phase_space_plot": phase_space_plot_bytes is not None,
        "has_amati_plot": amati_plot_bytes is not None,
        "has_multiwavelength_lc": mw_lc_bytes is not None,
        "has_broadband_sed": broadband_sed_bytes is not None,
        "has_blackbody_evolution_plot": bb_evo_bytes is not None,
        "has_precursor_plot": precursor_plot_bytes is not None,
        "has_host_decomposition_plot": host_decomp_bytes is not None,
        "has_uv_spectrum_plot": uv_spec_bytes is not None,
        "has_late_emission_profiles_plot": late_em_bytes is not None,
        "analysis_plot_count": len(analysis_figures),
    }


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
    if len(source_facts_list) < 2:
        raise ValueError("build_multi_source_comparison requires at least 2 sources.")

    names = [f.get("tns_name") or f["obj_id"] for f in source_facts_list]
    paper_title = title or ("Comparative Analysis of " + " and ".join(names))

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
            {
                "sources": [
                    {k: v for k, v in f.items() if not k.startswith("_")}
                    for f in source_facts_list
                ],
                "bimodality": bimodality,
            },
            indent=2,
            default=str,
        ).encode("utf-8"),
    }
    if pop_png is not None:
        files["figures/tde_population.png"] = pop_png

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


class ValencyApiError(RuntimeError):
    """Structured error returned by Valency Hub /api/cli/v1/*."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(f"{code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def resolve_reference_for_answers(
    reference: dict[str, Any],
    answers: dict[str, Any],
    draft: dict[str, Any],
) -> dict[str, Any]:
    """Reconcile AnswersV1 license, primary field, and AI template against Hub /reference."""
    updated = json.loads(json.dumps(answers))

    # Resolve primary field slug if present in reference.domains[].fields
    all_fields: list[str] = []
    for domain in reference.get("domains") or []:
        for field in domain.get("fields") or []:
            slug = field.get("slug") or field.get("id") or field.get("key")
            if isinstance(slug, str) and slug:
                all_fields.append(slug)
    if all_fields and updated["fields"]["primary"] not in all_fields:
        astro_match = next(
            (
                f
                for f in all_fields
                if any(tok in f.lower() for tok in ("astro", "cosmo", "physics"))
            ),
            all_fields[0],
        )
        updated["fields"]["primary"] = astro_match

    # Resolve AI contributor template_id + CRediT role keys when AI was used
    mc = draft.get("machine_contribution") or {}
    if mc.get("used_ai") and updated["ai"].get("kind") == "none":
        templates = reference.get("machine_templates") or []
        chosen = None
        model_hint = (draft.get("assistant_model") or "").lower()
        for tmpl in templates:
            name = str(
                tmpl.get("display_name") or tmpl.get("name") or tmpl.get("label") or ""
            ).lower()
            comp_models = " ".join(
                str(c.get("model_name") or c.get("display_name") or "").lower()
                for c in (tmpl.get("components") or [])
                if isinstance(c, dict)
            )
            haystack = f"{name} {comp_models}"
            if model_hint and model_hint.split("-")[0] in haystack:
                chosen = tmpl
                break
        if chosen is None:
            chosen = next(
                (t for t in templates if t.get("requires_display_name")),
                templates[0] if templates else None,
            )
        if chosen and chosen.get("id"):
            ref_roles = [
                r.get("key") or r.get("id") or r.get("name")
                for r in (reference.get("credit_roles") or [])
                if isinstance(r, dict)
            ]
            ref_roles = [r for r in ref_roles if isinstance(r, str) and r]
            selected_roles = []
            for desired in DEFAULT_AI_CREDIT_ROLES:
                if not ref_roles or desired in ref_roles:
                    selected_roles.append(desired)
                else:
                    match = next(
                        (
                            r
                            for r in ref_roles
                            if desired.split()[0].lower() in r.lower()
                        ),
                        None,
                    )
                    if match and match not in selected_roles:
                        selected_roles.append(match)
            if not selected_roles and ref_roles:
                selected_roles = [ref_roles[0]]
            contrib: dict[str, Any] = {
                "template_id": chosen["id"],
                "credit_roles": selected_roles or list(DEFAULT_AI_CREDIT_ROLES),
                "attribution_level": "COLLABORATOR",
            }
            if chosen.get("requires_display_name"):
                contrib["display_name"] = (
                    f"SkyPortal Assistant ({draft.get('assistant_model') or 'LLM'})"
                )[:200]
            updated["ai"] = {"kind": "contributors", "contributors": [contrib]}

    return updated


class ValencyHubCliClient:
    """Pure-Python client implementing Valency Hub CLI API v1 (/api/cli/v1/*)."""

    def __init__(
        self,
        token: str,
        *,
        hub_url: str = VALENCY_HUB_URL,
        timeout: float = 60.0,
        upload_timeout: float = 300.0,
    ):
        self.token = token.strip()
        self.hub_url = _validate_hub_url(hub_url)
        self.timeout = timeout
        self.upload_timeout = upload_timeout

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "User-Agent": VALENCY_CLI_USER_AGENT,
            "Accept": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        max_retries: int = 2,
    ) -> dict[str, Any] | None:
        url = f"{self.hub_url}{path}"
        backoff = 1.0
        for attempt in range(max_retries + 1):
            response = requests.request(
                method,
                url,
                headers=self._headers(extra_headers),
                json=json_body,
                timeout=self.timeout,
                allow_redirects=False,
            )
            if response.status_code == 204:
                return None
            if 200 <= response.status_code < 300:
                return response.json() if response.text.strip() else {}

            try:
                err_payload = response.json()
            except ValueError:
                err_payload = {}
            err_obj = (
                err_payload.get("error")
                if isinstance(err_payload.get("error"), dict)
                else err_payload
            )
            code = str(
                err_obj.get("code")
                or err_obj.get("reason")
                or f"http_{response.status_code}"
            )
            message = str(
                err_obj.get("message")
                or err_obj.get("detail")
                or response.text[:300]
                or f"HTTP {response.status_code}"
            )

            # Retry rate_limited (never submission_cap_reached) up to max_retries.
            if (
                response.status_code == 429
                and code != "submission_cap_reached"
                and attempt < max_retries
            ):
                retry_after = response.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.isdecimal() else backoff
                time.sleep(min(delay, 10.0))
                backoff *= 2
                continue

            raise ValencyApiError(
                response.status_code,
                code,
                message,
                details=err_obj if isinstance(err_obj, dict) else {},
            )
        raise ValencyApiError(429, "rate_limited", "Valency Hub rate limit exceeded")

    def whoami(self) -> dict[str, Any]:
        return self._request("GET", "/api/cli/v1/whoami") or {}

    def reference(self) -> dict[str, Any]:
        return self._request("GET", "/api/cli/v1/reference") or {}

    def check(self, answers: dict[str, Any], *, target: str | None = None) -> None:
        body: dict[str, Any] = {"answers": answers}
        if target:
            body["target"] = target
        self._request("POST", "/api/cli/v1/check", json_body=body)

    def create_submission(
        self,
        tarball: dict[str, Any],
        *,
        target: str | None = None,
        declared_format: str = "latex",
        main_file: str = "main.tex",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "file": {
                "size": tarball["size"],
                "sha256": tarball["sha256"],
                "manifest": tarball["manifest"],
            },
            "declared_format": declared_format,
            "main_file": main_file,
        }
        if target:
            body["target"] = target
        return self._request("POST", "/api/cli/v1/submissions", json_body=body) or {}

    def upload_archive(self, upload_info: dict[str, Any], tar_bytes: bytes) -> None:
        """POST the .tar.gz archive to presigned storage (no Authorization header)."""
        url = upload_info["url"]
        fields = upload_info.get("fields") or {}
        # Presigned S3/R2 POST requires form fields before the file part.
        multipart = [(k, (None, str(v))) for k, v in fields.items()]
        multipart.append(("file", ("archive.tar.gz", tar_bytes, "application/gzip")))
        response = requests.post(
            url,
            headers={"User-Agent": VALENCY_CLI_USER_AGENT},
            files=multipart,
            timeout=self.upload_timeout,
        )
        if not (200 <= response.status_code < 300):
            raise ValencyApiError(
                response.status_code,
                "upload_failed",
                f"Presigned archive upload failed with HTTP {response.status_code}",
            )

    def get_submission(self, submission_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/cli/v1/submissions/{submission_id}") or {}

    def poll_until_ready(
        self,
        submission_id: str,
        *,
        timeout_s: float = 120.0,
        poll_interval_s: float = 2.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        while True:
            status_obj = self.get_submission(submission_id)
            state = status_obj.get("status")
            if state in ("ready_to_finalize", "finalized"):
                return status_obj
            if state == "failed":
                failure = status_obj.get("failure") or {}
                raise ValencyApiError(
                    422,
                    str(failure.get("code") or "processing_failed"),
                    f"Valency Hub failed to process submission ({failure.get('disposition', 'failed')}).",
                    details=status_obj,
                )
            if time.monotonic() >= deadline:
                raise ValencyApiError(
                    408,
                    "processing_timeout",
                    f"Timed out waiting for Valency Hub processing (last status: {state}).",
                    details=status_obj,
                )
            time.sleep(poll_interval_s)

    def get_metadata(self, submission_id: str) -> dict[str, Any]:
        return (
            self._request("GET", f"/api/cli/v1/submissions/{submission_id}/metadata")
            or {}
        )

    def patch_metadata(
        self, submission_id: str, metadata: dict[str, Any], etag: str
    ) -> None:
        if_match = etag if etag.startswith('"') else f'"{etag}"'
        self._request(
            "PATCH",
            f"/api/cli/v1/submissions/{submission_id}",
            json_body={"metadata": metadata},
            extra_headers={"If-Match": if_match},
        )

    def finalize(
        self, submission_id: str, finalize_payload: dict[str, Any]
    ) -> dict[str, Any]:
        return (
            self._request(
                "POST",
                f"/api/cli/v1/submissions/{submission_id}/finalize",
                json_body=finalize_payload,
            )
            or {}
        )

    def get_work(self, work_id: str) -> dict[str, Any]:
        """Inspect an existing work created by the caller (WorkV1)."""
        return self._request("GET", f"/api/cli/v1/works/{work_id}") or {}

    def answer_integrity(
        self,
        submission_id: str,
        finding_id: str,
        answer: str,
        *,
        note: str | None = None,
        author_position: int | None = None,
    ) -> dict[str, Any]:
        """Answer an open integrity question (new_version / different_work / request_work)."""
        body: dict[str, Any] = {
            "finding_id": finding_id,
            "answer": answer,
        }
        if note and note.strip():
            body["note"] = note.strip()[:2000]
        if author_position is not None:
            body["author_position"] = int(author_position)
        return (
            self._request(
                "POST",
                f"/api/cli/v1/submissions/{submission_id}/integrity-answer",
                json_body=body,
            )
            or {}
        )


class ValencyPublisher(ABC):
    """Adapter boundary between SkyPortal's Valency bundler and Valency Hub transport."""

    mode: str

    @property
    def direct_publish_enabled(self) -> bool:
        return self.mode == "cli_v1"

    @abstractmethod
    def publish(
        self,
        bundle: dict[str, Any],
        draft: dict[str, Any],
        *,
        target_work_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Submit or prepare a bundle for Valency Hub."""


class ExportBundlePublisher(ValencyPublisher):
    """Fallback adapter when no Hub token is provided: prepares a valency.toml + LaTeX ZIP."""

    mode = "export"

    def __init__(self, submit_url: str = VALENCY_SUBMIT_URL):
        self.submit_url = submit_url

    def publish(
        self,
        bundle: dict[str, Any],
        draft: dict[str, Any],
        *,
        target_work_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        target_flag = f" --target {target_work_id}" if target_work_id else ""
        return {
            "mode": self.mode,
            "status": "ready_for_terminal",
            "submit_url": self.submit_url,
            "filename": bundle["filename"],
            "dir_name": bundle["dir_name"],
            "archive_sha256": bundle["tarball"]["sha256"],
            "size_bytes": bundle["size_bytes"],
            "cli_command": (
                f"unzip {bundle['filename']} -d {bundle['dir_name']} && "
                f"valency submit {bundle['dir_name']}{target_flag}"
            ),
            "message": (
                "No Valency Hub token provided. Download the bundle and run `valency submit` "
                "from your terminal (or paste a Valency CLI token to submit directly)."
            ),
        }


class ValencyHubCliPublisher(ValencyPublisher):
    """Direct draft-submission publisher implementing Valency Hub CLI API v1."""

    mode = "cli_v1"

    def __init__(
        self,
        token: str,
        *,
        hub_url: str = VALENCY_HUB_URL,
        timeout: float = 60.0,
        poll_timeout_s: float = 120.0,
    ):
        self.client = ValencyHubCliClient(token, hub_url=hub_url, timeout=timeout)
        self.poll_timeout_s = poll_timeout_s

    def publish(
        self,
        bundle: dict[str, Any],
        draft: dict[str, Any],
        *,
        target_work_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        tarball = bundle["tarball"]
        effective_target = (target_work_id or "").strip() or None
        existing_work: dict[str, Any] | None = None

        if effective_target:
            try:
                existing_work = self.client.get_work(effective_target)
            except ValencyApiError as exc:
                if exc.status_code != 404:
                    raise
                existing_work = None

            if existing_work:
                if existing_work.get("removed"):
                    # Per Valency CLI v1 WorkV1 spec, a removed work cannot receive new versions.
                    effective_target = None
                elif not dry_run and existing_work.get("open_submission_id"):
                    open_id = existing_work["open_submission_id"]
                    open_url = f"{self.client.hub_url}/submit/continue/{open_id}"
                    return {
                        "mode": self.mode,
                        "status": "open_submission_exists",
                        "work_id": existing_work.get("id") or effective_target,
                        "submission_id": open_id,
                        "review_url": open_url,
                        "url": open_url,
                        "message": (
                            "A new version of this work is already in progress on Valency Hub. "
                            "Open the review URL to finish or discard it before submitting another revision."
                        ),
                    }
                elif (
                    not dry_run
                    and existing_work.get("raw_sha256")
                    and existing_work["raw_sha256"] == tarball["sha256"]
                ):
                    work_url = f"{self.client.hub_url}/works/{existing_work.get('id') or effective_target}/manage"
                    return {
                        "mode": self.mode,
                        "status": "unchanged",
                        "work_id": existing_work.get("id") or effective_target,
                        "review_url": work_url,
                        "url": work_url,
                        "archive_sha256": tarball["sha256"],
                        "message": (
                            "The generated archive is identical to the latest version already on Valency Hub "
                            "(matching SHA-256). Edit the draft or include new data before submitting a new version."
                        ),
                    }

        reference = self.client.reference()
        answers = resolve_reference_for_answers(reference, bundle["answers"], draft)
        self.client.check(answers, target=effective_target)

        if dry_run:
            return {
                "mode": self.mode,
                "status": "validated",
                "target_work_id": effective_target,
                "archive_sha256": tarball["sha256"],
                "size_bytes": tarball["size"],
                "files": [m["path"] for m in tarball["manifest"]],
                "answers": answers,
                "message": (
                    f"Validated update to Valency work {effective_target} (/api/cli/v1/check); ready to submit."
                    if effective_target
                    else "Validated against Valency Hub (/api/cli/v1/check); ready to submit."
                ),
            }

        created = self.client.create_submission(
            tarball,
            target=effective_target,
            declared_format="latex",
            main_file="main.tex",
        )
        submission_id = created["id"]
        self.client.upload_archive(created["upload"], tarball["tar_bytes"])
        ready = self.client.poll_until_ready(
            submission_id, timeout_s=self.poll_timeout_s
        )
        review_url = (
            ready.get("submission_url")
            or f"{self.client.hub_url}/submit/continue/{submission_id}"
        )

        if ready.get("status") != "finalized":
            meta_read = self.client.get_metadata(submission_id)
            etag = meta_read.get("etag")
            authors_ro = bool(meta_read.get("authors_read_only", False))
            if etag:
                patch = build_cli_v1_metadata(
                    draft, answers, include_authors=not authors_ro
                )
                self.client.patch_metadata(submission_id, patch, etag)

            try:
                finalized = self.client.finalize(
                    submission_id, build_cli_v1_finalize(answers)
                )
            except ValencyApiError as exc:
                reason = exc.details.get("reason")
                if (
                    exc.code == "finalize_refused"
                    and reason == "integrity_response_required"
                ):
                    return {
                        "mode": self.mode,
                        "status": "integrity_response_required",
                        "submission_id": submission_id,
                        "review_url": review_url,
                        "url": review_url,
                        "finding_id": exc.details.get("finding_id"),
                        "match": exc.details.get("match"),
                        "allowed_answers": exc.details.get("allowed_answers") or [],
                        "message": (
                            "Valency Hub matched this draft to an existing work. Confirm below whether "
                            "to submit it as a new version of that paper or as a distinct work."
                        ),
                    }
                if exc.code == "finalize_refused" and reason == "names_not_set":
                    return {
                        "mode": self.mode,
                        "status": "names_not_set",
                        "submission_id": submission_id,
                        "review_url": review_url,
                        "url": review_url,
                        "profile_url": f"{self.client.hub_url}/account/settings",
                        "message": (
                            f"{exc.message} Your parsed draft is saved at the review URL "
                            "and can be finalized once your profile name is set."
                        ),
                    }
                raise
        else:
            finalized = ready

        work_id = finalized.get("work_id") or effective_target
        final_review_url = finalized.get("submission_url") or review_url
        return {
            "mode": self.mode,
            "status": finalized.get("status", "finalized"),
            "submission_id": submission_id,
            "work_id": work_id,
            "is_new_version": bool(effective_target),
            "review_url": final_review_url,
            "url": final_review_url,
            "archive_sha256": tarball["sha256"],
            "size_bytes": tarball["size"],
            "message": (
                "New version draft finalized on Valency Hub. Open the review URL to inspect checks and publish."
                if effective_target
                else "Draft finalized on Valency Hub. Open the review URL to inspect automated checks and click Publish."
            ),
        }

    def resolve_integrity(
        self,
        submission_id: str,
        finding_id: str,
        answer: str,
        bundle: dict[str, Any],
        draft: dict[str, Any],
        *,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Answer an integrity duplicate prompt in-place and finalize the submission."""
        answered = self.client.answer_integrity(
            submission_id, finding_id, answer, note=note
        )
        sub_obj = answered.get("submission") or {}
        review_url = (
            sub_obj.get("submission_url")
            or f"{self.client.hub_url}/submit/continue/{submission_id}"
        )
        version_of = answered.get("version_of")

        if sub_obj.get("status") == "failed":
            failure = sub_obj.get("failure") or {}
            raise ValencyApiError(
                422,
                str(failure.get("code") or "integrity_resolution_failed"),
                f"Valency Hub rejected the version link ({failure.get('code') or 'failed'}).",
                details=answered,
            )

        reference = self.client.reference()
        answers = resolve_reference_for_answers(reference, bundle["answers"], draft)

        # After `new_version`, Hub may have refilled metadata from the parent work;
        # re-read etag and patch updated metadata before finalizing.
        meta_read = self.client.get_metadata(submission_id)
        etag = meta_read.get("etag")
        authors_ro = bool(meta_read.get("authors_read_only", False))
        if etag:
            patch = build_cli_v1_metadata(
                draft, answers, include_authors=not authors_ro
            )
            self.client.patch_metadata(submission_id, patch, etag)

        finalized = self.client.finalize(submission_id, build_cli_v1_finalize(answers))
        work_id = finalized.get("work_id") or version_of
        final_review_url = finalized.get("submission_url") or review_url
        return {
            "mode": self.mode,
            "status": finalized.get("status", "finalized"),
            "submission_id": submission_id,
            "work_id": work_id,
            "version_of": version_of,
            "is_new_version": answer == "new_version",
            "review_url": final_review_url,
            "url": final_review_url,
            "archive_sha256": bundle["tarball"]["sha256"],
            "size_bytes": bundle["tarball"]["size"],
            "message": (
                "Converted to a new version of the existing Valency Hub work and finalized. "
                "Open the review URL to inspect checks and click Publish."
                if answer == "new_version"
                else "Confirmed as a distinct work and finalized on Valency Hub. "
                "Open the review URL to inspect checks and click Publish."
            ),
        }


def get_valency_publisher(
    cfg: dict[str, Any] | None,
    *,
    token_override: str | None = None,
    allow_global_token: bool = False,
) -> ValencyPublisher:
    """Select CLI v1 publisher when a Hub token is available, else terminal export mode."""
    valency_cfg = (cfg or {}).get("app.valency") or {}
    token = (token_override or "").strip()
    if not token and allow_global_token:
        token = (valency_cfg.get("hub_token") or "").strip() or (
            valency_cfg.get("api_token") or ""
        ).strip()
    hub_url = str(valency_cfg.get("hub_url") or VALENCY_HUB_URL)
    if token:
        return ValencyHubCliPublisher(
            token,
            hub_url=hub_url,
            timeout=float(valency_cfg.get("request_timeout", 60)),
            poll_timeout_s=float(valency_cfg.get("poll_timeout", 120)),
        )
    return ExportBundlePublisher(
        submit_url=str(valency_cfg.get("submit_url") or f"{hub_url.rstrip('/')}/submit")
    )
