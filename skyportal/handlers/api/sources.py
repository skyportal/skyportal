import hashlib
import json
import re
import time

import arrow
import astropy.units as u
import numpy as np
import sqlalchemy as sa
from astropy.time import Time
from astropy_healpix import nside_to_level, pixel_resolution_to_nside
from conesearch_alchemy.math import cosd, sind
from geojson import Feature, Point
from mocpy import MOC
from sqlalchemy.sql import and_, bindparam, text

from baselayer.app.env import load_env
from baselayer.log import make_log
from skyportal.models import (
    Allocation,
    Annotation,
    Classification,
    Comment,
    Galaxy,
    Group,
    Localization,
    LocalizationTile,
    Obj,
    ObjPriorityScore,
    PhotStat,
    PriorityMetric,
    Source,
    SourceLabel,
    SpatialCatalog,
    SpatialCatalogEntry,
    Thumbnail,
    User,
    cosmo,
)

from ...utils.cache import Cache, array_to_bytes, cache_folder
from ...utils.calculations import radec2lb
from ...utils.naive_datetime import utcnow_naive

_, cfg = load_env()
cache_dir = f"{cache_folder}/sources_queries"
cache = Cache(
    cache_dir=cache_dir,
    max_age=cfg["misc.minutes_to_keep_source_query_cache"] * 60,
)
log = make_log("api/sources")
log_verbose = make_log("sources_verbose")

DEFAULT_SOURCES_PER_PAGE = 1000

SORT_BY = {
    "saved_at": "most_recent_saved_at",  # default
    "id": "objs.id",
    "alias": "objs.alias",
    "origin": "objs.origin",
    "ra": "objs.ra",
    "dec": "objs.dec",
    "redshift": "objs.redshift",
    "gcn_status": None,
    "favorites": None,
    "priority": None,
    # TODO: sort by classification
    # TODO: sort by sourcesconfirmed in GCN status
}

SORT_ORDER = [
    "asc",
    "desc",
]

NULL_FIELDS = [
    "origin",
    "alias",
    "redshift",
]

DEGRA = np.pi / 180.0
HOOG_REDSHIFT_A, HOOG_REDSHIFT_B = 2.99e5 * u.km / u.s, 350 * u.km / u.s

OPERATORS = {
    "eq": "=",
    "ne": "!=",
    "gt": ">",
    "ge": ">=",
    "lt": "<",
    "le": "<=",
}

tns_name_with_designation_pattern = re.compile(
    r"(at|sn)\d{1,4}[a-zA-Z]*", re.IGNORECASE
)
tns_name_no_designation_pattern = re.compile(r"^\d{1,4}[a-zA-Z]*", re.IGNORECASE)


def array2sql(array: list, type=sa.String, prefix="array"):
    binparam_names = [f"{prefix}_{i}" for i in range(len(array))]
    query_str = f"({','.join(f':{name}' for name in binparam_names)})"
    bindparams = [
        bindparam(name, value=value, type_=type)
        for name, value in zip(binparam_names, array)
    ]
    return query_str, bindparams


def radec2xyz(ra, dec):
    """
        Convert RA, Dec to Cartesian coordinates
    :param ra_deg:
    :param dec_deg:
    :return: x, y, z
    """
    return (cosd(ra) * cosd(dec), sind(ra) * cosd(dec), sind(dec))


def within(ra1, dec1, ra2, dec2, radius):
    """
        Test if this point is within a given radius of another point.
    :param other: Point
        The other point.
    :param radius: float
        The match radius in degrees.
    :return: bool
    """
    sin_radius = sind(radius)
    cos_radius = cosd(radius)
    carts = radec2xyz(ra1, dec1), radec2xyz(ra2, dec2)
    # Evaluate boolean expressions for bounding box test and dot product
    terms = (
        (lhs.between(rhs - 2 * sin_radius, rhs + 2 * sin_radius), lhs * rhs)
        for lhs, rhs in zip(*carts)
    )
    bounding_box_terms, dot_product_terms = zip(*terms)
    return and_(*bounding_box_terms, sum(dot_product_terms) >= cos_radius)


def cone_healpix_prefilter(ra, dec, radius):
    """Index-friendly prefilter clause for a cone search.

    Restricts the indexed, level-29 nested ``objs.healpix`` to the multi-order
    coverage of the cone so the planner can range-scan the index instead of
    computing trig over every row. This is a superset of the true cone, so
    ``within()`` still applies the exact match. Objs with a NULL healpix fall
    through to that exact test. Returns ``None`` if no coverage is produced.
    """
    # ~4 cells across the radius keeps the range count small at any radius.
    depth = int(
        np.clip(
            nside_to_level(pixel_resolution_to_nside((radius / 4) * u.deg, round="up")),
            1,
            29,
        )
    )
    ranges = MOC.from_cone(
        lon=ra * u.deg, lat=dec * u.deg, radius=radius * u.deg, max_depth=depth
    ).to_depth29_ranges
    if len(ranges) == 0:
        return None
    terms = ["objs.healpix IS NULL"]
    terms += [
        f"objs.healpix >= {int(lo)} AND objs.healpix < {int(hi)}" for lo, hi in ranges
    ]
    return "(" + " OR ".join(terms) + ")"


async def localization_healpix_prefilter(session, partition, localization_id, cumprob):
    """Index-friendly prefilter clause for a localization, as for a cone above.

    The tiles inside the credible level are merged into contiguous healpix
    ranges and emitted as literal bounds. Postgres cannot estimate a range
    containment whose operands are not constants -- it assumes the join is
    unselective and scans every obj -- so the constants are what let it use the
    ``objs.healpix`` index. Returns ``None`` if the level covers no tiles.
    """
    rows = (
        await session.execute(
            sa.text(
                f"""
                SELECT lower(rng), upper(rng) FROM (
                  SELECT unnest(range_agg(ranked.healpix)) AS rng FROM (
                    SELECT {partition}.healpix,
                           SUM({partition}.probdensity *
                               (upper({partition}.healpix) - lower({partition}.healpix))
                               * 3.6331963520923245e-18
                           ) OVER (ORDER BY {partition}.probdensity DESC) AS cum_prob
                    FROM {partition}
                    WHERE {partition}.localization_id = :localization_id
                  ) AS ranked
                  WHERE ranked.cum_prob <= :cumprob
                ) AS merged"""
            ),
            {"localization_id": localization_id, "cumprob": cumprob},
        )
    ).all()
    if not rows:
        return None
    terms = [
        f"(objs.healpix >= {int(lo)} AND objs.healpix < {int(hi)})" for lo, hi in rows
    ]
    return "(" + " OR ".join(terms) + ")"


def great_circle_distance(ra1_deg, dec1_deg, ra2_deg, dec2_deg):
    """
        Distance between two points on the sphere
    :param ra1_deg:
    :param dec1_deg:
    :param ra2_deg:
    :param dec2_deg:
    :return: distance in degrees
    """
    # this is orders of magnitude faster than astropy.coordinates.Skycoord.separation

    ra1, dec1, ra2, dec2 = (
        ra1_deg * DEGRA,
        dec1_deg * DEGRA,
        ra2_deg * DEGRA,
        dec2_deg * DEGRA,
    )
    delta_ra = np.abs(ra2 - ra1)
    distance = np.arctan2(
        np.sqrt(
            (np.cos(dec2) * np.sin(delta_ra)) ** 2
            + (
                np.cos(dec1) * np.sin(dec2)
                - np.sin(dec1) * np.cos(dec2) * np.cos(delta_ra)
            )
            ** 2
        ),
        np.sin(dec1) * np.sin(dec2) + np.cos(dec1) * np.cos(dec2) * np.cos(delta_ra),
    )

    return distance * 180.0 / np.pi


def normalize_key(str):
    # convert the string to lowercase and remove underscores
    return str.lower().replace("_", "")


def get_color_mag(annotations, **kwargs):
    # please refer to `ObjColorMagHandler.get` below

    # ignore None inputs from e.g., query arguments
    inputs = {k: v for k, v in kwargs.items() if v is not None}

    catalog = inputs.get("catalog", "gaia")
    mag_key = inputs.get("apparentMagKey", "Mag_G")
    parallax_key = inputs.get("parallaxKey", "Plx")
    absorption_key = inputs.get("absorptionKey", "A_G")
    abs_mag_key = inputs.get("absoluteMagKey", None)
    blue_mag_key = inputs.get("blueMagKey", "Mag_Bp")
    red_mag_key = inputs.get("redMagKey", "Mag_Rp")
    color_key = inputs.get("colorKey", None)

    output = []

    for an in annotations:
        abs_mag = None
        color = None
        absorption = None
        if normalize_key(catalog) in normalize_key(an["origin"]):
            # found the right catalog, but does it have the right keys?

            # get the absolute magnitude
            if abs_mag_key is not None:  # get the absolute magnitude directly
                for k in an["data"]:
                    if normalize_key(abs_mag_key) == normalize_key(k):
                        abs_mag = an["data"][k]  # found it!
            else:  # we need to look for the apparent magnitude and parallax
                mag = None
                plx = None
                for k in an["data"]:
                    if normalize_key(mag_key) == normalize_key(k):
                        mag = an["data"][k]
                    if normalize_key(parallax_key) == normalize_key(k):
                        plx = an["data"][k]
                    if mag is not None and plx is not None:
                        if plx > 0:
                            abs_mag = mag + 5 * np.log10(plx / 100)
                        else:
                            abs_mag = np.nan

            # get the color data
            if color_key is not None:  # get the color value directly
                for k in an["data"]:
                    if normalize_key(color_key) == normalize_key(k):
                        color = float(an["data"][k])  # found it!
            else:
                blue = None
                red = None
                for k in an["data"]:
                    if normalize_key(blue_mag_key) == normalize_key(k):
                        blue = an["data"][k]
                    if normalize_key(red_mag_key) == normalize_key(k):
                        red = an["data"][k]
                    if blue is not None and red is not None:
                        # calculate the color between these two magnitudes
                        color = float(blue) - float(red)

            # only check this if given an absorption term
            if absorption_key is not None:
                for k in an["data"]:
                    if normalize_key(absorption_key) == normalize_key(k):
                        absorption = an["data"][k]

        if abs_mag is not None and color is not None:
            if absorption is not None and not np.isnan(absorption):
                abs_mag = abs_mag + absorption  # apply the absorption term

            output.append({"origin": an["origin"], "abs_mag": abs_mag, "color": color})

    return output


def get_period_exists(annotations):
    period_str_options = {"period", "Period", "PERIOD"}
    return any(
        isinstance(an["data"], dict)
        and period_str_options.intersection(
            set(an["data"].keys())
        )  # check if the period string is an annotation
        for an in annotations
    )


# A jsonb text value only casts to float if it looks like a number; Postgres has
# no try-cast, so the shape is checked before the cast to keep a string-valued
# annotation from erroring the whole query.
_NUMERIC_RE = r"^-?[0-9]+\.?[0-9]*([eE][-+]?[0-9]+)?$"


def _nested_annotation_clause(
    param_index, condition, localization_dateobs, params, key=None
):
    """A test applied to each sub-object of an annotation's data.

    Annotations that hold one entry per related thing (a GCN crossmatch keyed by
    event) put their fields one level down. `condition` is written against
    `value`, the sub-object. When an event is named, only the entry carrying that
    `dateobs` is considered; the two are compared as timestamps so a difference
    in formatting does not silently match nothing.

    `key` is the field `condition` reads. Given one, the sub-objects are only
    expanded for rows a jsonpath says could carry it, which is what makes this
    affordable over the whole table: expanding every annotation's data costs far
    more than the test applied to the result. The jsonpath is the looser
    question -- lax mode also unwraps arrays -- so it can only skip rows that
    could not have matched.
    """
    scope = ""
    if localization_dateobs is not None:
        params.append(
            bindparam(
                f"annotations_filter_dateobs_{param_index}",
                value=str(localization_dateobs),
                type_=sa.String,
            )
        )
        scope = (
            " AND (value ->> 'dateobs') IS NOT NULL"
            " AND (value ->> 'dateobs')::timestamp"
            f" = (:annotations_filter_dateobs_{param_index})::timestamp"
        )
    guard = ""
    if key is not None:
        # json.dumps quotes and escapes the key, so one carrying a quote cannot
        # change the shape of the path.
        params.append(
            bindparam(
                f"annotations_filter_jsonpath_{param_index}",
                value=f"$.*.{json.dumps(key)}",
                type_=sa.String,
            )
        )
        guard = (
            "annotations.data @? "
            f"CAST(:annotations_filter_jsonpath_{param_index} AS jsonpath) AND "
        )
    return f"""({guard}EXISTS (
        SELECT 1 FROM jsonb_each(annotations.data) AS entry(key, value)
        WHERE jsonb_typeof(value) = 'object'
          AND ({condition}){scope}
    ))"""


PROMPT_EXEMPT_ANNOTATIONS = ("ndethist",)


def _delta_t_clause(
    delta_t,
    origins,
    localization_dateobs,
    is_admin,
    accessible_group_ids,
    params,
    prefix="prompt",
):
    """Objects whose crossmatch puts them within `delta_t` days of the event.

    Used two ways. As the prompt exemption, a counterpart seen this close to the
    event is worth a look on that basis alone and is spared the cuts that thin a
    backlog of late, poorly constrained candidates. As the maximum age, it is a
    cut in its own right. `prefix` keeps the two sets of bind parameters apart.
    """
    param = f"{prefix}_delta_t"
    params.append(bindparam(param, value=float(delta_t), type_=sa.Float))
    condition = (
        f"(value ->> 'delta_t') ~ '{_NUMERIC_RE}'"
        f" AND abs((value ->> 'delta_t')::float) <= :{param}"
    )
    nested = _nested_annotation_clause(
        prefix, condition, localization_dateobs, params, key="delta_t"
    )
    origin_clause = ""
    if origins:
        origin_str, origin_bindparams = array2sql(
            [str(origin).lower() for origin in origins],
            type=sa.String,
            prefix=f"{prefix}_annotations_origin",
        )
        params.extend(origin_bindparams)
        origin_clause = f" AND lower(annotations.origin) IN {origin_str}"
    group_clause = ""
    if not is_admin:
        if not accessible_group_ids:
            group_clause = " AND false"
        else:
            group_str, group_bindparams = array2sql(
                accessible_group_ids,
                type=sa.Integer,
                prefix=f"{prefix}_annotations_group_ids",
            )
            params.extend(group_bindparams)
            group_clause = (
                " AND annotations.id IN (SELECT annotation_id FROM"
                f" group_annotations WHERE group_id IN {group_str})"
            )
    return f"""EXISTS (
        SELECT 1 FROM annotations WHERE annotations.obj_id = objs.id
          AND {nested}{origin_clause}{group_clause}
    )"""


async def _annotation_filter_hint(session, annotations_filter, origins):
    """Why an annotation filter matched nothing, in terms of what is stored.

    An empty result reads the same whether the sky is empty or the field name is
    wrong, and the second is far more common: these fields are often nested one
    level down, keyed by the thing they describe. Naming the keys that do exist
    turns a silent zero into something the caller can act on.
    """
    if not annotations_filter:
        return None

    def _as_list(value):
        """The handler passes these as raw comma-separated strings; iterating a
        string yields characters, which silently searches for nothing."""
        if value is None:
            return []
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return list(value)

    origins = _as_list(origins)
    names = []
    entries = _as_list(annotations_filter)
    for entry in entries:
        head = str(entry).split(":")[0].strip()
        if head:
            names.append(head)
    if not names:
        return None

    where, params = "true", {}
    if origins:
        where = "lower(a.origin) = ANY(:origins)"
        params["origins"] = [str(o).lower() for o in origins]
    rows = (
        await session.execute(
            sa.text(f"SELECT a.data FROM annotations a WHERE {where} LIMIT 200"),
            params,
        )
    ).all()
    if not rows:
        return f"No annotation exists for origin(s) {sorted(origins or [])}."

    top, nested = set(), set()
    for (data,) in rows:
        if not isinstance(data, dict):
            continue
        top.update(data.keys())
        for value in data.values():
            if isinstance(value, dict):
                nested.update(value.keys())
    missing = [n for n in names if n not in top and n not in nested]
    if not missing:
        return None
    where_found = (
        "nested one level down, keyed per event" if nested else "at the top level"
    )
    return (
        f"No annotation carries {missing}. Fields present are {where_found}: "
        f"{sorted(nested or top)[:12]}."
    )


def create_annotation_query(
    annotations_filter,
    annotations_filter_origin,
    annotations_filter_before,
    annotations_filter_after,
    param_index,
    is_admin,
    accessible_group_ids=None,
    localization_dateobs=None,
):
    stmts = []
    params = []
    if annotations_filter_origin is not None:
        query_str, bindparams = array2sql(
            # Compared against `lower(annotations.origin)`, so an origin given
            # with its real capitalisation ("GCN-crossmatch") has to be lowered
            # here or it silently matches nothing.
            [str(origin).lower() for origin in annotations_filter_origin],
            type=sa.String,
            prefix=f"annotations_filter_origin_{param_index}",
        )
        params.extend(bindparams)
        stmts.append(
            f"""
            lower(annotations.origin) in {query_str}
            """
        )
    if annotations_filter_before is not None:
        try:
            params.append(
                bindparam(
                    f"annotations_filter_before_{param_index}",
                    value=arrow.get(annotations_filter_before).datetime.strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    ),
                    type_=sa.DateTime,
                )
            )
            stmts.append(
                f"""
                annotations.created_at <= :annotations_filter_before_{param_index}
                """
            )
        except Exception as e:
            raise ValueError(
                f"Invalid annotations_filter_before: {annotations_filter_before} ({e})"
            )
    if annotations_filter_after is not None:
        try:
            params.append(
                bindparam(
                    f"annotations_filter_after_{param_index}",
                    value=arrow.get(annotations_filter_after).datetime.strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    ),
                    type_=sa.DateTime,
                )
            )
            stmts.append(
                f"""
                annotations.created_at >= :annotations_filter_after_{param_index}
                """
            )
        except Exception as e:
            raise ValueError(
                f"Invalid annotations_filter_after: {annotations_filter_after} ({e})"
            )
    if annotations_filter is not None:
        if len(annotations_filter) == 3:
            value = annotations_filter[1].strip()
            try:
                value = float(value)
            except ValueError as e:
                raise ValueError(f"Invalid annotation filter value: {e}")
            op = annotations_filter[2].strip()
            if op not in OPERATORS:
                raise ValueError(f"Invalid operator: {op}")
            # find the equivalent postgres operator
            comp_function = OPERATORS.get(op)

            params.append(
                bindparam(
                    f"annotations_filter_name_{param_index}",
                    value=annotations_filter[0].strip(),
                    type_=sa.String,
                )
            )
            params.append(
                bindparam(
                    f"annotations_filter_value_{param_index}",
                    value=value,
                    type_=sa.Float,
                )
            )
            # Some annotations nest their fields one level down, keyed by the
            # thing they describe -- a GCN crossmatch holds an entry per event,
            # since one object can fall inside several localizations. Match at
            # either level so those fields are reachable, and where the caller
            # named an event, only that event's entry counts: a value from a
            # different event would hide a source from the list it belongs to.
            nested = _nested_annotation_clause(
                param_index,
                f"(value ->> :annotations_filter_name_{param_index}) ~ '{_NUMERIC_RE}' "
                f"AND (value ->> :annotations_filter_name_{param_index})::float "
                f"{comp_function} (:annotations_filter_value_{param_index})::float",
                localization_dateobs,
                params,
                key=annotations_filter[0].strip(),
            )
            stmts.append(
                f"""
                (
                  ((annotations.data ->> :annotations_filter_name_{param_index}) ~ '{_NUMERIC_RE}'
                   AND (annotations.data ->> :annotations_filter_name_{param_index})::float {comp_function} (:annotations_filter_value_{param_index})::float)
                  OR {nested}
                )
                """
            )
        else:
            # else we just want to check if the annotation exists (IS NOT NULL)
            params.append(
                bindparam(
                    f"annotations_filter_name_{param_index}",
                    value=annotations_filter[0].strip(),
                    type_=sa.String,
                )
            )
            nested = _nested_annotation_clause(
                param_index,
                f"value ->> :annotations_filter_name_{param_index} IS NOT NULL",
                localization_dateobs,
                params,
                key=annotations_filter[0].strip(),
            )
            stmts.append(
                f"""
                (
                  (annotations.data ->> :annotations_filter_name_{param_index} IS NOT NULL)
                  OR {nested}
                )
                """
            )
    if len(stmts) > 0:
        group_clause = ""
        if not is_admin:
            if not accessible_group_ids:
                # No readable groups means no readable annotations, and an empty
                # IN list is not valid SQL.
                group_clause = "and false"
            else:
                group_str, group_bindparams = array2sql(
                    accessible_group_ids,
                    type=sa.Integer,
                    prefix=f"annotations_group_ids_{param_index}",
                )
                params.extend(group_bindparams)
                group_clause = (
                    "and annotations.id in (select annotation_id from "
                    f"group_annotations where group_id in {group_str})"
                )
        return (
            f"""
        EXISTS (SELECT obj_id from annotations where annotations.obj_id=objs.id and {" AND ".join(stmts)} {group_clause})
        """,
            params,
        )

    return None, None


async def get_localization(localization_dateobs, localization_name, session, user):
    startTime = time.time()
    if isinstance(localization_dateobs, str):
        localization_dateobs = arrow.get(localization_dateobs).naive
    localization_dateobs_str = localization_dateobs.strftime("%Y-%m-%d %H:%M:%S")
    # NOTE: this must go through Localization.select so that the GcnEvent group
    # restriction is honored. Selecting the tiles by raw localization_id below
    # bypasses every access policy, so a localization the user cannot read would
    # otherwise let them enumerate sources inside a restricted event's error
    # region -- disclosing the position of the event itself.
    if localization_name is None:
        result = await session.scalars(
            Localization.select(user, columns=[Localization.id])
            .where(Localization.dateobs == localization_dateobs)
            .order_by(Localization.created_at.desc())
        )
    else:
        result = await session.scalars(
            Localization.select(user, columns=[Localization.id])
            .where(Localization.dateobs == localization_dateobs)
            .where(Localization.localization_name == localization_name)
            .order_by(Localization.modified.desc())
        )
    localization_id = result.first()
    if localization_id is None:
        if localization_name is not None:
            raise ValueError(
                f"Localization {localization_dateobs_str} with name {localization_name} not found",
            )
        else:
            raise ValueError(
                f"Localization {localization_dateobs_str} not found",
            )

    partition_key = localization_dateobs
    localizationtile_partition_name = f"{partition_key.year}_{partition_key.month:02d}"
    localizationtilescls = LocalizationTile.partitions.get(
        localizationtile_partition_name, None
    )
    if localizationtilescls is None:
        localizationtilescls = LocalizationTile.partitions.get("def", LocalizationTile)
    else:
        partition_check = await session.scalars(
            sa.select(localizationtilescls.id).where(
                localizationtilescls.localization_id == localization_id
            )
        )
        if not partition_check.first():
            localizationtilescls = LocalizationTile.partitions.get(
                "def", LocalizationTile
            )

    endTime = time.time()
    log_verbose(f"get_localization took {endTime - startTime} seconds")

    return localization_id, localizationtilescls.__tablename__


def get_luminosity_distance(obj):
    """
    The luminosity distance in Mpc, using either DM or distance data
    in the altdata fields or using the cosmology/redshift. Specifically
    the user can add `dm` (mag), `parallax` (arcsec), `dist_kpc`,
    `dist_Mpc`, `dist_pc` or `dist_cm` to `altdata` and
    those will be picked up (in that order) as the distance
    rather than the redshift.

    Return None if the redshift puts the source not within the Hubble flow
    """

    # there may be a non-redshift based measurement of distance
    # for nearby sources
    if isinstance(obj["altdata"], dict):
        if obj["altdata"].get("dm") is not None:
            # see eq (24) of https://ned.ipac.caltech.edu/level5/Hogg/Hogg7.html
            return (
                (10 ** (float(obj["altdata"].get("dm")) / 5.0)) * 1e-5 * u.Mpc
            ).value
        if obj["altdata"].get("parallax") is not None:
            if float(obj["altdata"].get("parallax")) > 0:
                # assume parallax in arcsec
                return (1e-6 * u.Mpc / float(obj["altdata"].get("parallax"))).value

        if obj["altdata"].get("dist_kpc") is not None:
            return (float(obj["altdata"].get("dist_kpc")) * 1e-3 * u.Mpc).value
        if obj["altdata"].get("dist_Mpc") is not None:
            return (float(obj["altdata"].get("dist_Mpc")) * u.Mpc).value
        if obj["altdata"].get("dist_pc") is not None:
            return (float(obj["altdata"].get("dist_pc")) * 1e-6 * u.Mpc).value
        if obj["altdata"].get("dist_cm") is not None:
            return (float(obj["altdata"].get("dist_cm")) * u.Mpc / 3.085e18).value

    if obj["redshift"]:
        if obj["redshift"] * HOOG_REDSHIFT_A < HOOG_REDSHIFT_B:
            # stubbornly refuse to give a distance if the source
            # is not in the Hubble flow
            # cf. https://www.aanda.org/articles/aa/full/2003/05/aa3077/aa3077.html
            # within ~5 Mpc (cz ~ 350 km/s) a given galaxy velocty
            # can be between between ~0-500 km/s
            return None
        return (cosmo.luminosity_distance(obj["redshift"])).to(u.Mpc).value
    return None


# The objs join can never change the row set (obj_id is NOT NULL with an FK), so
# drop it unless a filter or sort needs an objs column -- decided once the whole
# statement, ORDER BY included, is assembled.
OBJ_ID_TOKEN = "__OBJ_ID__"
SOURCES_FROM_TOKEN = "__SOURCES_FROM__"


def resolve_obj_join(statement):
    """Substitute the FROM clause and id column, dropping the objs join if unused."""
    if "objs." in statement:
        return statement.replace(
            SOURCES_FROM_TOKEN, "objs INNER JOIN sources ON objs.id = sources.obj_id"
        ).replace(OBJ_ID_TOKEN, "objs.id")
    return statement.replace(SOURCES_FROM_TOKEN, "sources").replace(
        OBJ_ID_TOKEN, "sources.obj_id"
    )


def _order_by_clause(
    sort_by,
    sort_order,
    annotation_sort,
    sort_ann_origin,
    sort_ann_key,
    is_admin,
    user_accessible_group_ids,
    query_params,
):
    """ORDER BY clause for the obj id query; its bindparams go to query_params."""
    if annotation_sort:
        # Correlated subquery on the grouped obj id; -> keeps the
        # JSONB type so numeric values sort numerically. Restrict
        # to annotations the user can access so sorting can't leak
        # values from groups they don't belong to.
        ann_access_clause = ""
        if not is_admin:
            ann_groups_str, ann_groups_bindparams = array2sql(
                user_accessible_group_ids,
                type=sa.Integer,
                prefix="sort_ann_group",
            )
            query_params.extend(ann_groups_bindparams)
            ann_access_clause = (
                "AND annotations_sort.id in (select annotation_id "
                "from group_annotations where group_id in "
                f"{ann_groups_str}) "
            )
        query_params.append(sa.bindparam("sort_ann_key", sort_ann_key))
        query_params.append(sa.bindparam("sort_ann_origin", sort_ann_origin))
        return (
            "ORDER BY (SELECT annotations_sort.data -> :sort_ann_key "
            "FROM annotations AS annotations_sort "
            "WHERE annotations_sort.obj_id = objs.id "
            "AND annotations_sort.origin = :sort_ann_origin "
            f"{ann_access_clause}LIMIT 1) "
            f"{sort_order.upper()} NULLS LAST"
        )
    if sort_by == "gcn_status":
        return f"""ORDER BY
            CASE
                WHEN bool_and(gcneventobjs.obj_id IS NULL) = true THEN 4
                WHEN bool_or(gcneventobjs.status = 'confirmed') = true THEN 3
                WHEN bool_and(gcneventobjs.status IN ('pending', 'ambiguous')) = true THEN 2
                WHEN bool_or(gcneventobjs.status = 'rejected') = true THEN 1
                ELSE 0
            END {sort_order.upper()}"""
    if sort_by == "favorites":
        return f"""ORDER BY bool_and(listings.obj_id IS NULL) {sort_order.upper()}"""
    if sort_by == "priority":
        return f"""ORDER BY MAX(obj_priority_scores.score) {sort_order.upper()} NULLS LAST"""
    if sort_by in NULL_FIELDS:
        return f"""ORDER BY {SORT_BY[sort_by]} {sort_order.upper()} NULLS LAST"""
    if sort_by.startswith("altdata."):
        fields = sort_by.split(".")[1:]
        # qualified so resolve_obj_join keeps the objs join
        altdata_substatement = "objs.altdata->>:altdata_field_0"
        query_params.append(sa.bindparam("altdata_field_0", fields[0]))
        for i, field in enumerate(fields[1:]):
            # For nested json data, we cast the values we access to JSONB so we can access their keys
            altdata_substatement = (
                f"({altdata_substatement})::jsonb->>:altdata_field_{i + 1}"
            )
            query_params.append(sa.bindparam(f"altdata_field_{i + 1}", field))
        return f"""ORDER BY {altdata_substatement} {sort_order.upper()} NULLS LAST"""
    return f"""ORDER BY {SORT_BY[sort_by]} {sort_order.upper()}"""


async def get_sources(
    user_id,
    session,
    include_thumbnails=False,
    include_comments=False,
    include_photometry_exists=False,
    include_spectrum_exists=False,
    include_comment_exists=False,
    include_period_exists=False,
    include_detection_stats=False,
    include_labellers=False,
    include_hosts=False,
    include_tags=True,
    exclude_forced_photometry=False,
    require_detections=False,
    include_requested=False,
    requested_only=False,
    include_color_mag=False,
    remove_nested=False,
    first_detected_date=None,
    last_detected_date=None,
    detected_window_start=None,
    detected_window_end=None,
    has_tns_name=False,
    has_no_tns_name=False,
    is_roid=False,
    is_not_roid=False,
    moving_objects=False,
    has_spectrum=False,
    has_no_spectrum=False,
    has_followup_request=False,
    has_been_labelled=False,
    has_not_been_labelled=False,
    current_user_labeller=False,
    sourceID=None,
    rejectedSourceIDs=None,
    ra=None,
    dec=None,
    radius=None,
    has_spectrum_before=None,
    has_spectrum_after=None,
    followup_request_status=None,
    analysis_service_ids=None,
    analysis_status=None,
    saved_before=None,
    saved_after=None,
    saved_by_current_user=False,
    created_or_modified_after=None,
    list_name=None,
    simbad_class=None,
    min_abs_galactic_latitude=None,
    prompt_delta_t=None,
    max_delta_t=None,
    alias=None,
    origin=None,
    min_redshift=None,
    max_redshift=None,
    min_peak_magnitude=None,
    max_peak_magnitude=None,
    min_latest_magnitude=None,
    max_latest_magnitude=None,
    number_of_detections=None,
    classifications=None,
    classifications_simul=False,
    nonclassifications=None,
    classified=None,
    unclassified=False,
    annotations_filter=None,
    annotations_filter_origin=None,
    annotations_filter_before=None,
    annotations_filter_after=None,
    comments_filter=None,
    comments_filter_author=None,
    comments_filter_before=None,
    comments_filter_after=None,
    localization_dateobs=None,
    localization_name=None,
    localization_cumprob=None,
    localization_reject_sources=False,
    include_sources_in_gcn=False,
    spatial_catalog_name=None,
    spatial_catalog_entry_name=None,
    page_number=1,
    num_per_page=DEFAULT_SOURCES_PER_PAGE,
    sort_by=None,
    sort_order=None,
    priority_metric_id=None,
    priority_scored_only=True,
    include_expired_priority_scores=False,
    group_ids=[],
    user_accessible_group_ids=None,
    save_summary=False,
    includeGeoJSON=False,
    use_cache=False,
    query_id=None,
    verbose=False,
):
    try:
        page_number = int(page_number)
        num_per_page = int(num_per_page)
    except Exception as e:
        log(f"Invalid pagination arguments: {e}")
        raise ValueError(f"Invalid pagination arguments: {e}")

    if page_number < 1:
        raise ValueError("Invalid page_number: must be >= 1")
    if num_per_page < 1:
        raise ValueError("Invalid num_per_page: must be >= 1")

    if use_cache:
        if query_id is None and page_number > 1:
            raise ValueError(
                "Cannot use cache and not specify a query_id when requesting a page number > 1"
            )
        elif query_id is not None and page_number == 1:
            raise ValueError(
                "Cannot use cache and specify a query_id when requesting the first page"
            )

    try:
        # it takes one query argument, which is the query type
        # and the group_ids to query
        startMethodTime = time.time()

        if user_id is None:
            raise ValueError("No user_id provided.")

        explicit_sort_order = sort_order not in [None, "", "none"]
        if not explicit_sort_order:
            sort_order = "desc"
        elif sort_order.lower() not in SORT_ORDER:
            raise ValueError(f"Invalid sort_order: {sort_order}")

        # Sort by an annotation value, encoded as "annotation.<origin>.<key>".
        # The origin is the first token; the key is the remainder (may contain dots).
        annotation_sort = False
        sort_ann_origin = sort_ann_key = None
        explicit_sort_by = sort_by not in [None, "", "none"]
        if not explicit_sort_by:
            if localization_dateobs is not None:
                sort_by = "gcn_status"
            else:
                sort_by = "saved_at"
        elif sort_by.startswith("annotation."):
            sort_by_parts = sort_by.split(".")
            if len(sort_by_parts) < 3 or not all(sort_by_parts):
                raise ValueError(f"Invalid sort_by: {sort_by}")
            annotation_sort = True
            sort_ann_origin = sort_by_parts[1]
            sort_ann_key = ".".join(sort_by_parts[2:])
        elif sort_by.startswith("altdata."):
            sort_by_parts = sort_by.split(".")
            if not all(sort_by_parts):
                raise ValueError(f"Invalid sort_by: {sort_by}")
        elif sort_by not in SORT_BY:
            raise ValueError(f"Invalid sort_by: {sort_by}")

        if sort_by == "gcn_status" and localization_dateobs is None:
            raise ValueError("Cannot sort by gcn_status without localization_dateobs")
        elif sort_by == "favorites":
            # we reverse the condition here, so we can use bool_and later on
            sort_order = "desc" if sort_order.lower() == "asc" else "asc"

        from ...utils.data_access import accessible_group_ids_async

        user = await session.scalar(sa.select(User).where(User.id == user_id))
        if user is None:
            raise ValueError(f"Invalid user_id: {user_id}")
        is_admin = user.is_admin
        if user_accessible_group_ids is None:
            user_accessible_group_ids = await accessible_group_ids_async(user, session)

        priority_metric = None
        priority_now = None
        if priority_metric_id is not None:
            priority_metric = await session.scalar(
                PriorityMetric.select(user).where(
                    PriorityMetric.id == int(priority_metric_id)
                )
            )
            if priority_metric is None:
                raise ValueError(f"Priority metric {priority_metric_id} not found")
            priority_now = utcnow_naive()
            if not explicit_sort_by:
                sort_by = "priority"
            if sort_by == "priority" and not explicit_sort_order:
                sort_order = "desc" if priority_metric.higher_is_better else "asc"
        elif sort_by == "priority":
            raise ValueError("Cannot sort by priority without priorityMetricId")

        if group_ids is None:
            group_ids = []
        if len(group_ids) == 0 and not is_admin:
            group_ids = user_accessible_group_ids
        elif (
            not set(group_ids).issubset(set(user_accessible_group_ids)) and not is_admin
        ):
            raise ValueError("Selected group(s) not all accessible to user.")

        allocation_ids = []
        if not is_admin and len(group_ids) > 0:
            allocation_result = await session.scalars(
                Allocation.select(user)
                .options(sa.orm.load_only(Allocation.id))
                .where(Allocation.group_id.in_(group_ids))
            )
            allocation_ids = [a.id for a in allocation_result.unique().all()]

        groups_query_str, groups_bindparams = array2sql(
            group_ids, type=sa.Integer, prefix="group"
        )
        accessible_groups_query_str, accessible_groups_bindparams = array2sql(
            user_accessible_group_ids, type=sa.Integer, prefix="accessible_groups"
        )
        allocation_query_str, allocation_bindparams = array2sql(
            allocation_ids, type=sa.Integer, prefix="allocation"
        )

        def fill_group_placeholders(statement, query_params):
            """Expand the :accessible_group_ids and :allocation_ids placeholders."""
            if ":accessible_group_ids" in statement:
                statement = statement.replace(
                    ":accessible_group_ids", accessible_groups_query_str
                )
                query_params.extend(accessible_groups_bindparams)
            if ":allocation_ids" in statement:
                statement = statement.replace(":allocation_ids", allocation_query_str)
                query_params.extend(allocation_bindparams)
            return statement

        statements = []
        # Cuts that a prompt candidate is spared; combined with the prompt
        # clause once the annotation filters have been read.
        late_statements = []
        joins = []
        query_params = []

        def priority_score_join(inner: bool):
            join_kw = "INNER JOIN" if inner else "LEFT JOIN"
            expiry_sql = (
                ""
                if include_expired_priority_scores
                else " AND (obj_priority_scores.expires_at IS NULL OR obj_priority_scores.expires_at > :priority_now)"
            )
            params = [
                bindparam(
                    "priority_metric_id",
                    value=priority_metric.id,
                    type_=sa.Integer,
                )
            ]
            if not include_expired_priority_scores:
                params.append(
                    bindparam(
                        "priority_now",
                        value=priority_now,
                        type_=sa.DateTime,
                    )
                )
            return (
                f"{join_kw} obj_priority_scores ON obj_priority_scores.obj_id = objs.id "
                f"AND obj_priority_scores.metric_id = :priority_metric_id{expiry_sql}",
                params,
            )

        if priority_metric is not None and (
            priority_scored_only or sort_by == "priority"
        ):
            p_join, p_params = priority_score_join(inner=priority_scored_only)
            joins.append(p_join)
            query_params.extend(p_params)

        # GROUPS
        if len(group_ids) > 0:
            query_params.extend(groups_bindparams)
            statements.append(
                f"""
                sources.group_id IN {groups_query_str}
                """
            )

        # OBJ
        if sourceID not in [None, ""]:
            try:
                sourceID = str(sourceID).strip()
                query_params.append(
                    bindparam("sourceID", value=sourceID.lower(), type_=sa.String)
                )

                # we try to detect a potential TNS name as the sourceID,
                # and if so only keep the name without the designation
                # e.g. SN2011fe -> 2011fe, AT 2019abc -> 2019abc
                tns_name = sourceID.lower().replace(" ", "")
                if tns_name_with_designation_pattern.match(tns_name) is not None:
                    # keep only what's after the designation
                    tns_name = tns_name[2:]
                    query_params.append(
                        bindparam(
                            "tns_name",
                            value=tns_name,
                            type_=sa.String,
                        )
                    )
                elif tns_name_no_designation_pattern.match(tns_name) is not None:
                    query_params.append(
                        bindparam(
                            "tns_name",
                            value=tns_name,
                            type_=sa.String,
                        )
                    )
                else:
                    tns_name = None
                statements.append(
                    f"""
                        (lower(objs.id) LIKE '%' || :sourceID || '%' OR lower(objs.mpc_name) LIKE '%' || :sourceID || '%'{" OR lower(objs.tns_name) LIKE '%' || :tns_name || '%'" if tns_name is not None else ""})
                        """
                )
            except Exception as e:
                raise ValueError(f"Invalid sourceID: {sourceID} ({e})")
        if rejectedSourceIDs is not None:
            try:
                query_str, bindparams = array2sql(
                    rejectedSourceIDs, type=sa.String, prefix="rejectedSourceIDs"
                )
                query_params.extend(bindparams)
                statements.append(
                    f"""
                    objs.id NOT IN {query_str}
                    """
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid rejectedSourceIDs: {rejectedSourceIDs} ({e})"
                )
        if alias is not None:
            if alias in ["", None]:
                raise ValueError(f"Invalid alias: {alias}")
            query_params.append(
                bindparam("alias", value=str(alias).strip().lower(), type_=sa.String)
            )
            statements.append(
                """
                EXISTS (
                    SELECT 1 FROM unnest(objs.alias) AS a(name)
                    WHERE lower(a.name) LIKE '%' || :alias || '%'
                )
                """
            )
        if origin not in [None, ""]:
            query_params.append(
                bindparam("origin", value=str(origin).strip().lower(), type_=sa.String)
            )
            # use a LIKE query to allow for partial matches
            statements.append(
                """
                (lower(objs.origin) LIKE '%' || :origin || '%')
                """
            )
        if simbad_class not in [None, ""]:
            query_params.append(
                bindparam(
                    "simbad_class",
                    value=str(simbad_class).strip().lower(),
                    type_=sa.String,
                )
            )
            # cast simba_class to a string
            statements.append(
                """
                lower(((objs.altdata['simbad']) ->> 'class')) LIKE '%' || :simbad_class || '%'
                """
            )
        if min_abs_galactic_latitude is not None:
            # Galactic latitude is derived from ra/dec rather than stored, so it
            # is computed here: sin(b) from the north galactic pole at
            # (192.85948, 27.12825) in J2000. Filtering in the query keeps it on
            # the database side rather than pulling every source back to reject
            # most of them.
            query_params.append(
                bindparam(
                    "min_abs_galactic_latitude",
                    value=float(min_abs_galactic_latitude),
                    type_=sa.Float,
                )
            )
            galactic_statement = """
                abs(degrees(asin(
                    sind(objs.dec) * sind(27.12825)
                    + cosd(objs.dec) * cosd(27.12825) * cosd(objs.ra - 192.85948)
                ))) >= :min_abs_galactic_latitude
                """
            if prompt_delta_t is not None:
                late_statements.append(galactic_statement)
            else:
                statements.append(galactic_statement)
        # `IS NOT TRUE` rather than `IS FALSE`: the column is nullable and a
        # null has never been marked a moving object.
        if is_roid:
            statements.append(
                """
                objs.is_roid IS TRUE
                """
            )
        elif is_not_roid:
            statements.append(
                """
                objs.is_roid IS NOT TRUE
                """
            )
        if moving_objects:
            statements.append(
                """
                (objs.is_roid IS TRUE OR EXISTS (
                    SELECT 1 FROM annotations
                    WHERE annotations.obj_id = objs.id
                      AND annotations.data ->> 'track_id' IS NOT NULL
                ))
                """
            )
        if has_tns_name:
            statements.append(
                """
                objs.tns_name IS NOT NULL
                """
            )
        elif has_no_tns_name:
            statements.append(
                """
                objs.tns_name IS NULL
                """
            )
        if min_redshift is not None:
            try:
                query_params.append(
                    bindparam("min_redshift", value=float(min_redshift), type_=sa.Float)
                )
                statements.append(
                    """
                    objs.redshift >= :min_redshift
                    """
                )
            except Exception as e:
                raise ValueError(f"Invalid min_redshift: {min_redshift} ({e})")
        if max_redshift is not None:
            try:
                query_params.append(
                    bindparam("max_redshift", value=float(max_redshift), type_=sa.Float)
                )
                statements.append(
                    """
                    objs.redshift <= :max_redshift
                    """
                )
            except Exception as e:
                raise ValueError(f"Invalid max_redshift: {max_redshift} ({e})")
        if created_or_modified_after is not None:
            try:
                query_params.append(
                    bindparam(
                        "created_or_modified_after",
                        value=arrow.get(created_or_modified_after).datetime.strftime(
                            "%Y-%m-%d %H:%M:%S.%f"
                        ),
                        type_=sa.DateTime,
                    )
                )
                statements.append(
                    """
                    (objs.created_at > :created_or_modified_after OR objs.modified > :created_or_modified_after)
                    """
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid created_or_modified_after: {created_or_modified_after} ({e})"
                )

        if require_detections:
            # PHOTSTATS
            photstat_query = []
            # A detection window asks whether the source was detected *during*
            # a period, which is what a GCN counterpart search wants: an object
            # still being detected afterwards is the interesting case, and
            # first/last date bounds (below) exclude it, since those require
            # the whole detection history to sit inside the range.
            #
            # photstats only keeps the first and last detection, so this is the
            # closest question it can answer: the detected span overlaps the
            # window. A source detected before and after the window but not
            # during it would still pass.
            if detected_window_start is not None or detected_window_end is not None:
                first_col = (
                    "first_detected_mjd"
                    if not exclude_forced_photometry
                    else "first_detected_no_forced_phot_mjd"
                )
                last_col = (
                    "last_detected_mjd"
                    if not exclude_forced_photometry
                    else "last_detected_no_forced_phot_mjd"
                )
                if detected_window_end is not None:
                    try:
                        query_params.append(
                            bindparam(
                                "detected_window_end",
                                value=Time(arrow.get(detected_window_end).datetime).mjd,
                                type_=sa.Float,
                            )
                        )
                        photstat_query.append(
                            f"""photstats.{first_col} <= :detected_window_end"""
                        )
                    except Exception as e:
                        raise ValueError(
                            f"Invalid detected_window_end: {detected_window_end} ({e})"
                        )
                if detected_window_start is not None:
                    try:
                        query_params.append(
                            bindparam(
                                "detected_window_start",
                                value=Time(
                                    arrow.get(detected_window_start).datetime
                                ).mjd,
                                type_=sa.Float,
                            )
                        )
                        photstat_query.append(
                            f"""photstats.{last_col} >= :detected_window_start"""
                        )
                    except Exception as e:
                        raise ValueError(
                            f"Invalid detected_window_start: "
                            f"{detected_window_start} ({e})"
                        )
            if first_detected_date is not None:
                try:
                    col = (
                        "first_detected_mjd"
                        if not exclude_forced_photometry
                        else "first_detected_no_forced_phot_mjd"
                    )
                    query_params.append(
                        bindparam(
                            "first_detected_date",
                            value=Time(arrow.get(first_detected_date).datetime).mjd,
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(
                        f"""photstats.{col} >= :first_detected_date"""
                    )

                except Exception as e:
                    raise ValueError(
                        f"Invalid first_detected_date: {first_detected_date} ({e})"
                    )
            if last_detected_date is not None:
                try:
                    col = (
                        "last_detected_mjd"
                        if not exclude_forced_photometry
                        else "last_detected_no_forced_phot_mjd"
                    )
                    query_params.append(
                        bindparam(
                            "last_detected_date",
                            value=Time(arrow.get(last_detected_date).datetime).mjd,
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(f"""photstats.{col} <= :last_detected_date""")
                except Exception as e:
                    raise ValueError(
                        f"Invalid last_detected_date: {last_detected_date} ({e})"
                    )
            if number_of_detections is not None:
                try:
                    col = (
                        "num_det_global"
                        if not exclude_forced_photometry
                        else "num_det_no_forced_phot_global"
                    )
                    query_params.append(
                        bindparam(
                            "number_of_detections",
                            value=int(number_of_detections),
                            type_=sa.Integer,
                        )
                    )
                    photstat_query.append(
                        f"""photstats.{col} >= :number_of_detections"""
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid number_of_detections: {number_of_detections} ({e})"
                    )
            if min_peak_magnitude is not None:
                try:
                    query_params.append(
                        bindparam(
                            "min_peak_magnitude",
                            value=float(min_peak_magnitude),
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(
                        """photstats.peak_mag_global <= :min_peak_magnitude"""
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid min_peak_magnitude: {min_peak_magnitude} ({e})"
                    )
            if max_peak_magnitude is not None:
                try:
                    query_params.append(
                        bindparam(
                            "max_peak_magnitude",
                            value=float(max_peak_magnitude),
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(
                        """photstats.peak_mag_global >= :max_peak_magnitude"""
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid max_peak_magnitude: {max_peak_magnitude} ({e})"
                    )
            if min_latest_magnitude is not None:
                try:
                    query_params.append(
                        bindparam(
                            "min_latest_magnitude",
                            value=float(min_latest_magnitude),
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(
                        """photstats.last_detected_mag <= :min_latest_magnitude"""
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid min_latest_magnitude: {min_latest_magnitude} ({e})"
                    )
            if max_latest_magnitude is not None:
                try:
                    query_params.append(
                        bindparam(
                            "max_latest_magnitude",
                            value=float(max_latest_magnitude),
                            type_=sa.Float,
                        )
                    )
                    photstat_query.append(
                        """photstats.last_detected_mag >= :max_latest_magnitude"""
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid max_latest_magnitude: {max_latest_magnitude} ({e})"
                    )
            if len(photstat_query) > 0:
                statements.append(
                    f"""
                    EXISTS (SELECT obj_id from photstats where photstats.obj_id=objs.id and {" AND ".join(photstat_query)})
                    """
                )

        # CONE SEARCH
        if any([ra, dec, radius]):
            if not all([ra, dec, radius]):
                raise ValueError(f"Invalid ra, dec, radius: {ra}, {dec}, {radius}")
            try:
                ra, dec, radius = (
                    float(ra),
                    float(dec),
                    float(radius),
                )
                # Index-friendly healpix prefilter narrows candidates before the
                # exact trig test below (which cannot use an index).
                healpix_clause = cone_healpix_prefilter(ra, dec, radius)
                if healpix_clause is not None:
                    statements.append(healpix_clause)
                statements.append(
                    f"""
                    {within(Obj.ra, Obj.dec, ra, dec, radius).compile(compile_kwargs={"literal_binds": True})}
                    """
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid ra, dec, radius: {ra}, {dec}, {radius} ({e})"
                )

        # SOURCES
        if include_requested:
            # if include requested, we are fine with active sources and requested sources
            statements.append(
                """
                (sources.active = true OR sources.requested = true)
                """
            )
        elif requested_only:
            # if requested only, we only want requested sources
            statements.append(
                """
                sources.requested = true
                """
            )
        else:
            # otherwise, we want active sources
            statements.append(
                """
                sources.active = true
                """
            )
        if saved_before is not None:
            try:
                query_params.append(
                    bindparam(
                        "saved_before",
                        value=arrow.get(saved_before).datetime.strftime(
                            "%Y-%m-%d %H:%M:%S.%f"
                        ),
                        type_=sa.DateTime,
                    )
                )
                statements.append(
                    """
                    sources.saved_at < :saved_before
                    """
                )
            except Exception as e:
                raise ValueError(f"Invalid saved_before: {saved_before} ({e})")
        if saved_after is not None:
            try:
                query_params.append(
                    bindparam(
                        "saved_after",
                        value=arrow.get(saved_after).datetime.strftime(
                            "%Y-%m-%d %H:%M:%S.%f"
                        ),
                        type_=sa.DateTime,
                    )
                )
                statements.append(
                    """
                    sources.saved_at > :saved_after
                    """
                )
            except Exception as e:
                raise ValueError(f"Invalid saved_after: {saved_after} ({e})")
        if saved_by_current_user:
            query_params.append(
                bindparam("saved_by_user_id", value=user_id, type_=sa.Integer)
            )
            statements.append(
                """
                sources.saved_by_id = :saved_by_user_id
                """
            )

        # CLASSIFICATIONS
        if classified:
            statements.append(
                f"""
                EXISTS (SELECT obj_id from classifications where classifications.obj_id=objs.id and classifications.ml=false {"and classifications.id in (select classification_id from group_classifications where group_id in :accessible_group_ids)" if not is_admin else ""})
                """
            )
        elif unclassified:
            statements.append(
                f"""
                NOT EXISTS (SELECT obj_id from classifications where classifications.obj_id=objs.id and classifications.ml=false {"and classifications.id in (select classification_id from group_classifications where group_id in :accessible_group_ids)" if not is_admin else ""})
                """
            )
        else:
            taxonomy_name_to_id = {}
            all_taxonomy_names = []
            classification_taxonomy_names, classifications_text = [], []
            nonclassification_taxonomy_names, nonclassifications_text = [], []
            classifications_query, nonclassifications_query = [], []

            if classifications is not None:
                if isinstance(classifications, str) and "," in classifications:
                    classifications = [c.strip() for c in classifications.split(",")]
                elif isinstance(classifications, str):
                    classifications = [classifications]
                elif not isinstance(classifications, list):
                    raise ValueError(
                        "Invalid classifications value -- must provide at least one string value"
                    )
                if not all(":" in c for c in classifications):
                    raise ValueError(
                        "Invalid classifications value -- must provide a list of strings with each string in the format 'taxonomy_name:classification'"
                    )

                classification_taxonomy_names, classifications_text = list(
                    zip(
                        *[
                            (
                                c.split(":")[0].strip(),
                                c.split(":")[1].strip(),
                            )
                            for c in classifications
                        ]
                    )
                )
                all_taxonomy_names.extend(classification_taxonomy_names)

            if nonclassifications is not None:
                if isinstance(nonclassifications, str) and "," in nonclassifications:
                    nonclassifications = [
                        c.strip() for c in nonclassifications.split(",")
                    ]
                elif isinstance(nonclassifications, str):
                    nonclassifications = [nonclassifications]
                elif not isinstance(nonclassifications, list):
                    raise ValueError(
                        "Invalid nonclassifications value -- must provide at least one string value"
                    )
                if not all(":" in c for c in nonclassifications):
                    raise ValueError(
                        "Invalid nonclassifications value -- must provide a list of strings with each string in the format 'taxonomy_name:classification'"
                    )
                nonclassification_taxonomy_names, nonclassifications_text = list(
                    zip(
                        *[
                            (
                                c.split(":")[0].strip(),
                                c.split(":")[1].strip(),
                            )
                            for c in nonclassifications
                        ]
                    )
                )
                all_taxonomy_names.extend(nonclassification_taxonomy_names)

            if len(all_taxonomy_names) > 0:
                # fetch the taxonomy_ids for the taxonomy names
                # so we can have a mapper from name to id
                query_str, bindparams = array2sql(
                    all_taxonomy_names, type=sa.String, prefix="all_taxonomy_names"
                )
                stmt = f"""
                SELECT id, name FROM taxonomies WHERE name IN {query_str}
                """
                taxonomies = await session.execute(text(stmt).bindparams(*bindparams))
                taxonomy_name_to_id = {}
                for taxonomy in taxonomies:
                    if taxonomy[1] not in taxonomy_name_to_id:
                        taxonomy_name_to_id[taxonomy[1]] = []
                    taxonomy_name_to_id[taxonomy[1]].append(taxonomy[0])

                for taxonomy_name in all_taxonomy_names:
                    if taxonomy_name not in taxonomy_name_to_id:
                        raise ValueError(
                            f"Invalid taxonomy_name: {taxonomy_name} -- no taxonomy with that name exists"
                        )

            if len(classification_taxonomy_names) > 0:
                for i, (taxonomy_name, classification_text) in enumerate(
                    zip(classification_taxonomy_names, classifications_text)
                ):
                    taxonomy_query_str, taxonomy_bindparams = array2sql(
                        taxonomy_name_to_id[taxonomy_name],
                        type=sa.Integer,
                        prefix=f"classification_taxonomy_name_{i}",
                    )
                    query_params.extend(taxonomy_bindparams)
                    query_params.append(
                        bindparam(
                            f"classification_text_{i}",
                            value=classification_text,
                            type_=sa.String,
                        )
                    )
                    classifications_query.append(
                        f"""
                        (classifications.taxonomy_id IN {taxonomy_query_str} AND lower(classifications.classification) = lower(:classification_text_{i}))
                        """
                    )

                if not is_admin:
                    classification_statement = f"""
                RIGHT JOIN (SELECT obj_id, array_agg(DISTINCT classification) as classifications FROM classifications WHERE ({" OR ".join(classifications_query)}) and classifications.id in (select classification_id from group_classifications where group_id in :accessible_group_ids)
                GROUP BY obj_id) classifications ON classifications.obj_id=objs.id
                """
                else:
                    classification_statement = f"""
                    RIGHT JOIN (SELECT obj_id, array_agg(DISTINCT classification) as classifications FROM classifications WHERE {" OR ".join(classifications_query)}
                    GROUP BY obj_id) classifications ON classifications.obj_id=objs.id
                    """
                # add the join before any WHERE statements
                joins.append(classification_statement)

                # if classifications_simul is True, we want to match all of the classifications
                # that is, that the length of the array_agg of classifications is equal to the number of classifications we are searching for
                if classifications_simul:
                    statements.append(
                        f"""
                        array_length(classifications.classifications, 1) = {len(list(set(classifications_text)))}
                        """
                    )

            if len(nonclassification_taxonomy_names) > 0:
                for i, (taxonomy_name, classification_text) in enumerate(
                    zip(nonclassification_taxonomy_names, nonclassifications_text)
                ):
                    taxonomy_query_str, taxonomy_bindparams = array2sql(
                        taxonomy_name_to_id[taxonomy_name],
                        type=sa.Integer,
                        prefix=f"nonclassification_taxonomy_name_{i}",
                    )
                    query_params.extend(taxonomy_bindparams)
                    query_params.append(
                        bindparam(
                            f"nonclassification_text_{i}",
                            value=classification_text,
                            type_=sa.String,
                        )
                    )
                    nonclassifications_query.append(
                        f"""
                        (classifications.taxonomy_id IN {taxonomy_query_str} AND lower(classifications.classification) = lower(:nonclassification_text_{i}))
                        """
                    )
                # a left outer join was the fastest way to do this
                if not is_admin:
                    nonclassification_statement = f"""
                    LEFT OUTER JOIN (SELECT obj_id, array_agg(DISTINCT classification) as nonclassifications FROM classifications WHERE ({" OR ".join(nonclassifications_query)}) and classifications.id in (select classification_id from group_classifications where group_id in :accessible_group_ids)
                    GROUP BY obj_id) nonclassifications ON nonclassifications.obj_id=objs.id
                    """
                else:
                    nonclassification_statement = f"""
                    LEFT OUTER JOIN (SELECT obj_id, array_agg(DISTINCT classification) as nonclassifications FROM classifications WHERE {" OR ".join(nonclassifications_query)}
                    GROUP BY obj_id) nonclassifications ON nonclassifications.obj_id=objs.id
                    """
                # add the join before any WHERE statements
                joins.append(nonclassification_statement)
                statements.append(
                    """
                    nonclassifications.obj_id IS NULL
                    """
                )

        # SPECTRA
        if has_spectrum:
            statements.append(
                f"""
                EXISTS (SELECT obj_id from spectra where spectra.obj_id=objs.id {"and spectra.id in (select spectr_id from group_spectra where group_id in :accessible_group_ids)" if not is_admin else ""})
                """
            )
        elif has_no_spectrum:
            statements.append(
                f"""
                NOT EXISTS (SELECT obj_id from spectra where spectra.obj_id=objs.id {"and spectra.id in (select spectr_id from group_spectra where group_id in :accessible_group_ids)" if not is_admin else ""})
                """
            )
        if not has_no_spectrum:
            if has_spectrum_before is not None:
                try:
                    query_params.append(
                        bindparam(
                            "has_spectrum_before",
                            value=arrow.get(has_spectrum_before).datetime.strftime(
                                "%Y-%m-%d %H:%M:%S.%f"
                            ),
                            type_=sa.DateTime,
                        )
                    )
                    statements.append(
                        f"""
                        EXISTS (SELECT obj_id from spectra where spectra.obj_id=objs.id and spectra.observed_at <= :has_spectrum_before {"and spectra.id in (select spectr_id from group_spectra where group_id in :accessible_group_ids)" if not is_admin else ""})
                        """
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid has_spectrum_before: {has_spectrum_before} ({e})"
                    )
            if has_spectrum_after is not None:
                try:
                    query_params.append(
                        bindparam(
                            "has_spectrum_after",
                            value=arrow.get(has_spectrum_after).datetime.strftime(
                                "%Y-%m-%d %H:%M:%S.%f"
                            ),
                            type_=sa.DateTime,
                        )
                    )
                    statements.append(
                        f"""
                        EXISTS (SELECT obj_id from spectra where spectra.obj_id=objs.id and spectra.observed_at >= :has_spectrum_after {"and spectra.id in (select spectr_id from group_spectra where group_id in :accessible_group_ids)" if not is_admin else ""})
                        """
                    )
                except Exception as e:
                    raise ValueError(
                        f"Invalid has_spectrum_after: {has_spectrum_after} ({e})"
                    )

        # FOLLOWUP REQUESTS
        if has_followup_request:
            # we already grabbed the allocation's ids in advance, so we can use them here
            if is_admin:
                allocation_filter = ""
            elif len(allocation_ids) > 0:
                allocation_filter = (
                    "and followuprequests.allocation_id in :allocation_ids"
                )
            else:
                allocation_filter = "and false"
            try:
                if followup_request_status is not None:
                    query_params.append(
                        bindparam(
                            "has_followup_request_status",
                            value=str(followup_request_status).strip(),
                            type_=sa.String,
                        )
                    )
                    # if it contains the string, both lowercased, then we have a match
                    statements.append(
                        f"""
                        EXISTS (SELECT obj_id from followuprequests where followuprequests.obj_id=objs.id and lower(followuprequests.status) LIKE '%' || lower(:has_followup_request_status) || '%' {allocation_filter})
                        """
                    )
                else:
                    statements.append(
                        f"""
                        EXISTS (SELECT obj_id from followuprequests where followuprequests.obj_id=objs.id {allocation_filter})
                        """
                    )
            except Exception as e:
                raise ValueError(
                    f"Invalid has_followup_request: {has_followup_request} ({e})"
                )

        # ANALYSES
        if analysis_service_ids or analysis_status is not None:
            analysis_filter = ""
            if analysis_service_ids:
                ids_str, ids_bindparams = array2sql(
                    analysis_service_ids, type=sa.Integer, prefix="analysis_service"
                )
                query_params.extend(ids_bindparams)
                analysis_filter += f" and obj_analyses.analysis_service_id in {ids_str}"
            if analysis_status is not None:
                query_params.append(
                    bindparam(
                        "analysis_status", value=str(analysis_status), type_=sa.String
                    )
                )
                # status is an enum column; the bind is typed as varchar
                analysis_filter += (
                    " and CAST(obj_analyses.status AS TEXT) = :analysis_status"
                )
            if not is_admin:
                analysis_filter += " and obj_analyses.id in (select obj_analyse_id from group_obj_analyses where group_id in :accessible_group_ids)"
            statements.append(
                f"""
                EXISTS (SELECT obj_id from obj_analyses where obj_analyses.obj_id=objs.id {analysis_filter})
                """
            )

        # LISTINGS
        if list_name is not None:
            query_params.append(
                bindparam("list_name", value=str(list_name), type_=sa.String)
            )
            query_params.append(
                bindparam("user_id", value=int(user_id), type_=sa.Integer)
            )
            statements.append(
                """
                EXISTS (SELECT obj_id from listings where listings.obj_id=objs.id and listings.list_name = :list_name and listings.user_id = :user_id)
                """
            )

        # SOURCE LABELS
        if has_been_labelled:
            if current_user_labeller:
                query_params.append(
                    bindparam(
                        "current_user_labeller", value=int(user_id), type_=sa.Integer
                    )
                )
                statements.append(
                    f"""
                    EXISTS (SELECT obj_id from sourcelabels where sourcelabels.obj_id=objs.id and sourcelabels.labeller_id = :current_user_labeller {"and sourcelabels.group_id in :accessible_group_ids" if not is_admin else ""})
                    """
                )
            else:
                statements.append(
                    f"""
                    EXISTS (SELECT obj_id from sourcelabels where sourcelabels.obj_id=objs.id {"and sourcelabels.group_id in :accessible_group_ids" if not is_admin else ""})
                    """
                )
        elif has_not_been_labelled:
            if current_user_labeller:
                query_params.append(
                    bindparam(
                        "current_user_labeller", value=int(user_id), type_=sa.Integer
                    )
                )
                statements.append(
                    f"""
                    NOT EXISTS (SELECT obj_id from sourcelabels where sourcelabels.obj_id=objs.id and sourcelabels.labeller_id = :current_user_labeller {"and sourcelabels.group_id in :accessible_group_ids" if not is_admin else ""})
                    """
                )
            else:
                statements.append(
                    f"""
                    NOT EXISTS (SELECT obj_id from sourcelabels where sourcelabels.obj_id=objs.id {"and sourcelabels.group_id in :accessible_group_ids " if not is_admin else ""})
                    """
                )

        # ANNOTATIONS
        if (
            annotations_filter is not None
            or annotations_filter_origin is not None
            or annotations_filter_before is not None
            or annotations_filter_after is not None
        ):
            if annotations_filter_origin is not None:
                if (
                    isinstance(annotations_filter_origin, str)
                    and "," in annotations_filter_origin
                ):
                    annotations_filter_origin = [
                        a.strip() for a in annotations_filter_origin.split(",")
                    ]
                elif isinstance(annotations_filter_origin, str):
                    annotations_filter_origin = [annotations_filter_origin]

            if annotations_filter is not None:
                if isinstance(annotations_filter, str) and "," in annotations_filter:
                    annotations_filter = [
                        a.strip() for a in annotations_filter.split(",")
                    ]
                elif isinstance(annotations_filter, str):
                    annotations_filter = [annotations_filter]
                for i, ann_filter in enumerate(annotations_filter):
                    ann_split = ann_filter.split(":")
                    if not (len(ann_split) == 1 or len(ann_split) == 3):
                        raise ValueError(
                            "Invalid annotationsFilter value -- annotation filter must have 1 or 3 values"
                        )

                    (
                        annotations_query,
                        annotations_query_params,
                    ) = create_annotation_query(
                        ann_split,
                        annotations_filter_origin,
                        annotations_filter_before,
                        annotations_filter_after,
                        i,
                        is_admin,
                        accessible_group_ids=group_ids,
                        localization_dateobs=localization_dateobs,
                    )
                    if annotations_query is not None:
                        if (
                            prompt_delta_t is not None
                            and ann_split[0].strip() in PROMPT_EXEMPT_ANNOTATIONS
                        ):
                            late_statements.append(annotations_query)
                        else:
                            statements.append(annotations_query)
                        query_params.extend(annotations_query_params)
            else:
                annotations_query, annotations_query_params = create_annotation_query(
                    None,
                    annotations_filter_origin,
                    annotations_filter_before,
                    annotations_filter_after,
                    0,
                    is_admin,
                    accessible_group_ids=group_ids,
                    localization_dateobs=localization_dateobs,
                )
                if annotations_query is not None:
                    statements.append(annotations_query)
                    query_params.extend(annotations_query_params)

        # A counterpart is not one however well it scores if it arrived long
        # after the event, so the age cut applies to everything.
        if max_delta_t is not None:
            statements.append(
                _delta_t_clause(
                    max_delta_t,
                    annotations_filter_origin,
                    localization_dateobs,
                    is_admin,
                    group_ids,
                    query_params,
                    prefix="maxdt",
                )
            )

        prompt_clause = (
            _delta_t_clause(
                prompt_delta_t,
                annotations_filter_origin,
                localization_dateobs,
                is_admin,
                group_ids,
                query_params,
            )
            if prompt_delta_t is not None
            else None
        )
        if late_statements:
            if prompt_clause is not None:
                late = " AND ".join(f"({stmt})" for stmt in late_statements)
                statements.append(f"(({prompt_clause}) OR ({late}))")
            else:
                statements.extend(late_statements)
        elif prompt_clause is not None:
            # Nothing to be spared, so the exemption is an age cut in its own right.
            statements.append(prompt_clause)

        # COMMENTS
        comments_query = []
        if comments_filter is not None:
            if isinstance(comments_filter, str) and "," in comments_filter:
                comments_filter = [c.strip() for c in comments_filter.split(",")]
            elif isinstance(comments_filter, str):
                comments_filter = [comments_filter]
            elif isinstance(comments_filter, list):
                comments_filter = [str(c) for c in comments_filter]
            for i, c in enumerate(comments_filter):
                query_params.append(
                    bindparam(f"comments_filter_{i}", value=f"%{c}%", type_=sa.String)
                )
            comments_query.append(
                f"""comments.text ilike any(array[{", ".join([f":comments_filter_{i}" for i in range(len(comments_filter))])}])"""
            )
        if comments_filter_before is not None:
            try:
                query_params.append(
                    bindparam(
                        "comments_filter_before",
                        value=arrow.get(comments_filter_before).datetime.strftime(
                            "%Y-%m-%d %H:%M:%S.%f"
                        ),
                        type_=sa.DateTime,
                    )
                )
                comments_query.append(
                    """comments.created_at <= :comments_filter_before"""
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid comments_filter_before: {comments_filter_before} ({e})"
                )
        if comments_filter_after is not None:
            try:
                query_params.append(
                    bindparam(
                        "comments_filter_after",
                        value=arrow.get(comments_filter_after).datetime.strftime(
                            "%Y-%m-%d %H:%M:%S.%f"
                        ),
                        type_=sa.DateTime,
                    )
                )
                comments_query.append(
                    """comments.created_at >= :comments_filter_after"""
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid comments_filter_after: {comments_filter_after} ({e})"
                )
        if comments_filter_author is not None:
            try:
                query_params.append(
                    bindparam(
                        "comments_filter_author",
                        value=int(comments_filter_author),
                        type_=sa.Integer,
                    )
                )
                comments_query.append(
                    """comments.author_id = :comments_filter_author"""
                )
            except Exception as e:
                raise ValueError(
                    f"Invalid comments_filter_author: {comments_filter_author} ({e})"
                )
        if len(comments_query) > 0:
            statements.append(
                f"""
                EXISTS (SELECT obj_id from comments where comments.obj_id=objs.id and {" AND ".join(comments_query)} {"and comments.id in (select comment_id from group_comments where group_id in :accessible_group_ids)" if not is_admin else ""})
                """
            )
        localization_queries = []
        # GCN
        if localization_dateobs is not None:
            try:
                localization_dateobs = arrow.get(localization_dateobs).naive
                localization_cumprob = float(localization_cumprob)
                localization_id, partition = await get_localization(
                    localization_dateobs,
                    localization_name,
                    session,
                    user,
                )
                # this is twice as fast as if we ran each query (the localization tiles query,
                # and its overall with the sources) separately.
                # we used caching for that in prod, but now that we have partitions, we can do it this way
                # Narrow objs by the localization's merged healpix ranges
                # first: the containment below is a range operator with
                # non-constant operands, which the planner cannot estimate, so
                # on its own it scans every obj.
                prefilter = await localization_healpix_prefilter(
                    session, partition, localization_id, localization_cumprob
                )
                if prefilter is not None:
                    localization_queries.append(prefilter)
                localization_queries.append(
                    f"""EXISTS (
                    SELECT lt.id
                    FROM (
                        SELECT  {partition}.id,
                                {partition}.healpix,
                                {partition}.probdensity,
                                SUM({partition}.probdensity *
                                    (upper({partition}.healpix) - lower({partition}.healpix)) * 3.6331963520923245e-18
                                ) OVER (ORDER BY {partition}.probdensity DESC) AS cum_prob
                        FROM {partition}
                        WHERE {partition}.localization_id = {localization_id}
                    ) AS lt
                    WHERE lt.cum_prob <= {localization_cumprob} and lt.healpix @> objs.healpix
                    ORDER BY lt.probdensity DESC
                    )"""
                )
                if localization_reject_sources or sort_by == "gcn_status":
                    joins.append(
                        f"""
                        LEFT JOIN gcneventobjs ON gcneventobjs.obj_id = objs.id AND gcneventobjs.dateobs = '{localization_dateobs.strftime("%Y-%m-%d %H:%M:%S")}'
                        """
                    )
                    if localization_reject_sources:
                        statements.append(
                            """
                            gcneventobjs.status IS DISTINCT FROM 'rejected'
                            """
                        )
                if include_sources_in_gcn:
                    localization_queries.append(
                        f"""
                        EXISTS (SELECT gcneventobjs.obj_id FROM gcneventobjs WHERE gcneventobjs.obj_id = objs.id AND gcneventobjs.dateobs = '{localization_dateobs.strftime("%Y-%m-%d %H:%M:%S")}' AND gcneventobjs.status <> 'rejected')
                    """
                    )
            except Exception as e:
                raise ValueError(f"Invalid localization query parameters ({e})")

        # SPATIAL CATALOGS
        if spatial_catalog_name is not None:
            if spatial_catalog_entry_name is None:
                raise ValueError(
                    "must provide spatial_catalog_entry_name if using spatial_catalog_name"
                )
            try:
                # first try to find the catalog
                entry = (
                    await session.execute(
                        SpatialCatalogEntry.select(
                            session.user_or_token,
                            columns=[
                                SpatialCatalogEntry.catalog_id,
                                SpatialCatalogEntry.entry_name,
                            ],
                        ).where(
                            sa.func.lower(SpatialCatalogEntry.entry_name)
                            == str(spatial_catalog_entry_name).strip().lower(),
                            SpatialCatalogEntry.catalog.has(
                                sa.func.lower(SpatialCatalog.catalog_name)
                                == str(spatial_catalog_name).strip().lower(),
                            ),
                        )
                    )
                ).first()
                if entry is None:
                    raise ValueError("spatial catalog entry not found")

                query_params.extend(
                    [
                        bindparam("spatial_catalog_id", value=entry.catalog_id),
                        bindparam("spatial_catalog_entry_name", value=entry.entry_name),
                    ]
                )

                # this query will be very similar to the localization query, as the catalog entries are made of tiles
                statements.append(
                    """
                    EXISTS (
                        SELECT id
                        FROM spatial_catalog_entriess
                        WHERE spatial_catalog_entriess.catalog_id = :spatial_catalog_id
                        AND spatial_catalog_entriess.entry_name = :spatial_catalog_entry_name
                        AND spatial_catalog_entriess.healpix @> objs.healpix
                    )
                    """
                )
            except Exception as e:
                raise ValueError(f"Invalid spatial catalog query parameters ({e})")

        start, end = (
            (int(page_number) - 1) * int(num_per_page),
            int(page_number) * int(num_per_page),
        )

        data = {
            "totalMatches": 0,
            "sources": [],
            "pageNumber": page_number,
            "numPerPage": num_per_page,
        }

        # when querying for group sources, return the group_id used
        if len(group_ids) == 1:
            data["group_id"] = int(group_ids[0])

        if save_summary:
            all_source_ids = []

            if use_cache and query_id is not None:
                cache_filename = cache[query_id]
                if cache_filename is not None:
                    all_source_ids = np.load(cache_filename)
                    data["queryID"] = query_id
                    if len(all_source_ids) == 0:
                        return data

            if len(all_source_ids) == 0:
                if len(localization_queries) > 0:
                    for localization_query in localization_queries:
                        statement = f"""
                            SELECT sources.id
                            FROM sources INNER JOIN objs ON sources.obj_id = objs.id
                            {" ".join(joins)}
                            WHERE {" AND ".join(statements + [localization_query])}
                            GROUP BY sources.id
                        """

                        statement = fill_group_placeholders(statement, query_params)

                        statement = (
                            text(statement)
                            .bindparams(*query_params)
                            .columns(id=sa.String)
                        )
                        if verbose:
                            log_verbose(f"Params:\n{query_params}")
                            log_verbose(f"Query:\n{statement}")

                        startTime = time.time()

                        results = await session.execute(statement)
                        all_source_ids.extend([r[0] for r in results])

                        endTime = time.time()
                        if verbose:
                            log_verbose(
                                f"1. SUB SAVE SUMMARY Query took {endTime - startTime} seconds, returned {len(all_source_ids)} results."
                            )

                    all_source_ids = list(set(all_source_ids))
                    if verbose:
                        log_verbose(
                            f"1. COMBINING BOTH QUERY RESULTS TOOK {endTime - startTime} seconds, returned {len(all_source_ids)} results."
                        )
                else:
                    statement = f"""
                        SELECT sources.id
                        FROM sources INNER JOIN objs ON sources.obj_id = objs.id
                        {" ".join(joins)}
                        WHERE {" AND ".join(statements)}
                        GROUP BY sources.id
                    """
                    statement = fill_group_placeholders(statement, query_params)

                    statement = (
                        text(statement).bindparams(*query_params).columns(id=sa.String)
                    )
                    if verbose:
                        log_verbose(f"Params:\n{query_params}")
                        log_verbose(f"Query:\n{statement}")

                    startTime = time.time()

                    results = await session.execute(statement)
                    all_source_ids = [r[0] for r in results]

                    endTime = time.time()
                    if verbose:
                        log_verbose(
                            f"1. MAIN SAVE SUMMARY Query took {endTime - startTime} seconds, returned {len(all_source_ids)} results."
                        )

                if len(all_source_ids) == 0:
                    return data

                # in save_summary mode, we do not apply any sorting
                # so, for the results to be consistent, we simply return
                # the sources sorted by their id, ascending (essentially, the order they were saved in)
                #
                # we make it a numpy array to sort it, as it scales much better than a python list
                # (performs about the same with small lists, but much better with large lists)
                all_source_ids = np.array(all_source_ids)
                all_source_ids.sort()

                if use_cache:
                    all_source_ids_bytes = array_to_bytes(all_source_ids)
                    query_id = hashlib.sha256(all_source_ids_bytes).hexdigest()
                    cache[query_id] = all_source_ids_bytes
                    data["queryID"] = query_id

            sources, total_matches = [], len(all_source_ids)

            data["totalMatches"] = total_matches
            if start > total_matches:
                return data
            if end > total_matches:
                end = total_matches

            source_ids = all_source_ids[start:end]
            if isinstance(source_ids, np.ndarray):
                source_ids = source_ids.tolist()

            startTime = time.time()

            sources_result = await session.scalars(
                Source.select(user).where(Source.id.in_(source_ids))
            )
            sources = sources_result.all()
            # keep the order of the sources consistent with the order of the source_ids
            sources = sorted(sources, key=lambda s: source_ids.index(s.id))

            endTime = time.time()
            if verbose:
                log_verbose(f"2. Sources Query took {endTime - startTime} seconds.")

            data["sources"] = sources
            return data

        else:
            all_obj_ids = []
            total_matches = None
            page_offset = 0

            if use_cache and query_id is not None:
                cache_filename = cache[query_id]
                if cache_filename is not None:
                    all_obj_ids = np.load(cache_filename)
                    data["queryID"] = query_id
                    if len(all_obj_ids) == 0:
                        return data

            if len(all_obj_ids) == 0:
                if len(localization_queries) > 0:
                    for localization_query in localization_queries:
                        # ADD QUERY STATEMENTS
                        statement = f"""SELECT {OBJ_ID_TOKEN} AS id, MAX(sources.saved_at) AS most_recent_saved_at
                            FROM {SOURCES_FROM_TOKEN}
                            {" ".join(joins)}
                            WHERE {" AND ".join(statements + [localization_query])}
                            GROUP BY {OBJ_ID_TOKEN}
                        """

                        statement = fill_group_placeholders(statement, query_params)

                        statement = (
                            text(resolve_obj_join(statement))
                            .bindparams(*query_params)
                            .columns(id=sa.String, most_recent_saved_at=sa.DateTime)
                        )
                        if verbose:
                            log_verbose(f"Params:\n{query_params}")
                            log_verbose(f"Query:\n{statement}")

                        startTime = time.time()

                        results = await session.execute(statement)
                        all_obj_ids.extend([r[0] for r in results])

                        endTime = time.time()
                        if verbose:
                            log_verbose(
                                f"1. SUB MAIN Query took {endTime - startTime} seconds, returned {len(all_obj_ids)} results."
                            )

                    all_obj_ids = list(set(all_obj_ids))
                    if len(all_obj_ids) == 0:
                        return data
                    # by running 2 seperate queries, we lost the ordering, so we need rerun a query with the ordering
                    joins = []
                    query_params = []

                    # SORTING JOINS
                    if sort_by == "gcn_status":
                        joins.append(
                            f"""
                            LEFT JOIN gcneventobjs ON gcneventobjs.obj_id = objs.id AND gcneventobjs.dateobs = '{localization_dateobs.strftime("%Y-%m-%d %H:%M:%S")}'
                            """
                        )
                    elif sort_by == "favorites":
                        joins.append(
                            f"""
                            LEFT JOIN listings ON listings.obj_id = objs.id AND listings.list_name = 'favorites' AND listings.user_id = {user_id}
                            """
                        )
                    elif sort_by == "priority" and priority_metric is not None:
                        p_join, p_params = priority_score_join(inner=False)
                        joins.append(p_join)
                        query_params.extend(p_params)

                    query_str, bindparams = array2sql(
                        all_obj_ids,
                        type=sa.String,
                        prefix="obj_id",
                    )
                    query_params.extend(bindparams)
                    statement = f"""SELECT {OBJ_ID_TOKEN} AS id, MAX(sources.saved_at) AS most_recent_saved_at
                        FROM {SOURCES_FROM_TOKEN}
                        {" ".join(joins)}
                        where objs.id in {query_str}
                        GROUP BY {OBJ_ID_TOKEN}
                    """

                    statement = fill_group_placeholders(statement, query_params)

                    statement += _order_by_clause(
                        sort_by,
                        sort_order,
                        annotation_sort,
                        sort_ann_origin,
                        sort_ann_key,
                        is_admin,
                        user_accessible_group_ids,
                        query_params,
                    )

                    statement = (
                        text(resolve_obj_join(statement))
                        .bindparams(*query_params)
                        .columns(id=sa.String, most_recent_saved_at=sa.DateTime)
                    )
                    results = await session.execute(statement)
                    all_obj_ids = [r[0] for r in results]

                    if verbose:
                        log_verbose(
                            f"1. COMBINING BOTH QUERY RESULTS TOOK {endTime - startTime} seconds, returned {len(all_obj_ids)} results."
                        )
                else:
                    # SORTING JOINS
                    if sort_by == "favorites":
                        joins.append(
                            f"""
                            LEFT JOIN listings ON listings.obj_id = objs.id AND listings.list_name = 'favorites' AND listings.user_id = {user_id}
                            """
                        )

                    total_column = (
                        "" if use_cache else ", COUNT(*) OVER () AS total_matches"
                    )

                    # ADD QUERY STATEMENTS
                    statement = f"""SELECT {OBJ_ID_TOKEN} AS id, MAX(sources.saved_at) AS most_recent_saved_at{total_column}
                        FROM {SOURCES_FROM_TOKEN}
                        {" ".join(joins)}
                        WHERE {" AND ".join(statements)}
                        GROUP BY {OBJ_ID_TOKEN}
                    """

                    statement = fill_group_placeholders(statement, query_params)

                    statement += _order_by_clause(
                        sort_by,
                        sort_order,
                        annotation_sort,
                        sort_ann_origin,
                        sort_ann_key,
                        is_admin,
                        user_accessible_group_ids,
                        query_params,
                    )

                    if not use_cache:
                        statement += (
                            f", {OBJ_ID_TOKEN} LIMIT {end - start} OFFSET {start}"
                        )

                    statement = (
                        text(resolve_obj_join(statement))
                        .bindparams(*query_params)
                        .columns(id=sa.String, most_recent_saved_at=sa.DateTime)
                    )
                    if verbose:
                        log_verbose(f"Params:\n{query_params}")
                        log_verbose(f"Query:\n{statement}")

                    startTime = time.time()

                    results = (await session.execute(statement)).all()
                    all_obj_ids = [r[0] for r in results]
                    if len(all_obj_ids) != len(set(all_obj_ids)):
                        raise ValueError(
                            f"Duplicate obj_ids in query results, query is incorrect: {all_obj_ids}"
                        )
                    if not use_cache:
                        total_matches = results[0].total_matches if results else 0
                        page_offset = start

                    endTime = time.time()
                    if verbose:
                        log_verbose(
                            f"1. MAIN Query took {endTime - startTime} seconds, returned {len(all_obj_ids)} results."
                        )

                if len(all_obj_ids) == 0:
                    return data

                if use_cache:
                    all_obj_ids_bytes = array_to_bytes(all_obj_ids)
                    query_id = hashlib.sha256(all_obj_ids_bytes).hexdigest()
                    cache[query_id] = all_obj_ids_bytes
                    data["queryID"] = query_id

            if total_matches is None:
                total_matches = len(all_obj_ids)
            data["totalMatches"] = total_matches
            if start > total_matches:
                return data
            if end > total_matches:
                end = total_matches

            startTime = time.time()

            obj_ids = all_obj_ids[start - page_offset : end - page_offset]
            if isinstance(obj_ids, np.ndarray):
                obj_ids = obj_ids.tolist()
            objs_result = await session.scalars(
                sa.select(Obj).where(Obj.id.in_(obj_ids)).distinct()
            )
            objs = objs_result.unique().all()
            # keep the original order
            objs = sorted(objs, key=lambda obj: obj_ids.index(obj.id))
            if include_hosts:
                # we add some keys already to avoid more loop(s) to add them later
                objs = [
                    {
                        **obj.to_dict(),
                        # frontend ws-refresh keys on internal_key (dropped by to_dict)
                        "internal_key": obj.internal_key,
                        "groups": [],
                        "host": None,
                        "host_offset": None,
                    }
                    for obj in objs
                ]  # convert to dict
            else:
                objs = [
                    {
                        **obj.to_dict(),
                        # frontend ws-refresh keys on internal_key (dropped by to_dict)
                        "internal_key": obj.internal_key,
                        "groups": [],
                    }
                    for obj in objs
                ]  # convert to dict

            endTime = time.time()
            if verbose:
                log_verbose(f"2. Objs Query took {endTime - startTime} seconds.")

            # SOURCES
            startTime = time.time()

            sources_result = await session.scalars(
                Source.select(user).where(Source.obj_id.in_(obj_ids))
            )
            sources = sources_result.unique().all()
            sources = sorted(
                (s.to_dict() for s in sources), key=lambda s: s["created_at"]
            )

            endTime = time.time()
            if verbose:
                log_verbose(f"3. Sources Query took {endTime - startTime} seconds.")

            if not remove_nested:
                # REFORMAT SOURCES (SAVE INFO)
                source_group_ids, source_user_ids = [], []
                for source in sources:
                    (
                        source_group_ids.append(source["group_id"]),
                        source_user_ids.append(source["saved_by_id"]),
                    )

                source_group_ids, source_user_ids = (
                    set(source_group_ids),
                    set(source_user_ids),
                )

                groups_result = await session.scalars(
                    sa.select(Group).where(Group.id.in_(source_group_ids)).distinct()
                )
                groups = {
                    group.id: group.to_dict() for group in groups_result.unique().all()
                }

                users_result = await session.scalars(
                    sa.select(User).where(User.id.in_(source_user_ids)).distinct()
                )
                users = {
                    user.id: user.to_dict() for user in users_result.unique().all()
                }

                # for each obj, add a 'groups' key with the groups tho which it has been saved as a source
                for source in sources:
                    obj = next(
                        (obj for obj in objs if obj["id"] == source["obj_id"]), None
                    )
                    obj["groups"].append(
                        {
                            **groups[source["group_id"]],
                            "active": source["active"],
                            "requested": source["requested"],
                            "saved_at": source["saved_at"],
                            "saved_by": users.get(source["saved_by_id"], None),
                        }
                    )

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"4. Sources Refomatting took {endTime - startTime} seconds."
                    )

            else:
                # remove the groups key from the objs
                for obj in objs:
                    obj.pop("groups", None)
            startTime = time.time()
            obj_coords = np.array(
                [[obj["ra"], obj["dec"]] for obj in objs], dtype=float
            ).reshape(-1, 2)
            has_position = np.isfinite(obj_coords).all(axis=1)
            gal_lon, gal_lat = radec2lb(*obj_coords[has_position].T)
            for obj in objs:
                obj["gal_lon"] = obj["gal_lat"] = None
            for i, lon, lat in zip(
                np.flatnonzero(has_position), gal_lon, gal_lat, strict=True
            ):
                objs[i]["gal_lon"] = lon
                objs[i]["gal_lat"] = lat
            for i in range(len(objs)):
                redshift = objs[i]["redshift"]
                luminosity_distance = get_luminosity_distance(objs[i])
                objs[i]["luminosity_distance"] = luminosity_distance
                objs[i]["dm"] = (
                    5.0 * np.log10((luminosity_distance * u.Mpc) / (10 * u.pc)).value
                    if luminosity_distance
                    else None
                )
                if luminosity_distance:
                    if redshift and redshift * HOOG_REDSHIFT_A > HOOG_REDSHIFT_B:
                        objs[i]["angular_diameter_distance"] = (
                            luminosity_distance / (1 + redshift) ** 2
                        )
                    else:
                        objs[i]["angular_diameter_distance"] = luminosity_distance
                else:
                    objs[i]["angular_diameter_distance"] = None

            endTime = time.time()
            if verbose:
                log_verbose(
                    f"5. Various obj computations took {endTime - startTime} seconds."
                )

            if include_thumbnails and not remove_nested:
                startTime = time.time()
                thumbnails_result = await session.scalars(
                    Thumbnail.select(user).where(Thumbnail.obj_id.in_(obj_ids))
                )
                thumbnails = thumbnails_result.unique().all()
                thumbnails = sorted(
                    (t.to_dict() for t in thumbnails), key=lambda t: t["created_at"]
                )

                for obj in objs:
                    obj["thumbnails"] = [
                        t for t in thumbnails if t["obj_id"] == obj["id"]
                    ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"6. Thumbnails Query took {endTime - startTime} seconds."
                    )

            if include_detection_stats:
                # PHOTSTATS
                startTime = time.time()

                photstats_result = await session.scalars(
                    PhotStat.select(user).where(PhotStat.obj_id.in_(obj_ids))
                )
                photstats = photstats_result.unique().all()
                photstats = sorted(
                    (p.to_dict() for p in photstats), key=lambda p: p["created_at"]
                )
                for obj in objs:
                    obj["photstats"] = [
                        p for p in photstats if p["obj_id"] == obj["id"]
                    ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"7. Photstats Query took {endTime - startTime} seconds."
                    )

            if not remove_nested:
                # CLASSIFICATIONS
                startTime = time.time()

                classifications_result = await session.scalars(
                    Classification.select(user).where(
                        Classification.obj_id.in_(obj_ids)
                    )
                )
                classifications = classifications_result.unique().all()
                classifications = [
                    {
                        **c.to_dict(),
                        "groups": [],  # TODO
                        "votes": [],  # TODO
                    }
                    for c in classifications
                ]
                classifications = sorted(classifications, key=lambda c: c["created_at"])
                for obj in objs:
                    obj["classifications"] = [
                        c for c in classifications if c["obj_id"] == obj["id"]
                    ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"8. Classifications Query took {endTime - startTime} seconds."
                    )

            if not remove_nested or include_period_exists:
                # ANNOTATIONS
                startTime = time.time()

                annotations_result = await session.scalars(
                    Annotation.select(user).where(Annotation.obj_id.in_(obj_ids))
                )
                annotations = annotations_result.unique().all()
                annotations = sorted(
                    (a.to_dict() for a in annotations), key=lambda a: a["created_at"]
                )

                for obj in objs:
                    obj["annotations"] = [
                        a for a in annotations if a["obj_id"] == obj["id"]
                    ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"9. Annotations Query took {endTime - startTime} seconds."
                    )

            if include_hosts:
                # HOST GALAXY
                startTime = time.time()
                host_ids = list(
                    {obj["host_id"] for obj in objs if obj["host_id"] is not None}
                )
                objs_with_host = []
                if len(host_ids) > 0:
                    hosts_result = await session.scalars(
                        Galaxy.select(session.user_or_token)
                        .where(Galaxy.id.in_(host_ids))
                        .distinct()
                    )
                    hosts_by_id = {
                        host.id: host.to_dict() for host in hosts_result.unique().all()
                    }

                    for i, obj in enumerate(objs):
                        host = hosts_by_id.get(obj["host_id"])
                        if host is not None:
                            obj["host"] = host
                            if has_position[i]:
                                objs_with_host.append(i)

                if objs_with_host:
                    hosts_coords = np.array(
                        [
                            [objs[i]["host"]["ra"], objs[i]["host"]["dec"]]
                            for i in objs_with_host
                        ],
                        dtype=float,
                    )
                    has_host_position = np.isfinite(hosts_coords).all(axis=1)
                    indices = np.asarray(objs_with_host)[has_host_position]
                    offsets = (
                        great_circle_distance(
                            *obj_coords[indices].T, *hosts_coords[has_host_position].T
                        )
                        * 3600
                    )  # arcsec
                    for i, offset in zip(indices, offsets, strict=True):
                        objs[i]["host_offset"] = offset

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"10. Hosts Query (+offset) took {endTime - startTime} seconds."
                    )

            if include_spectrum_exists:
                startTime = time.time()
                if has_spectrum:
                    # if we already filtered for sources with spectra, we can just set the flag to True
                    for obj in objs:
                        obj["spectrum_exists"] = True
                else:
                    query_str, bindparams = array2sql(
                        obj_ids, type=sa.String, prefix="obj_ids"
                    )
                    stmt = f"""
                    SELECT DISTINCT obj_id
                    FROM spectra
                    WHERE obj_id IN {query_str}
                    """
                    spectrum_exists_result = await session.execute(
                        text(stmt).bindparams(*bindparams)
                    )
                    spectrum_exists = [r[0] for r in spectrum_exists_result]
                    for obj in objs:
                        obj["spectrum_exists"] = obj["id"] in spectrum_exists

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"11. Spectrum Exists Query took {endTime - startTime} seconds."
                    )

            if include_comment_exists:
                startTime = time.time()
                if (
                    comments_filter is not None
                    or comments_filter_before is not None
                    or comments_filter_after is not None
                    or comments_filter_author is not None
                ):
                    # if we already filtered for sources with comments, we can just set the flag to True
                    for obj in objs:
                        obj["comment_exists"] = True
                else:
                    query_str, bindparams = array2sql(
                        obj_ids, type=sa.String, prefix="obj_ids"
                    )
                    stmt = f"""
                    SELECT DISTINCT obj_id
                    FROM comments
                    WHERE obj_id IN {query_str}
                    """
                    comment_exists_result = await session.execute(
                        text(stmt).bindparams(*bindparams)
                    )
                    comment_exists = [r[0] for r in comment_exists_result]
                    for obj in objs:
                        obj["comment_exists"] = obj["id"] in comment_exists

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"12. Comment Exists Query took {endTime - startTime} seconds."
                    )

            if include_photometry_exists:
                startTime = time.time()

                query_str, bindparams = array2sql(
                    obj_ids, type=sa.String, prefix="obj_ids"
                )
                stmt = f"""
                SELECT DISTINCT obj_id
                FROM photometry
                WHERE obj_id IN {query_str}
                """
                photometry_exists_result = await session.execute(
                    text(stmt).bindparams(*bindparams)
                )
                photometry_exists = [r[0] for r in photometry_exists_result]
                for obj in objs:
                    obj["photometry_exists"] = obj["id"] in photometry_exists
                objs_missing_photometry = [
                    obj["id"]
                    for i, obj in enumerate(objs)
                    if not obj["photometry_exists"]
                ]
                if len(objs_missing_photometry) > 0:
                    # if it doesn't exist, check if it has a photometric series
                    stmt = f"""
                        SELECT DISTINCT obj_id
                        FROM photometric_series
                        WHERE obj_id IN {query_str}
                    """
                    photometric_series_exists_result = await session.execute(
                        text(stmt).bindparams(*bindparams)
                    )
                    photometric_series_exists = [
                        r[0] for r in photometric_series_exists_result
                    ]
                    for obj in objs:
                        obj["photometry_exists"] = (
                            obj["photometry_exists"]
                            or obj["id"] in photometric_series_exists
                        )

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"13. Photometry Exists Query took {endTime - startTime} seconds."
                    )

            if include_period_exists:
                startTime = time.time()

                # the period, like the color_mag, is computed from the annotations
                # we already have the annotations, so we can compute the period for each obj
                for obj in objs:
                    obj["period"] = get_period_exists(obj["annotations"])

                endTime = time.time()
                if remove_nested:
                    # if we don't need the annotations anymore, we can remove them
                    for obj in objs:
                        del obj["annotations"]
                if verbose:
                    log_verbose(
                        f"14. Period Exists Query took {endTime - startTime} seconds."
                    )

            if include_comments:
                startTime = time.time()

                comments_result = await session.scalars(
                    Comment.select(user)
                    .where(Comment.obj_id.in_(obj_ids))
                    .where(Comment.channel.is_(None))
                )
                comments = comments_result.unique().all()
                comments = [c.to_dict() for c in comments]
                comments = sorted(comments, key=lambda c: c["created_at"])
                if len(comments) > 0:
                    for obj in objs:
                        obj["comments"] = [
                            {
                                k: v
                                for k, v in comment.items()
                                if k != "attachment_bytes"
                            }
                            for comment in [
                                c for c in comments if c["obj_id"] == obj["id"]
                            ]
                        ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"15. Comments Query took {endTime - startTime} seconds."
                    )

            if include_labellers:
                startTime = time.time()

                labellers_result = await session.scalars(
                    SourceLabel.select(user).where(SourceLabel.obj_id.in_(obj_ids))
                )
                labellers = labellers_result.unique().all()
                labellers = sorted(
                    (lab.to_dict() for lab in labellers),
                    key=lambda lab: lab["created_at"],
                )
                for obj in objs:
                    obj["labellers"] = [
                        lab for lab in labellers if lab["obj_id"] == obj["id"]
                    ]

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"16. Labellers Query took {endTime - startTime} seconds."
                    )

            if include_color_mag:
                startTime = time.time()
                for obj in objs:
                    obj["color_magnitude"] = get_color_mag(obj["annotations"])

                endTime = time.time()
                if verbose:
                    log_verbose(
                        f"17. Color Mag Query took {endTime - startTime} seconds."
                    )
            if include_tags:
                startTime = time.time()

                query_str, bindparams = array2sql(
                    obj_ids, type=sa.String, prefix="obj_ids"
                )
                # ObjTag.read: non-admins only see tags shared with one of their groups
                groups_filter = ""
                if not is_admin:
                    groups_filter = (
                        "AND obj_tags.id IN (SELECT obj_tag_id FROM group_obj_tags "
                        f"WHERE group_id IN {accessible_groups_query_str})"
                    )
                    bindparams += accessible_groups_bindparams
                stmt = f"""
                SELECT obj_tags.obj_id, obj_tags.id, objtagoptions.name, obj_tags.objtagoption_id
                FROM obj_tags
                JOIN objtagoptions ON obj_tags.objtagoption_id = objtagoptions.id
                WHERE obj_tags.obj_id IN {query_str}
                {groups_filter}
                """

                tags_result = await session.execute(text(stmt).bindparams(*bindparams))
                tags_by_obj = {}

                for row in tags_result:
                    obj_id = row[0]
                    tag_id = row[1]
                    tag_name = row[2]
                    objtagoption_id = row[3]

                    if obj_id not in tags_by_obj:
                        tags_by_obj[obj_id] = []

                    tags_by_obj[obj_id].append(
                        {
                            "id": tag_id,
                            "name": tag_name,
                            "objtagoption_id": objtagoption_id,
                        }
                    )

                for obj in objs:
                    obj["tags"] = tags_by_obj.get(obj["id"], [])

                endTime = time.time()
                if verbose:
                    log_verbose(f"18. Tags Query took {endTime - startTime} seconds.")

            if priority_metric is not None:
                score_stmt = sa.select(ObjPriorityScore).where(
                    ObjPriorityScore.metric_id == priority_metric.id,
                    ObjPriorityScore.obj_id.in_(obj_ids),
                )
                if not include_expired_priority_scores:
                    score_stmt = score_stmt.where(
                        sa.or_(
                            ObjPriorityScore.expires_at.is_(None),
                            ObjPriorityScore.expires_at > priority_now,
                        )
                    )
                score_rows = (await session.scalars(score_stmt)).all()
                scores_by_obj = {
                    row.obj_id: {
                        "metric_id": row.metric_id,
                        "score": row.score,
                        "prev_score": row.prev_score,
                        "reason": row.reason,
                        "modified": row.modified,
                        "expires_at": row.expires_at,
                    }
                    for row in score_rows
                }
                for obj in objs:
                    obj["priority_score"] = scores_by_obj.get(obj["id"])

            data["sources"] = objs

            # when querying for group sources, return the group_id used
            if len(group_ids) == 1:
                data["group_id"] = int(group_ids[0])

            if includeGeoJSON:
                startTime = time.time()
                features = []
                for source, positioned in zip(objs, has_position, strict=True):
                    if not positioned:
                        continue
                    source_name = ", ".join(
                        [
                            source["id"],
                        ]
                        + [alias for alias in (source["alias"] or []) if alias]
                    )

                    features.append(
                        Feature(
                            geometry=Point((source["ra"], source["dec"])),
                            properties={
                                "name": source_name,
                                "url": f"/source/{source['id']}",
                            },
                        )
                    )
                data["geojson"] = {
                    "type": "FeatureCollection",
                    "features": features,
                }

        endMethodTime = time.time()
        if verbose:
            log_verbose(f"TOTAL took {endMethodTime - startMethodTime} seconds.")

        return data
    except Exception as e:
        log_verbose(str(e))
        await session.rollback()
        raise e
