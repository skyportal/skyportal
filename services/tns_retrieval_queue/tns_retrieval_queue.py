import asyncio
import json
import sys
import time
import traceback
import urllib
from datetime import datetime, timedelta
from threading import Thread

import conesearch_alchemy as ca
import requests
import sqlalchemy as sa
import tornado.escape
import tornado.ioloop
import tornado.web

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import init_db, new_session
from baselayer.log import make_log
from skyportal.handlers.api.photometry import add_external_photometry
from skyportal.handlers.api.source import post_source_async
from skyportal.handlers.api.spectrum import post_spectrum
from skyportal.models import (
    Classification,
    Group,
    Obj,
    Source,
    TNSRetrievalRequest,
    User,
)
from skyportal.utils.parse import is_null
from skyportal.utils.services import check_loaded
from skyportal.utils.tns import (
    TNS_OTHER_INSTRUMENT_ID,
    TNS_URL,
    get_IAUname,
    get_recent_TNS,
    get_tns_headers,
    get_tns_url,
    read_tns_photometry,
    read_tns_spectrum,
    should_replace_tns_name,
    tns_designation,
    tns_error_message,
)

env, cfg = load_env()
log = make_log("tns_queue")

init_db(**cfg["database"])

USER_ID = 1  # super admin user ID
DEFAULT_RADIUS = 2.0 / 3600  # 2 arcsec in degrees

bot_id = cfg.get("app.tns.bot_id", None)
bot_name = cfg.get("app.tns.bot_name", None)
api_key = cfg.get("app.tns.api_key", None)
look_back_days = cfg.get("app.tns.look_back_days", 1)
min_request_interval = cfg.get("app.tns.min_request_interval", 3)
name_refresh_enabled = cfg.get("app.tns.name_refresh.enabled", True)
name_refresh_interval_hours = cfg.get("app.tns.name_refresh.interval_hours", 6)
name_refresh_batch_size = cfg.get("app.tns.name_refresh.batch_size", 50)
name_refresh_look_back_days = cfg.get("app.tns.name_refresh.look_back_days", 30)

processed_at = {}


def refresh_obj_on_frontend(obj, user_id="*"):
    """Refresh an object's source page on the frontend for all users or a specific user.

    Parameters
    ----------
    obj : `skyportal.models.Obj`
        The object to refresh, with an id and internal_key
    user_id : str, optional
        The user ID to refresh the object for. If '*', refresh for all users.
    """
    try:
        flow = Flow()
        flow.push(
            user_id,
            "skyportal/REFRESH_SOURCE",
            payload={"obj_key": obj.internal_key},
        )
    except Exception:
        log(f"Error refreshing object {obj.id} on frontend")


def claim_retrieval_request():
    """Mark the oldest pending TNSRetrievalRequest as processing and return it as a task."""
    with new_session() as session:
        request = session.scalar(
            sa.select(TNSRetrievalRequest)
            .where(TNSRetrievalRequest.status == "pending")
            .order_by(TNSRetrievalRequest.created_at)
            .limit(1)
        )
        if request is None:
            return None
        task = {
            "request_id": request.id,
            "obj_id": request.obj_id,
            "user_id": request.user_id,
            "radius": request.radius,
        }
        request.status = "processing"
        session.commit()
        return task


def finish_retrieval_request(task, status, error=None):
    """Store the outcome of a task's TNSRetrievalRequest, once, and tell the frontend."""
    request_id = task.pop("request_id", None)
    if request_id is None:
        return
    try:
        with new_session() as session:
            request = session.scalar(
                sa.select(TNSRetrievalRequest).where(
                    TNSRetrievalRequest.id == request_id
                )
            )
            if request is None:
                return
            request.status = status
            request.error = error
            session.commit()
            refresh_obj_on_frontend(request.obj)

        if status == "found":
            note, kind = f"Found {task['obj_id']} on TNS", "info"
        elif status == "not_found":
            note, kind = f"{task['obj_id']} not found on TNS", "warning"
        else:
            note, kind = f"TNS search for {task['obj_id']} failed", "error"
            if error:
                note += f": {error}"
        Flow().push(
            task["user_id"],
            action_type="baselayer/SHOW_NOTIFICATION",
            payload={"note": note, "type": kind},
        )
    except Exception as e:
        log(f"Error updating TNS retrieval request {request_id}: {e}")


def add_tns_name_to_existing_objs(tns_name, tns_source_data, tns_ra, tns_dec, session):
    """Add TNS name to existing objects within 2 arcseconds of the TNS position.

    Parameters
    ----------
    tns_name : str
        TNS name (with prefix) to be added to the object
    tns_source_data : dict
        TNS source data to be added to the object as tns_info
    tns_ra : float
        Right ascension of the TNS source
    tns_dec : float
        Declination of the TNS source
    session : `sqlalchemy.orm.session.Session`
        Database session object
    """
    tns_name = str(tns_name).strip()
    other = ca.Point(ra=tns_ra, dec=tns_dec)
    existing_objs = session.scalars(
        sa.select(Obj).where(Obj.within(other, DEFAULT_RADIUS))  # 2 arcseconds
    ).all()
    if len(existing_objs) > 0:
        for obj in existing_objs:
            try:
                if not should_replace_tns_name(obj, tns_name, tns_ra, tns_dec):
                    continue

                obj.tns_name = tns_name
                obj.tns_info = tns_source_data
                session.commit()
                log(f"Updated object {obj.id} with TNS name {tns_name}")
                refresh_obj_on_frontend(obj)
            except Exception as e:
                log(f"Error updating object: {str(e)}")
                session.rollback()


def add_tns_photometry(tns_name, tns_source, tns_source_data, public_group_id, session):
    """Add TNS photometry to a TNS source.

    Parameters
    ----------
    tns_name : str
        The full TNS name of the source, including the "AT" or "SN" prefix
    tns_source : str
        The TNS source, excluding the "AT" or "SN" prefix
    tns_source_data : dict
        The data retrieved from TNS for the source
    public_group_id : int
        The ID of the public group
    session : `sqlalchemy.orm.session.Session`
        Database session object
    """

    user = session.scalar(sa.select(User).where(User.id == USER_ID))
    if user is None:
        log(
            f"Error getting user {USER_ID}, required to add photometry with add_external_photometry()"
        )
        return

    photometry = [
        phot
        for phot in tns_source_data.get("photometry", [])
        if (phot.get("instrument") or {}).get("id") != TNS_OTHER_INSTRUMENT_ID
    ]
    if len(photometry) == 0:
        log(f"No photometry found on TNS for source {tns_source}")
        return

    failed_photometry = []
    failed_photometry_errors = []
    for phot in photometry:
        try:
            df, instrument_id = read_tns_photometry(phot, session)
            data_out = {
                "obj_id": tns_source,
                "instrument_id": instrument_id,
                "group_ids": [public_group_id],
                **df.to_dict(orient="list"),
            }
            read_photometry = True
        except Exception as e:
            failed_photometry.append(phot)
            failed_photometry_errors.append(str(e))
            log(f"Cannot read TNS photometry {str(phot)}: {str(e)}")
            continue
        if read_photometry:
            try:
                # bridge to the async impl on a fresh async session (sync poller)
                async def _add_external_photometry(d=data_out):
                    async with models.async_plain_session_factory() as s:
                        u = await s.scalar(sa.select(User).where(User.id == USER_ID))
                        await add_external_photometry(d, u, s)

                asyncio.run(_add_external_photometry())
            except Exception as e:
                failed_photometry.append(phot)
                failed_photometry_errors.append(str(e))
                continue

    if len(failed_photometry) > 0:
        log(
            f"Failed to retrieve {len(failed_photometry)}/{len(photometry)} TNS photometry points from {tns_name}: {str(list(set(failed_photometry_errors)))}"
        )
    else:
        log(
            f"Successfully retrieved {len(photometry)} TNS photometry points from {tns_name}"
        )


def add_tns_spectra(tns_name, tns_source, tns_source_data, public_group_id, session):
    """Add TNS spectra to a TNS source.

    Parameters
    ----------
    tns_name : str
        The full TNS name of the source, including the "AT" or "SN" prefix
    tns_source : str
        The TNS source, excluding the "AT" or "SN" prefix
    tns_source_data : dict
        The data retrieved from TNS for the source
    public_group_id : int
        The ID of the public group
    session : `sqlalchemy.orm.session.Session`
        Database session object
    """
    spectra = tns_source_data.get("spectra", [])
    if len(spectra) == 0:
        log(f"No spectra found on TNS for source {tns_source}")
        return

    failed_spectra = []
    failed_spectra_errors = []

    for spectrum in spectra:
        try:
            data = read_tns_spectrum(spectrum, session)
        except Exception as e:
            failed_spectra.append(spectrum)
            failed_spectra_errors.append(str(e))
            log(f"Cannot read TNS spectrum {str(spectrum)}: {str(e)}")
            continue
        data["obj_id"] = tns_source
        data["group_ids"] = [public_group_id]

        # bridge to the async impl on a fresh async session (sync poller)
        async def _post_spectrum(d=data):
            async with models.async_plain_session_factory() as s:
                await post_spectrum(d, USER_ID, s, sync=False)

        try:
            asyncio.run(_post_spectrum())
        except Exception as e:
            failed_spectra.append(spectrum)
            failed_spectra_errors.append(str(e))
            log(f"Cannot post TNS spectrum {str(spectrum)}: {str(e)}")

    if len(failed_spectra) > 0:
        log(
            f"Failed to retrieve {len(failed_spectra)}/{len(spectra)} TNS spectra from {tns_name}: {str(list(set(failed_spectra_errors)))}"
        )
    else:
        log(f"Successfully retrieved {len(spectra)} TNS spectra from {tns_name}")


def process_queue(queue):
    """Process the TNS retrieval queue

    Parameters
    ----------
    queue : list
        Tasks to be processed
    """
    if TNS_URL is None or bot_id is None or bot_name is None or api_key is None:
        log("TNS watcher not configured, skipping")
        return
    tns_headers = get_tns_headers(bot_id, bot_name)
    last_request_at = 0.0

    with new_session() as session:
        session.execute(
            sa.update(TNSRetrievalRequest)
            .where(TNSRetrievalRequest.status == "processing")
            .values(status="pending")
        )
        session.commit()

    while True:
        task = claim_retrieval_request()
        if task is None:
            if not queue:
                time.sleep(1)
                continue
            task = queue.pop(0)
        if not task:
            continue

        wait = min_request_interval - (time.monotonic() - last_request_at)
        if wait > 0:
            time.sleep(wait)
        last_request_at = time.monotonic()

        tns_name = None
        existing_obj = None
        request_status, request_error = "error", None
        try:
            with new_session() as session:
                public_group = session.scalar(
                    sa.select(Group).where(Group.name == cfg["misc.public_group_name"])
                )
                if public_group is None:
                    log(
                        f"WARNING: Public group {cfg['misc.public_group_name']} not found in the database, stopping TNS watcher"
                    )
                    return
                public_group_id = public_group.id

                if task.get("obj_id") is not None:
                    # here we are looking for the TNS name of an existing object
                    # to add the TNS name to the object + create a TNS source
                    existing_obj = session.scalar(
                        sa.select(Obj).where(Obj.id == task.get("obj_id"))
                    )
                    if existing_obj is None:
                        log(
                            f"Object {task['obj_id']} not found in the database, skipping"
                        )
                        continue

                    # find the most recent object on TNS within a certain radius (default 2 arcsec) of the object
                    tns_prefix, tns_source = get_IAUname(
                        api_key,
                        tns_headers,
                        ra=existing_obj.ra,
                        dec=existing_obj.dec,
                        radius=float(task.get("radius", DEFAULT_RADIUS)),
                        closest=True,  # get the closest object to the input coordinates as the TNS source
                    )
                    log(
                        f"Found TNS source {tns_source} for object {existing_obj.id} with prefix {tns_prefix}"
                    )
                    if is_null(tns_source):
                        log(f"{existing_obj.id} not found on TNS")
                        request_status = "not_found"
                        continue
                    tns_name = f"{tns_prefix} {tns_source}"
                elif task.get("tns_source"):
                    # here we just want to create a TNS source
                    tns_source = task.get("tns_source")
                    tns_prefix = task.get("tns_prefix")

                    # providing the prefix is not mandatory, just nice for logging if we already have it.
                    # we will retrieve it anyway if it's not provided when fetching the object from TNS
                    if tns_prefix:
                        tns_name = f"{tns_prefix} {tns_source}"
                    else:
                        tns_name = tns_source
                    log(f"Processing TNS source {tns_name}")
                else:
                    log("No obj_id or tns_name provided, skipping")
                    continue

                # fetch the data from TNS
                data = {
                    "api_key": api_key,
                    "data": json.dumps(
                        {
                            "objname": tns_source,
                            "photometry": 1,
                            "spectra": 1,
                        }
                    ),
                }

                # 24 * 10 seconds = 4 minutes of retries
                max_retries = 24
                retry_delay = 10
                max_timeouts = 3
                r = None
                for attempt in range(1, max_retries + 1):
                    try:
                        r = requests.post(
                            get_tns_url("object"),
                            headers=tns_headers,
                            data=data,
                            allow_redirects=True,
                            stream=True,
                            timeout=10,
                        )
                    except requests.exceptions.Timeout:
                        if attempt >= max_timeouts:
                            raise
                        continue
                    status_code = r.status_code
                    if status_code != 429:
                        break
                    time.sleep(retry_delay)

                if status_code != 200:
                    log(f"Error getting TNS data for {tns_name}: {r.text}")
                    request_error = tns_error_message(status_code)
                    continue

                try:
                    tns_source_data = r.json().get("data", {})
                except Exception:
                    tns_source_data = None
                if tns_source_data is None:
                    log(f"Error getting TNS data for {tns_name}: no reply in data")
                    request_error = "TNS sent no data"
                    continue

                try:
                    # '110' is the TNS code we get when an object is not found
                    msg = (
                        tns_source_data.get("name", {})
                        .get("110", {})
                        .get("message", None)
                    )
                    if msg == "No results found.":
                        log(f"Could not find {tns_name} on TNS at {TNS_URL}")
                        request_status = "not_found"
                        continue
                except Exception:
                    pass

                tns_prefix = tns_source_data.get("name_prefix", None)
                if tns_prefix is None:
                    log(
                        f"Error processing TNS source {tns_name}: obj has no prefix ({str(r.json())})"
                    )
                    request_error = f"{tns_name} has no prefix on TNS"
                    continue

                tns_name = f"{tns_prefix} {tns_source}"

                ra, dec = (
                    tns_source_data.get("radeg", None),
                    tns_source_data.get("decdeg", None),
                )
                if ra is None or dec is None:
                    log(f"Error processing TNS source {tns_name}: no coordinates")
                    request_error = f"{tns_name} has no coordinates on TNS"
                    continue

                if existing_obj:
                    # if existing obj add TNS name and info to it and update frontend
                    existing_obj.tns_name = tns_name
                    existing_obj.tns_info = tns_source_data
                    session.commit()
                    finish_retrieval_request(task, "found")
                else:
                    # otherwise, add the TNS name to all the existing sources within a 2 arcsec radius
                    add_tns_name_to_existing_objs(
                        tns_name, tns_source_data, ra, dec, session
                    )

                with new_session() as session:
                    existing_tns_obj = session.scalar(
                        sa.select(Obj).where(Obj.id == tns_source)
                    )
                    existing_tns_public_source = session.scalar(
                        sa.select(Source).where(
                            Source.obj_id == tns_source,
                            Source.group_id == public_group_id,
                        )
                    )
                    # if an object already exists for this tns_source, we update its TNS name
                    if existing_tns_obj and existing_tns_obj.tns_name != tns_name:
                        existing_tns_obj.tns_name = tns_name
                        existing_tns_obj.tns_info = tns_source_data
                        session.commit()
                        log(
                            f"TNS obj {tns_name} already exists in the database, updated its TNS name."
                        )
                        refresh_obj_on_frontend(existing_tns_obj)

                    # if the obj does not exist or if it exists but is saved to the public group,
                    # we create/save the TNS source to the public group
                    if existing_tns_public_source is None:
                        log(
                            f"Saving TNS source {tns_name} to the database (public group)"
                        )
                        new_source_data = {
                            "id": tns_source,  # the name without the prefix
                            "ra": ra,
                            "dec": dec,
                            "tns_name": tns_name,  # the name with the prefix (AT, SN, etc.)
                            "tns_info": tns_source_data,
                            "group_ids": [public_group_id],
                        }

                        async def _post_source(d=new_source_data):
                            async with models.async_plain_session_factory() as s:
                                await post_source_async(d, USER_ID, s)

                        asyncio.run(_post_source())

                        add_tns_photometry(
                            tns_name,
                            tns_source,
                            tns_source_data,
                            public_group_id,
                            session,
                        )

                        add_tns_spectra(
                            tns_name,
                            tns_source,
                            tns_source_data,
                            public_group_id,
                            session,
                        )
        except Exception as e:
            traceback.print_exc()
            log(f"Error processing TNS source {tns_name}: {e}")
            request_error = str(e)
        else:
            processed_at[tns_name] = datetime.now()
        finally:
            finish_retrieval_request(task, request_status, request_error)


def tns_watcher(queue):
    """Watch TNS for new sources and add them to the queue

    Parameters
    ----------
    queue : list
        The queue to add the TNS sources to, shared across threads
    """
    if not TNS_URL or not bot_id or not bot_name or not api_key or not look_back_days:
        log("TNS watcher not configured, skipping")
        return
    tns_headers = get_tns_headers(bot_id, bot_name)

    # when the service starts, we look back a certain number of days
    # useful if the app has been down for a while
    start_date = datetime.now() - timedelta(days=look_back_days)
    while True:
        try:
            tns_sources = get_recent_TNS(
                api_key,
                tns_headers,
                start_date.strftime(
                    "%Y-%m-%dT%H:%M:%S"
                ),  # convert start date to isot format
                get_data=False,
            )
            now = datetime.now()
            for name, processed in list(processed_at.items()):
                if now - processed > timedelta(hours=2):
                    processed_at.pop(name, None)
            queued = {task.get("tns_source") for task in list(queue)}
            for tns_source in tns_sources:
                if (
                    tns_source["id"] in queued
                    or f"{tns_source['prefix']} {tns_source['id']}" in processed_at
                ):
                    continue
                queue.append(
                    {
                        "tns_prefix": tns_source["prefix"],
                        "tns_source": tns_source["id"],
                        "obj_id": None,
                    }
                )
                log(f"Added TNS source {tns_source['id']} to the queue for processing")

            # if we got any sources, we update the start date to now - 1 hour
            # otherwise we keep querying TNS starting from same start date
            if tns_sources:
                start_date = datetime.now() - timedelta(hours=1)
        except Exception as e:
            log(f"Error getting TNS sources: {e}, retrying in 4 minutes")

        time.sleep(60 * 4)  # sleep for 4 minutes


def tns_name_refresher(queue):
    """Re-query TNS for recently classified objects that still carry an AT name.

    TNS is searched by public timestamp, which does not move when an object is
    classified, so a classification arriving after discovery never brings the
    object back through ``tns_watcher`` and its name stays at AT.

    Parameters
    ----------
    queue : list
        The queue to add the objects to, shared across threads
    """
    if not TNS_URL or not bot_id or not bot_name or not api_key:
        log("TNS name refresher not configured, skipping")
        return

    last_queued = {}
    while True:
        try:
            with new_session() as session:
                since = datetime.now() - timedelta(days=name_refresh_look_back_days)
                tns_names = session.scalars(
                    sa.select(Obj.tns_name)
                    .join(Classification, Classification.obj_id == Obj.id)
                    .where(
                        Obj.tns_name.ilike("AT%"),
                        Classification.ml.is_(False),
                        Classification.created_at >= since,
                    )
                    .group_by(Obj.tns_name)
                    .order_by(sa.func.max(Classification.created_at).desc())
                ).all()

            last_queued = {
                name: last_queued[name] for name in tns_names if name in last_queued
            }
            batch = sorted(tns_names, key=lambda name: last_queued.get(name, 0))[
                :name_refresh_batch_size
            ]
            for tns_name in batch:
                queue.append({"tns_source": tns_designation(tns_name)})
                last_queued[tns_name] = time.time()
            if batch:
                log(f"Queued {len(batch)} classified AT objects for a TNS name refresh")
        except Exception as e:
            log(f"Error queueing objects for a TNS name refresh: {e}")

        time.sleep(60 * 60 * name_refresh_interval_hours)


def api(queue):
    """Start the internal API that endpoint that receives requests from the main app

    Parameters
    ----------
    queue : list
        The queue to add the sources to, shared across threads
    """

    class QueueHandler(tornado.web.RequestHandler):
        def get(self):
            self.set_header("Content-Type", "application/json")
            self.write({"status": "success", "data": {"queue_length": len(queue)}})

        async def post(self):
            try:
                data = tornado.escape.json_decode(self.request.body)
            except json.JSONDecodeError:
                self.set_status(400)
                return self.write({"status": "error", "message": "Malformed JSON data"})

            if "tns_source" in data:
                queue.append({"tns_source": data["tns_source"]})
                self.set_status(200)
                return self.write(
                    {
                        "status": "success",
                        "message": "TNS request accepted into queue",
                        "data": {"queue_length": len(queue)},
                    }
                )

            self.set_status(400)
            return self.write(
                {"status": "error", "message": "TNS requests require a tns_source"}
            )

    app = tornado.web.Application([(r"/", QueueHandler)])
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    app.listen(cfg["ports.tns_retrieval_queue"])
    loop.run_forever()


@check_loaded(logger=log)
def service(*args, **kwargs):
    """Process the TNS retrieval queue"""

    queue = []
    threads = [
        Thread(target=process_queue, args=(queue,)),
        Thread(target=api, args=(queue,)),
        Thread(target=tns_watcher, args=(queue,)),
    ]
    # Started only when enabled, so a turned-off refresher is an absent thread
    # rather than a dead one the liveness check below would restart us over.
    if name_refresh_enabled:
        threads.append(Thread(target=tns_name_refresher, args=(queue,)))
    for thread in threads:
        thread.start()
    while True:
        log(f"Current TNS retrieval queue length: {len(queue)}")
        time.sleep(120)
        # Exit if any worker thread died (e.g. DB connection drop in a context
        # manager exit, outside the loop's try/except) so supervisor restarts us.
        if not all(thread.is_alive() for thread in threads):
            log("A TNS retrieval worker thread died, exiting for supervisor restart")
            sys.exit(1)


if __name__ == "__main__":
    """Start the internal API, the TNS watcher, and the TNS retrieval service"""
    try:
        service()
    except Exception as e:
        log(f"Error occurred in TNS retrieval queue: {str(e)}")
