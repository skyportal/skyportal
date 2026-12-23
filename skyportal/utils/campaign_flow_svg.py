"""Pure-SVG live workflow graph renderer for coordinated observing campaigns."""

from html import escape

PHASE_LABELS = {
    "prompt": "Prompt (0–1h)",
    "search": "Search (1–24h)",
    "characterization": "Characterization (1–14d)",
}

NODE_W = 236
NODE_H = 74
COL_PAD_X = 16
COL_TOP = 38
COL_PAD_BOTTOM = 16
COL_GAP = 44
ROW_GAP = 22
GUTTER_W = 28
LEGEND_H = 30
MARGIN_X = 14
MARGIN_TOP = 10
MARGIN_BOTTOM = 14


def _fmt_min(minutes):
    if minutes is None:
        return "?"
    if minutes == 0:
        return "T0"
    if minutes < 60:
        return f"T0+{minutes}m"
    hours = minutes / 60.0
    if hours < 48:
        return f"T0+{hours:g}h"
    days = hours / 24.0
    return f"T0+{days:g}d"


def _truncate(text, limit):
    text = str(text or "")
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def _state_palette(state, quality_state):
    """Return (fill, stroke, badge_bg, badge_fg) for a step's live execution state."""
    if state == "observed":
        if quality_state == "fail":
            return ("#fef2f2", "#dc2626", "#fee2e2", "#991b1b")
        if quality_state == "warn":
            return ("#fffbeb", "#d97706", "#fef3c7", "#92400e")
        return ("#f0fdf4", "#16a34a", "#dcfce7", "#166534")
    if state == "awaiting_approval":
        return ("#f5f3ff", "#7c3aed", "#ede9fe", "#5b21b6")
    if state in {"queued", "sending", "planned", "planning"}:
        return ("#eff6ff", "#2563eb", "#dbeafe", "#1e40af")
    if state in {"failed", "expired", "review_send", "review_cancel"}:
        return ("#fef2f2", "#dc2626", "#fee2e2", "#991b1b")
    if state in {"skipped", "canceled", "canceling"}:
        return ("#f9fafb", "#9ca3af", "#e5e7eb", "#4b5563")
    return ("#f8fafc", "#64748b", "#e2e8f0", "#334155")


def render_campaign_flow_svg(steps, *, svg_id="campaign_flow"):
    """Render an inline, XSS-safe SVG diagram of a campaign's phases, steps, and rules.

    Accepts sanitized step dicts (as returned by ``build_public_campaign_payload``)
    and never renders counterpart names, broker filter names, or facility messages.
    """
    if not steps:
        return ""

    phase_order = []
    by_phase = {}
    for step in steps:
        phase = step.get("phase") or "other"
        if phase not in by_phase:
            phase_order.append(phase)
            by_phase[phase] = []
        by_phase[phase].append(step)

    col_w = NODE_W + 2 * COL_PAD_X + GUTTER_W
    max_rows = max(len(items) for items in by_phase.values())
    col_h = (
        COL_TOP + max_rows * NODE_H + max(0, max_rows - 1) * ROW_GAP + COL_PAD_BOTTOM
    )
    total_w = (
        2 * MARGIN_X + len(phase_order) * col_w + max(0, len(phase_order) - 1) * COL_GAP
    )
    total_h = MARGIN_TOP + LEGEND_H + col_h + MARGIN_BOTTOM

    prefix = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in str(svg_id))
    parts = [
        f'<svg id="{escape(prefix, quote=True)}" class="campaign-flow-svg" '
        f'viewBox="0 0 {total_w} {total_h}" width="{total_w}" height="{total_h}" '
        f'role="img" aria-label="Campaign execution workflow diagram" '
        f'xmlns="http://www.w3.org/2000/svg" '
        f'style="max-width:100%;height:auto;display:block;font-family:system-ui,-apple-system,sans-serif;">',
        "<defs>",
        f'<marker id="{prefix}_arr_after" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8"/></marker>',
        f'<marker id="{prefix}_arr_fallback" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706"/></marker>',
        f'<marker id="{prefix}_arr_cancel" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 1 1 L 9 9 M 9 1 L 1 9" stroke="#dc2626" stroke-width="2" fill="none"/></marker>',
        "</defs>",
    ]

    # Compact legend bar.
    ly = MARGIN_TOP + 14
    parts.extend(
        [
            f'<line x1="{MARGIN_X}" y1="{ly}" x2="{MARGIN_X + 24}" y2="{ly}" stroke="#1d4ed8" stroke-width="2" marker-end="url(#{prefix}_arr_after)"/>',
            f'<text x="{MARGIN_X + 30}" y="{ly + 4}" font-size="11" fill="#334155">start after</text>',
            f'<line x1="{MARGIN_X + 100}" y1="{ly}" x2="{MARGIN_X + 124}" y2="{ly}" stroke="#d97706" stroke-width="2" stroke-dasharray="5,3" marker-end="url(#{prefix}_arr_fallback)"/>',
            f'<text x="{MARGIN_X + 130}" y="{ly + 4}" font-size="11" fill="#334155">fallback for</text>',
            f'<line x1="{MARGIN_X + 206}" y1="{ly}" x2="{MARGIN_X + 230}" y2="{ly}" stroke="#dc2626" stroke-width="2" stroke-dasharray="2,3" marker-end="url(#{prefix}_arr_cancel)"/>',
            f'<text x="{MARGIN_X + 236}" y="{ly + 4}" font-size="11" fill="#334155">cancel if observed</text>',
        ]
    )

    positions = {}
    phase_top = MARGIN_TOP + LEGEND_H

    # Phase containers and step boxes.
    for col_idx, phase in enumerate(phase_order):
        col_x = MARGIN_X + col_idx * (col_w + COL_GAP)
        phase_title = PHASE_LABELS.get(phase, phase.replace("_", " ").title())
        parts.append(
            f'<rect x="{col_x}" y="{phase_top}" width="{col_w}" height="{col_h}" '
            'rx="10" fill="#f8fafc" stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{col_x + COL_PAD_X}" y="{phase_top + 23}" font-size="12" '
            f'font-weight="700" fill="#475569">{escape(phase_title)}</text>'
        )

        for row_idx, step in enumerate(by_phase[phase]):
            x = col_x + COL_PAD_X
            y = phase_top + COL_TOP + row_idx * (NODE_H + ROW_GAP)
            positions[step["key"]] = (col_idx, row_idx, x, y)

            state = step.get("state") or "waiting"
            qstate = step.get("quality_state")
            fill, stroke, b_bg, b_fg = _state_palette(state, qstate)

            key_txt = _truncate(step["key"], 18)
            state_txt = state.replace("_", " ")
            fac = step.get("instrument") or f"Alloc {step.get('allocation_id', '?')}"
            kind = "Follow-up" if step.get("request_kind") == "followup" else "Obs plan"
            sub1 = _truncate(f"{fac} · {kind}", 30)

            win = f"{_fmt_min(step.get('start_minute'))}–{_fmt_min(step.get('end_minute'))}"
            meta_bits = [win]
            if qstate:
                meta_bits.append(f"QA:{qstate}")
            elif step.get("require_quality_check"):
                meta_bits.append("QA gate")
            if step.get("n_executed_observations"):
                meta_bits.append(f"{step['n_executed_observations']} obs")
            sub2 = _truncate(" · ".join(meta_bits), 32)

            badge_w = min(114, max(48, len(state_txt) * 6 + 14))
            badge_x = x + NODE_W - badge_w - 8

            parts.append("<g>")
            parts.append(
                f'<rect x="{x}" y="{y}" width="{NODE_W}" height="{NODE_H}" '
                f'rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
            )
            parts.append(
                f'<text x="{x + 10}" y="{y + 22}" font-size="12" font-weight="700" '
                f'fill="#0f172a">{escape(key_txt)}</text>'
            )
            parts.append(
                f'<rect x="{badge_x}" y="{y + 9}" width="{badge_w}" height="18" '
                f'rx="9" fill="{b_bg}"/>'
            )
            parts.append(
                f'<text x="{badge_x + badge_w / 2:.1f}" y="{y + 21}" text-anchor="middle" '
                f'font-size="10" font-weight="600" fill="{b_fg}">{escape(_truncate(state_txt, 18))}</text>'
            )
            parts.append(
                f'<text x="{x + 10}" y="{y + 43}" font-size="11" fill="#334155">{escape(sub1)}</text>'
            )
            parts.append(
                f'<text x="{x + 10}" y="{y + 61}" font-size="10.5" fill="#64748b">{escape(sub2)}</text>'
            )
            parts.append("</g>")

    # Dependency edges rendered cleanly after nodes so arrowheads stay visible.
    edge_specs = (
        ("start_after", "#1d4ed8", "", f"url(#{prefix}_arr_after)"),
        (
            "fallback_for",
            "#d97706",
            ' stroke-dasharray="5,3"',
            f"url(#{prefix}_arr_fallback)",
        ),
        (
            "cancel_if_observed",
            "#dc2626",
            ' stroke-dasharray="2,3"',
            f"url(#{prefix}_arr_cancel)",
        ),
    )
    same_col_arcs = 0
    for step in steps:
        dst_pos = positions.get(step["key"])
        if dst_pos is None:
            continue
        dc, dr, dx, dy = dst_pos
        for field, color, dash, marker in edge_specs:
            src_key = step.get(field)
            if not src_key or src_key not in positions:
                continue
            sc, sr, sx, sy = positions[src_key]
            if sc == dc:
                same_col_arcs += 1
                arc_x = sx + NODE_W + 12 + (same_col_arcs % 3) * 8
                y1 = sy + NODE_H * 0.65
                y2 = dy + NODE_H * 0.35
                path = (
                    f"M {sx + NODE_W} {y1:.1f} "
                    f"C {arc_x} {y1:.1f}, {arc_x} {y2:.1f}, {dx + NODE_W + 2} {y2:.1f}"
                )
            else:
                x1 = sx + NODE_W
                y1 = sy + NODE_H / 2
                x2 = dx - 2
                y2 = dy + NODE_H / 2
                mid_x = (x1 + x2) / 2
                path = f"M {x1} {y1:.1f} C {mid_x:.1f} {y1:.1f}, {mid_x:.1f} {y2:.1f}, {x2} {y2:.1f}"
            parts.append(
                f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.8"'
                f'{dash} marker-end="{marker}"/>'
            )

    parts.append("</svg>")
    return "".join(parts)
