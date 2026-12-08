"""Create a new database's schema, or migrate an existing one, before the app starts.

A new database is built from the models and stamped at head, so the next image
knows which migrations it already has. One built from the models but never
stamped is first given the revision its schema matches, then upgraded.
"""

import subprocess
import sys

import sqlalchemy as sa

from baselayer.app.env import load_env
from baselayer.app.models import init_db
from baselayer.log import make_log

log = make_log("docker_db_init")

env, cfg = load_env()
config_files = env.config or []
config = [f"--config={path}" for path in config_files]
alembic = [sys.executable, "-m", "alembic", "-x", f"config={':'.join(config_files)}"]

engine = init_db(**{**cfg["database"], "pooler": None})
tables = set(sa.inspect(engine).get_table_names())
engine.dispose()

if "users" not in tables:
    log("New database: creating the schema from the models")
    subprocess.run([sys.executable, "skyportal/initial_setup.py", *config], check=True)
    subprocess.run([*alembic, "stamp", "head"], check=True)
else:
    if "alembic_version" not in tables:
        log("Schema never stamped: recording the revision it matches")
        subprocess.run(
            [
                sys.executable,
                "tools/db_revision_from_schema.py",
                "--stamp",
                "--yes",
                *config,
            ],
            check=True,
        )
    subprocess.run([*alembic, "upgrade", "head"], check=True)
