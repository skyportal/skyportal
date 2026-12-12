"""Lightweight typography normalization for LLM-generated astronomical publications."""
from __future__ import annotations

import re

# Non-ASCII whitespace, hyphens, and dashes commonly emitted by open-weight LLMs
# (e.g. gpt-oss-120b) that break pdflatex utf8 compilation and ASCII GCN/ATel regex parsers.
_UNICODE_TYPOGRAPHY_TABLE = str.maketrans(
    {
        "\u00a0": " ",   # NO-BREAK SPACE
        "\u202f": " ",   # NARROW NO-BREAK SPACE
        "\u2009": " ",   # THIN SPACE
        "\u2007": " ",   # FIGURE SPACE
        "\u2008": " ",   # PUNCTUATION SPACE
        "\u2002": " ",   # EN SPACE
        "\u2003": " ",   # EM SPACE
        "\u200b": "",    # ZERO WIDTH SPACE
        "\ufeff": "",    # ZERO WIDTH NO-BREAK SPACE (BOM)
        "\u2010": "-",   # HYPHEN
        "\u2011": "-",   # NON-BREAKING HYPHEN
        "\u2012": "-",   # FIGURE DASH
        "\u2013": "-",   # EN DASH
        "\u2014": "--",  # EM DASH
        "\u2212": "-",   # MINUS SIGN
        "\u2018": "'",   # LEFT SINGLE QUOTATION MARK
        "\u2019": "'",   # RIGHT SINGLE QUOTATION MARK
        "\u201c": '"',   # LEFT DOUBLE QUOTATION MARK
        "\u201d": '"',   # RIGHT DOUBLE QUOTATION MARK
    }
)
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def normalize_ascii_typography(text: str, *, collapse_spaces: bool = False) -> str:
    """Normalize LLM Unicode spaces, hyphens, minus signs, and smart quotes to ASCII."""
    if not text:
        return ""
    out = str(text).translate(_UNICODE_TYPOGRAPHY_TABLE)
    if collapse_spaces:
        out = _MULTI_SPACE_RE.sub(" ", out)
    return out
