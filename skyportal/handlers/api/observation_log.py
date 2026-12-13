import datetime
import json
import math
import re
import uuid
from urllib.parse import urlsplit

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions

from ...models import Annotation, Group, Obj, Source
from ...models.annotation import OBSERVATION_LOG_ORIGIN
from ..base import BaseHandler

LEGACY_SEEING_VALUES = {
    "Excellent": 0.5,
    "Good": 1.0,
    "Fair": 1.5,
    "Poor": 2.0,
    "Very Poor": 2.5,
    "Unknown": None,
}
STATUS_VALUES = {"Observed", "Not Observed", "Cancelled", "Planned"}
LOG_STATUS_VALUES = {"Active", "Inactive"}

OBSERVATION_FIELDS = {
    "id",
    "observationDate",
    "observingRun",
    "instrument",
    "observer",
    "exposureMinutes",
    "seeing",
    "status",
    "notes",
    "googleDocUrl",
    "commentUrl",
    "details",
    "nightMetadata",
    "createdAt",
    "modifiedAt",
}

DETAIL_FIELDS = {
    "target",
    "usable",
    "data",
    "red",
    "red2025",
    "stf",
    "mod",
    "nFrames",
    "tIntMinutes",
    "nUsed",
    "strehl",
    "fwhm",
    "astError",
    "nRef",
    "sourceAstErrorX",
    "sourceAstErrorY",
    "timeLostComments",
    "timeLostNights",
    "timeAllocatedNights",
    "reducePyRun",
    "analysisPyRun",
    "otherNotes",
}

NIGHT_METADATA_FIELDS = {
    "utDate",
    "program",
    "weather",
    "observers",
    "saOa",
    "dataDirectory",
    "comment1",
    "nightLogUrl",
}


def _utcnow_iso():
    return datetime.datetime.now(datetime.UTC).isoformat()


def _empty_log():
    return {
        "version": 1,
        "targetDocumentUrl": "",
        "logStatus": "Inactive",
        "observations": [],
    }


def _clean_string(value):
    if value in (None, ""):
        return ""
    return str(value).strip()


def _clean_url(value):
    value = _clean_string(value)
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if url.scheme in {"http", "https"} and url.hostname:
            return value
    except ValueError:
        pass
    return ""


def _clean_log_status(value):
    value = _clean_string(value) or "Inactive"
    normalized = value.capitalize()
    if normalized not in LOG_STATUS_VALUES:
        raise ValueError(
            f"Observation log status must be one of: {', '.join(sorted(LOG_STATUS_VALUES))}."
        )
    return normalized


def _clean_seeing(value):
    value = _clean_string(value)
    if not value:
        return None
    if value in LEGACY_SEEING_VALUES:
        return LEGACY_SEEING_VALUES[value]

    seeing = float(value)
    if not 0 <= seeing <= 3:
        raise ValueError("Seeing must be between 0.0 and 3.0.")
    tenths = round(seeing * 10)
    if abs(seeing * 10 - tenths) > 1e-9:
        raise ValueError("Seeing must be entered in 0.1 increments.")
    return round(tenths / 10, 1)


def _clean_night_metadata(value):
    if not isinstance(value, dict):
        value = {}
    cleaned = {
        key: _clean_string(value.get(key)) for key in sorted(NIGHT_METADATA_FIELDS)
    }
    cleaned["nightLogUrl"] = _clean_url(value.get("nightLogUrl"))
    return cleaned


def _clean_details(value):
    if not isinstance(value, dict):
        value = {}
    cleaned = {key: _clean_string(value.get(key)) for key in sorted(DETAIL_FIELDS)}
    if not cleaned["usable"]:
        cleaned["usable"] = _clean_string(value.get("use"))
    return cleaned


def _clean_observation(value):
    if not isinstance(value, dict):
        raise ValueError("Observation payload must be an object.")

    cleaned = {key: value.get(key) for key in OBSERVATION_FIELDS}
    cleaned["id"] = _clean_string(cleaned.get("id")) or str(uuid.uuid4())
    cleaned["observationDate"] = _clean_string(cleaned.get("observationDate"))
    cleaned["observingRun"] = _clean_string(cleaned.get("observingRun"))
    cleaned["instrument"] = _clean_string(cleaned.get("instrument"))
    cleaned["observer"] = _clean_string(cleaned.get("observer"))
    cleaned["notes"] = _clean_string(cleaned.get("notes"))
    cleaned["googleDocUrl"] = _clean_url(cleaned.get("googleDocUrl"))
    cleaned["commentUrl"] = _clean_url(cleaned.get("commentUrl"))
    cleaned["details"] = _clean_details(cleaned.get("details"))
    cleaned["createdAt"] = _clean_string(cleaned.get("createdAt"))
    cleaned["modifiedAt"] = _clean_string(cleaned.get("modifiedAt"))

    exposure = cleaned.get("exposureMinutes")
    if exposure in (None, ""):
        cleaned["exposureMinutes"] = None
    else:
        cleaned["exposureMinutes"] = float(exposure)
        if (
            not math.isfinite(cleaned["exposureMinutes"])
            or cleaned["exposureMinutes"] < 0
        ):
            raise ValueError("Exposure time must be finite and nonnegative.")

    try:
        cleaned["seeing"] = _clean_seeing(cleaned.get("seeing"))
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid seeing value: {error}")

    cleaned["status"] = _clean_string(cleaned.get("status")) or "Observed"
    if cleaned["status"] not in STATUS_VALUES:
        raise ValueError(f"Status must be one of: {', '.join(sorted(STATUS_VALUES))}.")

    cleaned["nightMetadata"] = _clean_night_metadata(cleaned.get("nightMetadata"))
    return cleaned


def _normalize_log(data):
    if not isinstance(data, dict):
        return _empty_log()
    observations = data.get("observations", [])
    if not isinstance(observations, list):
        observations = []
    return {
        "version": 1,
        "targetDocumentUrl": _clean_url(data.get("targetDocumentUrl")),
        "logStatus": _clean_log_status(data.get("logStatus")),
        "observations": [_clean_observation(row) for row in observations],
    }


def _log_origin(group_id):
    return f"{OBSERVATION_LOG_ORIGIN}/{group_id}"


def _serialize_log(annotation):
    payload = _empty_log() if annotation is None else _normalize_log(annotation.data)
    payload["origin"] = (
        OBSERVATION_LOG_ORIGIN if annotation is None else annotation.origin
    )
    payload["annotationId"] = annotation.id if annotation is not None else None
    payload["modified"] = (
        annotation.modified.isoformat()
        if annotation is not None and annotation.modified is not None
        else None
    )
    return payload


class SourceObservationLogHandler(BaseHandler):
    async def _annotation(self, session, obj_id, group_id, mode="read"):
        return await session.scalar(
            Annotation.select(session.user_or_token, mode=mode).where(
                Annotation.obj_id == obj_id,
                Annotation.origin == _log_origin(group_id),
            )
        )

    async def _groups(self, session, obj_id):
        saved_groups = Source.select(
            session.user_or_token, columns=[Source.group_id]
        ).where(Source.obj_id == obj_id, Source.active.is_(True))
        return (
            await session.scalars(
                Group.select(session.user_or_token).where(Group.id.in_(saved_groups))
            )
        ).all()

    async def _choices(self, session, obj_id):
        logs = await session.scalars(
            Annotation.select(session.user_or_token)
            .where(
                Annotation.obj_id == obj_id,
                Annotation.origin.startswith(f"{OBSERVATION_LOG_ORIGIN}/"),
            )
            .options(selectinload(Annotation.groups))
            .order_by(Annotation.id)
        )
        choices = {group.id: (group, True) for log in logs for group in log.groups}
        for group in await self._groups(session, obj_id):
            choices.setdefault(group.id, (group, False))
        return list(choices.values())

    def _selected_group(self, choices):
        requested = self.get_query_argument("groupID", None)
        if requested is None:
            return choices[0][0].id if choices else None
        if not requested.isdigit() or int(requested) not in {
            group.id for group, _ in choices
        }:
            raise ValueError("Choose a group that saves this source.")
        return int(requested)

    @auth_or_token
    async def get(self, obj_id: str, observation_id: str | None = None):
        if observation_id is not None:
            return self.error("Method not allowed for observation rows.", status=405)
        if self.get_query_argument("capabilities", None) == "true":
            return self.success(data={"explicit_group_snapshot_import": True})
        async with self.AsyncSession() as session:
            if not await session.scalar(
                Obj.select(session.user_or_token, columns=[Obj.id]).where(
                    Obj.id == obj_id
                )
            ):
                return self.error("Source not found.", status=404)
            choices = await self._choices(session, obj_id)
            try:
                group_id = self._selected_group(choices)
            except ValueError as error:
                return self.error(str(error), status=403)
            annotation = (
                await self._annotation(session, obj_id, group_id)
                if group_id is not None
                else None
            )
            payload = _serialize_log(annotation)
            payload["groupId"] = group_id
            payload["groups"] = [
                {
                    "id": group.id,
                    "name": group.nickname or group.name,
                    "hasLog": has_log,
                }
                for group, has_log in choices
            ]
            can_annotate = {"Annotate", "System admin"}.intersection(
                self.current_user.permissions
            )
            payload["canEdit"] = bool(
                can_annotate
                and group_id is not None
                and (
                    annotation is None
                    or await self._annotation(session, obj_id, group_id, mode="update")
                )
            )
            return self.success(data=payload)

    async def _import_snapshot(self, obj_id, body):
        # An import must never inherit readers from unrelated source saves.
        data = body["import_snapshot"]
        group_ids = body.get("group_ids")
        if (
            set(body) != {"import_snapshot", "group_ids"}
            or not isinstance(group_ids, list)
            or not group_ids
            or any(type(group_id) is not int for group_id in group_ids)
            or not isinstance(data, dict)
            or not isinstance(data.get("observations"), list)
        ):
            return self.error(
                "A log snapshot and explicit group IDs are required.", status=400
            )

        identifiers = set()
        for row in data["observations"]:
            if not isinstance(row, dict):
                return self.error("Observation payload must be an object.", status=400)
            row_id = row.get("id")
            if (
                not isinstance(row_id, str)
                or not re.fullmatch(r"[0-9A-Za-z-]+", row_id)
                or row_id in identifiers
            ):
                return self.error(
                    "Snapshot observation IDs must be unique and valid.", status=400
                )
            identifiers.add(row_id)
        _normalize_log(data)

        async with self.AsyncSession() as session:
            source = await session.scalar(
                Obj.select(session.user_or_token)
                .where(Obj.id == obj_id)
                .with_for_update(of=Obj)
            )
            if source is None:
                return self.error("Source not found.", status=404)
            allowed = {
                group.id: group
                for group in await self._groups(session, obj_id)
                if group.private
                and not group.discoverable_data
                and not group.auto_accept_requests
            }
            if not set(group_ids) <= allowed.keys():
                return self.error(
                    "Snapshot groups must be private active source groups.", status=403
                )
            logs = []
            for group_id in sorted(set(group_ids)):
                annotation = await self._annotation(session, obj_id, group_id)
                if annotation is None:
                    annotation = Annotation(
                        obj_id=obj_id,
                        origin=_log_origin(group_id),
                        author_id=self.associated_user_object.id,
                        groups=[allowed[group_id]],
                        data=data,
                    )
                    session.add(annotation)
                elif annotation.data != data:
                    return self.error(
                        "An observation log with different data already exists.",
                        status=409,
                    )
                logs.append(annotation)
            try:
                await session.flush()
                annotation_ids = [annotation.id for annotation in logs]
                await session.commit()
            except IntegrityError:
                return self.error("An observation log already exists.", status=409)
            return self.success(
                data={
                    "annotationIds": annotation_ids,
                    "group_ids": sorted(set(group_ids)),
                }
            )

    async def _write(self, obj_id, method, observation_id=None):
        body = {}
        if method != "DELETE":
            try:
                body = json.loads(self.request.body) if self.request.body else {}
                if not isinstance(body, dict):
                    raise ValueError("Expected a JSON object.")
                is_snapshot = method == "POST" and "import_snapshot" in body
                if method in {"POST", "PUT"} and not is_snapshot:
                    row = _clean_observation(
                        {**body, "id": observation_id} if observation_id else body
                    )
                    if not re.fullmatch(r"[0-9A-Za-z-]+", row["id"]):
                        raise ValueError("Invalid observation ID.")
                if method == "PATCH" and "logStatus" in body:
                    body["logStatus"] = _clean_log_status(body["logStatus"])
            except (TypeError, ValueError) as error:
                return self.error(
                    f"Invalid observation log payload: {error}", status=400
                )

        if method == "POST" and "import_snapshot" in body:
            try:
                return await self._import_snapshot(obj_id, body)
            except (TypeError, ValueError) as error:
                return self.error(
                    f"Invalid observation log snapshot: {error}", status=400
                )

        async with self.AsyncSession() as session:
            # Lock the source so parallel requests cannot overwrite each other's rows.
            source = await session.scalar(
                Obj.select(session.user_or_token)
                .where(Obj.id == obj_id)
                .with_for_update(of=Obj)
            )
            if source is None:
                return self.error("Source not found.", status=404)

            choices = await self._choices(session, obj_id)
            try:
                group_id = self._selected_group(choices)
            except ValueError as error:
                return self.error(str(error), status=403)
            if group_id is None:
                return self.error(
                    "Save the source to a group before creating a log.", status=403
                )
            annotation = await self._annotation(session, obj_id, group_id)
            if annotation is not None:
                if not await self._annotation(session, obj_id, group_id, mode="update"):
                    return self.error(
                        "You cannot edit this observation log.", status=403
                    )
            elif method in {"POST", "PATCH"}:
                annotation = Annotation(
                    obj_id=obj_id,
                    origin=_log_origin(group_id),
                    author_id=self.associated_user_object.id,
                    groups=[group for group, _ in choices if group.id == group_id],
                )
                session.add(annotation)
            else:
                return self.error("Observation not found.", status=404)

            payload = _serialize_log(annotation)
            rows = payload["observations"]
            if method == "POST":
                if any(existing["id"] == row["id"] for existing in rows):
                    return self.error("Observation ID already exists.", status=409)
                row["createdAt"] = row["modifiedAt"] = _utcnow_iso()
                rows.append(row)
            elif method == "PATCH":
                if "targetDocumentUrl" in body:
                    payload["targetDocumentUrl"] = _clean_url(body["targetDocumentUrl"])
                if "logStatus" in body:
                    payload["logStatus"] = body["logStatus"]
            else:
                index = next(
                    (
                        i
                        for i, existing in enumerate(rows)
                        if existing["id"] == observation_id
                    ),
                    None,
                )
                if index is None:
                    return self.error("Observation not found.", status=404)
                if method == "DELETE":
                    rows.pop(index)
                else:
                    row["createdAt"] = rows[index]["createdAt"] or _utcnow_iso()
                    row["modifiedAt"] = _utcnow_iso()
                    rows[index] = row

            annotation.data = _normalize_log(payload)
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Could not save the observation log.", status=409)
            await session.refresh(annotation)
            payload = _serialize_log(annotation)
            payload["groupId"] = group_id
            payload["canEdit"] = True
            return self.success(data=payload)

    @permissions(["Annotate"])
    async def post(self, obj_id: str, observation_id: str | None = None):
        if observation_id is not None:
            return self.error("Method not allowed for observation rows.", status=405)
        return await self._write(obj_id, "POST")

    @permissions(["Annotate"])
    async def patch(self, obj_id: str, observation_id: str | None = None):
        if observation_id is not None:
            return self.error("Method not allowed for observation rows.", status=405)
        return await self._write(obj_id, "PATCH")

    @permissions(["Annotate"])
    async def put(self, obj_id: str, observation_id: str | None = None):
        if observation_id is None:
            return self.error("Observation ID is required.", status=405)
        return await self._write(obj_id, "PUT", observation_id)

    @permissions(["Annotate"])
    async def delete(self, obj_id: str, observation_id: str | None = None):
        if observation_id is None:
            return self.error("Observation ID is required.", status=405)
        return await self._write(obj_id, "DELETE", observation_id)
