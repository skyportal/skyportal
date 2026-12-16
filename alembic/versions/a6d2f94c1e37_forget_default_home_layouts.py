"""Forget saved home page layouts that are a copy of the default one

Revision ID: a6d2f94c1e37
Revises: b3e8f1c2d4a6

"""

import json

import sqlalchemy as sa

from alembic import op

revision = "a6d2f94c1e37"
down_revision = "b3e8f1c2d4a6"
branch_labels = None
depends_on = None

BREAKPOINTS = ["xlg", "lg", "md", "sm", "xs"]

# fmt: off
DEFAULTS = {
    "GettingStarted": [(0, 0, 4, 3), (0, 0, 2, 3), (0, 0, 3, 3), (0, 0, 6, 3), (0, 0, 4, 3)],
    "WeatherWidget": [(10, 6, 6, 3), (7, 6, 5, 3), (5, 9, 5, 3), (0, 14, 6, 2), (0, 24, 4, 2)],
    "SourceCounts": [(14, 0, 2, 1), (10, 0, 2, 1), (7, 0, 3, 1), (0, 3, 3, 2), (0, 3, 4, 1)],
    "RecentSources": [(4, 0, 5, 3), (2, 0, 4, 3), (3, 0, 4, 3), (3, 5, 3, 3), (0, 9, 4, 3)],
    "NewsFeed": [(0, 3, 5, 3), (0, 3, 4, 3), (5, 3, 5, 3), (0, 8, 3, 3), (0, 12, 4, 3)],
    "NeedsAttention": [(0, 6, 10, 3), (0, 6, 7, 3), (0, 9, 5, 3), (3, 11, 3, 3), (0, 21, 4, 3)],
    "TopSources": [(9, 0, 5, 3), (6, 0, 4, 3), (0, 3, 5, 3), (0, 5, 3, 3), (0, 6, 4, 3)],
    "TopSavers": [(11, 3, 5, 3), (8, 3, 4, 3), (5, 6, 5, 3), (3, 8, 3, 3), (0, 15, 4, 3)],
    "RecentGcnEvents": [(5, 3, 6, 3), (4, 3, 4, 3), (0, 6, 5, 3), (0, 11, 3, 3), (0, 18, 4, 3)],
    "PaperCorner": [(0, 12, 8, 3), (0, 12, 6, 3), (0, 15, 5, 3), (0, 19, 6, 3), (0, 29, 4, 3)],
    "TopicFeed": [(0, 9, 8, 3), (0, 9, 6, 3), (0, 12, 5, 3), (0, 16, 6, 3), (0, 26, 4, 3)],
    "GroupList": [(14, 1, 2, 2), (10, 1, 2, 2), (7, 1, 3, 2), (3, 3, 3, 2), (0, 4, 4, 2)],
}

WITHOUT_GETTING_STARTED = {
    "SourceCounts": [(12, 0, 4, 1), (8, 0, 4, 1), (5, 0, 5, 1)],
    "RecentSources": [(0, 0, 6, 3), (0, 0, 4, 3), (0, 0, 5, 3)],
    "TopSources": [(6, 0, 6, 3), (4, 0, 4, 3), (0, 3, 5, 3)],
    "GroupList": [(12, 1, 4, 2), (8, 1, 4, 2), (5, 1, 5, 2)],
}
# fmt: on


def compact(positions):
    placed = {}
    for name, (x, y, w, h) in sorted(
        positions.items(), key=lambda item: (item[1][1], item[1][0])
    ):
        top = max(
            (
                other_y + other_h
                for other_x, other_y, other_w, other_h in placed.values()
                if other_x < x + w and x < other_x + other_w
            ),
            default=0,
        )
        placed[name] = (x, top, w, h)
    return placed


def is_default(index, items):
    saved = {
        item.get("i"): tuple(item.get(key) for key in "xywh") for item in items or []
    }
    if any(
        name not in DEFAULTS or None in position for name, position in saved.items()
    ):
        return False
    expected = {name: DEFAULTS[name][index] for name in saved}
    if "GettingStarted" not in saved and index < 3:
        expected |= {
            name: positions[index]
            for name, positions in WITHOUT_GETTING_STARTED.items()
            if name in saved
        }
    return compact(saved) == compact(expected)


def upgrade():
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, preferences -> 'layouts' FROM users"
            " WHERE jsonb_typeof(preferences -> 'layouts') = 'object'"
        )
    ).all()
    for user_id, layouts in rows:
        customized = {
            breakpoint: layouts[breakpoint]
            for index, breakpoint in enumerate(BREAKPOINTS)
            if not is_default(index, layouts.get(breakpoint))
        }
        conn.execute(
            sa.text(
                "UPDATE users SET preferences = jsonb_set(preferences, '{layouts}', CAST(:layouts AS jsonb))"
                " WHERE id = :user_id"
            ),
            {"user_id": user_id, "layouts": json.dumps(customized or None)},
        )


def downgrade():
    pass
