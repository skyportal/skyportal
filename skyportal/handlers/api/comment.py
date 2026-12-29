import base64
import os
import string
import time
import unicodedata
from typing import Annotated

import arrow
import sqlalchemy as sa
from marshmallow.exceptions import ValidationError
from pydantic import Field
from skyportal_py_models.comments import (
    CommentAttachmentGetQuery,
    CommentGetQuery,
    CommentPostBody,
    CommentPostResponse,
    CommentPutBody,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import selectinload, undefer

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.log import make_log

from ...models import (
    Allocation,
    AllocationUser,
    Comment,
    CommentOnEarthquake,
    CommentOnGCN,
    CommentOnShift,
    CommentOnSpectrum,
    EarthquakeEvent,
    GcnEvent,
    Group,
    GroupComment,
    Instrument,
    Obj,
    Shift,
    Spectrum,
    Stream,
    Token,
    User,
    UserNotification,
)
from ...models.sync_copy import parse_sync_marker
from ...utils.fits_display import get_fits_preview
from ...utils.notifications import wants_in_app
from ...utils.parse import get_page_and_n_per_page, mentioned_usernames
from ...utils.reasoning_ledger_db import get_provenance_map_async
from ...utils.sizeof import SIZE_WARNING_THRESHOLD, sizeof
from ...utils.sync_enqueue import enqueue_deleted_comments, enqueue_sync
from ...utils.sync_marker import (
    SyncMarkerRefused,
    assert_marker_scoped_to_link,
    expect_marker_kind,
    is_copy_of,
    refuse_own_marker,
    reject_edit_on_copy,
    require_bot_for_marker,
    resolve_sync_bot_link,
)
from ..base import BaseHandler

AssociatedResourceType = Annotated[
    str,
    Field(
        description='What underlying data the comment is on: "sources" or "spectra" or "gcn_event" or "earthquake" or "shift".'
    ),
]
ResourceId = Annotated[
    str,
    Field(
        description="The ID of the source, spectrum, gcn_event, earthquake, or shift that the comment is posted to. This would be a string for a source ID or an integer for a spectrum, gcn_event, earthquake, or shift."
    ),
]

_, cfg = load_env()

log = make_log("api/comment")

MAX_COMMENTS_NO_RESOURCE_ID = 1000


AUDIO_EXTENSION_TO_CONTENT_TYPE = {
    "aac": "audio/aac",
    "mp3": "audio/mpeg",
    "oga": "audio/ogg",
    "wav": "audio/wav",
}

VIDEO_EXTENSION_TO_CONTENT_TYPE = {
    "mp4": "video/mp4",
    "ogg": "video/ogg",
    "ogv": "video/ogg",
    "webm": "video/webm",
}

IMAGE_EXTENSION_TO_CONTENT_TYPE = {
    "apng": "image/apng",
    "avif": "image/avif",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "ico": "image/x-icon",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "png": "image/png",
    "svg": "image/svg+xml",
    "webp": "image/webp",
}

TEXT_EXTENSION_TO_CONTENT_TYPE = {
    "txt": "text/plain",
    "log": "text/plain",
    "logs": "text/plain",
    "csv": "text/csv",
    "htm": "text/html",
    "html": "text/html",
    "js": "text/javascript",
    "mjs": "text/javascript",
    "json": "application/json",
    "xml": "application/xml",
    "pdf": "application/pdf",
}

EXTENSION_TO_CONTENT_TYPE = {
    **AUDIO_EXTENSION_TO_CONTENT_TYPE,
    **VIDEO_EXTENSION_TO_CONTENT_TYPE,
    **IMAGE_EXTENSION_TO_CONTENT_TYPE,
    **TEXT_EXTENSION_TO_CONTENT_TYPE,
}


async def users_mentioned(text, session):
    usernames = mentioned_usernames(text)
    if not usernames:
        return []
    result = await session.scalars(
        User.select(session.user_or_token).where(
            User.username.in_(usernames),
            User.preferences["notifications"]["mention"]["active"]
            .astext.cast(sa.Boolean)
            .is_(True),
        )
    )
    return result.unique().all()


async def instruments_mentioned(text, session):
    punctuation = string.punctuation.replace("-", "").replace("#", "")
    instrument_names = []
    for word in text.replace(",", " ").split():
        word = word.strip(punctuation)
        if word.startswith("#"):
            instrument_names.append(word.replace("#", ""))
    if not instrument_names:
        return []

    instruments_result = await session.scalars(
        Instrument.select(session.user_or_token).where(
            Instrument.name.in_(instrument_names),
        )
    )
    instruments = instruments_result.unique().all()
    if not instruments:
        return []

    instrument_ids = [i.id for i in instruments]
    # Pull allocation users for those instruments via explicit join
    user_ids_result = await session.scalars(
        sa.select(AllocationUser.user_id)
        .join(Allocation, Allocation.id == AllocationUser.allocation_id)
        .where(Allocation.instrument_id.in_(instrument_ids))
        .distinct()
    )
    user_ids = list(user_ids_result.all())
    if not user_ids:
        return []

    users_result = await session.scalars(
        User.select(session.user_or_token).where(
            User.id.in_(user_ids),
            User.preferences["notifications"]["mention"]["active"]
            .astext.cast(sa.Boolean)
            .is_(True),
        )
    )
    return users_result.unique().all()


COMMENT_TABLES = {
    "sources": (Comment, "obj_id"),
    "spectra": (CommentOnSpectrum, "spectrum_id"),
    "gcn_event": (CommentOnGCN, "gcn_id"),
    "earthquake": (CommentOnEarthquake, "earthquake_id"),
    "shift": (CommentOnShift, "shift_id"),
}


def _coerce_comment_resource_id(associated_resource_type, resource_id):
    """For comments, sources use a string obj_id; everything else uses an
    integer id. Returns the coerced value or None on parse failure (which
    only applies to the integer cases).
    """
    if associated_resource_type.lower() == "sources":
        return resource_id
    try:
        return int(resource_id)
    except (TypeError, ValueError):
        return None


async def _resolve_comment_resource_id(session, associated_resource_type, resource_id):
    """The value a comment's resource column holds.

    A GCN event is addressed everywhere else by dateobs, so accept that here too
    and resolve it to the id CommentOnGCN stores.
    """
    coerced = _coerce_comment_resource_id(associated_resource_type, resource_id)
    if coerced is not None or associated_resource_type.lower() != "gcn_event":
        return coerced
    try:
        dateobs = arrow.get(str(resource_id).strip()).datetime.replace(tzinfo=None)
    except Exception:
        return None
    return await session.scalar(
        sa.select(GcnEvent.id).where(GcnEvent.dateobs == dateobs)
    )


class CommentHandler(BaseHandler):
    @auth_or_token
    async def get(
        self,
        associated_resource_type: AssociatedResourceType,
        resource_id: ResourceId = None,
        comment_id: int | None = None,
        *,
        query: CommentGetQuery = None,
    ):
        """
        ---
        single:
          summary: Get a comment
          description: Retrieve a comment
          tags:
            - comments
          responses:
            200:
              content:
                application/json:
                  schema: SingleComment
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Retrieve all comments
          description: Retrieve all comments associated with specified resource
          tags:
            - comments
          responses:
            200:
              content:
                application/json:
                  schema: ArrayOfComments
            400:
              content:
                application/json:
                  schema: Error
        """

        query = self.parse_query(CommentGetQuery)

        text = query.text
        try:
            pageNumber, numPerPage = get_page_and_n_per_page(
                query.pageNumber, query.numPerPage, MAX_COMMENTS_NO_RESOURCE_ID
            )
        except ValueError as e:
            return self.error(str(e))

        start = time.time()

        async with self.AsyncSession() as session:
            if comment_id is None:
                if resource_id is None and (text is None or str(text).strip() == ""):
                    return self.error(
                        "Please provide a resource_id or text to search for."
                    )
                mapping = COMMENT_TABLES.get(associated_resource_type.lower())
                if mapping is None:
                    return self.error(
                        f'Unsupported associated resource type "{associated_resource_type}".'
                    )
                table, resource_id_col = mapping

                stmt = table.select(
                    session.user_or_token,
                    options=[selectinload(table.author), selectinload(table.groups)],
                )
                channel = query.channel
                stmt = stmt.where(
                    table.channel == channel if channel else table.channel.is_(None)
                )
                if resource_id is not None:
                    coerced = await _resolve_comment_resource_id(
                        session, associated_resource_type, resource_id
                    )
                    if coerced is None:
                        return self.error(f"Invalid resource_id: {resource_id}")
                    stmt = stmt.where(getattr(table, resource_id_col) == coerced)
                if text is not None:
                    stmt = stmt.where(
                        table.text.ilike(f"%{str(text).lower()}%")
                    ).order_by(table.created_at.desc())
                    stmt = stmt.offset((pageNumber - 1) * numPerPage).limit(numPerPage)

                if associated_resource_type.lower() == "gcn_event":
                    stmt = stmt.options(selectinload(CommentOnGCN.gcn))
                result = await session.scalars(stmt)
                comments = result.unique().all()

                artifact_type = {
                    "sources": "comment",
                    "gcn_event": "comment_on_gcn",
                }.get(associated_resource_type.lower())
                provenance_map = (
                    await get_provenance_map_async(
                        session, artifact_type, [c.id for c in comments]
                    )
                    if artifact_type
                    else {}
                )

                if associated_resource_type in [
                    "sources",
                    "spectra",
                    "earthquake",
                    "shift",
                ]:
                    query_output = [
                        {
                            **c.to_dict(),
                            "resourceType": associated_resource_type.lower(),
                            "author": c.construct_author_info_dict(),
                            "provenance": provenance_map.get(str(c.id)),
                        }
                        for c in comments
                    ]
                elif associated_resource_type == "gcn_event":
                    query_output = [
                        {
                            **c.to_dict(),
                            "resourceType": "gcn_event",
                            "dateobs": c.gcn.dateobs,
                            "author": c.construct_author_info_dict(),
                            "provenance": provenance_map.get(str(c.id)),
                        }
                        for c in comments
                    ]
                else:
                    return self.error(
                        f'Unsupported associated resource type "{associated_resource_type}".'
                    )
                query_size = sizeof(query_output)
                if query_size >= SIZE_WARNING_THRESHOLD:
                    end = time.time()
                    duration = end - start
                    log(
                        f"User {self.associated_user_object.id} comment query returned {query_size} bytes in {duration} seconds"
                    )

                return self.success(data=query_output)

            try:
                comment_id = int(comment_id)
            except (TypeError, ValueError):
                return self.error("Must provide a valid (scalar integer) comment ID. ")

            mapping = COMMENT_TABLES.get(associated_resource_type.lower())
            if mapping is None:
                return self.error(
                    f'Unsupported associated_resource_type "{associated_resource_type}".'
                )
            table, resource_id_col = mapping
            comment = await session.scalar(
                table.select(session.user_or_token).where(table.id == comment_id)
            )
            if comment is None:
                return self.error("Could not find any accessible comments.", status=403)
            comment_resource_id_str = str(getattr(comment, resource_id_col))

            if comment_resource_id_str != resource_id:
                return self.error(
                    f"Comment resource ID does not match resource ID given in path ({resource_id})"
                )

            comment_data = {
                **comment.to_dict(),
                "resourceType": associated_resource_type.lower(),
            }
            query_size = sizeof(comment_data)
            if query_size >= SIZE_WARNING_THRESHOLD:
                end = time.time()
                duration = end - start
                log(
                    f"User {self.associated_user_object.id} comment query returned {query_size} bytes in {duration} seconds"
                )

            return self.success(data=comment_data)

    @permissions(["Comment"])
    async def post(
        self,
        associated_resource_type: AssociatedResourceType,
        resource_id: ResourceId,
        *ignore_args,
        body: CommentPostBody = None,
    ) -> CommentPostResponse:
        """
        ---
        summary: Post a comment
        description: Post a new comment. If sent through the API (authenticated with a token), it will be flagged as a bot comment.
        tags:
          - comments
        """
        body = self.parse_body(CommentPostBody)

        comment_text = body.text
        attachment_bytes, attachment_name, data_to_disk = None, None, None

        if body.attachment is not None:
            attachment_name = body.attachment.name
            if body.attachment.body is None:
                return self.error("Comment attachment body is empty")

            data_to_disk = base64.b64decode(body.attachment.body.split("base64,")[-1])

        author_id = self.associated_user_object.id
        author_username = self.associated_user_object.username
        is_bot_request = isinstance(self.current_user, Token)
        marker = body.sync_marker

        async with self.AsyncSession() as session:
            try:
                sync_bot_link = None
                if marker is not None:
                    # source comments only; sync bot auth; refuse own marker (loop guard).
                    if associated_resource_type.lower() != "sources":
                        return self.error(
                            "sync_marker is only accepted on comments on sources."
                        )
                    if body.public_text is not None:
                        return self.error(
                            "sync_marker is not accepted alongside public_text; "
                            "the sender should post private and public copies "
                            "as separate requests."
                        )
                    sync_bot_link = await resolve_sync_bot_link(
                        session, self.current_user
                    )
                    try:
                        require_bot_for_marker(marker, sync_bot_link)
                        refuse_own_marker(marker)
                        expect_marker_kind(marker, "comment")
                        assert_marker_scoped_to_link(marker, sync_bot_link)
                    except SyncMarkerRefused as exc:
                        return self.error(str(exc))
                    # Marker POSTs target exactly the bot's link group; a mismatch
                    # is a sender bug, not something to silently correct.
                    expected = [sync_bot_link.group_id]
                    if (
                        not isinstance(body.group_ids, list)
                        or body.group_ids != expected
                    ):
                        return self.error(
                            f"sync_marker requires group_ids={expected} "
                            "(the bot's link group)."
                        )

                group_ids = body.group_ids
                if not isinstance(group_ids, list) or len(group_ids) == 0:
                    public_group = await session.scalar(
                        sa.select(Group.id).where(
                            Group.name == cfg["misc.public_group_name"]
                        )
                    )
                    if public_group is None:
                        return self.error(
                            f'No group_ids were specified and the public group "{cfg["misc.public_group_name"]}" does not exist. Cannot post comment'
                        )
                    group_ids = [public_group]
                groups_result = await session.scalars(
                    Group.select(session.user_or_token).where(Group.id.in_(group_ids))
                )
                groups = list(groups_result.all())
                if {g.id for g in groups} != set(group_ids):
                    return self.error(
                        f"Cannot find one or more groups with IDs: {group_ids}."
                    )

                stream_ids = sorted(set(body.stream_ids or [])) or None
                hidden_stream_ids = sorted(set(body.hidden_stream_ids or [])) or None
                restricting_ids = set(stream_ids or []) | set(hidden_stream_ids or [])
                public_text = body.public_text or None
                if public_text is not None and (
                    stream_ids is None or hidden_stream_ids is not None
                ):
                    return self.error(
                        "A public version needs stream_ids and no hidden_stream_ids."
                    )
                if restricting_ids:
                    if associated_resource_type.lower() != "sources":
                        return self.error(
                            "Stream restrictions are only supported on comments on sources."
                        )
                    streams = await session.scalars(
                        Stream.select(session.user_or_token).where(
                            Stream.id.in_(restricting_ids)
                        )
                    )
                    if {s.id for s in streams} != restricting_ids:
                        return self.error(
                            f"Cannot find one or more streams with IDs: {sorted(restricting_ids)}."
                        )

                comment = None
                existing = None
                obj_id = None
                spectrum_id = None
                gcnevent_id = None
                earthquake_id = None
                shift_id = None
                channel = body.channel or None

                if associated_resource_type.lower() == "sources":
                    obj_id = resource_id
                    if marker is not None:
                        # Marker is the dedup key for sync copies; skip the bot content check.
                        sender_url, _, kind, local_id = parse_sync_marker(marker)
                        existing = await session.scalar(
                            sa.select(Comment).where(
                                is_copy_of(Comment, sender_url, kind, local_id)
                            )
                        )
                        if existing is not None:
                            # Catches a sender bug early: the marker maps
                            # to one owner-side record, which has one obj.
                            if existing.obj_id != obj_id:
                                return self.error(
                                    f"sync_marker matches a comment on "
                                    f"{existing.obj_id}, not {obj_id}."
                                )
                            comment_id = existing.id
                            # Core statements bypass the ORM author-match check:
                            # marker scope proved the bot is on this peer,
                            # and the group attached is its own link's.
                            await session.execute(
                                sa.update(Comment)
                                .where(Comment.id == comment_id)
                                .values(
                                    text=comment_text,
                                    channel=channel,
                                    stream_ids=stream_ids,
                                    hidden_stream_ids=hidden_stream_ids,
                                    sync_marker=marker,
                                )
                            )
                            await session.execute(
                                pg_insert(GroupComment.__table__)
                                .values(
                                    group_id=sync_bot_link.group_id,
                                    comment_id=comment_id,
                                )
                                .on_conflict_do_nothing(
                                    index_elements=["group_id", "comment_id"],
                                )
                            )
                            await session.commit()
                            obj_for_refresh = await session.scalar(
                                sa.select(Obj).where(Obj.id == obj_id)
                            )
                            if obj_for_refresh is not None:
                                self.push_all(
                                    action="skyportal/REFRESH_SOURCE",
                                    payload={"obj_key": obj_for_refresh.internal_key},
                                )
                            return self.success(data={"comment_id": comment_id})
                    elif is_bot_request:
                        existing_result = await session.scalars(
                            Comment.select(session.user_or_token)
                            .options(selectinload(Comment.groups))
                            .where(
                                Comment.text == comment_text,
                                Comment.obj_id == obj_id,
                                Comment.channel.is_(None)
                                if channel is None
                                else Comment.channel == channel,
                                Comment.attachment_bytes == attachment_bytes,
                                Comment.attachment_name == attachment_name,
                                Comment.author_id == author_id,
                                Comment.bot.is_(True),
                                Comment.origin == body.origin,
                                Comment.stream_ids.is_(None)
                                if stream_ids is None
                                else Comment.stream_ids == stream_ids,
                                Comment.hidden_stream_ids.is_(None)
                                if hidden_stream_ids is None
                                else Comment.hidden_stream_ids == hidden_stream_ids,
                            )
                        )
                        existing = existing_result.first()
                        if existing is not None:
                            if {g.id for g in existing.groups} != set(group_ids):
                                existing = None
                    if existing is None:
                        comment = Comment(
                            text=comment_text,
                            obj_id=obj_id,
                            channel=channel,
                            stream_ids=stream_ids,
                            hidden_stream_ids=hidden_stream_ids,
                            attachment_bytes=attachment_bytes,
                            attachment_name=attachment_name,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                            origin=body.origin,
                            sync_marker=marker,
                        )
                elif associated_resource_type.lower() == "spectra":
                    try:
                        spectrum_id = int(resource_id)
                    except (TypeError, ValueError):
                        return self.error(f"Invalid spectrum id: {resource_id}")
                    spectrum = await session.scalar(
                        Spectrum.select(session.user_or_token).where(
                            Spectrum.id == spectrum_id
                        )
                    )
                    if spectrum is None:
                        return self.error(
                            f"Could not find any accessible spectra with ID {spectrum_id}."
                        )
                    if is_bot_request:
                        existing_result = await session.scalars(
                            CommentOnSpectrum.select(session.user_or_token)
                            .options(selectinload(CommentOnSpectrum.groups))
                            .where(
                                CommentOnSpectrum.text == comment_text,
                                CommentOnSpectrum.channel.is_(None)
                                if channel is None
                                else CommentOnSpectrum.channel == channel,
                                CommentOnSpectrum.spectrum_id == spectrum_id,
                                CommentOnSpectrum.attachment_bytes == attachment_bytes,
                                CommentOnSpectrum.attachment_name == attachment_name,
                                CommentOnSpectrum.author_id == author_id,
                                CommentOnSpectrum.bot.is_(True),
                            )
                        )
                        existing = existing_result.first()
                        if existing is not None:
                            if {g.id for g in existing.groups} != set(group_ids):
                                existing = None
                    if existing is None:
                        comment = CommentOnSpectrum(
                            text=comment_text,
                            channel=channel,
                            spectrum_id=spectrum_id,
                            attachment_bytes=attachment_bytes,
                            attachment_name=attachment_name,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                            obj_id=spectrum.obj_id,
                        )

                elif associated_resource_type.lower() == "gcn_event":
                    gcnevent_id = await _resolve_comment_resource_id(
                        session, associated_resource_type, resource_id
                    )
                    if gcnevent_id is None:
                        return self.error(f"Invalid gcn event id: {resource_id}")
                    gcn_event = await session.scalar(
                        GcnEvent.select(session.user_or_token).where(
                            GcnEvent.id == gcnevent_id
                        )
                    )
                    if gcn_event is None:
                        return self.error(
                            f"Could not find any accessible gcn events with ID {gcnevent_id}."
                        )
                    if is_bot_request:
                        existing_result = await session.scalars(
                            CommentOnGCN.select(session.user_or_token)
                            .options(selectinload(CommentOnGCN.groups))
                            .where(
                                CommentOnGCN.text == comment_text,
                                CommentOnGCN.channel.is_(None)
                                if channel is None
                                else CommentOnGCN.channel == channel,
                                CommentOnGCN.gcn_id == gcnevent_id,
                                CommentOnGCN.attachment_bytes == attachment_bytes,
                                CommentOnGCN.attachment_name == attachment_name,
                                CommentOnGCN.author_id == author_id,
                                CommentOnGCN.bot.is_(True),
                            )
                        )
                        existing = existing_result.first()
                        if existing is not None:
                            if {g.id for g in existing.groups} != set(group_ids):
                                existing = None
                    if existing is None:
                        comment = CommentOnGCN(
                            text=comment_text,
                            channel=channel,
                            gcn_id=gcn_event.id,
                            attachment_bytes=attachment_bytes,
                            attachment_name=attachment_name,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                        )
                elif associated_resource_type.lower() == "earthquake":
                    try:
                        earthquake_id = int(resource_id)
                    except (TypeError, ValueError):
                        return self.error(f"Invalid earthquake id: {resource_id}")
                    earthquake = await session.scalar(
                        EarthquakeEvent.select(session.user_or_token).where(
                            EarthquakeEvent.id == earthquake_id
                        )
                    )
                    if earthquake is None:
                        return self.error(
                            f"Could not find any accessible earthquakes with ID {earthquake_id}."
                        )
                    if is_bot_request:
                        existing_result = await session.scalars(
                            CommentOnEarthquake.select(session.user_or_token)
                            .options(selectinload(CommentOnEarthquake.groups))
                            .where(
                                CommentOnEarthquake.text == comment_text,
                                CommentOnEarthquake.channel.is_(None)
                                if channel is None
                                else CommentOnEarthquake.channel == channel,
                                CommentOnEarthquake.earthquake_id == earthquake_id,
                                CommentOnEarthquake.attachment_bytes
                                == attachment_bytes,
                                CommentOnEarthquake.attachment_name == attachment_name,
                                CommentOnEarthquake.author_id == author_id,
                                CommentOnEarthquake.bot.is_(True),
                            )
                        )
                        existing = existing_result.first()
                        if existing is not None:
                            if {g.id for g in existing.groups} != set(group_ids):
                                existing = None
                    if existing is None:
                        comment = CommentOnEarthquake(
                            text=comment_text,
                            channel=channel,
                            earthquake_id=earthquake.id,
                            attachment_bytes=attachment_bytes,
                            attachment_name=attachment_name,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                        )
                elif associated_resource_type.lower() == "shift":
                    try:
                        shift_id = int(resource_id)
                    except (TypeError, ValueError):
                        return self.error(f"Invalid shift id: {resource_id}")
                    shift = await session.scalar(
                        Shift.select(session.user_or_token).where(Shift.id == shift_id)
                    )
                    if shift is None:
                        return self.error(
                            f"Could not access Shift {shift_id}.", status=403
                        )
                    if is_bot_request:
                        existing_result = await session.scalars(
                            CommentOnShift.select(session.user_or_token)
                            .options(selectinload(CommentOnShift.groups))
                            .where(
                                CommentOnShift.text == comment_text,
                                CommentOnShift.channel.is_(None)
                                if channel is None
                                else CommentOnShift.channel == channel,
                                CommentOnShift.shift_id == shift_id,
                                CommentOnShift.attachment_bytes == attachment_bytes,
                                CommentOnShift.attachment_name == attachment_name,
                                CommentOnShift.author_id == author_id,
                                CommentOnShift.bot.is_(True),
                            )
                        )
                        existing = existing_result.first()
                        if existing is not None:
                            if {g.id for g in existing.groups} != set(group_ids):
                                existing = None
                    if existing is None:
                        comment = CommentOnShift(
                            text=comment_text,
                            channel=channel,
                            shift_id=shift.id,
                            attachment_bytes=attachment_bytes,
                            attachment_name=attachment_name,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                        )
                else:
                    return self.error(
                        f'Unknown resource type "{associated_resource_type}".'
                    )

                if existing is not None:
                    # Bot content-dedup shortcut: an identical comment already
                    # exists, no new write.
                    return self.success(
                        data={
                            "comment_id": existing.id,
                            "message": "Same comment already exists.",
                        }
                    )

                # Build per-resource text + notification URL for mention pushes.
                if associated_resource_type.lower() == "sources":
                    mention_text = (
                        f"*@{author_username}* mentioned you in a comment on *{obj_id}*"
                    )
                    url_endpoint = f"/source/{obj_id}"
                    instrument_text = (
                        f"*@{author_username}* "
                        "mentioned an instrument you have an "
                        f"allocation on in a comment on *{obj_id}*"
                    )
                elif associated_resource_type.lower() == "spectra":
                    mention_text = f"*@{author_username}* mentioned you in a comment on *{spectrum.obj_id}*"
                    url_endpoint = f"/source/{spectrum.obj_id}"
                    instrument_text = (
                        f"*@{author_username}* "
                        "mentioned an instrument you have an "
                        f"allocation on in a comment on *{spectrum.obj_id}*"
                    )
                elif associated_resource_type.lower() == "gcn_event":
                    dateobs = gcn_event.dateobs.isoformat()
                    mention_text = f"*@{author_username}* mentioned you in a comment on *{dateobs}*"
                    url_endpoint = f"/gcn_events/{dateobs}"
                    instrument_text = (
                        f"*@{author_username}* "
                        "mentioned an instrument you have an "
                        f"allocation on in a comment on *{dateobs}*"
                    )
                elif associated_resource_type.lower() == "shift":
                    mention_text = f"*@{author_username}* mentioned you in a comment on *shift {shift_id}*"
                    url_endpoint = "/shifts"
                    instrument_text = (
                        f"*@{author_username}* "
                        "mentioned an instrument you have an "
                        f"allocation on in a comment on *shift {shift_id}*"
                    )
                elif associated_resource_type.lower() == "earthquake":
                    mention_text = f"*@{author_username}* mentioned you in a comment on *{earthquake.event_id}*"
                    url_endpoint = f"/earthquakes/{earthquake.event_id}"
                    instrument_text = (
                        f"*@{author_username}* "
                        "mentioned an instrument you have an "
                        f"allocation on in a comment on *{earthquake.event_id}*"
                    )
                else:
                    return self.error(
                        f'Unknown resource type "{associated_resource_type}".'
                    )

                # Skip mentions on sync copies (sender-side handles).
                users_mentioned_in_comment = (
                    [] if marker else await users_mentioned(comment_text, session)
                )
                if users_mentioned_in_comment:
                    for user_mentioned in users_mentioned_in_comment:
                        if not wants_in_app(user_mentioned.preferences, "mention"):
                            continue
                        session.add(
                            UserNotification(
                                user_id=user_mentioned.id,
                                text=mention_text,
                                notification_type="mention",
                                url=url_endpoint,
                            )
                        )

                users_mentioned_in_instrument_comment = (
                    [] if marker else await instruments_mentioned(comment_text, session)
                )
                if users_mentioned_in_instrument_comment:
                    for user_mentioned in users_mentioned_in_instrument_comment:
                        if not wants_in_app(user_mentioned.preferences, "mention"):
                            continue
                        session.add(
                            UserNotification(
                                user_id=user_mentioned.id,
                                text=instrument_text,
                                notification_type="mention",
                                url=url_endpoint,
                            )
                        )

                session.add(comment)
                if public_text is not None:
                    await session.flush()
                    session.add(
                        Comment(
                            text=public_text,
                            obj_id=obj_id,
                            channel=channel,
                            hidden_stream_ids=stream_ids,
                            private_version_id=comment.id,
                            author_id=author_id,
                            groups=groups,
                            bot=is_bot_request,
                            origin=body.origin,
                        )
                    )
                # Queue the comment for any linked partner group (copies skipped internally).
                if (
                    isinstance(comment, Comment)
                    and associated_resource_type.lower() == "sources"
                ):
                    if comment.id is None:
                        await session.flush()
                    await enqueue_sync(
                        session, "comment", comment, [g.id for g in groups]
                    )
                await session.commit()
                if data_to_disk is not None:
                    comment.save_data(attachment_name, data_to_disk)
                    await session.commit()

                if users_mentioned_in_comment:
                    for user_mentioned in users_mentioned_in_comment:
                        self.flow.push(
                            user_mentioned.id, "skyportal/FETCH_NOTIFICATIONS", {}
                        )

                # Compute push-target keys/IDs via async reads on the freshly
                # committed comment instead of lazy relationship access.
                if isinstance(comment, Comment | CommentOnSpectrum):
                    target_obj_id = comment.obj_id
                    target_obj = await session.scalar(
                        sa.select(Obj).where(Obj.id == target_obj_id)
                    )
                    if target_obj is not None:
                        self.push_all(
                            action="skyportal/REFRESH_SOURCE",
                            payload={"obj_key": target_obj.internal_key},
                        )
                        if isinstance(comment, CommentOnSpectrum):
                            self.push_all(
                                action="skyportal/REFRESH_SOURCE_SPECTRA",
                                payload={"obj_internal_key": target_obj.internal_key},
                            )

                if isinstance(comment, CommentOnGCN):
                    gcn_target = await session.scalar(
                        sa.select(GcnEvent).where(GcnEvent.id == comment.gcn_id)
                    )
                    if gcn_target is not None:
                        self.push_all(
                            action="skyportal/REFRESH_GCN_EVENT",
                            payload={"gcnEvent_dateobs": gcn_target.dateobs},
                        )
                elif isinstance(comment, CommentOnEarthquake):
                    eq_target = await session.scalar(
                        sa.select(EarthquakeEvent).where(
                            EarthquakeEvent.id == comment.earthquake_id
                        )
                    )
                    if eq_target is not None:
                        self.push_all(
                            action="skyportal/REFRESH_EARTHQUAKE",
                            payload={"earthquake_event_id": eq_target.event_id},
                        )
                elif isinstance(comment, CommentOnShift):
                    self.push_all(
                        action="skyportal/REFRESH_SHIFT",
                        payload={"shift_id": comment.shift_id},
                    )

                return self.success(data={"comment_id": comment.id})
            except Exception as e:
                await session.rollback()
                return self.error(
                    f"Error posting comment for {associated_resource_type} {resource_id}: {e!s}"
                )

    @permissions(["Comment"])
    async def put(
        self,
        associated_resource_type: AssociatedResourceType,
        resource_id: ResourceId,
        comment_id: int,
        *,
        body: CommentPutBody = None,
    ):
        """
        ---
        summary: Update a comment
        description: Update a comment
        tags:
          - comments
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
        body = self.parse_body(CommentPutBody)

        try:
            comment_id = int(comment_id)
        except (TypeError, ValueError):
            return self.error("Must provide a valid (scalar integer) comment ID. ")

        async with self.AsyncSession() as session:
            try:
                mapping = COMMENT_TABLES.get(associated_resource_type.lower())
                if mapping is None:
                    return self.error(
                        f'Unsupported associated_resource_type "{associated_resource_type}".'
                    )
                table, resource_id_col = mapping
                schema = table.__schema__()
                c = await session.scalar(
                    table.select(session.user_or_token, mode="update")
                    .options(selectinload(table.groups))
                    .where(table.id == comment_id)
                )
                if c is None:
                    return self.error(
                        "Could not find any accessible comments.", status=403
                    )
                # Block edits on copies except from the owner's own bot.
                if table is Comment and c.sync_marker is not None:
                    bot_link = await resolve_sync_bot_link(session, self.current_user)
                    try:
                        reject_edit_on_copy(c.sync_marker, "edit", bot_link)
                    except SyncMarkerRefused as exc:
                        return self.error(str(exc), status=403)
                comment_resource_id_str = str(getattr(c, resource_id_col))
                previous_group_ids = [g.id for g in c.groups]

                data = body.model_dump(exclude_unset=True)
                group_ids = data.pop("group_ids", None)
                data["id"] = comment_id

                attachment_name, data_to_disk = None, None
                attachment = data.pop("attachment", None)
                if attachment:
                    attachment_name = attachment["name"]
                    data_to_disk = base64.b64decode(
                        attachment["body"].split("base64,")[-1]
                    )

                try:
                    schema.load(data, partial=True)
                except ValidationError as e:
                    return self.error(
                        f"Invalid/missing parameters: {e.normalized_messages()}"
                    )

                if "text" in data:
                    c.text = data["text"]
                if attachment_name:
                    c.attachment_name = attachment_name

                if isinstance(group_ids, list) and len(group_ids) > 0:
                    groups_result = await session.scalars(
                        Group.select(session.user_or_token).where(
                            Group.id.in_(group_ids)
                        )
                    )
                    groups = list(groups_result.all())
                    if {g.id for g in groups} != set(group_ids):
                        return self.error(
                            f"Cannot find one or more groups with IDs: {group_ids}."
                        )
                    c.groups = groups

                if comment_resource_id_str != resource_id:
                    return self.error(
                        f"Comment resource ID does not match resource ID given in path ({resource_id})"
                    )

                session.add(c)
                if table is Comment:
                    # A linked group the comment left has to drop its copy.
                    await enqueue_sync(
                        session,
                        "comment",
                        c,
                        [*previous_group_ids, *(g.id for g in c.groups)],
                    )
                await session.commit()
                if data_to_disk is not None:
                    c.save_data(attachment_name, data_to_disk)
                    await session.commit()

                # Push refreshes using async lookups instead of lazy relationships.
                if isinstance(c, Comment | CommentOnSpectrum):
                    target_obj = await session.scalar(
                        sa.select(Obj).where(Obj.id == c.obj_id)
                    )
                    if target_obj is not None:
                        self.push_all(
                            action="skyportal/REFRESH_SOURCE",
                            payload={"obj_key": target_obj.internal_key},
                        )
                        if isinstance(c, CommentOnSpectrum):
                            self.push_all(
                                action="skyportal/REFRESH_SOURCE_SPECTRA",
                                payload={"obj_internal_key": target_obj.internal_key},
                            )
                elif isinstance(c, CommentOnGCN):
                    gcn_target = await session.scalar(
                        sa.select(GcnEvent).where(GcnEvent.id == c.gcn_id)
                    )
                    if gcn_target is not None:
                        self.push_all(
                            action="skyportal/REFRESH_GCN_EVENT",
                            payload={"gcnEvent_dateobs": gcn_target.dateobs},
                        )
                elif isinstance(c, CommentOnEarthquake):
                    eq_target = await session.scalar(
                        sa.select(EarthquakeEvent).where(
                            EarthquakeEvent.id == c.earthquake_id
                        )
                    )
                    if eq_target is not None:
                        self.push_all(
                            action="skyportal/REFRESH_EARTHQUAKE",
                            payload={"earthquake_id": eq_target.event_id},
                        )
                elif isinstance(c, CommentOnShift):
                    self.push_all(
                        action="skyportal/REFRESH_SHIFT",
                        payload={"shift_id": c.shift_id},
                    )

                return self.success()
            except Exception as e:
                return self.error(
                    f"Failed to update comment with ID {comment_id}: {e!s}"
                )

    @permissions(["Comment"])
    async def delete(
        self,
        associated_resource_type: AssociatedResourceType,
        resource_id: ResourceId,
        comment_id: int,
    ):
        """
        ---
        summary: Delete a comment
        description: Delete a comment
        tags:
          - comments
        responses:
          200:
            content:
              application/json:
                schema: Success
        """

        try:
            comment_id = int(comment_id)
        except (TypeError, ValueError):
            return self.error("Must provide a valid (scalar integer) comment ID.")

        async with self.AsyncSession() as session:
            mapping = COMMENT_TABLES.get(associated_resource_type.lower())
            if mapping is None:
                return self.error(
                    f'Unsupported associated_resource_type "{associated_resource_type}".'
                )
            table, resource_id_col = mapping
            c = await session.scalar(
                table.select(session.user_or_token, mode="delete").where(
                    table.id == comment_id
                )
            )
            if c is None:
                return self.error("Could not find any accessible comments.", status=403)
            if table is Comment and c.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(c.sync_marker, "delete", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)
            comment_resource_id_str = str(getattr(c, resource_id_col))

            # Resolve push-refresh targets BEFORE deletion using async lookups
            # (avoid lazy relationship access).
            gcnevent_dateobs = None
            event_id = None
            shift_target_id = None
            obj_key = None
            if isinstance(c, CommentOnGCN):
                gcn_target = await session.scalar(
                    sa.select(GcnEvent).where(GcnEvent.id == c.gcn_id)
                )
                gcnevent_dateobs = gcn_target.dateobs if gcn_target else None
            elif isinstance(c, CommentOnEarthquake):
                eq_target = await session.scalar(
                    sa.select(EarthquakeEvent).where(
                        EarthquakeEvent.id == c.earthquake_id
                    )
                )
                event_id = eq_target.event_id if eq_target else None
            elif isinstance(c, CommentOnShift):
                shift_target_id = c.shift_id
            else:
                target_obj = await session.scalar(
                    sa.select(Obj).where(Obj.id == c.obj_id)
                )
                obj_key = target_obj.internal_key if target_obj else None

            if comment_resource_id_str != resource_id:
                return self.error(
                    f"Comment resource ID does not match resource ID given in path ({resource_id})"
                )

            comment_type = type(c)
            if comment_type is Comment and c.sync_marker is None:
                await enqueue_deleted_comments(session, c.obj_id, [c.id])
            await session.delete(c)
            await session.commit()

            if comment_type in (Comment, CommentOnSpectrum) and obj_key is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj_key},
                )

            if comment_type is CommentOnGCN and gcnevent_dateobs is not None:
                self.push_all(
                    action="skyportal/REFRESH_GCN_EVENT",
                    payload={"gcnEvent_dateobs": gcnevent_dateobs},
                )
            elif comment_type is CommentOnEarthquake and event_id is not None:
                self.push_all(
                    action="skyportal/REFRESH_EARTHQUAKE",
                    payload={"earthquake_event_id": event_id},
                )
            elif comment_type is CommentOnSpectrum and obj_key is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE_SPECTRA",
                    payload={"obj_internal_key": obj_key},
                )
            elif comment_type is CommentOnShift and shift_target_id is not None:
                self.push_all(
                    action="skyportal/REFRESH_SHIFT",
                    payload={"shift_id": shift_target_id},
                )

            return self.success()


class CommentAttachmentHandler(BaseHandler):
    @auth_or_token
    async def get(
        self,
        associated_resource_type: AssociatedResourceType,
        resource_id: ResourceId,
        comment_id: int,
        *,
        query: CommentAttachmentGetQuery = None,
    ):
        """
        ---
        summary: Download/Preview comment attachment
        description: Download comment attachment
        tags:
          - comments
        responses:
          200:
            content:
              application:
                schema:
                  type: string
                  format: base64
                  description: base64-encoded contents of attachment
              application/json:
                schema:
                  allOf:
                    - $ref: '#/components/schemas/Success'
                    - type: object
                      properties:
                        data:
                          type: object
                          properties:
                            comment_id:
                              type: integer
                              description: Comment ID attachment came from
                            attachment:
                              type: string
                              description: The attachment file contents decoded as a string

        """
        query = self.parse_query(CommentAttachmentGetQuery)

        try:
            comment_id = int(comment_id)
        except (TypeError, ValueError):
            return self.error("Must provide a valid (scalar integer) comment ID. ")

        download = query.download
        preview = query.preview

        if download is True and preview is True:
            return self.error(
                "Cannot set both download and preview to True. Please set only one to True, or set both to False."
            )

        mapping = COMMENT_TABLES.get(associated_resource_type.lower())
        if mapping is None:
            return self.error(
                f'Unsupported associated resource type "{associated_resource_type}".'
            )
        table, resource_id_col = mapping

        async with self.AsyncSession() as session:
            comment = await session.scalar(
                table.select(session.user_or_token)
                .options(undefer(table.attachment_bytes))
                .where(table.id == comment_id)
            )
            if comment is None:
                return self.error("Could not find any accessible comments.", status=403)

            if str(getattr(comment, resource_id_col)) != str(resource_id):
                return self.error(
                    f"Comment resource ID does not match resource ID given in path ({resource_id})"
                )

            data_path = comment.get_attachment_path()
            if not comment.attachment_bytes and not data_path:
                return self.error("Comment has no attachment")

            if data_path is None:
                try:
                    attachment = base64.b64decode(comment.attachment_bytes)
                except Exception as e:
                    return self.error(f"Error decoding comment attachment: {e}")
            else:
                try:
                    if os.path.isfile(data_path):
                        with open(data_path, "rb") as f:
                            attachment = f.read()
                    else:
                        return self.error(
                            f"Comment attachment cannot be found on disk: {data_path}"
                        )
                except Exception as e:
                    return self.error(f"Error reading comment attachment: {e}")

            attachment_name = "".join(
                c
                for c in unicodedata.normalize("NFD", comment.attachment_name)
                if unicodedata.category(c) != "Mn"
            )
            attachment_name = "".join(
                [i if ord(i) < 128 else " " for i in attachment_name]
            )

            if download:
                self.set_header(
                    "Content-Disposition",
                    f'attachment; filename="{attachment_name}"',
                )
                self.set_header("Content-type", "application/octet-stream")
                return self.write(attachment)

            if preview:
                if attachment_name.lower().endswith(
                    (".fit", ".fits", ".fit.fz", ".fits.fz")
                ):
                    try:
                        attachment = get_fits_preview(attachment_name, attachment)
                        attachment_name = os.path.splitext(attachment_name)[0] + ".png"
                    except Exception as e:
                        log(f"Cannot render {attachment_name} as image: {e!s}")
                        return self.error(
                            f"Cannot render {attachment_name} as image: {e!s}"
                        )

                extension = attachment_name.split(".")[-1].strip().lower()
                if extension not in EXTENSION_TO_CONTENT_TYPE:
                    return self.error(
                        f'Unsupported file type "{extension}" for preview, must be one of: "{EXTENSION_TO_CONTENT_TYPE.keys()}"'
                    )

                self.set_header(
                    "Content-Disposition",
                    f'inline; filename="{attachment_name}"',
                )
                self.set_header("Content-type", EXTENSION_TO_CONTENT_TYPE[extension])
                return self.write(attachment)

            comment_data = {
                "commentId": int(comment_id),
                "attachment": attachment.decode("utf-8")
                if isinstance(attachment, bytes)
                else attachment,
                "attachmentName": attachment_name,
            }

            query_size = sizeof(comment_data)
            if query_size >= SIZE_WARNING_THRESHOLD:
                log(
                    f"User {self.associated_user_object.id} comment attachment query ({table.__tablename__} with ID {comment_id}) returned {query_size} bytes"
                )

            return self.success(data=comment_data)


class CommentChannelHandler(BaseHandler):
    @staticmethod
    def _resolve(associated_resource_type, resource_id):
        """Comment table, its resource id column, and the coerced id."""
        mapping = COMMENT_TABLES.get(associated_resource_type.lower())
        if mapping is None:
            return None, None, None
        table, resource_id_col = mapping
        return (
            table,
            resource_id_col,
            _coerce_comment_resource_id(associated_resource_type, resource_id),
        )

    @auth_or_token
    async def get(self, associated_resource_type: str, resource_id: str):
        """
        ---
        summary: List the conversations opened on a resource
        description: >
            Retrieve the names of the resource's named conversations. A
            conversation exists as soon as a comment carries its name.
        tags:
          - comments
        parameters:
          - in: path
            name: associated_resource_type
            required: true
            schema:
              type: string
              enum: [sources, spectra, gcn_event, earthquake, shift]
          - in: path
            name: resource_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        table, resource_id_col, coerced = self._resolve(
            associated_resource_type, resource_id
        )
        if table is None:
            return self.error(
                f'Unsupported associated resource type "{associated_resource_type}".'
            )
        if coerced is None:
            return self.error(f"Invalid resource id: {resource_id}")

        async with self.AsyncSession() as session:
            channels = await session.scalars(
                table.select(session.user_or_token, columns=[table.channel])
                .where(
                    getattr(table, resource_id_col) == coerced,
                    table.channel.isnot(None),
                )
                .distinct()
            )
            return self.success(data=sorted(channels.all()))

    @permissions(["Comment"])
    async def delete(self, associated_resource_type: str, resource_id: str):
        """
        ---
        summary: Delete a conversation on a resource
        description: >
            Delete a named conversation and every comment it holds. Restricted
            to the user who opened it (the author of its first comment) and to
            system admins.
        tags:
          - comments
        parameters:
          - in: path
            name: associated_resource_type
            required: true
            schema:
              type: string
              enum: [sources, spectra, gcn_event, earthquake, shift]
          - in: path
            name: resource_id
            required: true
            schema:
              type: string
          - in: query
            name: channel
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        channel = self.get_query_argument("channel", None)
        if not channel:
            return self.error("`channel` must be provided")

        table, resource_id_col, coerced = self._resolve(
            associated_resource_type, resource_id
        )
        if table is None:
            return self.error(
                f'Unsupported associated resource type "{associated_resource_type}".'
            )
        if coerced is None:
            return self.error(f"Invalid resource id: {resource_id}")
        belongs_to = getattr(table, resource_id_col) == coerced

        async with self.AsyncSession() as session:
            opener_id = await session.scalar(
                sa.select(table.author_id)
                .where(belongs_to, table.channel == channel)
                .order_by(table.created_at)
                .limit(1)
            )
            if opener_id is None:
                return self.error("Invalid channel")

            if (
                not self.current_user.is_system_admin
                and opener_id != self.associated_user_object.id
            ):
                return self.error(
                    "Only the user who opened this conversation can delete it",
                    status=403,
                )

            comment_ids = (
                (
                    await session.scalars(
                        table.select(session.user_or_token, columns=[table.id]).where(
                            belongs_to, table.channel == channel
                        )
                    )
                )
                .unique()
                .all()
            )
            if not comment_ids:
                return self.error("Invalid channel")

            # Sync copies are owned remotely; keep them, delete the rest.
            delete_stmt = sa.delete(table).where(table.id.in_(comment_ids))
            if table is Comment:
                delete_stmt = delete_stmt.where(Comment.sync_marker.is_(None))

            deleted_ids = (await session.scalars(delete_stmt.returning(table.id))).all()
            if table is Comment:
                await enqueue_deleted_comments(session, coerced, deleted_ids)
            await session.commit()

            await self._push_refresh(session, associated_resource_type, coerced)
            return self.success()

    async def _push_refresh(self, session, associated_resource_type, resource_id):
        """Tell the front end the resource's comments changed."""
        if associated_resource_type.lower() == "sources":
            target_obj = await session.scalar(
                sa.select(Obj).where(Obj.id == resource_id)
            )
            if target_obj is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": target_obj.internal_key},
                )
        elif associated_resource_type.lower() == "gcn_event":
            event = await session.scalar(
                sa.select(GcnEvent).where(GcnEvent.id == resource_id)
            )
            if event is not None:
                self.push_all(
                    action="skyportal/REFRESH_GCN_EVENT",
                    payload={"gcnEvent_dateobs": event.dateobs},
                )
