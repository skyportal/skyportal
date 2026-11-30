"""Import verified upload streams without copying them to local cloud storage."""

import gzip
import hashlib
import io
import logging
import zlib
from contextlib import ExitStack

import sqlalchemy as sa

from baselayer.app.models import db_engine

from ..models import new_session
from ..models.catalog_upload import catalog_upload_chunks as chunks
from ..models.catalog_upload import catalog_uploads as uploads
from .catalog_import import import_simbad
from .galaxy_catalog_import import import_galaxies

log = logging.getLogger(__name__)
CHUNK_SIZE = 4 * 1024**2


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


def load_upload(session, upload_id, manifest):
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
            )
            return {
                "rows_imported": count,
                "rows_skipped": skipped,
                "negative_redshifts": blueshifted,
            }
        release = import_simbad(
            session,
            sources["basic"],
            sources["ident"],
            manifest["release"],
            group_ids=groups,
            allow_existing=False,
            before_activation=verify,
        )
        return {"rows_imported": release.entries_count}


def process_upload(upload_id):
    """Publish staged data once, including after an interrupted worker is retried."""
    key = sa.func.hashtextextended(upload_id, 0)
    with db_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        if not lock.scalar(sa.select(sa.func.pg_try_advisory_lock(key))):
            return
        try:
            publish_upload(upload_id)
        finally:
            lock.execute(sa.select(sa.func.pg_advisory_unlock(key)))


def publish_upload(upload_id):
    with new_session() as session:
        record = session.execute(
            sa.select(uploads.c.manifest).where(
                uploads.c.id == upload_id, uploads.c.status == "loading"
            )
        ).scalar_one_or_none()
        if record is None:
            return
        try:
            result = load_upload(session, upload_id, record)
            published = session.execute(
                uploads.update()
                .where(uploads.c.id == upload_id, uploads.c.status == "loading")
                .values(status="complete", result=result)
            )
            if published.rowcount != 1:
                raise ValueError("Upload was removed during publication")
            session.execute(chunks.delete().where(chunks.c.upload_id == upload_id))
            session.commit()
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
                .where(uploads.c.id == upload_id)
                .values(status="failed", error=error)
            )
            session.commit()
