"""Spitzer, Herschel and ALMA bandpasses

Revision ID: c4a91e7d2b58
Revises: e3b7d15a9c42
Create Date: 2026-12-22 22:00:00.000000

"""

from alembic import op

revision = "c4a91e7d2b58"
down_revision = "e3b7d15a9c42"
branch_labels = None
depends_on = None

BANDPASSES = (
    "irac-3.6um",
    "irac-4.5um",
    "irac-5.8um",
    "irac-8.0um",
    "mips-24um",
    "mips-70um",
    "mips-160um",
    "pacs-70um",
    "pacs-100um",
    "pacs-160um",
    "spire-250um",
    "spire-350um",
    "spire-500um",
    "alma-band1",
    "alma-band3",
    "alma-band4",
    "alma-band5",
    "alma-band6",
    "alma-band7",
    "alma-band8",
    "alma-band9",
    "alma-band10",
)


def upgrade():
    with op.get_context().autocommit_block():
        for bandpass in BANDPASSES:
            op.execute(f"ALTER TYPE bandpasses ADD VALUE IF NOT EXISTS '{bandpass}'")


def downgrade():
    pass
