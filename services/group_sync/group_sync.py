"""Group sync service: delivers queued records to the paired peer."""

import json
import sys
import time
import traceback
import uuid
from datetime import timedelta
from threading import Thread

import numpy as np
import sncosmo
import sqlalchemy as sa
from skyportal_py_models.peer_instances import normalize_peer_url
from sqlalchemy.exc import IntegrityError

from baselayer.app.env import load_env
from baselayer.app.models import init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import (
    PHOT_SYS,
    PHOT_ZP,
    Comment,
    DBSession,
    GroupSyncLink,
    Obj,
    PeerInstance,
    Photometry,
    PhotometrySyncCopy,
    Source,
    Spectrum,
    SpectrumObserver,
    SpectrumPI,
    SpectrumReducer,
    SyncQueue,
    User,
)
from skyportal.models.sync_copy import build_sync_marker
from skyportal.utils.app import get_app_base_url
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.peer_client import peer_delete, peer_get, peer_post
from skyportal.utils.services import check_loaded

env, cfg = load_env()
init_db(**cfg["database"])
log = make_log("group_sync")

# Guardrail so a stuck query can't wedge a backend.
STATEMENT_TIMEOUT = "120s"

POLL_INTERVAL_SECONDS = 1.0

# Capped back-off; first retry is quick, last is long enough to tolerate a dead peer.
BACKOFF_SECONDS = (5, 15, 60, 300, 900)

# Peers allow a few requests per second: points of one light curve share these lookups.
_partner_instrument_ids = {}


def _backoff_for(attempts):
    return BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS) - 1)]


def _claim_due_row(session):
    # SKIP LOCKED so concurrent workers never block each other.
    row = session.scalar(
        sa.select(SyncQueue)
        .where(
            SyncQueue.state == "pending",
            sa.or_(
                SyncQueue.next_attempt_at.is_(None),
                SyncQueue.next_attempt_at <= utcnow_naive(),
            ),
        )
        .order_by(
            SyncQueue.kind == "photometry",
            SyncQueue.next_attempt_at.asc().nulls_first(),
            SyncQueue.id.asc(),
        )
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if row is None:
        return None
    row.state = "sending"
    session.commit()
    return row


def _mark_failed(session, row_id, error, attempts):
    row = session.scalar(sa.select(SyncQueue).where(SyncQueue.id == row_id))
    if row is None:
        return
    row.state = "pending"
    row.attempts = attempts
    row.last_error = (error or "")[:2000]
    row.next_attempt_at = utcnow_naive() + timedelta(seconds=_backoff_for(attempts))
    try:
        session.commit()
    except IntegrityError:
        # A newer pending row for this record+action already exists: it carries
        # the latest content, so this failed sending row is stale. Drop it.
        session.rollback()
        session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
        session.commit()
        log(f"sync_queue row {row_id} superseded by a newer pending row; dropped")


def _delete_row(session, row_id):
    session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
    session.commit()


def _this_instance_url():
    return normalize_peer_url(get_app_base_url())


def _active_link(session, row):
    """The row's link and peer, or None once the row has been dropped."""
    link = session.scalar(
        sa.select(GroupSyncLink).where(GroupSyncLink.id == row.link_id)
    )
    if link is None or link.state != "active" or link.direction != "outgoing":
        log(f"Link {row.link_id} inactive; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return None

    peer = session.scalar(
        sa.select(PeerInstance).where(PeerInstance.id == link.peer_instance_id)
    )
    if peer is None:
        log(f"Peer gone for link {link.id}; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return None

    if not link.bot_token:
        raise RuntimeError("Active link is missing its bot token.")
    return link, peer


def _save_source_on_partner(session, row, link, peer, source_row, author):
    """False once the row has been dropped: the partner group removed the source."""
    obj = session.scalar(sa.select(Obj).where(Obj.id == source_row.obj_id))
    if obj is None:
        raise RuntimeError(f"Source {source_row.id} references unknown obj.")

    # The response tells us whether it's still active there.
    source_data = peer_post(
        peer,
        "/api/sources",
        {
            "id": obj.id,
            "ra": obj.ra,
            "dec": obj.dec,
            "group_ids": [link.partner_group_id],
            "sync_marker": build_sync_marker(
                _this_instance_url(), author.username, "source", int(source_row.id)
            ),
        },
        token=link.bot_token,
    )
    if source_data is not None and source_data.get("active") is False:
        log(
            f"Partner group {link.partner_group_id} on {peer.url} removed "
            f"{obj.id}; dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return False
    return True


def _remove_copy(session, row, link, peer):
    peer_delete(
        peer, f"/api/sync_links/copies/{row.kind}/{row.local_id}", token=link.bot_token
    )
    _delete_row(session, row.id)


def _deliver_comment(session, row):
    target = _active_link(session, row)
    if target is None:
        return
    link, peer = target

    comment = session.scalar(sa.select(Comment).where(Comment.id == row.local_id))
    if comment is None or not any(
        group.id == link.group_id or group.name == cfg["misc.public_group_name"]
        for group in comment.groups
    ):
        _remove_copy(session, row, link, peer)
        return

    author = session.scalar(sa.select(User).where(User.id == comment.author_id))
    if author is None:
        raise RuntimeError(f"Comment {comment.id} has no author user.")

    # Owner-side sources row for (obj, link group) carries the id in the source marker.
    # active=False means the owner unsaved it locally; its comments must not cross.
    source_row = session.scalar(
        sa.select(Source).where(
            Source.obj_id == comment.obj_id,
            Source.group_id == link.group_id,
            Source.active.is_(True),
        )
    )
    if source_row is None:
        log(
            f"Obj {comment.obj_id} not saved in group {link.group_id}; "
            f"dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    if not _save_source_on_partner(session, row, link, peer, source_row, author):
        return

    comment_body = {
        "text": comment.text,
        "group_ids": [link.partner_group_id],
        "sync_marker": build_sync_marker(
            _this_instance_url(), author.username, "comment", int(comment.id)
        ),
    }
    if comment.origin is not None:
        comment_body["origin"] = comment.origin
    peer_post(
        peer,
        f"/api/sources/{comment.obj_id}/comments",
        comment_body,
        token=link.bot_token,
    )
    if comment.attachment_name:
        log(
            f"Comment {comment.id} had attachment {comment.attachment_name!r}; "
            "attachment sync not yet supported, text crossed alone"
        )
    _delete_row(session, row.id)


def _deliver_spectrum(session, row):
    target = _active_link(session, row)
    if target is None:
        return
    link, peer = target

    spectrum = session.scalar(sa.select(Spectrum).where(Spectrum.id == row.local_id))
    if spectrum is None or link.group_id not in [g.id for g in spectrum.groups]:
        _remove_copy(session, row, link, peer)
        return

    # A group can be given a spectrum of a source that only other groups saved.
    source_row = session.scalar(
        sa.select(Source)
        .where(Source.obj_id == spectrum.obj_id, Source.active.is_(True))
        .order_by((Source.group_id == link.group_id).desc(), Source.id)
        .limit(1)
    )
    if source_row is None:
        log(
            f"Obj {spectrum.obj_id} not saved in any group; "
            f"dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    instrument_name = spectrum.instrument.name
    instruments = peer_get(
        peer, "/api/instrument", {"name": instrument_name}, token=link.bot_token
    )
    if not instruments:
        raise RuntimeError(f"{peer.url} has no instrument named {instrument_name!r}.")

    if not _save_source_on_partner(
        session, row, link, peer, source_row, spectrum.owner
    ):
        return

    # JSON has no NaN, and the API refuses null points.
    keep = np.isfinite(spectrum.wavelengths) & np.isfinite(spectrum.fluxes)
    errors = None if spectrum.errors is None else spectrum.errors[keep]
    if errors is not None and not np.isfinite(errors).all():
        errors = None

    body = {
        "obj_id": spectrum.obj_id,
        "instrument_id": instruments[0]["id"],
        "observed_at": spectrum.observed_at.isoformat(),
        "wavelengths": spectrum.wavelengths[keep].tolist(),
        "fluxes": spectrum.fluxes[keep].tolist(),
        "errors": None if errors is None else errors.tolist(),
        "units": spectrum.units,
        "origin": spectrum.origin,
        "type": spectrum.type,
        "label": spectrum.label,
        "altdata": spectrum.altdata if isinstance(spectrum.altdata, dict) else None,
        "group_ids": [link.partner_group_id],
        "sync_marker": build_sync_marker(
            _this_instance_url(),
            spectrum.owner.username,
            "spectrum",
            int(spectrum.id),
        ),
    }
    for field, role, people in (
        ("external_pi", SpectrumPI, spectrum.pis),
        ("external_reducer", SpectrumReducer, spectrum.reducers),
        ("external_observer", SpectrumObserver, spectrum.observers),
    ):
        external = getattr(role, field)
        body[field] = session.scalar(
            sa.select(external)
            .where(role.spectr_id == spectrum.id, external.is_not(None))
            .limit(1)
        ) or ", ".join(
            f"{person.first_name or ''} {person.last_name or ''}".strip()
            or person.username
            for person in people
        )

    peer_post(
        peer,
        "/api/spectrum",
        {key: value for key, value in body.items() if value not in (None, "")},
        token=link.bot_token,
    )
    _delete_row(session, row.id)


def _build_photometry_payload(
    photometry,
    partner_instrument_id,
    partner_group_id,
    sender_url,
):
    """Build a single-point POST /api/photometry payload in standardized AB flux space."""
    flux = (
        None
        if photometry.flux is None or not np.isfinite(photometry.flux)
        else float(photometry.flux)
    )
    body = {
        "obj_id": photometry.obj_id,
        "instrument_id": partner_instrument_id,
        "mjd": float(photometry.mjd),
        "filter": photometry.filter,
        "flux": flux,
        "fluxerr": float(photometry.fluxerr),
        "zp": PHOT_ZP,
        "magsys": PHOT_SYS,
        "group_ids": [partner_group_id],
        "sync_marker": build_sync_marker(
            sender_url,
            photometry.owner.username,
            "photometry",
            int(photometry.id),
        ),
    }

    if photometry.origin is not None:
        body["origin"] = photometry.origin

    for field in ("ra", "dec", "ra_unc", "dec_unc"):
        val = getattr(photometry, field, None)
        if val is not None and np.isfinite(val):
            body[field] = float(val)

    if (
        photometry.ref_flux is not None
        and np.isfinite(photometry.ref_flux)
        and photometry.ref_fluxerr is not None
        and np.isfinite(photometry.ref_fluxerr)
    ):
        body["ref_flux"] = float(photometry.ref_flux)
        body["ref_fluxerr"] = float(photometry.ref_fluxerr)
        body["ref_zp"] = PHOT_ZP

    orig = photometry.original_user_data
    if isinstance(orig, dict) and orig.get("limiting_mag") is not None:
        try:
            lim = float(orig["limiting_mag"])
        except (TypeError, ValueError):
            lim = None
        if lim is not None and np.isfinite(lim):
            orig_magsys = orig.get("magsys") or PHOT_SYS
            if orig_magsys != PHOT_SYS:
                try:
                    ms_out = sncosmo.get_magsystem(PHOT_SYS)
                    ms_in = sncosmo.get_magsystem(orig_magsys)
                    lim = lim + 2.5 * float(
                        np.log10(
                            ms_out.zpbandflux(photometry.filter)
                            / ms_in.zpbandflux(photometry.filter)
                        )
                    )
                except Exception:
                    lim = None
            if lim is not None and np.isfinite(lim):
                body["limiting_mag"] = lim

    altdata = photometry.altdata
    if isinstance(altdata, str):
        try:
            altdata = json.loads(altdata)
        except json.JSONDecodeError:
            altdata = None
    if isinstance(altdata, dict) and altdata:
        # Wrap in a 1-element list so standardize_photometry_data keeps
        # list-valued altdata keys intact instead of broadcasting them.
        body["altdata"] = [altdata]

    return body


def _deliver_photometry(session, row):
    photometry = session.scalar(
        sa.select(Photometry).where(Photometry.id == row.local_id)
    )
    if photometry is None:
        log(f"Photometry {row.local_id} gone; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return

    # Defense in depth: copies travel one hop only and stream-restricted points stay local.
    if (
        session.scalar(
            sa.select(PhotometrySyncCopy.id).where(
                PhotometrySyncCopy.photometry_id == photometry.id
            )
        )
        is not None
    ):
        log(
            f"Photometry {photometry.id} is a sync copy; dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return
    if photometry.streams:
        log(
            f"Photometry {photometry.id} is stream-restricted; "
            f"dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    target = _active_link(session, row)
    if target is None:
        return
    link, peer = target

    # A group can be given photometry of a source that only other groups saved.
    source_row = session.scalar(
        sa.select(Source)
        .where(Source.obj_id == photometry.obj_id, Source.active.is_(True))
        .order_by((Source.group_id == link.group_id).desc(), Source.id)
        .limit(1)
    )
    if source_row is None:
        log(
            f"Obj {photometry.obj_id} not saved in any group; "
            f"dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    instrument_name = photometry.instrument.name
    light_curve = (link.id, photometry.obj_id, instrument_name)
    partner_instrument_id = _partner_instrument_ids.pop(light_curve, None)
    if partner_instrument_id is None:
        instruments = peer_get(
            peer, "/api/instrument", {"name": instrument_name}, token=link.bot_token
        )
        if not instruments:
            raise RuntimeError(
                f"{peer.url} has no instrument named {instrument_name!r}."
            )
        partner_instrument_id = instruments[0]["id"]

        if not _save_source_on_partner(
            session, row, link, peer, source_row, photometry.owner
        ):
            return

    body = _build_photometry_payload(
        photometry,
        partner_instrument_id=partner_instrument_id,
        partner_group_id=link.partner_group_id,
        sender_url=_this_instance_url(),
    )
    peer_post(peer, "/api/photometry", body, token=link.bot_token)
    _partner_instrument_ids[light_curve] = partner_instrument_id
    _delete_row(session, row.id)


DELIVERERS = {
    "comment": _deliver_comment,
    "photometry": _deliver_photometry,
    "spectrum": _deliver_spectrum,
}


def process_sync_queue():
    session_context_id.set(uuid.uuid4().hex)
    while True:
        try:
            with DBSession() as session:
                session.execute(
                    sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                )
                row = _claim_due_row(session)
                if row is None:
                    _partner_instrument_ids.clear()
                    time.sleep(POLL_INTERVAL_SECONDS)
                    continue

                row_id = row.id
                attempts = row.attempts + 1
                deliver = DELIVERERS.get(row.kind)
                if deliver is None:
                    # Unknown kind: hold with an error so the mistake is visible.
                    _mark_failed(
                        session,
                        row_id,
                        f"Kind {row.kind!r} not yet implemented by group_sync",
                        attempts,
                    )
                    continue

                try:
                    deliver(session, row)
                except Exception as exc:
                    try:
                        session.rollback()
                    except Exception as rb_exc:
                        log(f"Error rolling back after delivery failure: {rb_exc}")
                    traceback.print_exc()
                    log(f"Delivery failed for sync_queue row {row_id}: {exc}")
                    # Same scoped session; the rollback above cleared the failed state.
                    _mark_failed(session, row_id, str(exc), attempts)
        except Exception as e:
            log(f"Error in group_sync loop, retrying: {e}")
            time.sleep(5)
            continue


def recover_in_flight():
    # Rows claimed by a worker that then crashed would otherwise stay 'sending'
    # forever. Flip each one back to 'pending'; if a newer pending row has
    # taken its (link, kind, local_id, action) slot in the meantime, drop the
    # stale row.
    with DBSession() as session:
        row_ids = session.scalars(
            sa.select(SyncQueue.id).where(SyncQueue.state == "sending")
        ).all()
        for row_id in row_ids:
            row = session.get(SyncQueue, row_id)
            if row is None:
                continue
            row.state = "pending"
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
                session.commit()
                log(f"sync_queue row {row_id} superseded on recovery; dropped")


@check_loaded(logger=log)
def service(*args, **kwargs):
    recover_in_flight()
    t = Thread(target=process_sync_queue)
    t.start()
    while True:
        log("group_sync heartbeat")
        time.sleep(120)
        if not t.is_alive():
            log("group_sync worker thread died, exiting for supervisor restart")
            sys.exit(1)


if __name__ == "__main__":
    try:
        service()
    except Exception as e:
        log(f"Error starting group_sync: {e}")
        raise
