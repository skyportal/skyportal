import gzip
import hashlib
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa

from skyportal.models import DBSession, Galaxy, GalaxyCatalog, SpatialCatalog
from skyportal.models.catalog_upload import catalog_upload_chunks, catalog_uploads
from skyportal.tests import api, assert_api, cfg, retry_until, session
from skyportal.utils.catalog_upload import (
    CHUNK_SIZE,
    lock_engine,
    process_upload,
    publish_upload,
)
from skyportal.utils.galaxy_catalog_import import import_galaxies
from skyportal.utils.naive_datetime import utcnow_naive

UPLOADS = "catalogs/uploads"
SIMBAD = Path(__file__).resolve().parents[2] / "data" / "simbad"


def manifest_file(data, encoding="identity"):
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "encoding": encoding,
    }


def call(method, endpoint, token, **kwargs):
    status, payload = api(method, endpoint, token=token, **kwargs)
    assert_api(status, payload)
    return payload["data"]


def put(upload_id, filename, index, data, token):
    return session.put(
        f"http://localhost:{cfg['ports.app']}/api/{UPLOADS}/{upload_id}/{filename}/{index}",
        data=data,
        headers={
            "Authorization": f"token {token}",
            "Content-Type": "application/octet-stream",
        },
        timeout=30,
    )


def wait_for(upload_id, token, state):
    final = None

    def check():
        nonlocal final
        final = call("GET", f"{UPLOADS}/{upload_id}", token)
        assert final["status"] == state, final

    retry_until(check, timeout=30)
    return final


def test_resumable_galaxy_catalog_upload(
    super_admin_token, view_only_token, public_group
):
    token = super_admin_token
    name = f"Bulk Galaxy {uuid4()}"
    # Blank lines keep the fixture tiny in rows while exercising multiple HTTP chunks.
    data = b"name,ra,dec,redshift\nExample Galaxy,89,36,-0.003\n" + b"\n" * CHUNK_SIZE
    manifest = {
        "kind": "galaxy",
        "catalog_name": name,
        "group_ids": [public_group.id],
        "files": {"galaxies": manifest_file(data)},
    }
    try:
        status, _ = api("POST", UPLOADS, token=view_only_token, data=manifest)
        assert status == 403
        created = call("POST", UPLOADS, token, data=manifest)
        upload_id = created["id"]
        assert created["chunk_size"] == CHUNK_SIZE
        assert created["status"] == "uploading"
        assert created["received"] == {"galaxies": []}

        # Stage the last chunk first, then recover the upload from its manifest.
        tail = data[CHUNK_SIZE:]
        assert put(upload_id, "galaxies", 1, tail, token).status_code == 200
        assert put(upload_id, "galaxies", 1, tail, token).status_code == 200
        assert put(upload_id, "galaxies", 1, b"x" + tail[1:], token).status_code == 409
        resumed = call("POST", UPLOADS, token, data=manifest)
        assert resumed["id"] == upload_id
        assert resumed["received"] == {"galaxies": [1]}
        status, _ = api("POST", f"{UPLOADS}/{upload_id}/finalize", token=token)
        assert status == 409

        assert (
            put(upload_id, "galaxies", 0, data[:CHUNK_SIZE], token).status_code == 200
        )
        call("POST", f"{UPLOADS}/{upload_id}/finalize", token)
        completed = wait_for(upload_id, token, "complete")
        assert completed["result"] == {
            "rows_imported": 1,
            "negative_redshifts": 1,
            "rows_skipped": 0,
        }
        assert call("POST", f"{UPLOADS}/{upload_id}/finalize", token) == completed
        matches = call(
            "GET",
            "catalogs/resolve",
            view_only_token,
            params={"name": "Example Galaxy"},
        )["matches"]
        assert any(
            match["catalog_name"] == name and match["redshift"] == -0.003
            for match in matches
        )
    finally:
        with DBSession.session_factory.begin() as db:
            db.execute(sa.delete(GalaxyCatalog).where(GalaxyCatalog.name == name))


def test_publish_simbad_only_after_both_files_validate(
    super_admin_token, view_only_token, public_group
):
    token = super_admin_token
    sources = {
        name: gzip.compress((SIMBAD / f"{name}.csv").read_bytes())
        for name in ("basic", "ident")
    }
    manifest = {
        "kind": "simbad",
        "release": f"upload-fixture-{uuid4()}",
        "group_ids": [public_group.id],
        "files": {name: manifest_file(data, "gzip") for name, data in sources.items()},
    }
    try:
        broken = {
            **manifest,
            "files": {
                **manifest["files"],
                "ident": {**manifest["files"]["ident"], "sha256": "0" * 64},
            },
        }
        for body, state in ((broken, "failed"), (manifest, "complete")):
            upload_id = call("POST", UPLOADS, token, data=body)["id"]
            for name, data in sources.items():
                assert put(upload_id, name, 0, data, token).status_code == 200
            call("POST", f"{UPLOADS}/{upload_id}/finalize", token)
            result = wait_for(upload_id, token, state)
            matches = call(
                "GET", "catalogs/resolve", view_only_token, params={"name": "M31"}
            )["matches"]
            releases = {row["release"] for row in matches}
            if state == "failed":
                assert "does not match its manifest" in result["error"]
                assert manifest["release"] not in releases
                status, _ = api("DELETE", f"{UPLOADS}/{upload_id}", token=token)
                assert status == 200
            else:
                assert result["result"]["rows_imported"] == 3
                assert manifest["release"] in releases
    finally:
        with DBSession.session_factory.begin() as db:
            db.execute(
                sa.delete(SpatialCatalog).where(SpatialCatalog.catalog_name == "SIMBAD")
            )


def test_galaxy_upload_retry_replaces_interrupted_rows(
    super_admin_user, public_group, tmp_path
):
    name = f"Retried Galaxy {uuid4()}"
    data = b"name,ra,dec\nRetried A,10,10\nRetried B,11,11\n"
    prepared = tmp_path / "galaxies.csv"
    prepared.write_bytes(data)
    upload_id = str(uuid4())
    started_at = utcnow_naive()

    def interrupt():
        raise KeyboardInterrupt

    try:
        # The interrupted attempt committed its rows under the upload's start time.
        with pytest.raises(KeyboardInterrupt), DBSession.session_factory() as db:
            import_galaxies(
                db,
                prepared,
                name,
                group_ids=[public_group.id],
                created_at=started_at,
                before_finish=interrupt,
            )
        with DBSession.session_factory.begin() as db:
            db.execute(
                catalog_uploads.insert().values(
                    id=upload_id,
                    owner_id=super_admin_user.id,
                    fingerprint=hashlib.sha256(upload_id.encode()).hexdigest(),
                    manifest={
                        "kind": "galaxy",
                        "catalog_name": name,
                        "group_ids": [public_group.id],
                        "files": {"galaxies": manifest_file(data)},
                    },
                    status="loading",
                    result={"started_at": started_at.isoformat()},
                )
            )
            db.execute(
                catalog_upload_chunks.insert().values(
                    upload_id=upload_id,
                    file_name="galaxies",
                    chunk_index=0,
                    sha256=hashlib.sha256(data).hexdigest(),
                    data=data,
                )
            )

        publish_upload(upload_id)

        with DBSession.session_factory() as db:
            status, result = db.execute(
                sa.select(catalog_uploads.c.status, catalog_uploads.c.result).where(
                    catalog_uploads.c.id == upload_id
                )
            ).one()
            assert status == "complete"
            assert result["rows_imported"] == 2
            assert sorted(
                db.scalars(
                    sa.select(Galaxy.name)
                    .join(GalaxyCatalog)
                    .where(GalaxyCatalog.name == name)
                )
            ) == ["Retried A", "Retried B"]
    finally:
        with DBSession.session_factory.begin() as db:
            db.execute(
                catalog_uploads.delete().where(catalog_uploads.c.id == upload_id)
            )
            db.execute(sa.delete(GalaxyCatalog).where(GalaxyCatalog.name == name))


def test_publication_skips_an_upload_another_worker_holds(super_admin_user):
    upload_id = str(uuid4())
    data = b"name,ra,dec\nLocked Galaxy,10,10\n"
    with DBSession.session_factory.begin() as db:
        db.execute(
            catalog_uploads.insert().values(
                id=upload_id,
                owner_id=super_admin_user.id,
                fingerprint=hashlib.sha256(upload_id.encode()).hexdigest(),
                manifest={
                    "kind": "galaxy",
                    "catalog_name": f"Locked Galaxy {upload_id}",
                    "files": {"galaxies": manifest_file(data)},
                },
                status="loading",
            )
        )
    key = sa.func.hashtextextended(upload_id, 0)
    try:
        with (
            lock_engine()
            .connect()
            .execution_options(isolation_level="AUTOCOMMIT") as other_worker
        ):
            assert other_worker.scalar(sa.select(sa.func.pg_try_advisory_lock(key)))
            process_upload(upload_id)
            other_worker.execute(sa.select(sa.func.pg_advisory_unlock(key)))
        with DBSession.session_factory() as db:
            status, result = db.execute(
                sa.select(catalog_uploads.c.status, catalog_uploads.c.result).where(
                    catalog_uploads.c.id == upload_id
                )
            ).one()
        assert (status, result) == ("loading", None)
    finally:
        with DBSession.session_factory.begin() as db:
            db.execute(
                catalog_uploads.delete().where(catalog_uploads.c.id == upload_id)
            )
