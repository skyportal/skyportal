"""Tag the objects of an event whose circular extraction carries a watched class.

The mapping lives in config under `app.gcn_extraction_tags`, keyed by the
taxonomy class name; an unmapped class tags nothing.
"""

import sqlalchemy as sa

from baselayer.app.env import load_env
from baselayer.log import make_log

from ..models import (
    GcnEvent,
    GcnEventObj,
    GcnTag,
    Localization,
    Obj,
    ObjTag,
    ObjTagOption,
)

env, cfg = load_env()
log = make_log("gcn_extraction_tags")


def classification_of(extraction_data):
    """The class name an extraction reports, or None."""
    classification = (extraction_data or {}).get("classification") or {}
    return classification.get("classification")


def subtype_of(extraction_data):
    """The finer class an extraction reports, or None.

    A class the taxonomy has no node for rides on the subtype (an X-ray flash is
    reported as a GRB with subtype "XRF"), and it is the more specific of the two.
    """
    classification = (extraction_data or {}).get("classification") or {}
    return classification.get("subtype")


def wants_classification(preferences, label):
    """Whether a user's notification preferences ask for this class.

    An empty or absent watch list means every classification.
    """
    if not label:
        return False
    watched = (preferences or {}).get("gcn_extractions", {}).get(
        "classifications"
    ) or []
    return not watched or label in watched


def tag_name_for(label):
    """The obj tag configured for a taxonomy class, or None."""
    if not label:
        return None
    mapping = cfg.get("app.gcn_extraction_tags") or {}
    return mapping.get(label)


def tag_event(session, extraction, author_id):
    """Tag the event itself. Returns the tag written, or None.

    A circular can classify a trigger without there being any object to tag:
    "the EP-WXT trigger is likely a stellar flare" names no counterpart.
    """
    tag_name = tag_name_for(subtype_of(extraction.data)) or tag_name_for(
        classification_of(extraction.data)
    )
    if tag_name is None:
        return None

    exists = session.scalar(
        sa.select(GcnTag).where(
            GcnTag.dateobs == extraction.dateobs, GcnTag.text == tag_name
        )
    )
    if exists is not None:
        return None
    session.add(GcnTag(dateobs=extraction.dateobs, text=tag_name, sent_by_id=author_id))
    return tag_name


def apply_tags(session, extraction, author_id):
    """Tag every object linked to the extraction's event. Returns the obj ids tagged."""
    tag_name = tag_name_for(subtype_of(extraction.data)) or tag_name_for(
        classification_of(extraction.data)
    )
    if tag_name is None:
        return []

    option = session.scalar(
        sa.select(ObjTagOption).where(ObjTagOption.name == tag_name)
    )
    if option is None:
        log(f"no ObjTagOption named {tag_name}; skipping")
        return []

    obj_ids = session.scalars(
        sa.select(GcnEventObj.obj_id).where(GcnEventObj.dateobs == extraction.dateobs)
    ).all()
    # ObjTags are read through their groups; the circular's readers are the event's
    event = session.scalar(
        sa.select(GcnEvent).where(GcnEvent.dateobs == extraction.dateobs)
    )
    groups = list(event.groups) if event is not None else []

    tagged = []
    for obj_id in obj_ids:
        exists = session.scalar(
            sa.select(ObjTag).where(
                ObjTag.obj_id == obj_id, ObjTag.objtagoption_id == option.id
            )
        )
        if exists is not None:
            if not exists.groups:
                exists.groups = groups
            continue
        session.add(
            ObjTag(
                obj_id=obj_id,
                objtagoption_id=option.id,
                author_id=author_id,
                groups=groups,
            )
        )
        tagged.append(obj_id)
    return tagged


def _extraction_counterpart_names(extraction_data):
    """Extract candidate object identifiers/TNS names reported in a circular extraction."""
    if not isinstance(extraction_data, dict):
        return []
    names = []
    for key in ("counterpart_obj_id", "obj_id", "source_id", "tns_name"):
        val = extraction_data.get(key)
        if isinstance(val, str) and val.strip():
            names.append(val.strip())
    for key in ("counterparts", "objects", "sources"):
        items = extraction_data.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, str) and item.strip():
                    names.append(item.strip())
                elif isinstance(item, dict):
                    for subkey in ("obj_id", "id", "name", "tns_name"):
                        val = item.get(subkey)
                        if isinstance(val, str) and val.strip():
                            names.append(val.strip())
    seen = set()
    ordered = []
    for name in names:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def confirm_counterpart_from_extraction(session, extraction, author_id):
    """Auto-confirm a named counterpart on GcnEventObj when configured for that extraction class.

    Controlled by ``app.gcn_extraction_confirm_classes`` (a list of taxonomy class or
    subtype labels, empty by default so confirmation is strictly opt-in per instance).
    Returns the confirmed ``obj_id`` or ``None``.
    """
    allowed_classes = {
        str(c).strip().lower()
        for c in (cfg.get("app.gcn_extraction_confirm_classes") or [])
        if str(c).strip()
    }
    if not allowed_classes:
        return None
    label = subtype_of(extraction.data) or classification_of(extraction.data)
    if not label or str(label).strip().lower() not in allowed_classes:
        return None

    names = _extraction_counterpart_names(extraction.data)
    if not names:
        return None

    obj = session.scalar(
        sa.select(Obj)
        .where(sa.or_(Obj.id.in_(names), Obj.tns_name.in_(names)))
        .limit(1)
    )
    if obj is None:
        return None

    explanation = (
        f"Confirmed from GCN Circular {extraction.circular_id} ({label})"
        if getattr(extraction, "circular_id", None)
        else f"Confirmed from GCN extraction ({label})"
    )
    existing = session.scalar(
        sa.select(GcnEventObj).where(
            GcnEventObj.dateobs == extraction.dateobs,
            GcnEventObj.obj_id == obj.id,
        )
    )
    if existing is not None:
        if existing.status == "confirmed":
            return None
        existing.status = "confirmed"
        existing.confirmer_id = author_id
        existing.explanation = explanation
        return obj.id

    localization_id = session.scalar(
        sa.select(Localization.id)
        .where(Localization.dateobs == extraction.dateobs)
        .order_by(Localization.created_at.desc(), Localization.id.desc())
        .limit(1)
    )
    if localization_id is None:
        return None
    session.add(
        GcnEventObj(
            obj_id=obj.id,
            dateobs=extraction.dateobs,
            localization_id=localization_id,
            status="confirmed",
            confirmer_id=author_id,
            explanation=explanation,
        )
    )
    return obj.id
