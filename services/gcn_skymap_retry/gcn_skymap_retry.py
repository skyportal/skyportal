import asyncio
from datetime import timedelta

import sqlalchemy as sa

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log
from skyportal.handlers.api.gcn import post_skymap_from_notice
from skyportal.models import GcnNotice
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("gcn_skymap_retry")

init_db(**cfg["database"])

INTERVAL_SECONDS = 120
LOOK_BACK_HOURS = 24
NOTICE_TYPES = ["FERMI_GBM_FIN_POS", "FERMI_GBM_SUBTHRESH"]


async def retry_all():
    async with models.async_plain_session_factory() as session:
        notices = (
            await session.execute(
                sa.select(GcnNotice.id, GcnNotice.dateobs, GcnNotice.sent_by_id).where(
                    GcnNotice.notice_type.in_(NOTICE_TYPES),
                    GcnNotice.localization_ingested.is_(False),
                    GcnNotice.created_at
                    >= utcnow_naive() - timedelta(hours=LOOK_BACK_HOURS),
                )
            )
        ).all()
    for notice_id, dateobs, sent_by_id in notices:
        try:
            async with models.async_plain_session_factory() as session:
                await post_skymap_from_notice(
                    dateobs,
                    notice_id,
                    sent_by_id,
                    session,
                    notify=False,
                    skip_planned=True,
                )
        except Exception as e:
            log(f"No skymap yet for notice {notice_id} of event {dateobs}: {e}")


async def run():
    while True:
        try:
            await retry_all()
        except Exception as e:
            log(f"Error retrying GCN skymaps: {e}")
        await asyncio.sleep(INTERVAL_SECONDS)


@check_loaded(logger=log)
def service(*args, **kwargs):
    asyncio.run(run())


if __name__ == "__main__":
    service()
