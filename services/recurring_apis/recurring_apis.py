import asyncio
import json
import time
from datetime import timedelta

from astropy.time import Time

from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log
from skyportal.models import DBSession, RecurringAPI, User, UserNotification
from skyportal.tests import api
from skyportal.utils.assistant import SERVICE_TOKEN_PREFIX
from skyportal.utils.assistant_schedule import run_due_queries
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import HOST, check_loaded

env, cfg = load_env()

init_db(**cfg["database"])

log = make_log("recurring_apis")

MAX_SLEEP = cfg.get("misc", {}).get("max_seconds_to_sleep_recurring_apis_service", 60)
MAX_RETRIES = 10


def record_outcome(session, recurring_api, text, notify=True):
    log(text)
    session.add(recurring_api)
    if notify:
        session.add(
            UserNotification(
                user=recurring_api.owner,
                text=text,
                notification_type="Recurring API",
            )
        )
    session.commit()


def perform_api_calls(assistant_sleep=None):
    sleep_time = (
        MAX_SLEEP if assistant_sleep is None else min(MAX_SLEEP, assistant_sleep)
    )
    now = utcnow_naive()
    with DBSession() as session:
        try:
            user = session.query(User).where(User.id == 1).first()
            recurring_apis = session.scalars(
                RecurringAPI.select(user).where(
                    RecurringAPI.next_call <= now, RecurringAPI.active.is_(True)
                )
            ).all()
        except Exception as e:
            log(e)
            return

        for recurring_api in recurring_apis:
            # a non-positive delay would spin the next_call loop below forever
            if recurring_api.call_delay <= 0:
                recurring_api.active = False
                record_outcome(
                    session,
                    recurring_api,
                    f"Recurring API {recurring_api.id} has a call_delay of "
                    f"{recurring_api.call_delay} days and cannot schedule a next "
                    "call, deactivating it.",
                )
                continue

            tokens = [
                token
                for token in recurring_api.owner.tokens
                if not token.name.startswith(SERVICE_TOKEN_PREFIX)
            ]
            if not tokens:
                recurring_api.active = False
                record_outcome(
                    session,
                    recurring_api,
                    f"Recurring API {recurring_api.id} cannot run because its owner "
                    "has no API token, deactivating it.",
                )
                continue

            token = max(tokens, key=lambda token: len(token.acls)).id
            if isinstance(recurring_api.payload, str):
                data = json.loads(recurring_api.payload)
            elif isinstance(recurring_api.payload, dict):
                data = recurring_api.payload
            else:
                raise Exception("payload must be dictionary or string")

            if recurring_api.method.upper() == "POST":
                response_status, data = api(
                    recurring_api.method.upper(),
                    recurring_api.endpoint,
                    token=token,
                    host=HOST,
                    data=data,
                )
            elif recurring_api.method.upper() == "GET":
                response_status, data = api(
                    recurring_api.method.upper(),
                    recurring_api.endpoint,
                    token=token,
                    host=HOST,
                    params=data,
                )
            else:
                log("Unable to execute recurring API calls that are not GET or POST")
                continue

            while True:
                recurring_api.next_call += timedelta(days=recurring_api.call_delay)
                if recurring_api.next_call > Time(now, format="datetime"):
                    break

            if response_status == 200:
                recurring_api.number_of_retries = MAX_RETRIES
                text_to_send = f"Successfully called recurring API {recurring_api.id}"
            else:
                recurring_api.number_of_retries = recurring_api.number_of_retries - 1
                if recurring_api.number_of_retries <= 0:
                    recurring_api.active = False
                    text_to_send = f"Failed call to recurring API {recurring_api.id}: {str(data)}; Maximum Retries exceeded, deactivating service."
                else:
                    text_to_send = f"Failed call to recurring API {recurring_api.id}: {str(data)}; will try again {recurring_api.next_call}, remaining calls before deactivation: {recurring_api.number_of_retries}."

            record_outcome(
                session, recurring_api, text_to_send, notify=response_status != 200
            )

        next_recurring_api = session.scalars(
            RecurringAPI.select(user)
            .where(
                RecurringAPI.next_call > now,
                RecurringAPI.next_call <= now + timedelta(seconds=sleep_time),
                RecurringAPI.active.is_(True),
            )
            .order_by(RecurringAPI.next_call)
            .limit(1)
        ).first()
        if next_recurring_api is not None:
            dt = (next_recurring_api.next_call - now).total_seconds()
            sleep_time = min(sleep_time, dt)

    time.sleep(sleep_time)


@check_loaded(logger=log)
def service(*args, **kwargs):
    with asyncio.Runner() as runner:
        while True:
            assistant_sleep = None
            try:
                assistant_sleep = runner.run(run_due_queries(cfg))
            except Exception as exc:
                log(f"Scheduled assistant queries failed: {exc}")
            try:
                perform_api_calls(assistant_sleep)
            except Exception as exc:
                log(exc)


if __name__ == "__main__":
    service()
