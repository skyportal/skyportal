"""Import verified upload streams without copying them to local cloud storage."""

import gzip
import hashlib
import io
import logging
import zlib
from contextlib import ExitStack
from datetime import timedelta
from uuid import uuid4

import sqlalchemy as sa

from ..models import new_session
from ..models.catalog_upload import catalog_upload_chunks as chunks
from ..models.catalog_upload import catalog_uploads as uploads
from .catalog_import import LeaseLost, import_points, import_simbad
from .galaxy_catalog_import import import_galaxies

log = logging.getLogger(__name__)
CHUNK_SIZE = 4 * 1024**2
LEASE = timedelta(minutes=30)


class UploadedBytes(io.RawIOBase):
    """Read one staged chunk at a time and verify the complete byte stream."""

    def __init__(self, session, upload_id, name, file):
        super().__init__()
        self.session = session
        self.upload_id = upload_id
        self.name = name
        self.file = file
        self.digest = hashlib.sha256()
        self.count = 0
        self.index = 0
        self.pending = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, target):
        if not self.pending:
            # One short transaction per chunk, so a long load holds no snapshot.
            with self.session.begin():
                data = self.session.scalar(
                    sa.select(chunks.c.data).where(
                        chunks.c.upload_id == self.upload_id,
                        chunks.c.file_name == self.name,
                        chunks.c.chunk_index == self.index,
                    )
                )
            if data is None:
                return 0
            self.index += 1
            self.digest.update(data)
            self.count += len(data)
            self.pending = memoryview(data)
        size = min(len(target), len(self.pending))
        target[:size] = self.pending[:size]
        self.pending = self.pending[size:]
        return size

    def verify(self):
        scratch = bytearray(io.DEFAULT_BUFFER_SIZE)
        while self.readinto(scratch):
            pass
        if (
            self.count != self.file["size"]
            or self.digest.hexdigest() != self.file["sha256"]
        ):
            raise ValueError(f"Uploaded {self.name} file does not match its manifest")


def load_upload(session, upload_id, manifest, progress, save_progress):
    """Load in committed batches and leave a Galaxy publication to the caller."""
    with new_session() as reader, ExitStack() as stack:
        sources = {}
        raw_files = []
        for name, file in manifest["files"].items():
            raw = UploadedBytes(reader, upload_id, name, file)
            raw_files.append(raw)
            stream = stack.enter_context(io.BufferedReader(raw))
            if file["encoding"] == "gzip":
                stream = stack.enter_context(gzip.GzipFile(fileobj=stream))
            sources[name] = stack.enter_context(
                io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
            )

        def verify():
            for raw in raw_files:
                raw.verify()

        groups = manifest.get("group_ids")
        if manifest["kind"] == "galaxy":
            count, blueshifted, skipped = import_galaxies(
                session,
                sources["galaxies"],
                manifest["catalog_name"],
                group_ids=groups,
                before_publish=verify,
                progress=progress,
                save_progress=save_progress,
            )
            return {
                "rows_imported": count,
                "rows_skipped": skipped,
                "negative_redshifts": blueshifted,
            }
        options = {
            "group_ids": groups,
            "allow_existing": False,
            "before_activation": verify,
            "progress": progress,
            "save_progress": save_progress,
        }
        if manifest["kind"] == "points":
            release = import_points(
                session,
                sources["points"],
                manifest["catalog_name"],
                manifest["release"],
                url=manifest.get("url"),
                **options,
            )
        else:
            release = import_simbad(
                session,
                sources["basic"],
                sources["ident"],
                manifest["release"],
                **options,
            )
        return {"rows_imported": release.entries_count}


def claim_upload(upload_id):
    token = str(uuid4())
    with new_session() as session:
        claimed = session.execute(
            uploads.update()
            .where(
                uploads.c.id == upload_id,
                uploads.c.status == "loading",
                sa.or_(
                    uploads.c.lease_until.is_(None),
                    uploads.c.lease_until < sa.func.now(),
                ),
            )
            .values(lease_token=token, lease_until=sa.func.now() + LEASE)
        ).rowcount
        session.commit()
    return token if claimed else None


def process_upload(upload_id):
    """Publish staged data once, resuming after an interrupted worker."""
    token = claim_upload(upload_id)
    if token is not None:
        publish_upload(upload_id, token)


def publish_upload(upload_id, token):
    released = {"lease_token": None, "lease_until": None, "progress": None}
    with new_session() as session:
        owned = sa.and_(uploads.c.id == upload_id, uploads.c.lease_token == token)

        def save_progress(progress):
            renewed = session.execute(
                uploads.update()
                .where(owned)
                .values(progress=progress, lease_until=sa.func.now() + LEASE)
            )
            if renewed.rowcount != 1:
                raise LeaseLost(upload_id)

        record = session.execute(
            sa.select(uploads.c.manifest, uploads.c.progress).where(
                owned, uploads.c.status == "loading"
            )
        ).one_or_none()
        if record is None:
            return
        try:
            result = load_upload(
                session, upload_id, record.manifest, record.progress, save_progress
            )
            published = session.execute(
                uploads.update()
                .where(owned)
                .values(status="complete", result=result, **released)
            )
            if published.rowcount != 1:
                raise LeaseLost(upload_id)
            session.execute(chunks.delete().where(chunks.c.upload_id == upload_id))
            session.commit()
        except LeaseLost:
            session.rollback()
            log.warning("Catalog upload %s continues in another worker", upload_id)
        except Exception as exc:
            session.rollback()
            log.exception("Catalog upload %s failed", upload_id)
            error = (
                str(exc)[:400]
                if isinstance(exc, (ValueError, OSError, EOFError, zlib.error))
                else "Catalog publication failed. Check the SkyPortal server logs."
            )
            session.execute(
                uploads.update()
                .where(owned)
                .values(status="failed", error=error, **released)
            )
            session.commit()
