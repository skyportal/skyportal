"""In-core broker ingestion service.

Runs each active `Broker` whose provider implements `run_ingestion` (a
long-running consumer: Kafka/REST -> shared save transform). One asyncio task
per broker in a single event loop; the providers offload blocking I/O (e.g.
Kafka poll) via `asyncio.to_thread` so brokers don't starve each other.

Scales out to `brokers.ingest_processes` OS processes (supervisor numprocs).
Process 0 runs every broker; higher-index processes run only providers whose
ingestion is safe to replicate (a shared Kafka consumer group Kafka rebalances),
so REST-polling providers are not duplicated.

Enable with `brokers.ingest_enabled: true` in the config.
"""

import asyncio
import sys
import time
from datetime import timedelta

import sqlalchemy as sa

from baselayer.app import models as baselayer_models
from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log
from skyportal.broker_apis.boom import link_position_counterparts
from skyportal.models import Broker, Source, User
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

env, cfg = load_env()
log = make_log("broker_ingest")

init_db(**cfg["database"])

# This process's index within the broker_ingest program (supervisor --process).
_PROCESS_INDEX = 0
for _arg in sys.argv[1:]:
    if _arg.startswith("--process="):
        try:
            _PROCESS_INDEX = int(_arg.split("=", 1)[1])
        except ValueError:
            pass

# How often to re-scan the DB for newly-added / activated brokers.
RESCAN_INTERVAL = 60  # seconds

MAX_RETRY_INTERVAL = 3600  # seconds, ceiling on the wait between two attempts

COUNTERPARTS_INTERVAL_SECONDS = 60
COUNTERPARTS_LOOKBACK = timedelta(minutes=10)


async def _run_broker(broker, stop):
    """Run one broker's ingestion loop until `stop` is set, logging (not raising)
    on failure so a single broker crash doesn't take down the service. Returns
    whether it ended without crashing."""
    try:
        await broker.broker_class.run_ingestion(broker, stop=stop)
    except Exception as e:
        log(f"broker {broker.id} ({broker.name}) ingestion crashed: {e}")
        return False
    return True


async def _active_ingestion_brokers(session):
    brokers = (
        await session.scalars(
            sa.select(Broker).where(Broker.active.is_(True), Broker.ingest.is_(True))
        )
    ).all()
    wanted = {}
    for b in brokers:
        try:
            if not b.broker_class.implements().get("run_ingestion"):
                continue
            # Replica processes run only providers safe to replicate across a
            # shared Kafka consumer group; REST pollers stay on process 0. A
            # provider that is one or the other depending on its configuration
            # declares a callable and is asked about this broker.
            parallel = getattr(b.broker_class, "parallel_ingestion", False)
            if callable(parallel):
                parallel = parallel(b.altdata)
            if _PROCESS_INDEX > 0 and not parallel:
                continue
            session.expunge(b)  # detached: used from a long-lived task
            wanted[b.id] = b
        except Exception as e:
            log(f"skipping broker {b.id}: {e}")
    return wanted


async def _run_loop():
    running: dict[int, tuple[asyncio.Task, object, asyncio.Event]] = {}
    delay: dict[int, float] = {}
    next_try: dict[int, float] = {}

    while True:
        try:
            # Resolve on the baselayer module at call time: init_db() rebinds the
            # global there, but skyportal.models star-imported it as None at import
            # time and keeps that stale binding.
            async with baselayer_models.async_plain_session_factory() as session:
                wanted = await _active_ingestion_brokers(session)
        except Exception as e:
            # A failed listing says nothing about which brokers to stop.
            log(f"failed to list brokers: {e}")
            await asyncio.sleep(RESCAN_INTERVAL)
            continue

        # Stop brokers switched off, deactivated or deleted, and drop their entry
        # once the task has ended. Until then a broker re-enabled meanwhile waits
        # for the old consumer to drain.
        for bid, (task, _, stop) in list(running.items()):
            if bid not in wanted:
                stop.set()
                if task.done():
                    running.pop(bid)
                    delay.pop(bid, None)
                    next_try.pop(bid, None)

        now = time.monotonic()
        for bid, broker in wanted.items():
            entry = running.get(bid)
            if entry is not None:
                task, started_on, _ = entry
                if not task.done():
                    continue
                running.pop(bid)
                if broker.modified != started_on or task.result():
                    delay.pop(bid, None)
                    next_try.pop(bid, None)
                else:
                    delay[bid] = min(
                        delay.get(bid, RESCAN_INTERVAL) * 2, MAX_RETRY_INTERVAL
                    )
                    next_try[bid] = now + delay[bid]
                    log(f"retrying broker {bid} in {delay[bid]:.0f}s")
            if now < next_try.get(bid, 0):
                continue
            log(f"starting ingestion for broker {bid} ({broker.name})")
            stop = asyncio.Event()
            task = asyncio.create_task(_run_broker(broker, stop))
            running[bid] = (task, broker.modified, stop)

        await asyncio.sleep(RESCAN_INTERVAL)


async def _link_counterparts_loop():
    linked = {}
    since = utcnow_naive() - COUNTERPARTS_LOOKBACK
    while True:
        next_since = utcnow_naive() - COUNTERPARTS_LOOKBACK
        linked = {obj_id: at for obj_id, at in linked.items() if at >= since}
        try:
            async with baselayer_models.async_plain_session_factory() as session:
                user = await session.scalar(sa.select(User).where(User.id == 1))
                brokers = (
                    await session.scalars(
                        sa.select(Broker).where(
                            Broker.broker_classname == "BOOMBROKER",
                            Broker.active.is_(True),
                            Broker.ingest.is_(True),
                        )
                    )
                ).all()
                for broker in brokers:
                    session.expunge(broker)
                saves = (
                    await session.execute(
                        sa.select(Source.obj_id, sa.func.max(Source.saved_at))
                        .where(Source.active.is_(True), Source.saved_at >= since)
                        .group_by(Source.obj_id)
                    )
                ).all()
                for obj_id, saved_at in saves:
                    if linked.get(obj_id) == saved_at:
                        continue
                    linked[obj_id] = saved_at
                    try:
                        found = await link_position_counterparts(
                            obj_id, brokers, session, user
                        )
                        if found:
                            log(f"linked {obj_id} to {', '.join(sorted(found))}")
                    except Exception as e:
                        await session.rollback()
                        await session.refresh(user)
                        log(f"could not link {obj_id} to its counterparts: {e}")
        except Exception as e:
            log(f"counterpart linking failed: {e}")
        else:
            since = next_since
        await asyncio.sleep(COUNTERPARTS_INTERVAL_SECONDS)


async def _main():
    loops = [_run_loop()]
    if _PROCESS_INDEX == 0:
        loops.append(_link_counterparts_loop())
    await asyncio.gather(*loops)


@check_loaded(logger=log)
def service(*args, **kwargs):
    log(f"broker_ingest process {_PROCESS_INDEX} starting")
    asyncio.run(_main())


if __name__ == "__main__":
    if not cfg.get("brokers.ingest_enabled", False):
        log("broker ingestion disabled (set brokers.ingest_enabled: true to enable)")
        # Idle instead of exiting so supervisor doesn't restart-loop.
        import time

        while True:
            time.sleep(3600)
    else:
        service()
