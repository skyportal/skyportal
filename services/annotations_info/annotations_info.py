import asyncio

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log
from skyportal.utils.annotations_info import get_annotations_info
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("annotations_info")

init_db(**cfg["database"])

INTERVAL_SECONDS = 1800


async def run():
    while True:
        try:
            async with models.async_plain_session_factory() as session:
                info = await get_annotations_info(session, refresh=True)
            log(f"Refreshed annotation keys for {len(info)} origins")
        except Exception as e:
            log(f"Error refreshing annotation keys: {e}")
        await asyncio.sleep(INTERVAL_SECONDS)


@check_loaded(logger=log)
def service(*args, **kwargs):
    asyncio.run(run())


if __name__ == "__main__":
    service()
