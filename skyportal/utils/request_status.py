import re

import sqlalchemy as sa


def status_category(status, categories):
    lowered = (status or "").lower()
    return next(
        (
            category
            for category, words in categories.items()
            if any(word in lowered for word in words)
        ),
        "other",
    )


def status_category_clause(column, category, categories):
    """SQL clause for the statuses status_category puts in category."""

    def contains_any(words):
        return sa.or_(*[column.icontains(word) for word in words])

    earlier = []
    for name, words in categories.items():
        if name == category:
            return sa.and_(contains_any(words), *earlier)
        earlier.append(~contains_any(words))
    return sa.and_(*earlier)


def status_clause(column, status, categories):
    """SQL clause for a status category, or else for any status containing it."""
    if status in categories or status == "other":
        return status_category_clause(column, status, categories)
    return column.icontains(status)


def status_reason_clause(column, reason):
    """SQL clause for statuses grouped under reason: the text before ": ",
    ignoring a leading "failed: "."""
    detail = sa.func.regexp_replace(column, r"^\s*failed:\s+", "", type_=sa.String)
    return detail.regexp_match(rf"^\s*{re.escape(reason.strip())}(\s*$|:\s)")


def seconds_between(start, end):
    return sa.cast(sa.extract("epoch", end - start), sa.Float)
