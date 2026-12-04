"""Standalone unit tests for skyportal.utils.transient_diagnostics.

These tests exercise the general-purpose transient diagnostic utilities directly
without importing any Valency-specific modules.
"""

from __future__ import annotations

import math

import pytest

from skyportal.utils.transient_diagnostics import (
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

_C_CGS = 2.99792458e10
_H_CGS = 6.62607015e-27
_KB_CGS = 1.380649e-16

_BANDPASS_TABLE = {
    "uvot::uvw2": (2030.0, 2.7),
    "uvot::uvm2": (2231.0, 2.9),
    "uvot::uvw1": (2634.0, 2.1),
    "ztfg": (4770.0, 1.2),
    "ztfr": (6231.0, 0.85),
    "swiftxrt": (_C_CGS / 4.835978e17 * 1e8, 0.0),
    "radio-6GHz": (_C_CGS / 6e9 * 1e8, 0.0),
    "radio-15GHz": (_C_CGS / 15e9 * 1e8, 0.0),
    "radio-33GHz": (_C_CGS / 33e9 * 1e8, 0.0),
    "radio-100GHz": (_C_CGS / 100e9 * 1e8, 0.0),
    "radio-200GHz": (_C_CGS / 200e9 * 1e8, 0.0),
}


def _resolve_bandpass(filt: str) -> tuple[float, float] | None:
    return _BANDPASS_TABLE.get(filt)


def _classify_regime(filt: str) -> str:
    fl = filt.lower()
    if "xrt" in fl:
        return "xray"
    if "radio" in fl:
        return "radio"
    return "optical"


def _phot_flux_cgs(p: dict) -> tuple[float | None, float | None, bool]:
    mag = p.get("mag")
    lim = p.get("limiting_mag")
    if mag is not None:
        f_nu = 10.0 ** (-0.4 * (float(mag) + 48.6))
        err_mag = float(p.get("magerr") or 0.1)
        f_err = f_nu * err_mag * (math.log(10.0) / 2.5)
        return f_nu, f_err, False
    if lim is not None:
        f_nu = 10.0 ** (-0.4 * (float(lim) + 48.6))
        return f_nu, None, True
    return None, None, False


def _fit_single_bb(
    rest_freqs_hz: list[float], l_nu_vals: list[float], l_nu_errs: list[float]
) -> dict | None:
    """Minimal Planck fitter in (T, R) for standalone blackbody evolution tests."""
    import numpy as np
    from scipy.optimize import least_squares

    nu = np.asarray(rest_freqs_hz, dtype=float)
    y = np.asarray(l_nu_vals, dtype=float)
    s = np.maximum(np.asarray(l_nu_errs, dtype=float), 0.05 * np.abs(y))

    def _resid(params: np.ndarray) -> np.ndarray:
        t_k = 10.0 ** params[0]
        r_cm = 10.0 ** params[1]
        x = np.clip((_H_CGS * nu) / (_KB_CGS * t_k), 1e-6, 700.0)
        b_nu = (2.0 * _H_CGS * (nu**3) / (_C_CGS**2)) / np.expm1(x)
        model = 4.0 * (math.pi**2) * (r_cm**2) * b_nu
        return (model - y) / s

    res = least_squares(_resid, x0=[4.25, 15.0], bounds=([3.3, 13.0], [5.3, 17.5]))
    if not res.success:
        return None
    t_k = 10.0 ** float(res.x[0])
    r_cm = 10.0 ** float(res.x[1])
    l_bol = 4.0 * math.pi * (r_cm**2) * 5.670374419e-5 * (t_k**4)
    dof = max(len(nu) - 2, 1)
    rchi2 = float(np.sum(res.fun**2)) / dof
    return {
        "temperature_k": t_k,
        "temperature_err_k": 0.05 * t_k,
        "radius_cm": r_cm,
        "radius_err_cm": 0.05 * r_cm,
        "luminosity_bol_erg_s": l_bol,
        "reduced_chi2": rchi2,
        "n_bands": len(nu),
    }


def test_spec_metadata_helpers_and_uv_optical_separation():
    """Nested SkyPortal instrument dicts parse cleanly and UV/optical spectra split properly."""
    keck_spec = {
        "id": 1,
        "instrument": {
            "id": 3,
            "name": "LRIS",
            "telescope": {"id": 62, "name": "Keck I 10m"},
        },
        "observed_at": "2024-07-02T05:00:00",
        "wavelengths": [3500.0 + 10.0 * i for i in range(400)],
        "fluxes": [1e-16] * 400,
    }
    cos_spec = {
        "id": 2,
        "instrument_name": "COS",
        "observed_at": "2024-07-10T05:00:00",
        "wavelengths": [1150.0 + 3.0 * i for i in range(400)],
        "fluxes": [2e-15 * ((1150.0 + 3.0 * i) / 1500.0) ** -2.0 for i in range(400)],
    }

    assert spec_instrument_name(keck_spec) == "LRIS"
    assert spec_telescope_name(keck_spec) == "Keck I 10m"

    opt, uv = select_optical_and_uv_spectra(
        [
            (keck_spec, list(zip(keck_spec["wavelengths"], keck_spec["fluxes"]))),
            (cos_spec, list(zip(cos_spec["wavelengths"], cos_spec["fluxes"]))),
        ]
    )
    assert [s["id"] for s, _ in opt] == [1]
    assert [s["id"] for s, _ in uv] == [2]

    uv_png = render_uv_spectrum_png("ZTF24uv1", [keck_spec, cos_spec], redshift=0.0868)
    assert uv_png is not None and uv_png[:8] == b"\x89PNG\r\n\x1a\n"


def test_outburst_filtering_and_characteristic_duration():
    """Pre-flare forced-photometry noise spikes are filtered while preserving t_1/2."""
    dets = [
        {"mjd": 58522.5, "mag": 21.5, "magerr": 0.35, "filter": "ztfr", "origin": "fp"},
        {"mjd": 59309.2, "mag": 21.4, "magerr": 0.32, "filter": "ztfg", "origin": "fp"},
        {"mjd": 59504.5, "mag": 18.2, "magerr": 0.25, "filter": "ztfr", "origin": "fp"},
    ]
    for dt in range(-30, 95, 5):
        dets.append(
            {
                "mjd": 60500.0 + dt,
                "mag": round(18.0 + 0.75 * ((dt / 30.0) ** 2), 3),
                "magerr": 0.06,
                "filter": "ztfg",
            }
        )

    kept, n_filtered = filter_outburst_detections(dets, [])
    assert n_filtered == 3
    assert min(d["mjd"] for d in kept) == pytest.approx(60470.0, abs=0.5)

    cd = compute_characteristic_duration(kept, redshift=0.20)
    assert cd is not None
    assert cd["t_half_obs_days"] == pytest.approx(60.0, rel=0.15)
    assert cd["t_half_rest_days"] == pytest.approx(50.0, rel=0.15)


def test_boom_thermal_blackbody_evolution_and_substructure():
    """BOOM thermal extraction, multi-epoch BB evolution (with E_rad & v_ph), and substructure detection."""
    z = 0.19
    dl_mpc = 950.0
    dl_cm = dl_mpc * 3.0856775814913673e24

    def _bb_mag(wave_a: float, temp_k: float, r_cm: float) -> float:
        nu_rest = (_C_CGS / (wave_a * 1e-8)) * (1.0 + z)
        x = (_H_CGS * nu_rest) / (_KB_CGS * temp_k)
        b_nu = (2.0 * _H_CGS * (nu_rest**3) / (_C_CGS**2)) / math.expm1(x)
        l_nu = 4.0 * (math.pi**2) * (r_cm**2) * b_nu
        f_nu = l_nu * (1.0 + z) / (4.0 * math.pi * (dl_cm**2))
        return -2.5 * math.log10(f_nu) - 48.6

    boom = extract_boom_thermal_features(
        annotations=[
            {
                "origin": "boom:lightcurve_fitting",
                "data": {
                    "thermal_log_temp_peak": 4.30,
                    "thermal_cooling_rate": -0.0004,
                    "thermal_chi2": 1.2,
                },
            }
        ]
    )
    assert boom is not None
    assert boom["temp_peak_k"] == pytest.approx(19952.6, rel=0.02)

    schedule = [
        (60462.0, 19.5, None),
        (60465.0, 20.4, None),
        (60469.0, 21.3, None),
        (60485.0, 19.6, None),
        (60495.0, 18.6, None),
        (60505.0, 18.0, (20000.0, 2.0e15)),
        (60520.0, 18.2, (19500.0, 1.8e15)),
        (60550.0, 18.7, None),
        (60600.0, 19.3, (18000.0, 1.3e15)),
        (60720.0, 21.2, None),
        (60750.0, 21.3, None),
        (60810.0, 20.2, None),
        (60830.0, 20.1, None),
    ]
    uv_bands = [
        ("uvot::uvw2", 2030.0),
        ("uvot::uvm2", 2231.0),
        ("uvot::uvw1", 2634.0),
        ("ztfg", 4770.0),
        ("ztfr", 6231.0),
    ]
    dets = []
    for mjd, g_mag, bb_spec in schedule:
        dets.append({"mjd": mjd, "mag": g_mag, "magerr": 0.06, "filter": "ztfg"})
        if bb_spec is not None:
            t_k, r_cm = bb_spec
            for filt, wa in uv_bands:
                if filt == "ztfg":
                    continue
                dets.append(
                    {
                        "mjd": mjd + 0.1,
                        "mag": round(_bb_mag(wa, t_k, r_cm), 3),
                        "magerr": 0.06,
                        "filter": filt,
                    }
                )

    bb_evo = compute_blackbody_evolution(
        dets,
        redshift=z,
        dl_mpc=dl_mpc,
        ebv=0.0,
        t0_mjd=60462.0,
        resolve_bandpass=_resolve_bandpass,
        fit_single_bb=_fit_single_bb,
        boom_thermal=boom,
    )
    assert bb_evo is not None
    assert bb_evo["n_uv_epochs"] >= 3
    assert bb_evo["n_fixed_tbb_epochs"] >= 2
    assert bb_evo["peak_temperature_k"] == pytest.approx(20000.0, rel=0.20)
    assert (
        bb_evo["radiated_energy_erg"] is not None
        and bb_evo["radiated_energy_erg"] > 1e50
    )

    sub = detect_lightcurve_substructure(
        dets,
        redshift=z,
        ebv=0.0,
        t0_mjd=60462.0,
        resolve_bandpass=_resolve_bandpass,
    )
    assert sub is not None
    assert sub["precursor"] is not None
    assert sub["precursor"]["significance_sigma"] >= 3.0
    assert sub["rebrightening"] is not None
    assert sub["rebrightening"]["amplitude_mag"] >= 0.8

    bb_png = render_blackbody_evolution_png("ZTF24bb1", bb_evo)
    pre_png = render_precursor_flux_png(
        "ZTF24bb1",
        dets,
        sub,
        redshift=z,
        ebv=0.0,
        t0_mjd=60462.0,
        resolve_bandpass=_resolve_bandpass,
    )
    assert bb_png is not None and bb_png[:8] == b"\x89PNG\r\n\x1a\n"
    assert pre_png is not None and pre_png[:8] == b"\x89PNG\r\n\x1a\n"


def test_transient_spectroscopy_nuclear_vs_sf_host_and_late_double_peaked_emission():
    """Host+BB decomposition distinguishes nuclear TDE hosts from offset SF hosts and finds double peaks."""
    z = 0.0868
    c_km_s = 299792.458
    w_rest = [3400.0 + 5.0 * i for i in range(900)]
    w_obs = [w * (1.0 + z) for w in w_rest]

    def _gauss(w: float, center: float, sig: float, amp: float) -> float:
        return amp * math.exp(-0.5 * ((w - center) / sig) ** 2)

    # 1. Nuclear passive host + blue Planck continuum -> featureless & radiative AGN ruled out.
    def _bb_flam(w: float, t_k: float) -> float:
        x = 1.438776877e8 / (w * t_k)
        xp = 1.438776877e8 / (5000.0 * t_k)
        return math.exp(
            -5.0 * math.log(w / 5000.0)
            - math.log(math.expm1(x))
            + math.log(math.expm1(xp))
        )

    host_passive = [1e-16 * ((w / 5000.0) ** 0.7) for w in w_rest]
    nuclear_specs = [
        {
            "id": 1,
            "instrument_name": "LRIS",
            "observed_at": "2024-07-02T05:00:00",
            "wavelengths": w_obs,
            "fluxes": [
                h + 1.2e-16 * _bb_flam(w, 20000.0) for h, w in zip(host_passive, w_rest)
            ],
        },
        {
            "id": 2,
            "instrument_name": "KAST",
            "observed_at": "2024-08-28T05:00:00",
            "wavelengths": w_obs,
            "fluxes": [
                h + 0.6e-16 * _bb_flam(w, 18000.0) for h, w in zip(host_passive, w_rest)
            ],
        },
        {
            "id": 3,
            "instrument_name": "LRIS",
            "observed_at": "2025-06-01T05:00:00",
            "wavelengths": w_obs,
            "fluxes": host_passive,
        },
    ]
    nuc_res = analyze_transient_spectroscopy(
        nuclear_specs,
        redshift=z,
        dl_mpc=400.0,
        first_mjd=60430.0,
        ebv=0.02,
        annotations=[{"origin": "allwise", "data": {"w1mpro": 14.28, "w2mpro": 13.99}}],
        is_nuclear_or_tde=True,
    )
    assert nuc_res is not None
    assert nuc_res["is_featureless"] is True
    assert nuc_res["oiii_5007_detected"] is False
    assert nuc_res["radiative_agn_ruled_out"] is True
    host_png = render_host_decomposition_png("ZTF24nuc1", nuc_res)
    assert host_png is not None and host_png[:8] == b"\x89PNG\r\n\x1a\n"

    # 2. Offset FBOT star-forming host -> AGN test skipped; Balmer A_V & O3N2 metallicity computed.
    sf_flux = [
        1e-16
        * (
            1.0
            + _gauss(w, 4861.3, 2.2, 0.50)
            + _gauss(w, 5006.8, 2.2, 1.40)
            + _gauss(w, 6562.8, 2.5, 1.75)
            + _gauss(w, 6583.5, 2.5, 0.45)
        )
        for w in w_rest
    ]
    sf_res = analyze_transient_spectroscopy(
        [
            {
                "id": 3,
                "instrument_name": "KCWI",
                "observed_at": "2025-01-01T10:00:00",
                "wavelengths": w_obs,
                "fluxes": sf_flux,
            }
        ],
        redshift=z,
        dl_mpc=400.0,
        first_mjd=60578.0,
        ebv=0.026,
        is_nuclear_or_tde=False,
    )
    assert sf_res is not None
    assert sf_res["is_nuclear_or_tde"] is False
    assert sf_res["radiative_agn_ruled_out"] is None
    assert sf_res["host_star_formation"] is not None
    assert "Halpha" in sf_res["host_star_formation"]["lines_detected"]
    assert sf_res["host_star_formation"]["balmer_av_mag"] is not None
    assert sf_res["host_star_formation"]["metallicity_12_log_oh_o3n2"] is not None

    # 3. Late-time double-peaked Halpha (0 & -6600 km/s) + He I 5876.
    ha_blue = 6562.8 * (1.0 - 6600.0 / c_km_s)
    late_flux = [
        1e-16
        * (
            1.0
            + _gauss(w, 6562.8, 20.0, 0.35)
            + _gauss(w, ha_blue, 20.0, 0.32)
            + _gauss(w, 5875.6 * (1.0 - 6600.0 / c_km_s), 18.0, 0.25)
        )
        for w in w_rest
    ]
    lep = analyze_late_emission_profiles(
        [
            {
                "id": 4,
                "instrument_name": "LRIS",
                "observed_at": "2024-11-08T10:00:00",
                "wavelengths": w_obs,
                "fluxes": late_flux,
            },
            {
                "id": 5,
                "instrument_name": "FORS2_VLT",
                "observed_at": "2024-11-21T10:00:00",
                "wavelengths": w_obs,
                "fluxes": late_flux,
            },
        ],
        redshift=z,
        first_mjd=60578.44,
    )
    assert lep is not None
    ha = next(line for line in lep["lines"] if line["line"] == "Halpha")
    assert ha["double_peaked"] is True
    assert ha["velocity_separation_km_s"] == pytest.approx(6600.0, abs=600.0)
    lep_png = render_late_emission_profiles_png("ZTF24wpp1", lep)
    assert lep_png is not None and lep_png[:8] == b"\x89PNG\r\n\x1a\n"


def test_smbh_xray_radio_ssa_and_bimodality():
    """SMBH scaling, rapid X-ray variability, radio SSA shock evolution, and bimodality test."""
    smbh = compute_smbh_diagnostics(
        host_properties={
            "sigma_star_km_s": 230.5,
            "sigma_star_err_km_s": 19.8,
            "log_m_gal": 11.39,
        },
        peak_l_bol_erg_s=3.0e44,
    )
    assert smbh is not None
    assert smbh["log_mbh_sigma"] == pytest.approx(8.76, abs=0.02)
    assert smbh["log_mbh_mgal"] == pytest.approx(8.81, abs=0.02)
    assert smbh["exceeds_schwarzschild_hills_mass"] is True

    def _xray_mag(nu_f_nu_cgs: float) -> float:
        return -2.5 * math.log10(nu_f_nu_cgs / 4.835978e17) - 48.6

    xr_phot = [
        {
            "mjd": 60510.00,
            "mag": _xray_mag(5.0e-13),
            "magerr": 0.12,
            "filter": "swiftxrt",
            "photon_index": 2.1,
        },
        {
            "mjd": 60510.08,
            "mag": _xray_mag(1.6e-12),
            "magerr": 0.12,
            "filter": "swiftxrt",
            "photon_index": 2.0,
        },
        {
            "mjd": 60520.0,
            "mag": None,
            "limiting_mag": 21.8,
            "filter": "radio-6GHz",
        },
    ]
    xr = compute_xray_radio_diagnostics(
        xr_phot,
        redshift=0.2045,
        dl_mpc=1025.0,
        smbh=smbh,
        classify_regime=_classify_regime,
        resolve_bandpass=_resolve_bandpass,
        phot_flux_cgs=_phot_flux_cgs,
    )
    assert xr is not None
    assert xr["xray_variability"]["min_dt_rest_hours"] < 2.5
    assert xr["xray_variability"]["r_x_upper_limit_rg"] < 15.0
    assert xr["xray_spectral_state"]["state"] == "hard/coronal"
    assert xr["radio_jet_constraints"]["j1644_like_jet_disfavored"] is True

    # Multi-epoch Chevalier SSA radio evolution.
    z_fbot = 0.0868

    def _mjy_to_ab(f_mjy: float) -> float:
        return -2.5 * math.log10(f_mjy * 1e-26) - 48.6

    def _ssa_mjy(nu_ghz: float, nup: float, fp: float) -> float:
        return (
            fp
            * (((nu_ghz / nup) ** -3.0 + (nu_ghz / nup) ** 1.5) ** (-1.0 / 1.5))
            * (2.0 ** (1.0 / 1.5))
        )

    ssa_phot = []
    for dt_obs, nup, fp in ((33.0, 55.0, 1.8), (72.0, 18.0, 1.7)):
        for nu in (6.0, 15.0, 33.0, 100.0, 200.0):
            ssa_phot.append(
                {
                    "mjd": 60578.44 + dt_obs,
                    "mag": _mjy_to_ab(_ssa_mjy(nu * (1.0 + z_fbot), nup, fp)),
                    "magerr": 0.08,
                    "filter": f"radio-{nu:.0f}GHz",
                }
            )

    ssa = compute_radio_ssa_evolution(
        ssa_phot,
        redshift=z_fbot,
        dl_mpc=400.0,
        t0_mjd=60578.44,
        classify_regime=_classify_regime,
        resolve_bandpass=_resolve_bandpass,
        phot_flux_cgs=_phot_flux_cgs,
    )
    assert ssa is not None
    assert ssa["n_epochs"] == 2
    assert 0.05 <= ssa["median_beta_sh"] <= 0.6
    assert ssa["csm_density_slope_s"] is not None and ssa["csm_density_slope_s"] > 1.0

    # Bimodality bootstrap + population plot rendering.
    bim = run_bimodality_bootstrap(
        [43.2, 43.3, 43.4, 43.5, 44.8, 44.9, 45.0, 45.1, 45.2]
    )
    assert bim["is_bimodal"] is True
    pop_png = render_tde_population_png(
        [
            {
                "label": "AT 2024kmq",
                "log_l_bb": 44.7,
                "log_r_bb": 15.25,
                "t_bb": 20000.0,
            },
            {
                "label": "AT 2024lhc",
                "log_l_bb": 44.4,
                "log_r_bb": 15.0,
                "t_bb": 21000.0,
            },
        ]
    )
    assert pop_png is not None and pop_png[:8] == b"\x89PNG\r\n\x1a\n"
