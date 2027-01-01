import asyncio
import base64
import time
import uuid

import conesearch_alchemy as ca
import sqlalchemy as sa

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import init_db, new_session, session_context_id
from baselayer.log import make_log
from skyportal.facility_apis.analysis_photometry import RESULTS_DELAY, RUNNING
from skyportal.handlers.api.analysis import start_request_timeout_message
from skyportal.handlers.api.spectrum import post_spectrum
from skyportal.models import (
    AnalysisService,
    Comment,
    Group,
    Instrument,
    Obj,
    ObjAnalysis,
    PhotStat,
    RomanSlitlessExposure,
    Source,
    Spectrum,
    User,
)
from skyportal.utils import roman_slitless as rs
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

env, cfg = load_env()
log = make_log("roman_slitless")

init_db(**cfg["database"])

ORIGIN = "roman-slitless (MAST)"
RUNNERS = ("analysis_service", "command")


def load_settings(config):
    section = config.get("roman_slitless") or {}
    window = section.get("detection_window_days") or [-30, 365]
    return {
        "interval": section.get("interval_seconds", 3600),
        "collect_interval": section.get("collect_interval_seconds", 300),
        "look_back_days": section.get("look_back_days", 60),
        "runner": section.get("runner", "analysis_service"),
        "analysis_service_id": section.get("analysis_service_id"),
        "command": section.get("command"),
        "command_timeout": section.get("command_timeout_seconds", 1800),
        "watch_group_ids": section.get("watch_group_ids") or [],
        "detection_window": (float(window[0]), float(window[1])),
        "max_objs_per_pass": section.get("max_objs_per_pass", 20),
        "max_attempts": section.get("max_attempts", 3),
        "group_ids": section.get("group_ids") or [],
        "bot_user_id": section.get("bot_user_id"),
        "instrument_id": section.get("instrument_id"),
        "exclude_mjd_ranges": section.get("exclude_mjd_ranges") or [],
    }


def missing_settings(settings):
    required = {
        "roman_slitless.bot_user_id": settings["bot_user_id"],
        "roman_slitless.group_ids": settings["group_ids"],
    }
    if settings["runner"] == "command":
        required["roman_slitless.command"] = settings["command"]
    elif settings["runner"] == "analysis_service":
        required["roman_slitless.analysis_service_id"] = settings["analysis_service_id"]
    else:
        return [f"roman_slitless.runner (one of {', '.join(RUNNERS)})"]
    return [name for name, value in required.items() if not value]


def find_instrument_id(session, settings):
    if settings["instrument_id"]:
        return settings["instrument_id"]
    return session.scalar(
        sa.select(Instrument.id).where(sa.func.lower(Instrument.name) == "roman")
    )


def watched_objs(session, ra, dec, radius, watch_group_ids):
    """(id, ra, dec, first detection MJD) of saved sources within the cone."""
    saved = sa.select(Source.obj_id).where(Source.active.is_(True))
    if watch_group_ids:
        saved = saved.where(Source.group_id.in_(watch_group_ids))
    return session.execute(
        sa.select(Obj.id, Obj.ra, Obj.dec, PhotStat.first_detected_mjd)
        .outerjoin(PhotStat, PhotStat.obj_id == Obj.id)
        .where(
            Obj.within(ca.Point(ra=ra, dec=dec), radius),
            Obj.id.in_(saved),
        )
    ).all()


def in_window(exposure_mjd, first_detected_mjd, window):
    """Sources without photometry are kept: their age is unknown, not too great."""
    if first_detected_mjd is None:
        return True
    lo, hi = window
    return lo <= exposure_mjd - first_detected_mjd <= hi


def match_exposures(session, exposures, settings):
    """(obj_id, exposure) for each watched source inside an exposure's footprint."""
    matches = []
    for ra, dec, radius, members in rs.cone_groups(exposures):
        for obj_id, obj_ra, obj_dec, first_detected in watched_objs(
            session, ra, dec, radius, settings["watch_group_ids"]
        ):
            for exposure in members:
                if in_window(
                    exposure["mjd"], first_detected, settings["detection_window"]
                ) and rs.contains(exposure["vertices"], obj_ra, obj_dec):
                    matches.append((obj_id, exposure))
    return matches


def record_matches(exposures, settings):
    """Add a pending row for each new (exposure, source) pair; returns how many."""
    with new_session() as session:
        matches = match_exposures(session, exposures, settings)
        if not matches:
            return 0
        known = set(
            session.execute(
                sa.select(
                    RomanSlitlessExposure.obs_id, RomanSlitlessExposure.obj_id
                ).where(
                    RomanSlitlessExposure.obj_id.in_({obj_id for obj_id, _ in matches})
                )
            ).all()
        )
        added = 0
        for obj_id, exposure in matches:
            if (exposure["obs_id"], obj_id) in known:
                continue
            known.add((exposure["obs_id"], obj_id))
            session.add(
                RomanSlitlessExposure(
                    obs_id=exposure["obs_id"],
                    obj_id=obj_id,
                    element=exposure["element"],
                    mjd=exposure["mjd"],
                    status="pending",
                    attempts=0,
                )
            )
            added += 1
        session.commit()
    return added


def request_obs_ids(rows):
    """The exposures to extract together: whole visits holding a pending exposure.

    A visit already posted is extracted again with its new exposures, so its
    spectrum is replaced rather than joined by a second one.
    """
    selected = []
    for epoch in rs.epochs(
        [
            {"obs_id": r.obs_id, "element": r.element, "mjd": r.mjd, "status": r.status}
            for r in rows
        ]
    ):
        if not any(e["status"] == "pending" for e in epoch):
            continue
        same_element = [s for s in selected if s["element"] == epoch[0]["element"]]
        if same_element and len(same_element) + len(epoch) > rs.MAX_FRAMES:
            continue
        selected += epoch
    return [e["obs_id"] for e in selected]


def spectrum_data(spectrum, obj_id, instrument_id, settings):
    altdata = dict(spectrum.get("altdata") or {})
    altdata["summary"] = spectrum.get("summary") or {}
    return {
        "obj_id": obj_id,
        "instrument_id": instrument_id,
        "group_ids": list(settings["group_ids"]),
        "observed_at": rs.observed_at(spectrum),
        "wavelengths": spectrum["wavelengths"],
        "fluxes": spectrum["fluxes"],
        "errors": spectrum["errors"],
        "units": spectrum.get("units") or "erg/s/cm/cm/AA",
        "type": "source",
        "origin": ORIGIN,
        "label": spectrum.get("label"),
        "altdata": altdata,
    }


async def _post_spectrum(data, user_id):
    async with models.async_plain_session_factory() as session:
        return await post_spectrum(data, user_id, session, sync=False)


def replace_spectrum(spectrum_id, data):
    """Overwrite a spectrum this service posted; False if it is gone."""
    with new_session() as session:
        spectrum = session.get(Spectrum, spectrum_id)
        if spectrum is None:
            return False
        for key in (
            "observed_at",
            "wavelengths",
            "fluxes",
            "errors",
            "units",
            "label",
            "altdata",
        ):
            setattr(spectrum, key, data[key])
        session.commit()
        internal_key = spectrum.obj.internal_key
    Flow().push(
        "*",
        "skyportal/REFRESH_SOURCE_SPECTRA",
        payload={"obj_internal_key": internal_key},
    )
    return True


def post_comment(obj_id, text, plot, settings):
    with new_session() as session:
        groups = session.scalars(
            sa.select(Group).where(Group.id.in_(settings["group_ids"]))
        ).all()
        comment = Comment(
            text=text,
            obj_id=obj_id,
            author_id=settings["bot_user_id"],
            groups=list(groups),
            bot=True,
            origin=ORIGIN,
        )
        if plot is not None:
            comment.attachment_name = plot[0]
        session.add(comment)
        session.commit()
        if plot is not None:
            comment.save_data(*plot)
            session.commit()
        internal_key = session.scalar(
            sa.select(Obj.internal_key).where(Obj.id == obj_id)
        )
    Flow().push("*", "skyportal/REFRESH_SOURCE", payload={"obj_key": internal_key})


def ingest(
    obj_id,
    obs_ids,
    status,
    message,
    analysis,
    instrument_id,
    settings,
    analysis_id=None,
):
    """Post the spectra of one extraction and record what became of each exposure."""
    results = rs.outcomes(obs_ids, status, message, analysis)
    spectra = (
        rs.results_data(analysis).get("spectra") or [] if status == "success" else []
    )
    plots = (analysis or {}).get("plots") or []
    # The bridge plots each spectrum in order, up to a cap; trust the order only
    # when no plot is missing below that cap.
    aligned = len(plots) == min(len(spectra), 8)

    with new_session() as session:
        rows = {
            row.obs_id: (row.element, row.mjd, row.spectrum_id)
            for row in session.scalars(
                sa.select(RomanSlitlessExposure).where(
                    RomanSlitlessExposure.obj_id == obj_id,
                    RomanSlitlessExposure.obs_id.in_(obs_ids),
                )
            )
        }

    spectrum_ids = {}
    for index, spectrum in enumerate(spectra):
        members = [o for o in rs.spectrum_obs_ids(spectrum) if o in rows]
        if not members:
            continue
        payload = spectrum_data(spectrum, obj_id, instrument_id, settings)
        previous = sorted({rows[o][2] for o in members if rows[o][2] is not None})
        updated = bool(previous) and replace_spectrum(previous[0], payload)
        if updated:
            spectrum_id = previous[0]
        else:
            try:
                spectrum_id = asyncio.run(
                    _post_spectrum(payload, settings["bot_user_id"])
                )
            except Exception as e:
                log(f"Could not post a Roman spectrum of {obj_id}: {e}")
                continue
        for o in members:
            spectrum_ids[o] = spectrum_id

        summary = spectrum.get("summary") or {}
        element = str(summary.get("element", "")).upper()
        refused = {
            o: reason
            for o, (outcome, reason, _) in results.items()
            if outcome == "refused" and rows.get(o, ("",))[0] == element
        }
        plot = None
        if aligned and index < len(plots):
            plot = (
                f"roman_{element.lower()}_{summary.get('mjd') or 0:.2f}.png",
                base64.b64decode(plots[index]["data"]),
            )
        try:
            post_comment(
                obj_id,
                rs.comment_text(spectrum_id, summary, refused, updated=updated),
                plot,
                settings,
            )
        except Exception as e:
            log(f"Could not comment on Roman spectrum {spectrum_id}: {e}")

    with new_session() as session:
        for row in session.scalars(
            sa.select(RomanSlitlessExposure).where(
                RomanSlitlessExposure.obj_id == obj_id,
                RomanSlitlessExposure.obs_id.in_(obs_ids),
            )
        ):
            outcome, reason, _ = results[row.obs_id]
            if row.obs_id in spectrum_ids:
                row.status, row.message = "posted", None
                row.spectrum_id = spectrum_ids[row.obs_id]
            elif row.status == "posted":
                continue
            elif outcome == "retry" or outcome == "posted":
                # posted here means its spectrum could not be stored
                row.attempts += 1
                row.status = (
                    "failed" if row.attempts >= settings["max_attempts"] else "pending"
                )
                row.message = reason or "the spectrum could not be posted"
            else:
                row.status, row.message = outcome, reason
            if analysis_id is not None:
                row.analysis_id = analysis_id
        session.commit()
    return len(set(spectrum_ids.values()))


def start_analysis(obj_id, obs_ids, settings):
    """Send the exposures to the roman_slitless analysis service; returns the analysis id."""
    from skyportal.handlers.api.analysis import post_analysis

    with new_session() as session:
        user = session.scalar(sa.select(User).where(User.id == settings["bot_user_id"]))
        service = session.scalar(
            sa.select(AnalysisService).where(
                AnalysisService.id == settings["analysis_service_id"]
            )
        )
        if user is None or service is None:
            raise ValueError("bot user or analysis service not found")
        groups = session.scalars(
            sa.select(Group).where(Group.id.in_(settings["group_ids"]))
        ).all()
        return post_analysis(
            "obj",
            obj_id,
            current_user=user,
            author=user,
            groups=list(groups),
            analysis_service=service,
            session=session,
            trigger=f"roman_slitless: {len(obs_ids)} exposure(s) of {obj_id}",
            analysis_parameters=rs.analysis_parameters(obs_ids),
            show_parameters=True,
            show_plots=True,
        )


def collect_finished(instrument_id, settings):
    """Ingest the analyses that have called back since the last pass."""
    with new_session() as session:
        queued = session.execute(
            sa.select(
                RomanSlitlessExposure.obj_id,
                RomanSlitlessExposure.analysis_id,
            )
            .where(RomanSlitlessExposure.status == "queued")
            .distinct()
        ).all()
    for obj_id, analysis_id in queued:
        with new_session() as session:
            analysis = (
                session.get(ObjAnalysis, analysis_id)
                if analysis_id is not None
                else None
            )
            if analysis is None:
                status, message, data = "failure", "the analysis was deleted", {}
            elif (
                analysis.status in RUNNING
                or analysis.status_message
                == start_request_timeout_message(analysis.analysis_service.url)
            ):
                if (
                    analysis.invalid_after is None
                    or utcnow_naive() < analysis.invalid_after
                ):
                    continue
                status, message, data = "failure", "timed out", {}
            elif (
                analysis.status == "completed"
                and not rs.results_data(analysis.data)
                and utcnow_naive() < analysis.last_activity + RESULTS_DELAY
            ):
                continue
            else:
                status = "success" if analysis.status == "completed" else "failure"
                message = analysis.status_message
                data = analysis.data if status == "success" else {}
            obs_ids = session.scalars(
                sa.select(RomanSlitlessExposure.obs_id).where(
                    RomanSlitlessExposure.obj_id == obj_id,
                    RomanSlitlessExposure.status == "queued",
                    RomanSlitlessExposure.analysis_id == analysis_id,
                )
            ).all()
            if analysis is not None:
                requested = (analysis.analysis_parameters or {}).get("obs_ids") or ""
                obs_ids = sorted(set(obs_ids) | set(filter(None, requested.split(","))))
        posted = ingest(
            obj_id,
            obs_ids,
            status,
            message,
            data,
            instrument_id,
            settings,
            analysis_id=analysis_id,
        )
        log(f"Analysis {analysis_id} of {obj_id}: {status}, {posted} spectra")
        if posted:
            # Kept analyses would reach max_analysis_per_obj_per_user.
            with new_session() as session:
                session.delete(session.get(ObjAnalysis, analysis_id))
                session.commit()


def request_extractions(instrument_id, settings):
    """Extract the pending exposures of up to max_objs_per_pass sources.

    A source with an analysis still out waits for it, so one visit is never
    extracted twice at once.
    """
    queued = sa.select(RomanSlitlessExposure.obj_id).where(
        RomanSlitlessExposure.status == "queued"
    )
    with new_session() as session:
        obj_ids = session.scalars(
            sa.select(RomanSlitlessExposure.obj_id)
            .where(
                RomanSlitlessExposure.status == "pending",
                RomanSlitlessExposure.obj_id.not_in(queued),
            )
            .group_by(RomanSlitlessExposure.obj_id)
            .order_by(sa.func.min(RomanSlitlessExposure.modified))
            .limit(settings["max_objs_per_pass"])
        ).all()
    for obj_id in obj_ids:
        with new_session() as session:
            rows = session.scalars(
                sa.select(RomanSlitlessExposure).where(
                    RomanSlitlessExposure.obj_id == obj_id,
                    RomanSlitlessExposure.status.in_(["pending", "posted"]),
                )
            ).all()
            obs_ids = request_obs_ids(rows)
            obj = session.get(Obj, obj_id)
            position = {"id": obj.id, "ra": obj.ra, "dec": obj.dec}
        if not obs_ids:
            continue
        log(f"Extracting {len(obs_ids)} Roman exposure(s) of {obj_id}")
        if settings["runner"] == "command":
            try:
                bundle = rs.run_command(
                    settings["command"],
                    position,
                    rs.analysis_parameters(obs_ids),
                    settings["command_timeout"],
                )
            except Exception as e:
                bundle = {"status": "failure", "message": str(e)[:1024]}
            posted = ingest(
                obj_id,
                obs_ids,
                bundle.get("status"),
                bundle.get("message"),
                bundle.get("analysis") or {},
                instrument_id,
                settings,
            )
            log(f"{obj_id}: {bundle.get('message')}; {posted} spectra posted")
            continue
        try:
            analysis_id = start_analysis(obj_id, obs_ids, settings)
        except Exception as e:
            log(f"Could not start the roman_slitless analysis of {obj_id}: {e}")
            # Also updates `modified`, which sends the source to the back of the queue.
            with new_session() as session:
                session.execute(
                    sa.update(RomanSlitlessExposure)
                    .where(
                        RomanSlitlessExposure.obj_id == obj_id,
                        RomanSlitlessExposure.status == "pending",
                    )
                    .values(message=str(e)[:1024])
                )
                session.commit()
            continue
        with new_session() as session:
            for row in session.scalars(
                sa.select(RomanSlitlessExposure).where(
                    RomanSlitlessExposure.obj_id == obj_id,
                    RomanSlitlessExposure.obs_id.in_(obs_ids),
                    RomanSlitlessExposure.status == "pending",
                )
            ):
                row.status, row.analysis_id = "queued", analysis_id
            session.commit()


def poll_once(settings, fetch_exposures=rs.recent_exposures):
    with new_session() as session:
        instrument_id = find_instrument_id(session, settings)
    if instrument_id is None:
        log("No ROMAN instrument (set roman_slitless.instrument_id)")
        return
    try:
        exposures = [
            e
            for e in fetch_exposures(settings["look_back_days"])
            if not rs.excluded(e, settings["exclude_mjd_ranges"])
        ]
        added = record_matches(exposures, settings)
        if added:
            log(f"{added} new Roman slitless exposure(s) of saved sources")
    except Exception as e:
        log(f"Error querying MAST for Roman slitless exposures: {e}")
    if settings["runner"] == "analysis_service":
        collect_finished(instrument_id, settings)
    request_extractions(instrument_id, settings)


def collect_once(settings):
    """Post the spectra of finished analyses, without asking MAST for new exposures."""
    if settings["runner"] != "analysis_service":
        return
    with new_session() as session:
        instrument_id = find_instrument_id(session, settings)
    if instrument_id is not None:
        collect_finished(instrument_id, settings)


@check_loaded(logger=log)
def service(*args, **kwargs):
    settings = load_settings(cfg)
    log(
        f"Extracting Roman WFI slitless spectra from MAST every {settings['interval']}s"
    )
    polled = None
    while True:
        # A fresh scoped session for anything a pass reaches through DBSession.
        session_context_id.set(uuid.uuid4().hex)
        due = polled is None or time.monotonic() - polled >= settings["interval"]
        try:
            if due:
                poll_once(settings)
            else:
                collect_once(settings)
        except Exception as e:
            log(f"Error extracting Roman slitless spectra: {e}")
        if due:
            polled = time.monotonic()
        time.sleep(min(settings["interval"], settings["collect_interval"]))


if __name__ == "__main__":
    missing = missing_settings(load_settings(cfg))
    if missing:
        log(f"Not extracting Roman spectra, missing config: {', '.join(missing)}")
    else:
        try:
            service()
        except Exception as e:
            log(f"Error starting the Roman slitless service: {e}")
