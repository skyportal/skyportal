"""Shared save-as-source machinery for broker providers.

Turning a broker alert/object into an skyportal Obj + Source + photometry is
survey-dependent (zeropoint, instrument, stream), not broker-dependent — every
provider that yields a standard alert object (candidate + prv_candidates /
prv_nondetections / fp_hists, with psfFlux/band/jd) shares this exact logic. A
provider's ``save_as_source`` should fetch the object and delegate here.
"""

from baselayer.log import make_log

log = make_log("broker/save")

# AB zeropoint per survey: flux in nJy is scaled to Jy and takes 8.9, and
# magnitudes are converted against the same zeropoint.
ZP_PER_SURVEY = {
    "LSST": 8.9,
    "ZTF": 8.9,
    "WINTER": 8.9,
    "DECAM": 8.9,
    "ARGUS": 8.9,
    "ASKAP": 8.9,
    "ROMAN": 8.9,
    "JWST": 8.9,
}

# Surveys whose filters are not named <survey><band>. Keys are normalized bands,
# so any survey prefix is already stripped. An unmapped band raises rather than
# storing a point under a filter that would misreport it. WINTER has no k filter.
BAND_TO_FILTER_PER_SURVEY = {
    "WINTER": {"y": "desy", "j": "2massj", "h": "2massh"},
    "DECAM": {
        "u": "sdssu",
        "g": "desg",
        "r": "desr",
        "i": "desi",
        "z": "desz",
        "y": "desy",
    },
    "ASKAP": {
        "askap-855mhz": "askap-855MHz",
        "askap-887mhz": "askap-887MHz",
        "askap-943mhz": "askap-943MHz",
        "askap-1367mhz": "askap-1367MHz",
        "askap-1655mhz": "askap-1655MHz",
    },
    "ROMAN": {
        band: band
        for band in ("f062", "f087", "f106", "f129", "f146", "f158", "f184", "f213")
    },
    # NIRCam's wide and medium bands.
    "JWST": {
        band: band
        for band in (
            "f070w",
            "f090w",
            "f115w",
            "f140m",
            "f150w",
            "f162m",
            "f182m",
            "f200w",
            "f210m",
            "f250m",
            "f277w",
            "f300m",
            "f335m",
            "f356w",
            "f360m",
            "f410m",
            "f430m",
            "f444w",
            "f460m",
            "f480m",
        )
    },
}

# A "detection" must clear this S/N unless a Filter's criteria override it. Broker
# science topics/filters are often broad, so a Filter can carry an extra criteria
# gate (see _passes_criteria) that alerts must satisfy before becoming Candidates.
_DEFAULT_MIN_SNR = 5.0
# sigma_mag = 2.5/ln(10) / SNR, so SNR = (2.5/ln(10)) / sigma_mag in mag space.
_MAG_SNR_CONST = 1.0857362
# ZTF isdiffpos values marking a negative subtraction (ALeRCE sends -1).
_NEGATIVE_DIFFPOS = {"f", "0", "-1", "false"}

# Default cone radius (arcsec) for the positional junk-group auto-save skip when a
# filter sets ignore-groups but no explicit `autoSaveIgnoreRadius`. Set 0 to skip
# only on an exact obj match.
_DEFAULT_IGNORE_RADIUS_ARCSEC = 2.0


def _point_snr(p):
    """S/N of a photometry point, handling both flux-space (psfFlux/psfFluxErr,
    e.g. BOOM/LSST) and mag-space (magpsf/sigmapsf, e.g. Fink ZTF) normalizations.
    Returns None for a non-detection / upper limit (no usable flux or error)."""
    flux, flux_err = p.get("psfFlux"), p.get("psfFluxErr")
    if flux is not None and flux_err:
        return abs(flux) / flux_err
    mag, mag_err = p.get("magpsf"), p.get("sigmapsf")
    if mag is not None and mag_err:
        return _MAG_SNR_CONST / mag_err
    return None


def _normalize_band(band):
    """Collapse survey-prefixed band names to a bare filter letter so per-band
    criteria are provider-agnostic (``ztfg`` -> ``g``, ``g`` -> ``g``)."""
    b = str(band or "").lower()
    for prefix in ("ztf", "lsst", "atlas", "winter", "decam", "argus", "roman", "jwst"):
        if b.startswith(prefix) and len(b) > len(prefix):
            return b[len(prefix) :].lstrip("_")
    return b


def _filter_name(survey, band):
    # The SkyPortal filter a band belongs to, <survey><band> unless mapped.
    normalized = _normalize_band(band)
    mapping = BAND_TO_FILTER_PER_SURVEY.get(survey)
    if mapping is None:
        return f"{survey.lower()}{normalized}"
    name = mapping.get(normalized)
    if name is None:
        raise ValueError(f"No filter configured for survey '{survey}' band '{band}'.")
    return name


def _passes_criteria(data, criteria):
    """Whether an alert satisfies a Filter's optional ingestion ``criteria``
    (stored in ``Filter.altdata['criteria']``). An absent/empty block passes, so
    existing filters are unaffected. Supported keys:

      * ``min_snr`` (default 5): S/N a point needs to count as a detection.
      * ``min_detections`` (default 1): total qualifying detections.
      * ``min_detections_per_band``: ``{band: n}`` (bands normalized, e.g. ``g``).
      * ``min_time_baseline``: min days between first and last qualifying detection.
    """
    if not criteria:
        return True
    min_snr = float(criteria.get("min_snr", _DEFAULT_MIN_SNR))
    detections = [
        p
        for p in (data.get("prv_candidates") or [])
        if (snr := _point_snr(p)) is not None and snr >= min_snr
    ]
    if len(detections) < int(criteria.get("min_detections", 1)):
        return False
    per_band = criteria.get("min_detections_per_band") or {}
    if per_band:
        from collections import Counter

        counts = Counter(_normalize_band(p.get("band")) for p in detections)
        for band, need in per_band.items():
            if counts.get(_normalize_band(band), 0) < int(need):
                return False
    min_baseline = criteria.get("min_time_baseline")
    if min_baseline is not None:
        jds = [p.get("jd") for p in detections if p.get("jd") is not None]
        if len(jds) < 2 or (max(jds) - min(jds)) < float(min_baseline):
            return False
    return True


async def _filters_passing_criteria(session, filter_ids, data):
    """Subset of ``filter_ids`` whose Filter criteria the alert satisfies (a
    filter with no criteria always passes)."""
    import sqlalchemy as sa

    from ..models import Filter

    rows = (
        await session.scalars(sa.select(Filter).where(Filter.id.in_(filter_ids)))
    ).all()
    criteria_by_id = {f.id: (f.altdata or {}).get("criteria") for f in rows}
    return [
        fid for fid in filter_ids if _passes_criteria(data, criteria_by_id.get(fid))
    ]


async def programid_to_stream_ids(session):
    """Map (survey, programid) -> [stream_id] from each Stream's altdata."""
    import sqlalchemy as sa

    from ..models import Stream

    streams = (await session.scalars(sa.select(Stream))).all()
    mapper: dict = {}
    for stream in streams:
        altdata = stream.altdata or {}
        if "collection" not in altdata or "selector" not in altdata:
            continue
        key = (altdata["collection"].split("_")[0], max(altdata["selector"]))
        mapper.setdefault(key, []).append(stream.id)
    return mapper


async def get_or_create_obj(session, obj_id, **columns):
    import astropy.units as u
    import healpix_alchemy as ha
    import sqlalchemy as sa
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from ..models import Obj

    if columns.get("ra") is not None and columns.get("dec") is not None:
        columns["healpix"] = ha.constants.HPX.lonlat_to_healpix(
            columns["ra"] * u.deg, columns["dec"] * u.deg
        )
    inserted = await session.scalar(
        pg_insert(Obj)
        .values(id=obj_id, **columns)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(Obj.id)
    )
    obj = await session.scalar(sa.select(Obj).where(Obj.id == obj_id))
    return obj, inserted is not None


# Transaction-scoped only: pgbouncer pools connections per transaction.
async def xact_lock(session, key):
    import sqlalchemy as sa

    await session.execute(
        sa.select(sa.func.pg_advisory_xact_lock(sa.func.hashtextextended(key, 0)))
    )


# Always the last lock of its transaction, after any object lock, so none can deadlock.
SUPER_OBJ_LOCK = "super_objs"


async def add_source(session, **columns):
    import sqlalchemy as sa

    from ..models import Source

    try:
        async with session.begin_nested():
            # obj_id, not obj=: rolling back would expire the Obj (MissingGreenlet).
            session.add(Source(**columns))
            await session.flush()
    except sa.exc.IntegrityError as e:
        if "sources_forward_ind" not in str(e.orig):
            raise
        return False
    return True


def build_photometry_groups(object_id, survey, data, instrument_id, programid2streamid):
    """Transform a standard alert object's photometry arrays into per-(survey,
    programid) groups in skyportal units, keyed by the stream that gates them.

    Pure (no I/O), so the persisting path and the read-only passthrough
    (``_photometry.py``) share one transform and cannot drift: what a
    passthrough displays is exactly what a save would have written.
    """
    import numpy as np

    from ..models.photometry import ALERT_STACK_ORIGIN

    zp = ZP_PER_SURVEY.get(survey)
    if zp is None:
        raise ValueError(f"No zeropoint configured for survey '{survey}'.")

    photometry_data: dict = {}
    # Dedup on Photometry's unique columns: ON CONFLICT cannot resolve duplicates within one INSERT.
    seen: set = set()
    for array_name in ["prv_candidates", "fp_hists", "prv_nondetections"]:
        # Forced photometry is separated by origin so it can be shown or hidden
        # on its own; everything else keeps the default origin.
        origin = "fp" if array_name == "fp_hists" else None
        for phot in data.get(array_name) or []:
            jd, band = phot.get("jd"), phot.get("band")
            if jd is None or band is None:
                continue

            # Flux space (psfFlux, e.g. BOOM/babamul) or magnitude space
            # (magpsf, e.g. Lasair) — a source is homogeneous either way.
            flux_err = phot.get("psfFluxErr")
            if flux_err is not None:
                flux = phot.get("psfFlux")
                flux_err *= 1e-9
                if flux is not None and not np.isnan(flux):
                    # Stored as measured, however faint: Photometry.mag already
                    # yields null (an upper limit) for a flux that is not
                    # positive, so a real but low-significance point stays a
                    # detection here instead of being flattened into a limit.
                    flux *= 1e-9
                columns = {"flux": flux, "fluxerr": flux_err, "zp": zp}
            elif phot.get("magpsf") is not None and phot.get("sigmapsf") is not None:
                # Magnitude space (e.g. Lasair): convert to flux with the survey
                # zeropoint so it flows through the flux path (skyportal's mag path
                # also requires a limiting_mag, which these brokers don't provide).
                # mag = -2.5*log10(flux) + zp, so flux = 10**(-0.4*(mag - zp)).
                mag, magerr = phot["magpsf"], phot["sigmapsf"]
                flux = 10.0 ** (-0.4 * (mag - zp))
                flux_err = flux * magerr * 0.9210340371976184  # ln(10)/2.5
                # magpsf is the magnitude of |flux|; a negative subtraction
                # (science fainter than reference) is a negative flux.
                if str(phot.get("isdiffpos")).strip().lower() in _NEGATIVE_DIFFPOS:
                    flux = -flux
                columns = {"flux": flux, "fluxerr": flux_err, "zp": zp}
            else:
                continue

            programid = phot.get("programid", 1) if survey == "ZTF" else 1
            key = (survey, programid)
            lane = phot.get("lane")
            point_origin = ALERT_STACK_ORIGIN if lane and origin else lane or origin

            epoch = (key, point_origin, round(jd - 2400000.5, 8), _normalize_band(band))
            if epoch in seen:
                continue
            seen.add(epoch)
            if key not in photometry_data:
                stream_ids = programid2streamid.get(key)
                if not stream_ids:
                    continue
                photometry_data[key] = {
                    "obj_id": object_id,
                    "stream_ids": stream_ids,
                    "instrument_id": instrument_id,
                    "mjd": [],
                    "filter": [],
                    # Per point, so forced photometry keeps its own origin
                    # without splitting the stream group it belongs to.
                    "origin": [],
                    "magsys": [],
                    "ra": [],
                    "dec": [],
                    # SSO geometry per point (rh/delta/phase) for the outburst
                    # statistic; populated from phot["sso"] when BOOM stamped it,
                    # else left null. `candid` is the alert this point came from,
                    # which is what the broker needs to hand back its cutouts.
                    # Pruned below if nothing was stamped.
                    "altdata": {"rh": [], "delta": [], "phase": [], "candid": []},
                    **{col: [] for col in columns},
                }
            pd = photometry_data[key]
            pd["mjd"].append(jd - 2400000.5)
            pd["filter"].append(_filter_name(survey, band))
            pd["origin"].append(point_origin)
            pd["magsys"].append("ab")
            pd["ra"].append(phot.get("ra"))
            pd["dec"].append(phot.get("dec"))
            # Per-point so re-sends (update-mode upsert) stay idempotent: each
            # point always carries its own geometry, never a null that would wipe
            # a neighbour's. Contract names: helio_dist->rh, topo_dist->delta.
            psso = phot.get("sso") or {}
            pd["altdata"]["rh"].append(psso.get("helio_dist"))
            pd["altdata"]["delta"].append(psso.get("topo_dist"))
            pd["altdata"]["phase"].append(psso.get("phase_angle"))
            # Forced photometry has no alert behind it, so this stays null there
            # and the point simply offers no cutout.
            candid = phot.get("candid")
            pd["altdata"]["candid"].append(str(candid) if candid is not None else None)
            for col, value in columns.items():
                pd.setdefault(col, []).append(value)

    # Drop the geometry block for groups where nothing was stamped (all non-SSO
    # points), so the update-mode upsert never writes null altdata over other rows.
    for pd in photometry_data.values():
        ad = pd.get("altdata")
        if ad and not any(v is not None for arr in ad.values() for v in arr):
            del pd["altdata"]

    return photometry_data


async def _flip_stale_positive_points(session, pd):
    """Negate stored copies of pd's negative points that were saved with a positive flux."""
    from ..handlers.api.photometry import (
        find_duplicate_photometry,
        full_update_phot_stats,
        standardize_photometry_data,
    )

    negative = [i for i, f in enumerate(pd["flux"]) if f is not None and f < 0]
    if not negative:
        return
    columns = ("mjd", "filter", "origin", "magsys", "flux", "fluxerr", "zp")
    df, _ = await standardize_photometry_data(
        {
            "obj_id": pd["obj_id"],
            "instrument_id": pd["instrument_id"],
            **{c: [pd[c][i] for i in negative] for c in columns},
        },
        session,
    )
    stored_negative = {i for i, _ in await find_duplicate_photometry(session, df)}
    df["standardized_flux"] = -df["standardized_flux"]
    stale = [
        p
        for i, p in await find_duplicate_photometry(session, df)
        if i not in stored_negative
    ]
    if not stale:
        return
    for p in stale:
        p.flux = -p.flux
    await session.flush()
    await full_update_phot_stats(session, [pd["obj_id"]])


async def _ingest_object(
    data,
    survey,
    session,
    user,
    *,
    group_ids=None,
    filter_ids=None,
    passing_alert_id=None,
    cutouts=None,
    annotations_by_filter_id=None,
    share_group_ids=None,
):
    """Create/refresh an Obj for ``data`` (a standard alert object), attach it to
    groups (as a Source) and/or filters (as a Candidate), and ingest its
    photometry. Returns ``{"id": object_id}``.

    Shared by the interactive save-as-source path (``group_ids``) and the
    ingestion path (``filter_ids`` + ``passing_alert_id``).

    Parameters
    ----------
    data : dict
        Alert object with ``objectId``, ``candidate``, and any of
        ``prv_candidates`` / ``prv_nondetections`` / ``fp_hists``.
    survey : str
        "ZTF", "LSST", ... — selects the instrument, zeropoint, and stream.
    cutouts : dict, optional
        ``{cutoutScience, cutoutTemplate, cutoutDifference}`` FITS payloads, if
        the provider supplies them, rendered into science/template/diff thumbnails.
    annotations_by_filter_id : dict, optional
        Maps a skyportal Filter id to the annotation data its pipeline produced,
        written as a filter annotation (origin ``"{group}:{filter}"``) on the obj.
    share_group_ids : list of int, optional
        Groups that can read the ingested photometry, without saving the obj to
        them as a Source.
    """
    import conesearch_alchemy as ca
    import sqlalchemy as sa
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.orm import joinedload

    from baselayer.app.models import utcnow

    from ..handlers.api.photometry import add_external_photometry
    from ..models import (
        Annotation,
        Candidate,
        Comment,
        Filter,
        Group,
        GroupAnnotation,
        Instrument,
        Obj,
        Source,
        User,
    )
    from ..utils.data_access import (
        any_group_auto_publishes,
        auto_source_publishing_async,
    )
    from ..utils.naive_datetime import utcnow_naive
    from ..utils.survey import instrument_name

    object_id = data["objectId"]
    cand = data.get("candidate") or {}
    # An Obj with no position is unreachable: no cone search, localization or
    # galactic coordinate can be computed from it.
    if cand.get("ra") is None or cand.get("dec") is None:
        raise ValueError(f"Alert for {object_id} carries no sky position.")
    saved_group_ids = []  # groups this call newly saves to (for auto-publish)
    autosave_comments = []  # (group_id, text, saver_id) to post after auto-save
    group_saver_id = {}  # group_id -> user id the auto-actions run under

    # Ingestion criteria gate: drop the alert against filters whose extra criteria
    # it fails. If nothing survives and this isn't an interactive save (group_ids),
    # skip before writing any Obj/Candidate/photometry.
    if filter_ids:
        filter_ids = await _filters_passing_criteria(session, filter_ids, data)
        if not filter_ids and not group_ids:
            return {"id": object_id}

    instrument_id = await session.scalar(
        sa.select(Instrument.id).where(Instrument.name == instrument_name(survey))
    )
    if instrument_id is None:
        raise ValueError(
            f"Instrument '{instrument_name(survey)}' not found in the database."
        )

    programid2streamid = await programid_to_stream_ids(session)

    obj, created = await get_or_create_obj(
        session,
        object_id,
        ra=cand.get("ra"),
        dec=cand.get("dec"),
        ra_dis=cand.get("ra"),
        dec_dis=cand.get("dec"),
        score=cand.get("drb"),
        origin=survey,
    )

    # Save-as-source: attach to groups (only meaningful on first save).
    if group_ids:
        groups = (
            await session.scalars(sa.select(Group).where(Group.id.in_(group_ids)))
        ).all()
        if len(groups) != len(set(group_ids)):
            raise ValueError("Some group_ids do not exist or are not accessible.")
        if created:
            for g in groups:
                session.add(Source(obj=obj, group=g, saved_by_id=user.id))
                saved_group_ids.append(g.id)

    # Ingestion: register as a Candidate under each filter, deduped on the passing
    # alert (the same alert may be re-consumed).
    if filter_ids:
        await xact_lock(session, object_id)
        for fid in filter_ids:
            exists = await session.scalar(
                sa.select(Candidate).where(
                    Candidate.obj_id == object_id,
                    Candidate.filter_id == fid,
                    Candidate.passing_alert_id == passing_alert_id,
                )
            )
            if exists is None:
                session.add(
                    Candidate(
                        obj=obj,
                        filter_id=fid,
                        passed_at=utcnow_naive(),
                        passing_alert_id=passing_alert_id,
                        uploader_id=user.id,
                    )
                )

        # Auto-save the passing object to the filter's group. Skip if it's already
        # an active Source there or in a filter `autoSaveIgnoreGroupIds` (junk) --
        # by exact obj, and, when `autoSaveIgnoreRadius` (arcsec) is set, also by
        # position, so a junk duplicate (AGN / high-PM star with a new id) blocks it.
        autosave_filters = (
            await session.scalars(
                sa.select(Filter).where(Filter.id.in_(filter_ids), Filter.autosave)
            )
        ).all()
        for f in autosave_filters:
            altdata = f.altdata or {}
            ignore_group_ids = altdata.get("autoSaveIgnoreGroupIds") or []
            ignore_radius = altdata.get("autoSaveIgnoreRadius")
            if ignore_radius is None:
                ignore_radius = _DEFAULT_IGNORE_RADIUS_ARCSEC
            skip_conditions = [
                sa.and_(
                    Source.obj_id == object_id,
                    Source.group_id.in_([f.group_id, *ignore_group_ids]),
                )
            ]
            if (
                ignore_group_ids
                and ignore_radius
                and obj.ra is not None
                and obj.dec is not None
            ):
                skip_conditions.append(
                    sa.and_(
                        Source.group_id.in_(ignore_group_ids),
                        Obj.within(
                            ca.Point(ra=obj.ra, dec=obj.dec),
                            float(ignore_radius) / 3600.0,
                        ),
                    )
                )
            already = await session.scalar(
                sa.select(Source.id)
                .join(Obj, Obj.id == Source.obj_id)
                .where(Source.active.is_(True), sa.or_(*skip_conditions))
            )
            if already is None:
                # Attribute the save (and the comment/TNS actions below) to a
                # configured user if set, else the bot.
                saver_id = altdata.get("autoSaveSaverId") or user.id
                if not await add_source(
                    session, obj_id=object_id, group_id=f.group_id, saved_by_id=saver_id
                ):
                    continue
                saved_group_ids.append(f.group_id)
                group_saver_id[f.group_id] = saver_id
                comment_text = (altdata.get("autoSaveComment") or "").strip()
                if comment_text:
                    autosave_comments.append((f.group_id, comment_text, saver_id))

    # autoflush is off on skyportal's async session; flush so new Candidate rows
    # are visible to add_external_photometry's existence check.
    if created or filter_ids:
        await session.flush()

    # Attach each passing filter's annotation (origin "{group}:{filter}"), scoped to
    # the filter's group so its scanners can see it. Upsert on the (obj_id, origin)
    # unique key so a concurrent re-pass refreshes the data instead of raising and
    # rolling back the whole alert.
    annotated = {
        fid: annotations_by_filter_id[fid]
        for fid in filter_ids or []
        if (annotations_by_filter_id or {}).get(fid)
    }
    if annotated:
        filters = (
            await session.scalars(
                sa.select(Filter)
                .options(joinedload(Filter.group))
                .where(Filter.id.in_(annotated))
            )
        ).all()
        for filt in filters:
            # autoAnnotate defaults on; a filter can opt out of writing annotations.
            if (filt.altdata or {}).get("autoAnnotate", True) is False:
                continue
            group = filt.group
            # origin matches the legacy broker-plugin format so new annotations
            # group with the historical ones.
            group_name = (group.nickname or group.name) if group else None
            origin = f"{group_name}:{filt.name}"
            annotation_id = await session.scalar(
                pg_insert(Annotation)
                .values(
                    obj_id=object_id,
                    origin=origin,
                    data=annotated[filt.id],
                    author_id=user.id,
                )
                .on_conflict_do_update(
                    index_elements=["obj_id", "origin"],
                    set_={"data": annotated[filt.id], "modified": utcnow},
                    where=Annotation.author_id == user.id,
                )
                .returning(Annotation.id)
            )
            if annotation_id is not None and group is not None:
                await session.execute(
                    pg_insert(GroupAnnotation)
                    .values(group_id=group.id, annotation_id=annotation_id)
                    .on_conflict_do_nothing()
                )

    photometry_data = build_photometry_groups(
        object_id, survey, data, instrument_id, programid2streamid
    )

    # Whoever can see the object has to be able to see its light curve. With no
    # group_ids the only group on the photometry is the ingesting account's own
    # single-user group, so a scanner opens a new candidate to an empty plot --
    # invisible for objects ZTF has seen before, whose points come from
    # elsewhere too.
    photometry_group_ids = (
        set(saved_group_ids) | set(group_ids or []) | set(share_group_ids or [])
    )
    if filter_ids:
        photometry_group_ids.update(
            (
                await session.scalars(
                    sa.select(Filter.group_id).where(Filter.id.in_(filter_ids))
                )
            ).all()
        )

    mag_space = any(
        p.get("psfFluxErr") is None and p.get("magpsf") is not None
        for p in data.get("prv_candidates") or []
    )
    for pd in photometry_data.values():
        if pd["mjd"]:  # never post empty photometry (breaks JSON coercion)
            # Bulk ingestion must not inherit the sitewide default-share; keep
            # ingested photometry scoped to the object's stream/user groups.
            if photometry_group_ids:
                pd["group_ids"] = sorted(photometry_group_ids)
            try:
                if mag_space:
                    await _flip_stale_positive_points(session, pd)
                await add_external_photometry(
                    pd,
                    user,
                    session,
                    apply_default_share=False,
                    update_flux=not mag_space,
                )
            except Exception as e:
                log(f"Failed to add photometry for {object_id}: {e}")

    # Best-effort science/template/difference thumbnails if the provider gave us
    # the cutouts.
    if cutouts:
        try:
            from ._thumbnails import add_thumbnails

            await add_thumbnails(
                object_id, cutouts, survey, session, user_id=user.id, jd=cand.get("jd")
            )
        except Exception as e:
            log(f"Failed to add thumbnails for {object_id}: {e}")

    # Resolve the users the auto-actions run under (a configured saver, else the
    # bot) so the comment author and the TNS submitter match the saver -- e.g. so
    # TNS author lists come out right.
    actor_ids = {sid for sid in group_saver_id.values() if sid != user.id}
    user_by_id = {user.id: user}
    if actor_ids:
        for u in (
            await session.scalars(sa.select(User).where(User.id.in_(actor_ids)))
        ).all():
            user_by_id[u.id] = u

    # Post each filter's optional auto-save comment (mirrors Kowalski
    # autosave.comment), scoped to the filter's group, authored by the saver.
    if autosave_comments:
        groups_by_id = {
            g.id: g
            for g in (
                await session.scalars(
                    sa.select(Group).where(
                        Group.id.in_({gid for gid, _, _ in autosave_comments})
                    )
                )
            ).all()
        }
        for gid, text, saver_id in autosave_comments:
            g = groups_by_id.get(gid)
            session.add(
                Comment(
                    text=text,
                    obj_id=object_id,
                    author=user_by_id.get(saver_id, user),
                    groups=[g] if g else [],
                    bot=True,
                )
            )

    # BOOM saves Sources via the ORM, bypassing post_source's auto-publish hook;
    # fire it here so TNS/Hermes/TROVE/Public-page auto-publishers react to new saves.
    if saved_group_ids and await any_group_auto_publishes(session, saved_group_ids):
        publish_to = ["TNS", "Hermes", "TROVE", "Public page"]
        for gid in saved_group_ids:
            saver = user_by_id.get(group_saver_id.get(gid), user)
            # The submission lookup underneath reads the session's actor instead
            # of taking one, and ingestion runs on a plain session that carries
            # none unless it is set here.
            session.user_or_token = saver
            await auto_source_publishing_async(
                session=session,
                saver=saver,
                obj=obj,
                group_id=gid,
                publish_to=publish_to,
            )

    await session.commit()
    return {"id": object_id}


async def save_object_as_source(data, survey, session, user, group_ids, cutouts=None):
    """Interactive save: create an Obj + Source(s) under ``group_ids`` and ingest
    photometry. A provider's ``save_as_source`` delegates here."""
    return await _ingest_object(
        data, survey, session, user, group_ids=group_ids, cutouts=cutouts
    )


async def save_object_as_candidate(
    data,
    survey,
    session,
    user,
    filter_ids,
    passing_alert_id=None,
    cutouts=None,
    annotations_by_filter_id=None,
):
    """Ingestion save: create/refresh an Obj, register it as a Candidate under each
    of ``filter_ids`` (deduped on ``passing_alert_id``), and ingest photometry.

    ``annotations_by_filter_id`` maps a skyportal Filter id to the annotation data
    that filter's pipeline produced, written as a filter annotation on the obj."""
    return await _ingest_object(
        data,
        survey,
        session,
        user,
        filter_ids=filter_ids,
        passing_alert_id=passing_alert_id,
        cutouts=cutouts,
        annotations_by_filter_id=annotations_by_filter_id,
    )


async def save_object_photometry(
    data, survey, session, user, cutouts=None, share_group_ids=None
):
    """Ingest an Obj and its photometry only — no Candidate/Source. Used for a
    cross-survey match's counterpart obj, which is linked via a SuperObj rather
    than scanned as a candidate (no filter_ids/group_ids skips both gates), and
    for a GCN crossmatch match, which raises its own Candidate.

    ``share_group_ids`` are the groups that can read the photometry; without
    them only the stream's members and the ingesting user can."""
    return await _ingest_object(
        data,
        survey,
        session,
        user,
        cutouts=cutouts,
        share_group_ids=share_group_ids,
    )


def space_based_conflicts(obj_ids, other_ids, positions):
    """Pairs across ``obj_ids`` and ``other_ids`` that are both space-based and too
    far apart to be one source; ``positions`` maps obj id to (ra, dec)."""
    from ..utils.calculations import great_circle_distance
    from ..utils.survey import match_radius_arcsec

    conflicts = []
    for a in obj_ids:
        for b in other_ids:
            if a == b or a not in positions or b not in positions:
                continue
            separation = great_circle_distance(*positions[a], *positions[b]) * 3600
            if separation > match_radius_arcsec(a, b, float("inf")):
                conflicts.append((a, b, separation))
    return conflicts


async def associate_super_obj(session, obj_id, associated_obj_ids):
    """Group ``obj_id`` and ``associated_obj_ids`` under one SuperObj (the
    cross-survey "same physical object" link), creating it on first association
    and otherwise merging the ones they already belong to into the oldest. An obj
    or SuperObj that would join two space-based objs Roman resolves is skipped."""
    import sqlalchemy as sa

    from ..models import Obj, ObjToSuperObj, SuperObj

    associated_obj_ids = {m for m in associated_obj_ids if m and m != obj_id}
    if not associated_obj_ids:
        return
    obj_ids = {obj_id, *associated_obj_ids}
    await xact_lock(session, SUPER_OBJ_LOCK)
    super_obj_ids = (
        await session.scalars(
            sa.select(ObjToSuperObj.super_obj_id)
            .join(SuperObj)
            .where(
                ObjToSuperObj.obj_id.in_(obj_ids),
                # Never a named or moving-object SuperObj: those are curated elsewhere.
                SuperObj.name.is_(None),
                SuperObj.is_roid.is_not(True),
            )
            .distinct()
            .order_by(ObjToSuperObj.super_obj_id)
        )
    ).all()
    members = (
        await session.execute(
            sa.select(ObjToSuperObj.obj_id, ObjToSuperObj.super_obj_id).where(
                ObjToSuperObj.super_obj_id.in_(super_obj_ids)
            )
        )
    ).all()
    by_super_obj = {s: set() for s in super_obj_ids}
    for m, s in members:
        by_super_obj[s].add(m)
    # obj_id's own SuperObjs are kept; every other SuperObj or loose obj is a unit
    # that joins whole or not at all.
    kept_ids = [s for s in super_obj_ids if obj_id in by_super_obj[s]]
    kept = {obj_id}.union(*(by_super_obj[s] for s in kept_ids))
    in_super_obj = set().union(*by_super_obj.values())
    units = [(s, by_super_obj[s]) for s in super_obj_ids if s not in kept_ids]
    units += [(None, {m}) for m in sorted(associated_obj_ids - in_super_obj)]
    positions = {
        i: (ra, dec)
        for i, ra, dec in await session.execute(
            sa.select(Obj.id, Obj.ra, Obj.dec).where(
                Obj.id.in_(kept.union(*(u for _, u in units)))
            )
        )
    }
    for super_id, unit in units:
        conflicts = space_based_conflicts(kept, unit, positions)
        if conflicts:
            a, b, separation = conflicts[0]
            log(
                f"not linking {sorted(unit)} with {obj_id}: {a} and {b} are "
                f'{separation:.2f}" apart'
            )
            continue
        kept |= unit
        if super_id is not None:
            kept_ids.append(super_id)
    if kept == {obj_id}:
        return
    kept_ids.sort()
    if not kept_ids:
        super_obj = SuperObj()
        session.add(super_obj)
        await session.flush()  # assign super_obj.id before linking
        kept_ids = [super_obj.id]
        by_super_obj[super_obj.id] = set()
    super_obj_id, *merged_ids = kept_ids
    if merged_ids:
        await session.execute(sa.delete(SuperObj).where(SuperObj.id.in_(merged_ids)))
    for member_id in kept - by_super_obj[super_obj_id]:
        session.add(ObjToSuperObj(obj_id=member_id, super_obj_id=super_obj_id))
