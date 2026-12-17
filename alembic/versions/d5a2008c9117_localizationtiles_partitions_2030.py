"""localizationtiles_partitions_2030

Revision ID: d5a2008c9117
Revises: a1b9c3d4e5f6
Create Date: 2026-12-17 17:30:00.000000

"""

import datetime

from dateutil.relativedelta import relativedelta

from alembic import op

# revision identifiers, used by Alembic.
revision = "d5a2008c9117"
down_revision = "a1b9c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    # Lets each CREATE below skip a full scan of the default partition.
    op.execute(
        "ALTER TABLE localizationtiles_def ADD CONSTRAINT localizationtiles_def_dateobs_check CHECK (dateobs < '2023-04-01') NOT VALID"
    )
    op.execute(
        "ALTER TABLE localizationtiles_def VALIDATE CONSTRAINT localizationtiles_def_dateobs_check"
    )
    for year in range(2028, 2031):
        for month in range(1, 13):
            date = datetime.date(year, month, 1)
            partition_name = f"localizationtiles_{date.strftime('%Y_%m')}"
            lower_bound = date.strftime("%Y-%m-%d")
            upper_bound = (date + relativedelta(months=1)).strftime("%Y-%m-%d")
            op.execute(
                f"CREATE TABLE {partition_name} PARTITION OF localizationtiles FOR VALUES FROM ('{lower_bound}') TO ('{upper_bound}')"
            )
            op.execute(
                f"ALTER TABLE {partition_name} RENAME CONSTRAINT localizationtiles_localization_id_fkey TO {partition_name}_localization_id_fkey"
            )
            op.execute(
                f"CREATE SEQUENCE {partition_name}_id_seq START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1"
            )
            op.execute(
                f"ALTER SEQUENCE {partition_name}_id_seq OWNED BY {partition_name}.id"
            )


def downgrade():
    op.execute(
        "ALTER TABLE localizationtiles_def DROP CONSTRAINT localizationtiles_def_dateobs_check"
    )
    for year in range(2028, 2031):
        for month in range(1, 13):
            date = datetime.date(year, month, 1)
            partition_name = f"localizationtiles_{date.strftime('%Y_%m')}"
            op.execute(
                f"INSERT INTO localizationtiles_def(localization_id, probdensity, healpix, created_at, modified, dateobs) SELECT localization_id, probdensity, healpix, created_at, modified, dateobs FROM {partition_name}"
            )
            op.execute(f"DROP TABLE {partition_name}")
