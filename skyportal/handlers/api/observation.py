import functools
import io
import json
import time
import urllib
from collections import defaultdict
from io import StringIO
from typing import Annotated, Literal

import arrow
import astropy.units as u
import healpix_alchemy as ha
import numpy as np
import pandas as pd
import requests
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from astropy.time import Time, TimeDelta
from marshmallow.exceptions import ValidationError
from pydantic import BaseModel, ConfigDict, Field
from regions import Regions
from skyportal_py_models.observations import (
    MAX_OBSERVATIONS,
    ObservationAirmassPostBody,
    ObservationAirmassResponse,
    ObservationASCIIFilePostBody,
    ObservationExternalAPIDeleteBody,
    ObservationExternalAPIGetQuery,
    ObservationExternalAPIPostBody,
    ObservationGetQuery,
    ObservationPostBody,
    ObservationSimSurveyGetQuery,
    ObservationTreasureMapDeleteBody,
    ObservationTreasureMapPostBody,
    ObservationTreasureMapPostQuery,
)
from sqlalchemy.orm import (
    joinedload,
    selectinload,
    undefer,
)
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.custom_exceptions import AccessError
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ...models import (
    Allocation,
    ExecutedObservation,
    GcnEvent,
    GcnNotice,
    Group,
    Instrument,
    InstrumentField,
    InstrumentFieldTile,
    Localization,
    LocalizationTile,
    QueuedObservation,
    SurveyEfficiencyForObservationPlan,
    SurveyEfficiencyForObservations,
    Telescope,
    User,
    new_session,
)
from ...models.schema import ObservationExternalAPIHandlerPost
from ...utils.cache import Cache, cache_folder
from ...utils.calculations import airmass_from_altitude
from ...utils.observation_plan import combine_healpix_tuples, remove_missing_quadrants
from ...utils.parse import str_to_bool
from ...utils.simsurvey import (
    get_simsurvey_parameters,
)
from ..base import BaseHandler, format_doc
from .instrument import add_tiles
from .observation_plan import (
    TREASUREMAP_FILTERS,
    TREASUREMAP_INSTRUMENT_IDS,
    TREASUREMAP_URL,
    observation_simsurvey,
    observation_simsurvey_plot,
)

AllocationId = Annotated[
    int, Field(description="ID for the allocation to delete queue")
]
InstrumentId = Annotated[int, Field(description="ID for the instrument to submit")]

env, cfg = load_env()

log = make_log("api/observation")

cache_dir = f"{cache_folder}/localization_instrument_queries"
cache = Cache(
    cache_dir=cache_dir,
    max_items=cfg.get("misc.max_items_in_localization_instrument_query_cache", 100),
    max_age=cfg.get("misc.minutes_to_keep_localization_instrument_query_cache", 24 * 60)
    * 60,  # defaults to 1 day
)


def add_queued_observations(instrument_id, obstable):
    """Fetch queued observations from ZTF scheduler.
    instrument_id: int
        ID of the instrument
    obstable: pandas.DataFrame
        A dataframe returned from the ZTF scheduler queue
    """

    session = new_session()

    # Schedulers that report pointings by position (e.g. Rubin ObsLocTAP) rather
    # than a fixed field grid: create the fields on the fly, as add_observations does.
    if ("RA" in obstable) and ("Dec" in obstable) and not ("field_id" in obstable):
        instrument = session.get(Instrument, instrument_id)
        regions = Regions.parse(instrument.region, format="ds9")
        field_ids = add_tiles(
            instrument.id,
            instrument.name,
            regions,
            obstable[["RA", "Dec"]],
            session=session,
        )
        obstable["field_id"] = field_ids

    try:
        observations = []
        for index, row in obstable.iterrows():
            field_id = int(row["field_id"])
            field = session.scalars(
                sa.select(InstrumentField).where(
                    InstrumentField.instrument_id == instrument_id,
                    InstrumentField.field_id == field_id,
                )
            ).first()
            if field is None:
                return log(
                    f"Unable to add observations for instrument {instrument_id}: Missing field {field_id}"
                )

            observations.append(
                QueuedObservation(
                    queue_name=row["queue_name"],
                    instrument_id=row["instrument_id"],
                    instrument_field_id=field.id,
                    obstime=row["obstime"],
                    validity_window_start=row["validity_window_start"],
                    validity_window_end=row["validity_window_end"],
                    exposure_time=row["exposure_time"],
                    filt=row["filter"],
                )
            )
        session.add_all(observations)
        session.commit()

        flow = Flow()
        flow.push("*", "skyportal/REFRESH_QUEUED_OBSERVATIONS")

        return log(
            f"Successfully added queued observations for instrument {instrument_id}"
        )
    except Exception as e:
        return log(
            f"Unable to add queued observations for instrument {instrument_id}: {e}"
        )
    finally:
        session.close()


def add_observations(instrument_id, obstable, *, atomic=False):
    """Post executed observations for a given instrument.
    obstable is a pandas DataFrame of the form:

   observation_id  field_id       obstime   seeing    limmag  exposure_time  \
0        84434604         1  2.458599e+06  1.57415  20.40705             30
1        84434651         1  2.458599e+06  1.58120  20.49405             30
2        84434696         1  2.458599e+06  1.64995  20.56030             30
3        84434741         1  2.458599e+06  1.54945  20.57400             30
4        84434788         1  2.458599e+06  1.62870  20.60385             30

  filter  processed_fraction airmass
0   ztfr                 1.0    None
1   ztfr                 1.0    None
2   ztfr                 1.0    None
3   ztfr                 1.0    None
4   ztfr                 1.0    None
     """

    session = new_session()

    try:
        # if the fields do not yet exist, we need to add them
        if ("RA" in obstable) and ("Dec" in obstable) and not ("field_id" in obstable):
            instrument = session.get(Instrument, instrument_id)
            regions = Regions.parse(instrument.region, format="ds9")
            field_data = obstable[["RA", "Dec"]]
            field_ids = add_tiles(
                instrument.id, instrument.name, regions, field_data, session=session
            )
            obstable["field_id"] = field_ids
    except Exception:
        session.close()
        raise

    try:
        if atomic:
            # Hold the lock across the existing-ID check and the batch insert.
            session.execute(
                sa.select(
                    sa.func.pg_advisory_xact_lock(
                        sa.func.hashtext("executed-observations"), int(instrument_id)
                    )
                )
            )

        id_mapper = {}  # mapper from Instrument.field_id to InstrumentField.id
        unique_field_ids = obstable["field_id"].unique()
        unique_field_ids_batched = np.array_split(
            unique_field_ids, 1 if atomic else 100
        )
        for field_ids in unique_field_ids_batched:
            fields = (
                session.scalars(
                    sa.select(InstrumentField).where(
                        InstrumentField.instrument_id == int(instrument_id),
                        InstrumentField.field_id.in_([int(f) for f in field_ids]),
                    )
                )
                .unique()
                .all()
            )
            missing = list(set(field_ids) - {f.field_id for f in fields})
            if len(missing) > 0:
                message = f"Unable to add observations for instrument {instrument_id}: {len(missing)} fields are missing: {missing[:100]}"
                if atomic:
                    raise ValueError(message)
                return log(message)
            for field in fields:
                id_mapper[field.field_id] = field.id

        del unique_field_ids, unique_field_ids_batched

        # Include the previous coordinate-based ID when checking Rubin replays.
        legacy_ids = obstable.get("legacy_observation_id")
        ids = obstable["observation_id"]
        if legacy_ids is not None:
            ids = pd.concat([ids, legacy_ids])
        unique_observation_ids = ids.unique()
        unique_observation_ids_batched = np.array_split(
            unique_observation_ids, 1 if atomic else 100
        )
        existing_ids = set()
        for observation_ids in unique_observation_ids_batched:
            observations = session.scalars(
                sa.select(ExecutedObservation.observation_id).where(
                    ExecutedObservation.instrument_id == int(instrument_id),
                    ExecutedObservation.observation_id.in_(
                        [int(o) for o in observation_ids]
                    ),
                )
            ).all()
            existing_ids.update(observations)

        exists = obstable["observation_id"].isin(existing_ids)
        if legacy_ids is not None:
            exists |= legacy_ids.isin(existing_ids)
        if exists.any():
            log(
                f"Skipping {exists.sum()} of {len(obstable)} observations for instrument {instrument_id} that already exist"
            )
            obstable = obstable.loc[~exists]

        obstable = obstable.assign(
            airmass=pd.to_numeric(obstable.get("airmass"), errors="coerce")
        )
        # again, batch the insertions. Split the positional indices (a numpy
        # array) and slice with iloc, rather than np.array_split(obstable, ...):
        # as of pandas 3.0 the latter returns numpy ndarrays (not DataFrames),
        # which lack .iterrows().
        indexes = np.arange(len(obstable))
        chunks = [indexes] if atomic else np.array_split(indexes, 100)
        for index_chunk in chunks:
            if len(index_chunk) == 0:
                continue
            chunk = obstable.iloc[index_chunk]
            observations = []
            try:
                for _, row in chunk.iterrows():
                    # enable multiple obstime formats
                    try:
                        # can catch iso and isot this way
                        obstime = Time(row["obstime"])
                    except ValueError:
                        # otherwise catch jd as the numerical example
                        obstime = Time(row["obstime"], format="jd")

                    observations.append(
                        ExecutedObservation(
                            instrument_id=instrument_id,
                            observation_id=int(row["observation_id"]),
                            instrument_field_id=int(id_mapper[row["field_id"]]),
                            obstime=obstime.datetime,
                            airmass=(
                                float(row["airmass"])
                                if np.isfinite(row["airmass"])
                                else None
                            ),
                            seeing=row.get("seeing", None),
                            limmag=(
                                float(row["limmag"])
                                if pd.notna(row.get("limmag"))
                                else None
                            ),
                            exposure_time=int(row["exposure_time"]),
                            filt=row["filter"],
                            processed_fraction=float(row["processed_fraction"]),
                            processed_quadrants=row.get("processed_quadrants"),
                            target_name=row["target_name"],
                        )
                    )
                session.add_all(observations)
                session.commit()
            except Exception as e:
                session.rollback()
                if atomic:
                    raise
                return log(
                    f"Unable to add observations for instrument {instrument_id}: {e}"
                )

        flow = Flow()
        flow.push("*", "skyportal/REFRESH_OBSERVATIONS")

        return log(f"Successfully added observations for instrument {instrument_id}")
    except Exception as e:
        if atomic:
            raise
        return log(f"Unable to add observations for instrument {instrument_id}: {e}")
    finally:
        session.close()


async def _coverage_stats_python(
    session,
    localizationtilescls,
    localization,
    min_probdensity,
    obs_query,
    stats_logging,
):
    """Return (area, prob) covered by the observed fields, via numpy tile overlaps."""
    obs_subquery = obs_query.subquery()
    t0 = time.time()
    localization_tiles_result = await session.scalars(
        sa.select(localizationtilescls)
        .where(
            localizationtilescls.localization_id == localization.id,
            localizationtilescls.probdensity >= min_probdensity,
        )
        .order_by(localizationtilescls.probdensity.desc())
        .distinct()
    )
    localization_tiles = localization_tiles_result.all()
    if stats_logging:
        log(
            "STATS: ",
            f"Number of localization tiles= {len(localization_tiles)}. "
            f"Runtime= {time.time() - t0:.2f}s. ",
        )

    t0 = time.time()
    field_tiles_result = await session.execute(
        sa.select(
            InstrumentFieldTile.instrument_field_id,
            InstrumentFieldTile.healpix.lower,
            InstrumentFieldTile.healpix.upper,
        )
        .join(
            obs_subquery,
            InstrumentFieldTile.instrument_field_id
            == obs_subquery.c.instrument_field_id,
        )
        .order_by(InstrumentFieldTile.healpix.lower)
        .distinct()
    )
    field_tiles = field_tiles_result.all()

    processed = {}
    if "processed_quadrants" in obs_subquery.c:
        quadrants_result = await session.execute(
            sa.select(
                obs_subquery.c.instrument_field_id,
                obs_subquery.c.processed_quadrants,
            )
        )
        for field_id, quadrants in quadrants_result:
            known = processed.get(field_id, set())
            processed[field_id] = (
                None if quadrants is None or known is None else known | set(quadrants)
            )
    unprocessed = defaultdict(list)
    for field_id, quadrants in processed.items():
        if quadrants is not None and len(quadrants) < 64:
            unprocessed[tuple(sorted(set(range(64)) - quadrants))].append(field_id)
    trimmed = {field_id for ids in unprocessed.values() for field_id in ids}

    instrument_field_tuples = [
        (lower, upper)
        for field_id, lower, upper in field_tiles
        if field_id not in trimmed
    ]
    if trimmed:
        from mocpy import MOC

        fields_result = await session.execute(
            sa.select(
                InstrumentField.id, InstrumentField.ra, InstrumentField.dec
            ).where(InstrumentField.id.in_(trimmed))
        )
        coords = {field_id: (ra, dec) for field_id, ra, dec in fields_result}
        ranges = defaultdict(list)
        for field_id, lower, upper in field_tiles:
            if field_id in trimmed:
                ranges[field_id].append((lower, upper))
        for quadrants, ids in unprocessed.items():
            ids = [field_id for field_id in ids if field_id in ranges]
            if not ids:
                continue
            mocs = remove_missing_quadrants(
                [MOC.from_depth29_ranges(10, np.array(ranges[i])) for i in ids],
                [coords[i][0] for i in ids],
                [coords[i][1] for i in ids],
                list(quadrants),
            )
            instrument_field_tuples += [
                (int(lower), int(upper))
                for moc in mocs
                for lower, upper in moc.to_depth29_ranges
            ]
        instrument_field_tuples.sort()

    field_lower_bounds = np.array([f[0] for f in instrument_field_tuples])
    field_upper_bounds = np.array([f[1] for f in instrument_field_tuples])

    if stats_logging:
        log(
            "STATS: ",
            f"Number of field tiles= {len(instrument_field_tuples)}. "
            f"Runtime= {time.time() - t0:.2f}s. ",
        )

    t0 = time.time()
    merged_tuples = combine_healpix_tuples(instrument_field_tuples)
    total_area = sum(t[1] - t[0] for t in merged_tuples)
    total_area *= ha.constants.PIXEL_AREA
    if stats_logging:
        log(
            "STATS: ",
            f"len(merged_tuples)= {len(merged_tuples)}, "
            f"total_area= {total_area:.2f}. "
            f"Runtime= {time.time() - t0:.2f}s. ",
        )

    t0 = time.time()
    intarea = 0  # total area covered by instrument field tiles
    intprob = 0  # total probability covered by instrument field tiles

    for i, t in enumerate(localization_tiles):
        # has True values where tile t has any overlap with one of the fields
        overlap_array = np.logical_and(
            t.healpix.lower <= field_upper_bounds,
            t.healpix.upper >= field_lower_bounds,
        )
        overlap_indices = np.where(overlap_array)[0]

        # only add area/prob if there's any overlap
        overlap = 0
        if len(overlap_indices) > 0:
            # print(f'sum(overlap_array): {np.sum(overlap_array)}')
            lower_upper = zip(
                field_lower_bounds[overlap_indices],
                field_upper_bounds[overlap_indices],
            )
            # tuples of (lower, upper) for all fields that overlap with tile t
            new_fields = [(tup[0], tup[1]) for tup in lower_upper]

            # combine any overlapping fields
            output_fields = combine_healpix_tuples(new_fields)

            # get the area of the combined fields that overlaps with tile t
            for lower, upper in output_fields:
                mx = np.minimum(t.healpix.upper, upper)
                mn = np.maximum(t.healpix.lower, lower)
                overlap += mx - mn

        intarea += overlap
        intprob += t.probdensity * overlap

    # sum_probability *= ha.constants.PIXEL_AREA
    intarea *= ha.constants.PIXEL_AREA
    intprob *= ha.constants.PIXEL_AREA

    if stats_logging:
        log(
            "STATS: ",
            f"area= {intarea}, prob= {intprob}. Runtime= {time.time() - t0:.2f}s. ",
        )

    return intarea, intprob


async def _coverage_stats_db(
    session,
    localizationtilescls,
    localization,
    min_probdensity,
    obs_query,
    stats_logging,
):
    """Same as _coverage_stats_python, via a healpix union in the database."""
    # below is old code that is too slow to use at scale
    # we may be able to speed it up at some point, then
    # it may be good to have this as reference for what
    # the queries should look like

    t0 = time.time()
    obs_subquery = obs_query.subquery()
    fields_query = sa.select(InstrumentField.id).join(
        obs_subquery,
        InstrumentField.id == obs_subquery.c.instrument_field_id,
    )
    fields_result = await session.scalars(fields_query)
    field_ids = fields_result.unique().all()

    union = (
        sa.select(ha.func.union(InstrumentFieldTile.healpix).label("healpix"))
        .where(InstrumentFieldTile.instrument_field_id.in_(field_ids))
        .distinct()
        .subquery()
    )

    area = sa.func.sum(union.columns.healpix.area)
    prob = sa.func.sum(
        localizationtilescls.probdensity
        * (union.columns.healpix * localizationtilescls.healpix).area
    )
    query_area = sa.select(area).filter(
        localizationtilescls.localization_id == localization.id,
        localizationtilescls.probdensity >= min_probdensity,
        union.columns.healpix.overlaps(localizationtilescls.healpix),
    )
    query_prob = sa.select(prob).filter(
        localizationtilescls.localization_id == localization.id,
        localizationtilescls.probdensity >= min_probdensity,
        union.columns.healpix.overlaps(localizationtilescls.healpix),
    )
    intprob_result = await session.execute(query_prob)
    intprob = intprob_result.scalar_one()
    intarea_result = await session.execute(query_area)
    intarea = intarea_result.scalar_one()

    if intprob is None:
        intprob = 0.0
    if intarea is None:
        intarea = 0.0

    if stats_logging:
        log(
            f"STATS: area= {intarea}, prob= {intprob}. Runtime= {time.time() - t0:.2f}s. "
        )

    return intarea, intprob


# sortBy values to attribute names, looked up on the executed or queued model.
OBSERVATION_SORT_COLUMNS = {
    "obstime": "obstime",
    "observation_id": "observation_id",
    "exposure_time": "exposure_time",
    "seeing": "seeing",
    "airmass": "airmass",
    "limmag": "limmag",
    "filt": "filt",
    "instrument_name": "instrument_id",
    "target_name": "target_name",
    "queue_name": "queue_name",
    "validity_window_start": "validity_window_start",
    "validity_window_end": "validity_window_end",
}


@format_doc(MAX_OBSERVATIONS=MAX_OBSERVATIONS)
def _observation_airmass(observer, ra, dec, times):
    targets = SkyCoord(ra=ra, dec=dec, unit=u.deg)
    altitude = observer.altaz(times, targets).alt.degree
    return altitude, airmass_from_altitude(altitude, below_horizon=np.nan)


def _add_observation_airmass_estimates(observations, rows):
    by_site = defaultdict(list)
    for observation, row in zip(observations, rows):
        if observation.airmass is not None and np.isfinite(observation.airmass):
            continue
        field = observation.field
        telescope = observation.instrument.telescope
        if (
            field.ra is not None
            and field.dec is not None
            and 0 <= field.ra <= 360
            and -90 <= field.dec <= 90
            and telescope.observer is not None
        ):
            by_site[telescope].append((observation, row))

    for telescope, pairs in by_site.items():
        records, summaries = zip(*pairs)
        _, airmass = _observation_airmass(
            telescope.observer,
            [record.field.ra for record in records],
            [record.field.dec for record in records],
            Time([record.obstime for record in records], scale="utc"),
        )
        for row, value in zip(summaries, airmass):
            if np.isfinite(value):
                row["estimated_airmass"] = round(float(value), 2)


async def get_observations(
    session,
    start_date,
    end_date,
    telescope_name=None,
    instrument_name=None,
    localization_dateobs=None,
    localization_name=None,
    localization_cumprob=0.95,
    min_observations_per_field=1,
    return_statistics=False,
    stats_method="python",
    stats_logging=False,
    includeGeoJSON=False,
    observation_status="executed",
    n_per_page=100,
    page_number=1,
    sort_order=None,
    sort_by=None,
    include_airmass_estimates=False,
):
    """Query for list of observations

    Parameters
    ----------
    session: sqlalchemy.Session
        Database session for this transaction
    start_date: datetime
        Start time of the observations
    end_date: datetime
        End time of the observations
    telescope_name : skyportal.models.instrument.Telescope.name
        The name of the telescope that the request is made based on
    instrument_name : skyportal.models.instrument.Instrument.name
        The name of the instrument that the request is made based on
    localization_dateobs : skyportal.models.Localization.dateobs
        Event time in ISO 8601 format (`YYYY-MM-DDTHH:MM:SS.sss`).
        Each localization is associated with a specific GCNEvent by
        the date the event happened, and this date is used as a unique
        identifier. It can be therefore found as Localization.dateobs,
        queried from the /api/localization endpoint or dateobs in the
        GcnEvent page table.
    localization_name : skyportal.models.Localization.localization_name
        Name of localization / skymap to use.
        Can be found in Localization.localization_name queried from
        /api/localization endpoint or skymap name in GcnEvent page table.
    localization_cumprob : number
        Cumulative probability up to which to include fields.
        Defaults to 0.95.
    min_observations_per_field : int
        Minimum number of observations per field required to include observations.
    return_statistics: bool
        Boolean indicating whether to include integrated probability and area.
        Defaults to false.
    stats_method: str
        Method to use for calculating statistics. Defaults to 'python'.
        To use the database/postgres based method, use 'db'.
    stats_logging: bool
        Boolean indicating whether to log the stats computation time. Defaults to false.
    includeGeoJSON: bool
                Boolean indicating whether to include associated GeoJSON fields. Defaults to false.
    observation_status: str
        Whether to include queued or executed observations. Defaults to
            executed.
    n_per_page: int
        Number of observations to return per paginated request. Defaults to 100. Can be no larger than {MAX_OBSERVATIONS}.
    page_number: int
        Page number for paginated query results. Defaults to 1.
    include_airmass_estimates: bool
        Estimate missing airmass on returned executed observations.
    Returns
    -------
    dict
        observations : list
            ExecutedObservations in dictionary format
        probability: number
            Integrated probability
        area: number
            Area covered in square degrees
    """
    if return_statistics and localization_dateobs is None:
        raise ValueError(
            "localization_dateobs must be specified if return_statistics=True"
        )

    # cast numeric/boolean query-arg values that may arrive as strings
    try:
        localization_cumprob = float(localization_cumprob)
    except (TypeError, ValueError):
        localization_cumprob = 0.95
    return_statistics = str_to_bool(return_statistics, default=False)
    stats_logging = str_to_bool(stats_logging, default=False)
    includeGeoJSON = str_to_bool(includeGeoJSON, default=False)

    if observation_status == "executed":
        Observation = ExecutedObservation
    elif observation_status == "queued":
        Observation = QueuedObservation
    else:
        raise ValueError("observation_status should be executed or queued")

    obs_query = Observation.select(
        session.user_or_token,
        mode="read",
    ).where(
        Observation.obstime >= start_date,
        Observation.obstime <= end_date,
    )

    # optional: slice by Instrument
    if telescope_name is not None and instrument_name is not None:
        telescope = await session.scalar(
            Telescope.select(session.user_or_token).where(
                Telescope.name == telescope_name
            )
        )
        if telescope is None:
            raise ValueError(f"Missing telescope {telescope_name}")

        instrument = await session.scalar(
            Instrument.select(
                session.user_or_token, options=[selectinload(Instrument.fields)]
            ).where(
                Instrument.telescope == telescope, Instrument.name == instrument_name
            )
        )
        if instrument is None:
            raise ValueError(f"Missing instrument {instrument_name}")

        obs_query = obs_query.where(Observation.instrument_id == instrument.id)
    elif instrument_name is not None:
        instrument = await session.scalar(
            Instrument.select(
                session.user_or_token, options=[selectinload(Instrument.fields)]
            ).where(Instrument.name == instrument_name)
        )
        if instrument is None:
            raise ValueError(f"Missing instrument {instrument_name}")

        obs_query = obs_query.where(Observation.instrument_id == instrument.id)

    # optional: slice by GcnEvent localization
    if localization_dateobs is not None:
        if isinstance(localization_dateobs, str):
            localization_dateobs_parsed = arrow.get(localization_dateobs).naive
        else:
            localization_dateobs_parsed = localization_dateobs
        if localization_name is not None:
            localization = await session.scalar(
                Localization.select(session.user_or_token).where(
                    Localization.dateobs == localization_dateobs_parsed,
                    Localization.localization_name == localization_name,
                )
            )
            if localization is None:
                raise ValueError("Localization not found")
        else:
            event = await session.scalar(
                GcnEvent.select(
                    session.user_or_token,
                    options=[selectinload(GcnEvent.localizations)],
                ).where(GcnEvent.dateobs == localization_dateobs_parsed)
            )
            if event is None:
                raise ValueError("GCN event not found")
            localization = event.localizations[-1]

        partition_key = arrow.get(localization.dateobs).datetime
        localizationtile_partition_name = (
            f"{partition_key.year}_{partition_key.month:02d}"
        )
        localizationtilescls = LocalizationTile.partitions.get(
            localizationtile_partition_name, None
        )
        if localizationtilescls is None:
            localizationtilescls = LocalizationTile.partitions.get(
                "def", LocalizationTile
            )
        else:
            # check that there is actually a localizationTile with the given localization_id in the partition
            # if not, use the default partition
            if not (
                await session.scalar(
                    localizationtilescls.select(session.user_or_token).where(
                        localizationtilescls.localization_id == localization.id
                    )
                )
            ):
                localizationtilescls = LocalizationTile.partitions.get(
                    "def", LocalizationTile
                )

        cum_prob = (
            sa.func.sum(
                localizationtilescls.probdensity * localizationtilescls.healpix.area
            )
            .over(order_by=localizationtilescls.probdensity.desc())
            .label("cum_prob")
        )
        localizationtile_subquery = (
            sa.select(localizationtilescls.probdensity, cum_prob).filter(
                localizationtilescls.localization_id == localization.id
            )
        ).subquery()
        min_probdensity = (
            sa.select(
                sa.func.min(localizationtile_subquery.columns.probdensity)
            ).filter(localizationtile_subquery.columns.cum_prob <= localization_cumprob)
        ).scalar_subquery()

        if telescope_name is not None and instrument_name is not None:
            query_id = f"{str(localization.id)}_{str(instrument.id)}_{str(localization_cumprob)}"
        else:
            query_id = f"{str(localization.id)}_{str(localization_cumprob)}"
        cache_filename = cache[query_id]
        if cache_filename is not None:
            field_ids = np.load(cache_filename).tolist()
            field_tiles_query = (
                sa.select(InstrumentField.id)
                .where(InstrumentField.field_id.in_(field_ids))
                .distinct()
            )
            if telescope_name is not None and instrument_name is not None:
                field_tiles_query = field_tiles_query.where(
                    InstrumentField.instrument_id == instrument.id
                )

            field_tiles_result = await session.scalars(field_tiles_query)
            field_tiles = field_tiles_result.all()
            field_tiles_subquery = (
                sa.select(InstrumentField.id)
                .where(InstrumentField.id.in_(field_tiles))
                .subquery()
            )
        else:
            field_tiles_query = sa.select(InstrumentField.id).where(
                localizationtilescls.localization_id == localization.id,
                localizationtilescls.probdensity >= min_probdensity,
                InstrumentFieldTile.instrument_field_id == InstrumentField.id,
                InstrumentFieldTile.healpix.overlaps(localizationtilescls.healpix),
            )

            if telescope_name is not None and instrument_name is not None:
                field_tiles_query = field_tiles_query.where(
                    InstrumentFieldTile.instrument_id == instrument.id
                )

            field_tiles_subquery = field_tiles_query.distinct().subquery()

        obs_query = obs_query.join(
            field_tiles_subquery,
            Observation.instrument_field_id == field_tiles_subquery.c.id,
        ).distinct()

        if min_observations_per_field > 1:
            min_obs_subquery = (
                sa.select(
                    Observation.instrument_field_id,
                    sa.func.count(Observation.id).label("nobs"),
                )
                .where(
                    Observation.obstime >= start_date,
                    Observation.obstime <= end_date,
                )
                .group_by(Observation.instrument_field_id)
                .having(sa.func.count(Observation.id) >= min_observations_per_field)
                .subquery()
            )
            obs_query = obs_query.join(
                min_obs_subquery,
                Observation.instrument_field_id
                == min_obs_subquery.c.instrument_field_id,
            )

        if return_statistics:
            if stats_method == "python":
                intarea, intprob = await _coverage_stats_python(
                    session,
                    localizationtilescls,
                    localization,
                    min_probdensity,
                    obs_query,
                    stats_logging,
                )
            elif stats_method == "db":
                intarea, intprob = await _coverage_stats_db(
                    session,
                    localizationtilescls,
                    localization,
                    min_probdensity,
                    obs_query,
                    stats_logging,
                )
            else:
                raise ValueError(
                    f'Invalid stats_method: {stats_method}. Use "db" or "python"'
                )

    t0 = time.time()
    total_matches = await session.scalar(
        sa.select(sa.func.count()).select_from(obs_query)
    )

    if sort_by is None:
        order_by = Observation.instrument_id.desc()
    elif sort_by in OBSERVATION_SORT_COLUMNS:
        column = getattr(Observation, OBSERVATION_SORT_COLUMNS[sort_by])
        order_by = column if sort_order == "asc" else column.desc()
    else:
        raise ValueError(f"Sort column {sort_by} not known.")
    obs_query = obs_query.order_by(order_by)

    if n_per_page is not None:
        obs_query = obs_query.limit(n_per_page).offset((page_number - 1) * n_per_page)

    t0 = time.time()
    # eager-load `field` relationship for serialization below.
    # also undefer `contour_summary` when GeoJSON is requested.
    if includeGeoJSON:
        field_load = selectinload(Observation.field).undefer(
            InstrumentField.contour_summary
        )
    else:
        field_load = joinedload(Observation.field)
    obs_query = obs_query.options(field_load)
    estimate_airmass = include_airmass_estimates and Observation is ExecutedObservation
    if estimate_airmass:
        obs_query = obs_query.options(
            selectinload(ExecutedObservation.instrument).selectinload(
                Instrument.telescope
            )
        )
    observations_result = await session.scalars(obs_query)
    observations = observations_result.unique().all()

    observations_list = []
    for o in observations:
        o = {
            **o.to_dict(),
            "field": o.field.to_dict(),
        }
        observations_list.append(o)

    if estimate_airmass:
        await IOLoop.current().run_in_executor(
            None, _add_observation_airmass_estimates, observations, observations_list
        )

    data = {
        "observations": observations_list,
        "totalMatches": int(total_matches),
    }

    if includeGeoJSON:
        # features are JSON representations that the d3 stuff understands.
        # We use these to render the contours of the sky localization and
        # locations of the transients.

        geojson = []
        fields_in = []
        for ii, observation in enumerate(observations):
            if observation.instrument_field_id not in fields_in:
                fields_in.append(observation.instrument_field_id)
                geojson.append(observation.field.contour_summary)
            else:
                continue

        if return_statistics:
            data = {
                **data,
                "probability": intprob,
                "area": intarea * (180.0 / np.pi) ** 2,  # sq. degrees,
                "geojson": geojson,
                "field_ids": fields_in,
            }
        else:
            data = {
                **data,
                "geojson": geojson,
                "field_ids": fields_in,
            }

    else:
        if return_statistics:
            data = {
                **data,
                "probability": intprob,
                "area": intarea * (180.0 / np.pi) ** 2,  # sq. degrees
                "min_observations_per_field": (
                    min_observations_per_field
                    if min_observations_per_field is not None
                    else 1
                ),
            }
    return data


# Shared by the JSON and ASCII upload handlers once the data is a dict of columns.
def _validate_and_ingest_observations(handler, instrument, observation_data):
    unique_keys = set(observation_data.keys())
    field_id_keys = {
        "observation_id",
        "field_id",
        "obstime",
        "filter",
        "exposure_time",
    }
    radec_keys = {
        "observation_id",
        "RA",
        "Dec",
        "obstime",
        "filter",
        "exposure_time",
    }
    if not field_id_keys.issubset(unique_keys) and not radec_keys.issubset(unique_keys):
        return handler.error(
            "observation_id, field_id (or RA and Dec), obstime, filter, and exposure_time required in observation_data."
        )

    if (
        ("RA" in observation_data)
        and ("Dec" in observation_data)
        and not ("field_id" in observation_data)
    ):
        if instrument.region is None:
            return handler.error(
                "instrument.region must not be None if providing only RA and Dec."
            )

    for filt in observation_data["filter"]:
        if filt not in instrument.filters:
            return handler.error(f"Filter {filt} not present in {instrument.filters}")

    # fill in any missing optional parameters
    optional_parameters = [
        "airmass",
        "seeing",
        "limmag",
        "target_name",
    ]
    for key in optional_parameters:
        if key not in observation_data:
            observation_data[key] = [None] * len(observation_data["observation_id"])

    if "processed_fraction" not in observation_data:
        observation_data["processed_fraction"] = [1] * len(
            observation_data["observation_id"]
        )

    obstable = pd.DataFrame.from_dict(observation_data)
    instrument_id = instrument.id
    # run async
    IOLoop.current().run_in_executor(
        None,
        lambda: add_observations(instrument_id, obstable),
    )

    return handler.success()


class ObservationHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: ObservationPostBody = None):
        """
        ---
        summary: Ingest a set of ExecutedObservations
        description: Ingest a set of ExecutedObservations
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        body = self.parse_body(ObservationPostBody)
        telescope_name = body.telescopeName
        instrument_name = body.instrumentName
        observation_data = body.observationData

        if observation_data is None:
            return self.error(message="Missing observation_data")

        async with self.AsyncSession() as session:
            telescope = await session.scalar(
                Telescope.select(self.current_user).where(
                    Telescope.name == telescope_name
                )
            )
            if telescope is None:
                return self.error(message=f"Missing telescope {telescope_name}")

            instrument = await session.scalar(
                Instrument.select(
                    self.current_user,
                    options=[
                        selectinload(Instrument.fields).selectinload(
                            InstrumentField.tiles
                        ),
                        undefer(Instrument.region),
                    ],
                ).where(
                    Instrument.telescope == telescope,
                    Instrument.name == instrument_name,
                )
            )
            if instrument is None:
                return self.error(message=f"Missing instrument {instrument_name}")

            return _validate_and_ingest_observations(self, instrument, observation_data)

    @auth_or_token
    async def get(self, *, query: ObservationGetQuery = None):
        """
        ---
          summary: Get all observations
          description: >
            Retrieve observations. With includeAirmassEstimates enabled,
            executed rows without measured airmass can include estimated_airmass
            from the field center, exposure time, and fixed ground site.
            Airmass sorting uses the stored values.
          tags:
            - observations
          responses:
            200:
              content:
                application/json:
                  schema:
                    allOf:
                      - $ref: '#/components/schemas/Success'
                      - type: object
                        properties:
                          data:
                            type: object
                            properties:
                              observations:
                                type: array
                                items:
                                  $ref: '#/components/schemas/ExecutedObservation'
                              totalMatches:
                                type: integer
            400:
              content:
                application/json:
                  schema: Error
        """

        query = self.parse_query(ObservationGetQuery)

        if query.numPerPage > MAX_OBSERVATIONS:
            return self.error(
                f"numPerPage should be no larger than {MAX_OBSERVATIONS}."
            )

        if query.startDate is None:
            return self.error(message="Missing start_date")

        if query.endDate is None:
            return self.error(message="Missing end_date")

        if query.numberObservations < 1:
            return self.error(
                message="numberObservations must be greater than 0 if specified"
            )

        try:
            start_date = arrow.get(query.startDate.strip()).datetime
        except arrow.ParserError as e:
            return self.error(f"Invalid input for parameter start_date : {str(e)}")

        try:
            end_date = arrow.get(query.endDate.strip()).datetime
        except arrow.ParserError as e:
            return self.error(f"Invalid input for parameter end_date : {str(e)}")

        async with self.AsyncSession() as session:
            try:
                data = await get_observations(
                    session,
                    start_date,
                    end_date,
                    telescope_name=query.telescopeName,
                    instrument_name=query.instrumentName,
                    localization_dateobs=query.localizationDateobs,
                    localization_name=query.localizationName,
                    localization_cumprob=query.localizationCumprob,
                    min_observations_per_field=query.numberObservations,
                    return_statistics=query.returnStatistics,
                    stats_method=query.statsMethod,
                    stats_logging=query.statsLogging,
                    includeGeoJSON=query.includeGeoJSON,
                    observation_status=query.observationStatus,
                    n_per_page=query.numPerPage,
                    page_number=query.pageNumber,
                    sort_by=query.sortBy,
                    sort_order=query.sortOrder,
                    include_airmass_estimates=query.includeAirmassEstimates,
                )
            except ValueError as e:
                return self.error(str(e))

            return self.success(data=data)

    @auth_or_token
    async def delete(self, observation_id: int):
        """
        ---
        summary: Delete an observation
        description: Delete an observation
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        try:
            observation_id_int = int(observation_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid observation_id: {observation_id}")

        async with self.AsyncSession() as session:
            observation = await session.scalar(
                ExecutedObservation.select(self.current_user).where(
                    ExecutedObservation.id == observation_id_int
                )
            )
            if observation is None:
                return self.error("ExecutedObservation not found", status=404)

            if not observation.is_accessible_by(self.current_user, mode="delete"):
                return self.error(
                    "Insufficient permissions: ExecutedObservation can only be deleted by original poster"
                )

            await session.delete(observation)
            await session.commit()

            return self.success()


class ObservationAirmassHandler(BaseHandler):
    @auth_or_token
    async def post(
        self, *, body: ObservationAirmassPostBody = None
    ) -> ObservationAirmassResponse:
        """
        ---
        summary: Estimate geometric airmass at observation times
        description: >
          Calculate airmass for supplied pointings without creating or updating
          observation records. Airmass is null at or below the horizon.
        tags:
          - observations
        responses:
          200:
            description: Airmass samples in input order.
          400:
            description: Invalid samples or a telescope without a fixed ground site.
        """
        body = self.parse_body(ObservationAirmassPostBody)
        async with self.AsyncSession() as session:
            if body.instrument_id is not None:
                instrument = await session.scalar(
                    Instrument.select(
                        session.user_or_token,
                        options=[joinedload(Instrument.telescope)],
                    ).where(Instrument.id == body.instrument_id)
                )
                telescope = instrument.telescope if instrument else None
            else:
                telescope = await session.scalar(
                    Telescope.select(session.user_or_token).where(
                        Telescope.id == body.telescope_id
                    )
                )
            if telescope is None or telescope.observer is None:
                return self.error("A telescope with a fixed ground site is required.")

            moments = []
            for i, sample in enumerate(body.samples, start=1):
                try:
                    if sample.utc is not None:
                        value = sample.utc.replace(" ", "T", 1)
                        moment = Time(value, format="isot", scale="utc")
                    else:
                        moment = Time(sample.jd, format="jd", scale="utc")
                except ValueError:
                    return self.error(
                        f"Sample {i} needs a valid observation timestamp."
                    )
                moments.append(moment)

            times = Time(moments)
            altitudes, airmasses = await IOLoop.current().run_in_executor(
                None,
                _observation_airmass,
                telescope.observer,
                [sample.ra for sample in body.samples],
                [sample.dec for sample in body.samples],
                times,
            )
            return self.success(
                data={
                    "telescope_id": telescope.id,
                    "telescope": telescope.name,
                    "method": "Pickering (2002) geometric estimate",
                    "samples": [
                        {
                            "ra": sample.ra,
                            "dec": sample.dec,
                            "utc": time.isot + "Z",
                            "altitude_deg": round(float(altitude), 2),
                            "airmass": (
                                round(float(airmass), 2)
                                if np.isfinite(airmass)
                                else None
                            ),
                        }
                        for sample, time, altitude, airmass in zip(
                            body.samples, times, altitudes, airmasses
                        )
                    ],
                }
            )


class ObservationASCIIFileHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: ObservationASCIIFilePostBody = None):
        """
        ---
        summary: Upload observation from ASCII file
        description: Upload observation from ASCII file
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        body = self.parse_body(ObservationASCIIFilePostBody)
        observation_data = body.observationData
        instrument_id = body.instrumentID

        if observation_data is None:
            return self.error(message="Missing observation_data")

        try:
            instrument_id_int = int(instrument_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid instrument_id: {instrument_id}")

        async with self.AsyncSession() as session:
            instrument = await session.scalar(
                Instrument.select(
                    self.current_user,
                    options=[
                        selectinload(Instrument.fields).selectinload(
                            InstrumentField.tiles
                        ),
                        undefer(Instrument.region),
                    ],
                ).where(Instrument.id == instrument_id_int)
            )
            if instrument is None:
                return self.error(message=f"Missing instrument with ID {instrument_id}")
            try:
                observation_data = pd.read_table(
                    StringIO(observation_data), sep=","
                ).to_dict(orient="list")
            except Exception as e:
                return self.error(f"Unable to read in observation file: {e}")

            return _validate_and_ingest_observations(self, instrument, observation_data)


class ObservationExternalAPIHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: ObservationExternalAPIPostBody = None):
        """
        ---
        summary: Retrieve observations from external API
        description: Retrieve observations from external API
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        body = self.parse_body(ObservationExternalAPIPostBody)
        data = body.model_dump(exclude_unset=True)
        if "start_date" in data:
            data["start_date"] = arrow.get(data["start_date"].strip()).datetime
        else:
            data["start_date"] = Time.now() - TimeDelta(3 * u.day)
        if "end_date" in data:
            data["end_date"] = arrow.get(data["end_date"].strip()).datetime
        else:
            data["end_date"] = Time.now()

        try:
            data = ObservationExternalAPIHandlerPost.load(data)
        except ValidationError as e:
            return self.error(
                f"Invalid / missing parameters: {e.normalized_messages()}"
            )

        data["requester_id"] = self.associated_user_object.id
        data["last_modified_by_id"] = self.associated_user_object.id
        data["allocation_id"] = int(data["allocation_id"])

        async with self.AsyncSession() as session:
            allocation = await session.scalar(
                Allocation.select(
                    session.user_or_token,
                    options=[joinedload(Allocation.instrument)],
                ).where(Allocation.id == data["allocation_id"])
            )
            if allocation is None:
                return self.error(
                    f"Cannot find Allocation with ID: {data['allocation_id']}"
                )
            instrument = allocation.instrument

            if instrument.api_classname_obsplan is None:
                return self.error("Instrument has no remote observation plan API.")

            if not instrument.api_class_obsplan.implements()["retrieve"]:
                return self.error(
                    "Submitting executed observation plan requests to this Instrument is not available."
                )

            try:
                # we now retrieve and commit to the database the
                # executed observations
                await instrument.api_class_obsplan.retrieve(
                    allocation, data["start_date"], data["end_date"]
                )
                self.push_notification(
                    "Observation ingestion in progress. Should be available soon."
                )
                return self.success()
            except Exception as e:
                return self.error(f"Error in querying instrument API: {e}")

    @permissions(["Upload data"])
    async def get(
        self,
        allocation_id: AllocationId,
        *,
        query: ObservationExternalAPIGetQuery = None,
    ):
        """
        ---
        summary: Retrieve queued observations from external API
        description: Retrieve queued observations from external API
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: ArrayOfPlannedObservations
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(ObservationExternalAPIGetQuery)

        start_date = query.startDate
        end_date = query.endDate
        queues_only = query.queuesOnly

        if not queues_only:
            if start_date is None:
                return self.error(message="Missing start_date")

            if end_date is None:
                return self.error(message="Missing end_date")

            start_date = arrow.get(start_date.strip()).datetime
            end_date = arrow.get(end_date.strip()).datetime

        data = {}
        data["requester_id"] = self.associated_user_object.id
        data["last_modified_by_id"] = self.associated_user_object.id
        data["allocation_id"] = int(allocation_id)
        data["start_date"] = start_date
        data["end_date"] = end_date

        async with self.AsyncSession() as session:
            allocation = await session.scalar(
                Allocation.select(
                    session.user_or_token,
                    options=[joinedload(Allocation.instrument)],
                ).where(Allocation.id == data["allocation_id"])
            )
            if allocation is None:
                return self.error(
                    f"Cannot find Allocation with ID: {data['allocation_id']}"
                )

            instrument = allocation.instrument

            if instrument.api_classname_obsplan is None:
                return self.error("Instrument has no remote observation plan API.")

            if not instrument.api_class_obsplan.implements()["queued"]:
                return self.error(
                    "Submitting executed observation plan requests to this Instrument is not available."
                )

            try:
                # we now retrieve and commit to the database the
                # executed observations
                queue_names = await instrument.api_class_obsplan.queued(
                    allocation,
                    data["start_date"],
                    data["end_date"],
                    queues_only=queues_only,
                )
                if not queues_only:
                    self.push_notification(
                        "Planned observation ingestion in progress. Should be available soon."
                    )
                return self.success(data={"queue_names": queue_names})
            except Exception as e:
                return self.error(f"Error in querying instrument API: {e}")

    @permissions(["Upload data"])
    async def delete(
        self,
        allocation_id: AllocationId,
        *,
        body: ObservationExternalAPIDeleteBody = None,
    ):
        """
        ---
        summary: Delete queued observations from external API
        description: Delete queued observations from external API
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        body = self.parse_body(ObservationExternalAPIDeleteBody)

        if "queueName" not in body.model_fields_set:
            return self.error("queueName is a required argument")
        queue_name = body.queueName

        try:
            allocation_id_int = int(allocation_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid allocation_id: {allocation_id}")

        async with self.AsyncSession() as session:
            allocation = await session.scalar(
                Allocation.select(
                    session.user_or_token,
                    options=[joinedload(Allocation.instrument)],
                ).where(Allocation.id == allocation_id_int)
            )
            if allocation is None:
                return self.error(
                    f"Cannot find Allocation with ID: {allocation_id_int}"
                )

            instrument = allocation.instrument

            if instrument.api_classname_obsplan is None:
                return self.error("Instrument has no remote observation plan API.")

            if not instrument.api_class_obsplan.implements()["remove_queue"]:
                return self.error("Cannot delete queues from this Instrument.")

            try:
                await instrument.api_class_obsplan.remove_queue(
                    allocation, queue_name, self.associated_user_object.username
                )
                return self.success()
            except Exception as e:
                return self.error(f"Error in querying instrument API: {e}")


class ObservationTreasureMapHandler(BaseHandler):
    @auth_or_token
    async def post(
        self,
        instrument_id: InstrumentId,
        *,
        query: ObservationTreasureMapPostQuery = None,
        body: ObservationTreasureMapPostBody = None,
    ):
        """
        ---
        summary: Submit observations to TreasureMap
        description: Submit the executed observations to treasuremap.space
        tags:
          - observation plan requests
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(ObservationTreasureMapPostQuery)
        body = self.parse_body(ObservationTreasureMapPostBody)
        start_date = body.startDate
        end_date = body.endDate
        localization_dateobs = body.localizationDateobs
        localization_name = body.localizationName
        localization_cumprob = body.localizationCumprob
        min_observations_per_field = query.numberObservations

        if start_date is None:
            return self.error(message="Missing start_date")

        if end_date is None:
            return self.error(message="Missing end_date")

        if min_observations_per_field < 1:
            return self.error(
                message="numberObservations must be greater than 0 if specified"
            )

        start_date = arrow.get(start_date.strip()).datetime
        end_date = arrow.get(end_date.strip()).datetime

        try:
            instrument_id_int = int(instrument_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid instrument_id: {instrument_id}")

        async with self.AsyncSession() as session:
            instrument = await session.scalar(
                Instrument.select(
                    session.user_or_token, options=[joinedload(Instrument.telescope)]
                ).where(Instrument.id == instrument_id_int)
            )
            if instrument is None:
                return self.error(message=f"Invalid instrument ID {instrument_id}")

            treasuremap_id = None
            if instrument.treasuremap_id is None:
                if instrument.name in TREASUREMAP_INSTRUMENT_IDS:
                    treasuremap_id = TREASUREMAP_INSTRUMENT_IDS[instrument.name]
                else:
                    return self.error(
                        message=f"Instrument {instrument.name} does not have a TreasureMap ID associated with it"
                    )
            else:
                treasuremap_id = instrument.treasuremap_id

            data = await get_observations(
                session,
                start_date,
                end_date,
                telescope_name=instrument.telescope.name,
                instrument_name=instrument.name,
                localization_dateobs=localization_dateobs,
                localization_name=localization_name,
                localization_cumprob=localization_cumprob,
                min_observations_per_field=min_observations_per_field,
                return_statistics=False,
                n_per_page=MAX_OBSERVATIONS,
                page_number=1,
            )

            observations = data["observations"]
            if len(observations) == 0:
                return self.error(
                    "Need at least one observation to send to Treasure Map"
                )

            localization_dateobs_parsed = arrow.get(localization_dateobs).naive
            # graceid parses the deferred notice content
            event = await session.scalar(
                GcnEvent.select(
                    session.user_or_token,
                    options=[
                        selectinload(GcnEvent.gcn_notices).undefer(GcnNotice.content)
                    ],
                ).where(GcnEvent.dateobs == localization_dateobs_parsed)
            )
            if event is None:
                return self.error(
                    message=f"Invalid GcnEvent dateobs: {localization_dateobs}"
                )

            stmt = Allocation.select(session.user_or_token).where(
                Allocation.instrument_id == instrument.id
            )
            allocations_result = await session.scalars(stmt)
            allocations = allocations_result.all()

            api_token = None
            for allocation in allocations:
                altdata = allocation.altdata
                if altdata and "TREASUREMAP_API_TOKEN" in altdata:
                    api_token = altdata["TREASUREMAP_API_TOKEN"]
            if not api_token:
                return self.error("Missing allocation information.")

            graceid = event.graceid
            payload = {"api_token": api_token, "graceid": graceid}

            # first check that all planned_observations have a filt that is in the TREASUREMAP_FILTERS dict
            if not all(obs["filt"] in TREASUREMAP_FILTERS for obs in observations):
                return self.error(
                    "Not all planned_observations have a filt that is in the TREASUREMAP_FILTERS dict, they cannot be submitted"
                )

            # we first get the pointings that are already on treasuremap to avoid duplicates
            url = urllib.parse.urljoin(TREASUREMAP_URL, "api/v1/pointings")
            r = requests.get(
                url=url,
                json={
                    **payload,
                    "status": "completed",
                    "instrumentid": str(treasuremap_id),
                },
            )
            r.raise_for_status()
            existing_pointings = r.json()

            pointings = []
            for obs in observations:
                pointing = {}
                pointing["ra"] = obs["field"]["ra"]
                pointing["dec"] = obs["field"]["dec"]
                pointing["instrumentid"] = str(treasuremap_id)
                pointing["status"] = "completed"
                pointing["time"] = Time(obs["obstime"], format="datetime").isot
                pointing["depth"] = obs["limmag"]
                pointing["depth_unit"] = "ab_mag"
                if isinstance(TREASUREMAP_FILTERS[obs["filt"]], list):
                    pointing["central_wave"] = TREASUREMAP_FILTERS[obs["filt"]][0]
                    pointing["bandwidth"] = TREASUREMAP_FILTERS[obs["filt"]][1]
                    pointing["wavelength_unit"] = "angstrom"
                else:
                    pointing["band"] = TREASUREMAP_FILTERS[obs["filt"]]

                exists = False
                for existing_pointing in existing_pointings:
                    if (
                        all(
                            existing_pointing[key] == pointing[key]
                            for key in [
                                "status",
                                "depth",
                                "central_wave",
                                "bandwidth",
                            ]
                        )
                        and existing_pointing["instrumentid"] == treasuremap_id
                        and existing_pointing["position"]
                        == f"POINT ({pointing['ra']} {pointing['dec']})"
                        and existing_pointing["time"] == pointing["time"].split(".")[0]
                    ):
                        exists = True
                        break
                if not exists:
                    pointings.append(pointing)

            if len(pointings) == 0:
                return self.error(
                    "All existing executed observations have already been uploaded to Treasure Map already"
                )
            payload["pointings"] = pointings

            r = requests.post(url=url, json=payload)
            r.raise_for_status()
            request_json = r.json()
            errors = request_json["ERRORS"]
            if len(errors) > 0:
                return self.error(f"TreasureMap upload failed: {errors}")
            self.push_notification("TreasureMap upload succeeded")
            return self.success()

    @auth_or_token
    async def delete(
        self,
        instrument_id: InstrumentId,
        *,
        body: ObservationTreasureMapDeleteBody = None,
    ):
        """
        ---
        summary: Remove observations from TreasureMap
        description: Remove observations from treasuremap.space.
        tags:
          - observation plan requests
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        body = self.parse_body(ObservationTreasureMapDeleteBody)
        localization_dateobs = body.localizationDateobs

        try:
            instrument_id_int = int(instrument_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid instrument_id: {instrument_id}")

        async with self.AsyncSession() as session:
            instrument = await session.scalar(
                Instrument.select(
                    self.current_user,
                    options=[joinedload(Instrument.telescope)],
                ).where(Instrument.id == instrument_id_int)
            )
            if instrument is None:
                return self.error(message=f"Invalid instrument ID {instrument_id}")

            treasuremap_id = None
            if instrument.treasuremap_id is None:
                if instrument.name in TREASUREMAP_INSTRUMENT_IDS:
                    treasuremap_id = TREASUREMAP_INSTRUMENT_IDS[instrument.name]
                else:
                    return self.error(
                        message=f"Instrument {instrument.name} does not have a TreasureMap ID associated with it"
                    )
            else:
                treasuremap_id = instrument.treasuremap_id

            if localization_dateobs is not None:
                localization_dateobs_parsed = arrow.get(localization_dateobs).naive
            else:
                localization_dateobs_parsed = None

            # graceid parses the deferred notice content
            event = await session.scalar(
                GcnEvent.select(
                    self.current_user,
                    options=[
                        selectinload(GcnEvent.gcn_notices).undefer(GcnNotice.content)
                    ],
                ).where(GcnEvent.dateobs == localization_dateobs_parsed)
            )
            if event is None:
                return self.error(
                    message=f"Invalid GcnEvent dateobs: {localization_dateobs}"
                )

            allocations_result = await session.scalars(
                Allocation.select(self.current_user).where(
                    Allocation.instrument_id == instrument.id
                )
            )
            allocations = allocations_result.all()

            api_token = None
            for allocation in allocations:
                altdata = allocation.altdata
                if altdata and "TREASUREMAP_API_TOKEN" in altdata:
                    api_token = altdata["TREASUREMAP_API_TOKEN"]
            if not api_token:
                return self.error("Missing allocation information.")

            graceid = event.graceid
            payload = {
                "api_token": api_token,
                "graceid": graceid,
                "instrumentid": str(treasuremap_id),
            }

            baseurl = urllib.parse.urljoin(TREASUREMAP_URL, "api/v1/cancel_all")
            url = f"{baseurl}?{urllib.parse.urlencode(payload)}"
            r = requests.post(url=url)
            r.raise_for_status()
            request_text = r.text
            if "successfully" not in request_text:
                return self.error(f"TreasureMap delete failed: {request_text}")
            self.push_notification(f"TreasureMap delete succeeded: {request_text}.")
            return self.success()


def retrieve_observations_and_simsurvey(
    session,
    start_date,
    end_date,
    localization_id,
    instrument_id,
    survey_efficiency_analysis_id,
    survey_efficiency_analysis_type,
):
    """Query for observations and run survey analysis

    Parameters
    ----------

    session: sqlalchemy.Session
        Database session for this transaction
    start_date: datetime
        Start time of the observations
    end_date: datetime
        End time of the observations
    localization_id : int
        The id of the skyportal.models.localization.Localization that the request is made based on
    instrument_id : int
        The id of the skyportal.models.instrument.Instrument that the request is made based on
    survey_efficiency_analysis_id : int
        The id of the survey efficiency analysis for the request (either skyportal.models.survey_efficiency.SurveyEfficiencyForObservations or skyportal.models.survey_efficiency.SurveyEfficiencyForObservationPlan).
    survey_efficiency_analysis_type : str
        Either SurveyEfficiencyForObservations or SurveyEfficiencyForObservationPlan.
    """

    if survey_efficiency_analysis_type == "SurveyEfficiencyForObservations":
        survey_efficiency_analysis = session.scalars(
            sa.select(SurveyEfficiencyForObservations).where(
                SurveyEfficiencyForObservations.id == survey_efficiency_analysis_id
            )
        ).first()
        if survey_efficiency_analysis is None:
            raise ValueError(
                f"No SurveyEfficiencyForObservations with ID {survey_efficiency_analysis_id}"
            )
    elif survey_efficiency_analysis_type == "SurveyEfficiencyForObservationPlan":
        survey_efficiency_analysis = session.scalars(
            sa.select(SurveyEfficiencyForObservationPlan).where(
                SurveyEfficiencyForObservationPlan.id == survey_efficiency_analysis_id
            )
        ).first()
        if survey_efficiency_analysis is None:
            raise ValueError(
                f"No SurveyEfficiencyForObservationPlan with ID {survey_efficiency_analysis_id}"
            )
    else:
        raise ValueError(
            "survey_efficiency_analysis_type must be SurveyEfficiencyForObservations or SurveyEfficiencyForObservationPlan"
        )

    payload = survey_efficiency_analysis.payload

    instrument = session.scalars(
        sa.select(Instrument)
        .options(joinedload(Instrument.telescope))
        .where(Instrument.id == instrument_id)
    ).first()

    localization = session.scalars(
        sa.select(Localization).where(Localization.id == localization_id)
    ).first()

    # get_observations is async; bridge from this sync executor thread by
    # opening an AsyncVerifiedSession on a temporary event loop.
    import asyncio

    from baselayer.app.models import AsyncVerifiedSession

    user = session.user_or_token

    async def _fetch_observations():
        async with AsyncVerifiedSession(user) as asession:
            return await get_observations(
                asession,
                start_date,
                end_date,
                telescope_name=instrument.telescope.name,
                instrument_name=instrument.name,
                localization_dateobs=localization.dateobs,
                localization_name=localization.localization_name,
                localization_cumprob=payload["localization_cumprob"],
            )

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        data = loop.run_until_complete(_fetch_observations())
    finally:
        loop.close()

    observations = data["observations"]

    if len(observations) == 0:
        raise ValueError("Need at least one observation to run SimSurvey")

    unique_filters = list({observation["filt"] for observation in observations})

    if not set(unique_filters).issubset(set(instrument.sensitivity_data.keys())):
        raise ValueError("Need sensitivity_data for all filters present")

    for filt in unique_filters:
        if not {"exposure_time", "limiting_magnitude", "zeropoint"}.issubset(
            set(instrument.sensitivity_data[filt].keys())
        ):
            raise ValueError(
                f"Sensitivity_data dictionary missing keys for filter {filt}"
            )

    # get height and width
    stmt = (
        InstrumentField.select(session.user_or_token)
        .where(InstrumentField.id == observations[0]["field"]["id"])
        .options(undefer(InstrumentField.contour_summary))
    )
    field = session.scalars(stmt).first()
    if field is None:
        raise ValueError(
            f"Missing field {observations[0]['field']['id']} required to estimate field size"
        )
    contour_summary = field.to_dict()["contour_summary"]["features"][0]
    coordinates = np.squeeze(np.array(contour_summary["geometry"]["coordinates"]))
    coords = SkyCoord(
        coordinates[:, 0] * u.deg, coordinates[:, 1] * u.deg, frame="icrs"
    )
    width, height = None, None
    for c1 in coords:
        for c2 in coords:
            dra, ddec = c1.spherical_offsets_to(c2)
            dra = dra.to(u.deg)
            ddec = ddec.to(u.deg)
            if width is None and height is None:
                width = dra
                height = ddec
            else:
                if dra > width:
                    width = dra
                if ddec > height:
                    height = ddec

    observation_simsurvey(
        observations,
        localization.id,
        instrument.id,
        survey_efficiency_analysis_id,
        survey_efficiency_analysis_type,
        width=width.value,
        height=height.value,
        number_of_injections=payload["number_of_injections"],
        number_of_detections=payload["number_of_detections"],
        detection_threshold=payload["detection_threshold"],
        minimum_phase=payload["minimum_phase"],
        maximum_phase=payload["maximum_phase"],
        model_name=payload["model_name"],
        optional_injection_parameters=payload["optional_injection_parameters"],
    )

    flow = Flow()
    flow.push(
        "*",
        "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY",
        payload={"gcnEvent_dateobs": localization.dateobs},
    )


class ObservationSimSurveyHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, instrument_id: InstrumentId, *, query: ObservationSimSurveyGetQuery = None
    ):
        """
        ---
        summary: Perform SimSurvey efficiency calculation
        description: Perform simsurvey efficiency calculation
        tags:
          - observations
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        query = self.parse_query(ObservationSimSurveyGetQuery)

        start_date = query.startDate
        end_date = query.endDate
        localization_dateobs = query.localizationDateobs
        localization_name = query.localizationName
        localization_cumprob = query.localizationCumprob

        number_of_injections = query.numberInjections
        number_of_detections = query.numberDetections
        detection_threshold = query.detectionThreshold
        minimum_phase = query.minimumPhase
        maximum_phase = query.maximumPhase
        model_name = query.modelName
        optional_injection_parameters = json.loads(query.optionalInjectionParameters)

        from ...utils.survey_sim import (
            ALL_EFFICIENCY_MODEL_NAMES,
            DEFAULT_INLINE_SKYMAP_NSIDE,
            DEFAULT_MAX_INLINE_OBSERVATIONS,
            LEGACY_SIMSURVEY_MODELS,
            build_survey_sim_parameters,
            dispatch_survey_sim_analysis,
            find_survey_sim_service_async,
            normalize_inline_observations,
            serialize_inline_skymap,
        )

        if model_name not in ALL_EFFICIENCY_MODEL_NAMES:
            return self.error(
                f"{model_name} must be one of {', '.join(ALL_EFFICIENCY_MODEL_NAMES)}"
            )

        if model_name in LEGACY_SIMSURVEY_MODELS:
            optional_injection_parameters = get_simsurvey_parameters(
                model_name, optional_injection_parameters
            )

        group_ids = query.group_ids

        try:
            instrument_id_int = int(instrument_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid instrument_id: {instrument_id}")

        async with self.AsyncSession() as session:
            from ...utils.data_access import accessible_group_ids_async

            survey_sim_service = await find_survey_sim_service_async(
                session, self.current_user
            )
            if survey_sim_service is None and model_name not in LEGACY_SIMSURVEY_MODELS:
                return self.error(
                    f"{model_name} requires a configured survey-sim analysis service "
                    f"(legacy simsurvey only supports {', '.join(LEGACY_SIMSURVEY_MODELS)})"
                )

            if not group_ids:
                group_ids = await accessible_group_ids_async(self.current_user, session)

            try:
                stmt = Group.select(self.current_user).where(Group.id.in_(group_ids))
                groups_result = await session.scalars(stmt)
                groups = groups_result.all()
            except AccessError:
                return self.error("Could not find any accessible groups.", status=403)

            start_date = arrow.get(start_date.strip()).datetime
            end_date = arrow.get(end_date.strip()).datetime
            localization_dateobs_parsed = arrow.get(localization_dateobs).naive

            instrument = await session.scalar(
                Instrument.select(
                    self.current_user,
                    options=[
                        joinedload(Instrument.telescope),
                    ],
                ).where(
                    Instrument.id == instrument_id_int,
                )
            )
            if instrument is None:
                return self.error(message=f"Invalid instrument ID {instrument_id}")

            if survey_sim_service is None and instrument.sensitivity_data is None:
                return self.error("Need sensitivity_data to evaluate efficiency")

            if localization_name is None:
                localization = await session.scalar(
                    Localization.select(
                        self.current_user,
                    )
                    .where(Localization.dateobs == localization_dateobs_parsed)
                    .order_by(Localization.created_at.desc())
                )
            else:
                localization = await session.scalar(
                    Localization.select(
                        self.current_user,
                    )
                    .where(Localization.dateobs == localization_dateobs_parsed)
                    .where(Localization.localization_name == localization_name)
                )

            event = await session.scalar(
                GcnEvent.select(
                    self.current_user,
                ).where(GcnEvent.dateobs == localization_dateobs_parsed)
            )
            if event is None:
                return self.error("GCN event not found")

            payload = {
                "start_date": Time(start_date).isot,
                "end_date": Time(end_date).isot,
                "telescope_name": instrument.telescope.name,
                "instrument_name": instrument.name,
                "localization_dateobs": localization_dateobs,
                "localization_name": localization_name,
                "localization_cumprob": localization_cumprob,
                "number_of_injections": number_of_injections,
                "number_of_detections": number_of_detections,
                "detection_threshold": detection_threshold,
                "minimum_phase": minimum_phase,
                "maximum_phase": maximum_phase,
                "model_name": model_name,
                "optional_injection_parameters": optional_injection_parameters,
            }
            if survey_sim_service is not None:
                payload["backend"] = "survey-sim"
                obs_data = await get_observations(
                    session,
                    start_date,
                    end_date,
                    telescope_name=instrument.telescope.name,
                    instrument_name=instrument.name,
                    localization_dateobs=localization.dateobs,
                    localization_name=localization.localization_name,
                    localization_cumprob=localization_cumprob,
                    n_per_page=DEFAULT_MAX_INLINE_OBSERVATIONS,
                )
                inline_obs = normalize_inline_observations(
                    obs_data.get("observations") or [], instrument=instrument
                )
                if not inline_obs:
                    return self.error(
                        "Need at least one observation to evaluate efficiency"
                    )
                nside = int(
                    optional_injection_parameters.get("skymap_nside")
                    or DEFAULT_INLINE_SKYMAP_NSIDE
                )
                inline_skymap = await session.run_sync(
                    lambda _: serialize_inline_skymap(localization, nside=nside)
                )

            survey_efficiency_analysis = SurveyEfficiencyForObservations(
                requester_id=self.associated_user_object.id,
                instrument_id=instrument_id_int,
                gcnevent_id=event.id,
                localization_id=localization.id,
                groups=groups,
                payload=payload,
                status="running",
            )

            session.add(survey_efficiency_analysis)
            await session.commit()

            sea_id = survey_efficiency_analysis.id

            if survey_sim_service is not None:
                author = await session.get(User, self.associated_user_object.id)
                analysis_params = build_survey_sim_parameters(
                    model_name=model_name,
                    number_of_injections=number_of_injections,
                    number_of_detections=number_of_detections,
                    detection_threshold=detection_threshold,
                    maximum_phase=maximum_phase,
                    optional_injection_parameters=optional_injection_parameters,
                    instrument_name=instrument.name,
                    telescope_name=instrument.telescope.name,
                    start_date=Time(start_date).isot,
                    end_date=Time(end_date).isot,
                    localization_cumprob=localization_cumprob,
                    survey_efficiency_id=sea_id,
                    survey_efficiency_type="SurveyEfficiencyForObservations",
                )
                analysis_id = await dispatch_survey_sim_analysis(
                    session,
                    analysis_service=survey_sim_service,
                    event=event,
                    localization=localization,
                    author=author,
                    groups=groups,
                    analysis_parameters=analysis_params,
                    inline_skymap=inline_skymap,
                    inline_observations=inline_obs,
                    background=True,
                )
                survey_efficiency_analysis.payload = {
                    **payload,
                    "survey_sim_analysis_id": analysis_id,
                }
                await session.commit()

                self.push_all(
                    "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY",
                    payload={"gcnEvent_dateobs": localization_dateobs},
                )
                self.push_notification(
                    f"survey-sim analysis queued (ID {analysis_id}). Results will appear when complete."
                )
                return self.success(data={"id": sea_id, "analysis_id": analysis_id})

            self.push_all(
                "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY",
                payload={"gcnEvent_dateobs": localization_dateobs},
            )

            self.push_notification(
                "Simsurvey analysis in progress. Should be available soon."
            )

            # retrieve_observations_and_simsurvey is sync and runs in an executor
            # thread. Open a fresh sync Session inside that helper rather than
            # passing the async session through.
            localization_id_final = localization.id
            instrument_id_final = instrument.id

            def _run_simsurvey():
                sync_session = new_session()
                try:
                    sync_session.user_or_token = self.current_user
                    retrieve_observations_and_simsurvey(
                        sync_session,
                        start_date,
                        end_date,
                        localization_id_final,
                        instrument_id_final,
                        sea_id,
                        "SurveyEfficiencyForObservations",
                    )
                except Exception as e:
                    sync_session.rollback()
                    analysis = sync_session.get(SurveyEfficiencyForObservations, sea_id)
                    if analysis is not None:
                        analysis.status = f"failed: {e}"
                        sync_session.commit()
                    log(f"Unable to complete survey efficiency analysis {sea_id}: {e}")
                finally:
                    sync_session.close()

            IOLoop.current().run_in_executor(None, _run_simsurvey)

            return self.success(data={"id": sea_id})

    @auth_or_token
    async def delete(self, survey_efficiency_analysis_id: int):
        """
        ---
        summary: Delete a SimSurvey efficiency calculation
        description: Delete a simsurvey efficiency calculation.
        tags:
          - survey efficiency
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            sea_id = int(survey_efficiency_analysis_id)
        except (TypeError, ValueError):
            return self.error(
                f"Invalid survey_efficiency_analysis_id: {survey_efficiency_analysis_id}"
            )

        async with self.AsyncSession() as session:
            survey_efficiency_analysis = await session.scalar(
                SurveyEfficiencyForObservations.select(
                    session.user_or_token, mode="delete"
                )
                .where(SurveyEfficiencyForObservations.id == sea_id)
                .options(joinedload(SurveyEfficiencyForObservations.localization))
            )
            if survey_efficiency_analysis is None:
                return self.error(
                    f"Missing survey_efficiency_analysis for id {survey_efficiency_analysis_id}"
                )
            dateobs = survey_efficiency_analysis.localization.dateobs
            await session.delete(survey_efficiency_analysis)
            await session.commit()

            self.push_all(
                "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY",
                payload={"gcnEvent_dateobs": dateobs},
            )

            return self.success()


class ObservationSimSurveyPlotHandler(BaseHandler):
    @auth_or_token
    async def get(self, survey_efficiency_analysis_id: int):
        """
        ---
        summary: Create summary plot for SimSurvey
        description: Create a summary plot for a simsurvey efficiency calculation.
        tags:
          - survey efficiency
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            sea_id = int(survey_efficiency_analysis_id)
        except (TypeError, ValueError):
            return self.error(
                f"Invalid survey_efficiency_analysis_id: {survey_efficiency_analysis_id}"
            )

        async with self.AsyncSession() as session:
            survey_efficiency_analysis = await session.scalar(
                SurveyEfficiencyForObservations.select(session.user_or_token).where(
                    SurveyEfficiencyForObservations.id == sea_id
                )
            )
            if survey_efficiency_analysis is None:
                return self.error(
                    f"Missing survey_efficiency_analysis for id {survey_efficiency_analysis_id}"
                )

            if survey_efficiency_analysis.lightcurves is None:
                return self.error(
                    f"survey_efficiency_analysis for id {survey_efficiency_analysis_id} not complete"
                )

            output_format = "pdf"
            simsurvey_analysis = functools.partial(
                observation_simsurvey_plot,
                lcs=json.loads(survey_efficiency_analysis.lightcurves),
                output_format=output_format,
            )

            self.push_notification(
                "Simsurvey analysis in progress. Should be available soon."
            )
            rez = await IOLoop.current().run_in_executor(None, simsurvey_analysis)

            filename = rez["name"]
            data = io.BytesIO(rez["data"])

            await self.send_file(data, filename, output_type=output_format)


class ObservationQualityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument_id: int = Field(gt=0)
    observation_ids: list[Annotated[int, Field(gt=0)]] = Field(
        min_length=1, max_length=500
    )
    quality_status: Literal["pass", "warn", "fail"]
    quality_flags: dict | None = None


class ObservationQualityHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: ObservationQualityInput = None):
        """
        ---
        summary: Record quick-look quality flags for executed observations
        tags:
          - observations
        responses:
          200:
            description: Updated observation count
        """
        body = self.parse_body(ObservationQualityInput)
        async with self.AsyncSession() as session:
            instrument = await session.scalar(
                Instrument.select(session.user_or_token).where(
                    Instrument.id == body.instrument_id
                )
            )
            if instrument is None:
                return self.error(
                    f"Missing instrument with ID {body.instrument_id}", status=404
                )
            values = {"quality_status": body.quality_status}
            if body.quality_flags is not None:
                values["quality_flags"] = body.quality_flags
            result = await session.execute(
                sa.update(ExecutedObservation)
                .where(
                    ExecutedObservation.instrument_id == body.instrument_id,
                    ExecutedObservation.observation_id.in_(body.observation_ids),
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            if not result.rowcount:
                return self.error("No matching executed observations found", status=404)
            await session.commit()
            return self.success(
                data={
                    "updated": result.rowcount,
                    "quality_status": body.quality_status,
                }
            )
