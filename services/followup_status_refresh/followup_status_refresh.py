import asyncio
import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import init_db, session_context_id
from baselayer.log import make_log
from skyportal.facility_apis.lco import LCOAPI
from skyportal.facility_apis.soar import SOARAPI
from skyportal.facility_apis.wendelstein import WENDELSTEINAPI
from skyportal.handlers.api.followup_request import (
    followup_status_category_clause,
    withdraw_classified_requests,
)
from skyportal.models import Allocation, Classification, FollowupRequest, Instrument
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("followup_status_refresh")

init_db(**cfg["database"])

INTERVAL_SECONDS = 3600
LOOK_BACK_DAYS = 60
API_CLASSNAMES = [
    api.__name__
    for api in [*LCOAPI.__subclasses__(), *SOARAPI.__subclasses__(), WENDELSTEINAPI]
]


async def refresh(request_id):
    async with models.async_plain_session_factory() as session:
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request_id)
            .options(
                selectinload(FollowupRequest.allocation).selectinload(
                    Allocation.instrument
                ),
                selectinload(FollowupRequest.obj),
            )
        )
        status = request.status
        await request.instrument.api_class.get(request, session)
        await session.commit()
        if request.status != status:
            log(f"Request {request_id}: {status} -> {request.status}")
            Flow().push(
                "*",
                "skyportal/REFRESH_SOURCE",
                payload={"obj_key": request.obj.internal_key},
            )


async def retry_withdrawals():
    async with models.async_plain_session_factory() as session:
        classification_ids = (
            await session.scalars(
                sa.select(Classification.id)
                .join(FollowupRequest, FollowupRequest.obj_id == Classification.obj_id)
                .where(
                    FollowupRequest.purpose == "classification",
                    FollowupRequest.modified < Classification.created_at,
                    sa.or_(
                        followup_status_category_clause("pending"),
                        followup_status_category_clause("submitted"),
                    ),
                    Classification.created_at
                    >= utcnow_naive() - timedelta(days=LOOK_BACK_DAYS),
                )
                .distinct()
            )
        ).all()
    await withdraw_classified_requests(classification_ids)


async def refresh_all():
    async with models.async_plain_session_factory() as session:
        request_ids = (
            await session.scalars(
                sa.select(FollowupRequest.id)
                .join(Allocation)
                .join(Instrument)
                .where(
                    Instrument.api_classname.in_(API_CLASSNAMES),
                    FollowupRequest.status.in_(["submitted", "pending"]),
                    FollowupRequest.created_at
                    >= utcnow_naive() - timedelta(days=LOOK_BACK_DAYS),
                )
            )
        ).all()
    for request_id in request_ids:
        try:
            await refresh(request_id)
        except Exception as e:
            log(f"Error refreshing request {request_id}: {e}")


async def run():
    while True:
        session_context_id.set(uuid.uuid4().hex)
        try:
            await refresh_all()
        except Exception as e:
            log(f"Error refreshing follow-up requests: {e}")
        try:
            await retry_withdrawals()
        except Exception as e:
            log(f"Error retrying withdrawals: {e}")
        await asyncio.sleep(INTERVAL_SECONDS)


@check_loaded(logger=log)
def service(*args, **kwargs):
    asyncio.run(run())


if __name__ == "__main__":
    service()
