"""Roman WFI pointings service.

Stores the footprint of every L2 imaging, prism and grism exposure at MAST in
roman_pointings, so /api/sources/<obj_id>/roman_coverage can say which
exposures cover a source without asking MAST. Each pass stores the exposures
of the last look_back_days, since MAST publishes them days to weeks after they
are taken; an element with none stored is first filled from backfill_start_mjd.

    python services/roman_pointings/roman_pointings.py --backfill [--since MJD]

reads the whole public archive once and exits.
"""

import argparse
import time
import uuid

import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.dialects.postgresql import insert

from baselayer.app.env import load_env
from baselayer.app.models import init_db, new_session, session_context_id, utcnow
from baselayer.log import make_log
from skyportal.models import RomanPointing
from skyportal.utils import roman_coverage as rc
from skyportal.utils.services import check_loaded

env, cfg = load_env()
log = make_log("roman_pointings")

init_db(**cfg["database"])

BATCH = 2000
UPDATED = (
    "program",
    "element",
    "detector",
    "t_min",
    "t_exptime",
    "s_ra",
    "s_dec",
    "vertices",
)


def load_settings(config):
    section = config.get("roman_pointings") or {}
    return {
        "interval": section.get("interval_seconds", 21600),
        "look_back_days": section.get("look_back_days", 30),
        "backfill_start_mjd": section.get("backfill_start_mjd", 61290),
        "elements": rc.parse_elements(section.get("elements")),
    }


def upsert(rows):
    """Add new pointings and rewrite those MAST changed; returns how many."""
    # MAST lists a few exposures twice, and one upsert cannot touch a row twice.
    rows = list({row["obs_id"]: row for row in rows}.values())
    table = RomanPointing.__table__
    changed = 0
    with new_session() as session:
        for start in range(0, len(rows), BATCH):
            statement = insert(table).values(rows[start : start + BATCH])
            new = statement.excluded
            statement = statement.on_conflict_do_update(
                index_elements=[table.c.obs_id],
                set_={**{name: new[name] for name in UPDATED}, "modified": utcnow},
                where=sa.or_(
                    *(table.c[name].is_distinct_from(new[name]) for name in UPDATED)
                ),
            )
            # Rows the WHERE leaves alone are not returned; rowcount is -1 here.
            changed += len(session.execute(statement.returning(table.c.id)).all())
        session.commit()
    return changed


def ingest(settings, start_mjd, end_mjd, fetch=rc.fetch_pointings):
    """Store each element's pointings that started in (start_mjd, end_mjd].

    Returns (pointings added or changed, elements MAST could not serve).
    """
    changed = failures = 0
    for element in settings["elements"]:
        try:
            rows = rc.fetch_span(element, start_mjd, end_mjd, fetch=fetch)
            changed += upsert(rows) if rows else 0
        except Exception as e:
            failures += 1
            log(f"Could not store {element} pointings since MJD {start_mjd:.1f}: {e}")
    return changed, failures


def missing_elements(elements):
    """The elements with no stored pointing, which still need their backfill."""
    with new_session() as session:
        stored = set(session.scalars(sa.select(RomanPointing.element).distinct()))
    return [element for element in elements if element not in stored]


def poll_once(settings, backfill=False, fetch=rc.fetch_pointings, now_mjd=None):
    """One pass: the look-back window, or the whole archive when backfilling.

    Returns the number of elements MAST could not serve.
    """
    now = Time.now().mjd if now_mjd is None else now_mjd
    start = (
        settings["backfill_start_mjd"] if backfill else now - settings["look_back_days"]
    )
    changed, failures = ingest(settings, start, now + 1, fetch)
    log(
        f"{changed} Roman pointing(s) added or changed since MJD {start:.1f}"
        + (f"; {failures} element(s) failed" if failures else "")
    )
    return failures


@check_loaded(logger=log)
def service(*args, **kwargs):
    settings = load_settings(cfg)
    log(f"Storing Roman WFI pointings from MAST every {settings['interval']}s")
    while True:
        session_context_id.set(uuid.uuid4().hex)
        try:
            missing = missing_elements(settings["elements"])
            stored = [e for e in settings["elements"] if e not in missing]
            for elements, backfill in ((missing, True), (stored, False)):
                if elements:
                    poll_once({**settings, "elements": elements}, backfill=backfill)
        except Exception as e:
            log(f"Error storing Roman pointings: {e}")
        time.sleep(settings["interval"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--since", type=float, help="first MJD of a backfill")
    args, _ = parser.parse_known_args()
    if args.backfill:
        settings = load_settings(cfg)
        if args.since is not None:
            settings["backfill_start_mjd"] = args.since
        session_context_id.set(uuid.uuid4().hex)
        poll_once(settings, backfill=True)
    else:
        try:
            service()
        except Exception as e:
            log(f"Error starting the Roman pointings service: {e}")
