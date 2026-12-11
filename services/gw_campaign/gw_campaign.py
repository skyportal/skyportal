import asyncio
import time

from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log
from skyportal.utils.gw_campaign import run_campaigns
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("gw_campaign")
init_db(**cfg["database"])


@check_loaded(logger=log)
def service(*args, **kwargs):
    with asyncio.Runner() as runner:
        while True:
            try:
                run_campaigns(runner)
            except Exception as exc:  # noqa: BLE001
                log(f"Could not scan for GW campaigns: {type(exc).__name__}")
            time.sleep(15)


if __name__ == "__main__":
    service()
