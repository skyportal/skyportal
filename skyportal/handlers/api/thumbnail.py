import base64
import hashlib
import io
import os
import re
from pathlib import Path

import sqlalchemy as sa
from PIL import Image, UnidentifiedImageError
from skyportal_py_models.thumbnails import (
    ThumbnailPathGetQuery,
    ThumbnailPathPatchQuery,
    ThumbnailPostBody,
    ThumbnailPostResponse,
    ThumbnailPutBody,
)
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import StatementError

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.models import utcnow
from baselayer.log import make_log

from ...models import Broker, Obj, Thumbnail, User
from ...utils.survey import survey_from_object_id
from ...utils.thumbnail import image_is_grayscale
from ..base import BaseHandler

log = make_log("api/thumbnail")

SURVEY_RE = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,31}")
LABEL_MAX_LENGTH = 64


async def post_thumbnail(data, user_id, session):
    """Post thumbnail to database (async).
    data: dict
        Thumbnail dictionary
    user_id : int
        SkyPortal ID of User posting the Thumbnail
    session: sqlalchemy.ext.asyncio.AsyncSession
        Async DB session for this transaction
    """

    obj_id, ttype = data["obj_id"], data["ttype"]
    observed_at = data.get("observed_at")
    field_of_view = data.get("field_of_view")
    user = await session.get(User, user_id)

    if await session.scalar(Obj.select(user).where(Obj.id == obj_id)) is None:
        raise AttributeError(f"Invalid obj_id: {obj_id}")

    basedir = Path(__file__).parents[3]
    obj_hash = hashlib.sha256(obj_id.encode("utf-8")).hexdigest()

    required_depth = 2
    subfolders = "/".join(obj_hash[i * 2 : (i + 1) * 2] for i in range(required_depth))

    # BOOM emits title-case names ("Ztf"), which the constraint reads as not "ZTF".
    survey = (data.get("survey") or "").strip().upper() or None
    # survey lands in the file path below, so it must not contain separators.
    if survey is not None and not SURVEY_RE.fullmatch(survey):
        raise ValueError(f"Invalid survey: {data['survey']}")
    label = (data.get("label") or "").strip() or None
    if label is not None and len(label) > LABEL_MAX_LENGTH:
        raise ValueError(f"Label is longer than {LABEL_MAX_LENGTH} characters")
    if ttype == "cutout" and label is None:
        raise ValueError("A cutout thumbnail needs a label")

    suffix = f"_{survey}" if survey else ""
    if label is not None:
        # Labels are free text, so only a digest of one reaches the file name.
        suffix += f"_{hashlib.sha256(label.encode('utf-8')).hexdigest()[:12]}"
    filename = f"{obj_id}_{ttype}{suffix}.png"
    file_uri = os.path.abspath(basedir / f"static/thumbnails/{subfolders}/{filename}")
    public_url = f"/static/thumbnails/{subfolders}/{filename}"
    os.makedirs(os.path.dirname(file_uri), exist_ok=True)

    file_bytes = base64.b64decode(data["data"])
    try:
        im = Image.open(io.BytesIO(file_bytes))
    except UnidentifiedImageError as e:
        raise UnidentifiedImageError(f"Invalid file type: {e}")

    if im.format != "PNG":
        raise ValueError("Invalid thumbnail image type. Only PNG are supported.")
    if not all(16 <= x <= 500 for x in im.size):
        raise ValueError(
            "Invalid thumbnail size. Only thumbnails "
            "between (16, 16) and (500, 500) allowed."
        )

    try:
        with open(file_uri, "wb") as f:
            f.write(file_bytes)

        # before_insert-only event listener doesn't fire on the upsert path below.
        is_grayscale = image_is_grayscale(file_uri)

        if survey is not None:
            # Relabel one pre-survey row so it stops rendering as a second tile;
            # one only, and never onto an existing survey, or the update collides.
            legacy, sibling = sa.orm.aliased(Thumbnail), sa.orm.aliased(Thumbnail)
            await session.execute(
                sa.update(Thumbnail)
                .where(
                    Thumbnail.id
                    == sa.select(legacy.id)
                    .where(
                        legacy.obj_id == obj_id,
                        legacy.type == ttype,
                        legacy.survey.is_(None),
                        legacy.label.is_not_distinct_from(label),
                    )
                    .order_by(legacy.id)
                    .limit(1)
                    .scalar_subquery(),
                    ~sa.select(sibling.id)
                    .where(
                        sibling.obj_id == obj_id,
                        sibling.type == ttype,
                        sibling.survey == survey,
                        sibling.label.is_not_distinct_from(label),
                    )
                    .exists(),
                )
                .values(survey=survey)
            )
            # A SELECT-then-write loses to a concurrent ingest, and the resulting
            # IntegrityError kills the whole ingest, not just this thumbnail.
            thumbnail_id = await session.scalar(
                pg_insert(Thumbnail)
                .values(
                    obj_id=obj_id,
                    type=ttype,
                    survey=survey,
                    label=label,
                    file_uri=file_uri,
                    public_url=public_url,
                    is_grayscale=is_grayscale,
                    observed_at=observed_at,
                    field_of_view=field_of_view,
                )
                .on_conflict_do_update(
                    index_elements=[
                        Thumbnail.obj_id,
                        Thumbnail.type,
                        Thumbnail.survey,
                        sa.func.coalesce(Thumbnail.label, sa.literal_column("''")),
                    ],
                    # ON CONFLICT ignores the column's onupdate, hence modified here.
                    set_={
                        "file_uri": file_uri,
                        "public_url": public_url,
                        "is_grayscale": is_grayscale,
                        "observed_at": observed_at,
                        "field_of_view": field_of_view,
                        "modified": utcnow,
                    },
                )
                .returning(Thumbnail.id)
            )
        else:
            # Each NULL is distinct to the index, so ON CONFLICT never fires here.
            t = await session.scalar(
                sa.select(Thumbnail).where(
                    Thumbnail.obj_id == obj_id,
                    Thumbnail.type == ttype,
                    Thumbnail.survey.is_(None),
                    Thumbnail.label.is_not_distinct_from(label),
                )
            )
            if t is None:
                t = Thumbnail(obj_id=obj_id, type=ttype, label=label)
                session.add(t)
            t.file_uri = file_uri
            t.public_url = public_url
            t.is_grayscale = is_grayscale
            t.observed_at = observed_at
            t.field_of_view = field_of_view
            await session.flush()
            thumbnail_id = t.id

        await session.commit()

    except StatementError as e:
        if "enum" in str(e):
            raise LookupError(f"Invalid ttype: {e}") from e
        raise

    return thumbnail_id


class ThumbnailHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: ThumbnailPostBody = None) -> ThumbnailPostResponse:
        """
        ---
        summary: Upload thumbnails
        description: |
          Upload a PNG thumbnail of an object. An object keeps one thumbnail per
          (ttype, survey, label): posting the same combination again replaces
          the image. Use ttype 'cutout' with a label (e.g. 'Roman F213') for
          images from instruments that are not alert surveys; an object can
          carry any number of them, and each tile is titled with its label.
        tags:
          - thumbnails
        """
        body = self.parse_body(ThumbnailPostBody)

        async with self.AsyncSession() as session:
            try:
                thumbnail_id = await post_thumbnail(
                    body.model_dump(), self.associated_user_object.id, session
                )
            except Exception as e:
                return self.error(f"Thumbnail failed to post: {e}")
            return self.success(data={"id": thumbnail_id})

    @auth_or_token
    async def get(self, thumbnail_id: int):
        """
        ---
        summary: Get a thumbnail
        description: Retrieve a thumbnail
        tags:
          - thumbnails
        responses:
          200:
            content:
              application/json:
                schema: SingleThumbnail
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            t = await session.scalar(
                Thumbnail.select(session.user_or_token).where(
                    Thumbnail.id == thumbnail_id
                )
            )
            if t is None:
                return self.error(f"Cannot find Thumbnail with ID: {thumbnail_id}")
            return self.success(data=t)

    @permissions(["Manage sources"])
    async def put(self, thumbnail_id: int, *, body: ThumbnailPutBody = None):
        """
        ---
        summary: Update a thumbnail
        description: Update thumbnail
        tags:
          - thumbnails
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
        body = self.parse_body(ThumbnailPutBody)
        async with self.AsyncSession() as session:
            t = await session.scalar(
                Thumbnail.select(session.user_or_token, mode="update").where(
                    Thumbnail.id == thumbnail_id
                )
            )
            if t is None:
                return self.error(f"Cannot find Thumbnail with ID: {thumbnail_id}")

            for field in body.model_fields_set:
                setattr(t, field, getattr(body, field))

            await session.commit()
            return self.success()

    @permissions(["Manage sources"])
    async def delete(self, thumbnail_id: int):
        """
        ---
        summary: Delete a thumbnail
        description: Delete a thumbnail
        tags:
          - thumbnails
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
        async with self.AsyncSession() as session:
            t = await session.scalar(
                Thumbnail.select(session.user_or_token, mode="delete").where(
                    Thumbnail.id == thumbnail_id
                )
            )
            if t is None:
                return self.error(f"Cannot find Thumbnail with ID: {thumbnail_id}")

            await session.delete(t)
            await session.commit()

            return self.success()


class ThumbnailPathHandler(BaseHandler):
    @permissions(["System admin"])
    async def get(self, *, query: ThumbnailPathGetQuery = None):
        """
        ---
        summary: Check thumbnail paths
        description: |
          Get information on thumbnails that are
          or are not in the correct folder/path.
        tags:
          - thumbnails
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
                            totalMatches:
                              type: integer
                            inCorrectFolder:
                              type: integer
                            inWrongFolder:
                              type: integer

        """
        query = self.parse_query(ThumbnailPathGetQuery)
        types = query.types
        required_depth = query.requiredDepth

        if required_depth < 0 or required_depth > 32:
            return self.error("requiredDepth must be between 0 and 32")

        good_like = f"%thumbnails{'/__' * required_depth}/%"
        bad_like = f"%thumbnails{'/__' * (required_depth + 1)}/%"

        async with self.AsyncSession() as session:
            total, good, bad = await count_thumbnails_in_folders(
                session, types, good_like, bad_like
            )

        return self.success(
            data={
                "totalMatches": total,
                "inCorrectFolder": good,
                "inWrongFolder": bad,
            }
        )

    @permissions(["System admin"])
    async def patch(self, *, query: ThumbnailPathPatchQuery = None):
        """
        ---
        summary: Update thumbnail paths
        description: |
          Update the file path and file_uri of the database rows
          of thumbnails that are not in the correct folder/path.
        tags:
          - thumbnails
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
                            totalMatches:
                              type: integer
                            inCorrectFolder:
                              type: integer
                            inWrongFolder:
                              type: integer

        """
        query = self.parse_query(ThumbnailPathPatchQuery)

        types = query.types
        required_depth = query.requiredDepth
        if required_depth < 0 or required_depth > 32:
            return self.error("requiredDepth must be between 0 and 32")
        page_number = query.pageNumber
        num_per_page = min(query.numPerPage, 1000)

        good_like = f"%thumbnails{'/__' * required_depth}/%"
        bad_like = f"%thumbnails{'/__' * (required_depth + 1)}/%"

        num_moved = 0
        async with self.AsyncSession() as session:
            stmt = (
                sa.select(Thumbnail)
                .where(
                    Thumbnail.type.in_(types),
                    sa.or_(
                        ~Thumbnail.file_uri.like(good_like),
                        Thumbnail.file_uri.like(bad_like),
                    ),
                )
                .offset((page_number - 1) * num_per_page)
                .limit(num_per_page)
            )
            for t in (await session.scalars(stmt)).unique().all():
                if t.file_uri is None:
                    continue

                # the delete is committed in check_thumbnail_file
                if not await check_thumbnail_file(
                    t, self.associated_user_object.id, session
                ):
                    continue
                obj_hash = hashlib.sha256(t.obj_id.encode("utf-8")).hexdigest()
                subfolders = "/".join(
                    obj_hash[i * 2 : (i + 1) * 2] for i in range(required_depth)
                )
                path = (
                    "thumbnails".join(t.file_uri.split("thumbnails")[:-1])
                    + "thumbnails"
                )
                filename = os.path.basename(t.file_uri)
                new_file_uri = os.path.join(path, subfolders, filename)
                new_public_url = os.path.join(
                    "/static/thumbnails", subfolders, filename
                )
                old_file_uri = t.file_uri

                try:
                    os.makedirs(os.path.dirname(new_file_uri), exist_ok=True)
                    if os.path.isfile(old_file_uri):
                        os.rename(old_file_uri, new_file_uri)
                except Exception as e:
                    return self.error(
                        f"Could not move {old_file_uri} to {new_file_uri}: {e}"
                    )

                if not os.path.isfile(new_file_uri):
                    return self.error(f"File {new_file_uri} does not exist!")

                try:
                    t.file_uri = new_file_uri
                    t.public_url = new_public_url
                    session.add(t)
                    await session.commit()
                except Exception as e:
                    await session.rollback()
                    os.rename(new_file_uri, old_file_uri)
                    return self.error(f"Could not update database row: {e}")

                num_moved += 1

            total, good, bad = await count_thumbnails_in_folders(
                session, types, good_like, bad_like
            )

        return self.success(
            data={
                "totalMatches": total,
                "inCorrectFolder": good,
                "inWrongFolder": bad,
                "numMoved": num_moved,
            }
        )

    # TODO: add a POST that only checks for missing or empty files

    @permissions(["System admin"])
    async def delete(self):
        """
        ---
        summary: Delete empty thumbnail folders
        description: |
          Delete all empty subfolders under "thumbnails".
          These can be left over if moving thumbnails to a
          different folder structure.

        tags:
          - thumbnails
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        basepath = os.path.join(
            os.path.dirname(__file__), "../../../", "static", "thumbnails"
        )
        basepath = os.path.abspath(basepath)
        for root, dirs, _files in os.walk(basepath, topdown=False):
            for d in dirs:
                try:
                    os.removedirs(os.path.join(root, d))
                except OSError:
                    pass  # not empty, skipping

        return self.success()


async def count_thumbnails_in_folders(session, types, good_like, bad_like):
    """Count the thumbnails in the correct and incorrect folders."""
    in_good_folder = sa.and_(
        Thumbnail.file_uri.like(good_like), ~Thumbnail.file_uri.like(bad_like)
    )
    in_bad_folder = sa.or_(
        ~Thumbnail.file_uri.like(good_like), Thumbnail.file_uri.like(bad_like)
    )
    counts = await session.execute(
        sa.select(
            func.count(),
            func.count().filter(in_good_folder),
            func.count().filter(in_bad_folder),
        ).where(Thumbnail.type.in_(types))
    )
    return counts.one()


async def recreate_thumbnails_from_broker(obj_id, user_id, session):
    """Rebuild an object's thumbnails from a broker's cutouts.

    Uses the broker flagged for alert search, else any active broker that can
    serve both an alert and its cutouts. Returns whether anything was posted.
    """
    from ...broker_apis._thumbnails import add_thumbnails
    from .broker import alert_permissions_async

    user = await session.get(User, user_id)
    if user is None:
        return False
    # Providers fail closed on the stream scope: no permissions means no alert
    # matches, and the rebuild silently does nothing instead of raising.
    permissions = await alert_permissions_async(user, session)

    brokers = await session.scalars(
        sa.select(Broker)
        .where(Broker.active.is_(True))
        .order_by(Broker.default_alert_search.desc(), Broker.id)
    )

    for broker in brokers:
        capabilities = broker.broker_class.implements()
        if not capabilities.get("get_alert") or not capabilities.get("get_cutouts"):
            continue
        try:
            data = (
                broker.broker_class.get_alert(
                    broker, obj_id, session, permissions=permissions
                )
                or {}
            )
            candid = data.get("candid") or (data.get("candidate") or {}).get("candid")
            if candid is None:
                continue
            survey = (
                data.get("survey")
                or survey_from_object_id(obj_id)
                or (broker.altdata or {}).get("survey")
            )
            cutouts = broker.broker_class.get_cutouts(
                broker, candid, session, survey=survey, permissions=permissions
            )
            if not cutouts:
                continue
            await add_thumbnails(
                obj_id,
                cutouts,
                survey,
                session,
                user_id=user_id,
                jd=(data.get("candidate") or {}).get("jd"),
            )
            return True
        except Exception as e:
            log(f"Could not rebuild thumbnails for {obj_id} from {broker.name}: {e}")

    return False


async def check_thumbnail_file(thumbnail, user_id, session):
    """Check whether a thumbnail's file is present, and rebuild it if not.

    Returns True when the file is usable; when it is missing the row is dropped
    and the cutouts are re-fetched, so the caller should skip this thumbnail.
    """
    if os.path.isfile(thumbnail.file_uri) and os.stat(thumbnail.file_uri).st_size != 0:
        return True

    obj_id = thumbnail.obj_id
    try:
        os.remove(thumbnail.file_uri)
    except OSError:
        pass
    await session.delete(thumbnail)
    await session.commit()

    await recreate_thumbnails_from_broker(obj_id, user_id, session)

    return False
