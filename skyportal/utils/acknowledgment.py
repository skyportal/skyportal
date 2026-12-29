"""Assemble a source's acknowledgment block from what it actually used.

Papers should cite the instance, the broker and filter that found the object,
and every facility and program that supplied its data. All of that is already
recorded per source, so it is derived here rather than left to memory.

Facilities carry their own `acknowledgment` sentence; where one is unset the
facility is named instead, so the block is useful before anyone fills them in.
"""

import sqlalchemy as sa

from baselayer.app.env import load_env

from ..models import (
    Allocation,
    Broker,
    Candidate,
    Filter,
    FollowupRequest,
    Instrument,
    Obj,
    Photometry,
    Spectrum,
    Telescope,
)

_, cfg = load_env()


def _sentence(text):
    """Normalize a fragment so joined sentences read correctly."""
    text = (text or "").strip()
    if text and not text.endswith((".", "!", "?")):
        text += "."
    return text


async def _filters_used(session, user, obj_id):
    """The filters this object passed, and the brokers behind them."""
    rows = (
        await session.execute(
            sa.select(Filter.id, Filter.name, Broker.name, Broker.acknowledgment)
            .join(Candidate, Candidate.filter_id == Filter.id)
            .outerjoin(Broker, Filter.broker_id == Broker.id)
            .where(
                Candidate.obj_id == obj_id,
                Filter.id.in_(Filter.select(user, columns=[Filter.id])),
            )
            .distinct()
            .order_by(Filter.name)
        )
    ).all()
    return [
        {
            "id": filter_id,
            "filter": name,
            "broker": broker,
            "broker_acknowledgment": broker_ack,
        }
        for filter_id, name, broker, broker_ack in rows
    ]


async def _facilities_used(session, user, obj_id):
    """Instruments that supplied photometry or spectra, with their telescopes."""
    instrument_ids = set(
        (
            await session.scalars(
                Photometry.select(user, columns=[Photometry.instrument_id]).where(
                    Photometry.obj_id == obj_id
                )
            )
        ).all()
    ) | set(
        (
            await session.scalars(
                Spectrum.select(user, columns=[Spectrum.instrument_id]).where(
                    Spectrum.obj_id == obj_id
                )
            )
        ).all()
    )
    instrument_ids.discard(None)
    if not instrument_ids:
        return []

    rows = (
        await session.execute(
            sa.select(
                Instrument.id,
                Instrument.name,
                Instrument.acknowledgment,
                Telescope.name,
                Telescope.nickname,
                Telescope.acknowledgment,
            )
            .join(Telescope, Instrument.telescope_id == Telescope.id)
            .where(Instrument.id.in_(instrument_ids))
            .order_by(Instrument.name)
        )
    ).all()

    return [
        {
            "id": instrument_id,
            "instrument": instrument,
            "telescope": telescope_nickname or telescope,
            "acknowledgment": instrument_ack or telescope_ack,
        }
        for instrument_id, instrument, instrument_ack, telescope, telescope_nickname, telescope_ack in rows
    ]


async def _programs_used(session, user, obj_id):
    """Allocations this object was observed under."""
    rows = (
        await session.execute(
            sa.select(
                Allocation.id, Allocation.proposal_id, Allocation.pi, Instrument.name
            )
            .join(FollowupRequest, FollowupRequest.allocation_id == Allocation.id)
            .join(Instrument, Allocation.instrument_id == Instrument.id)
            .where(
                FollowupRequest.obj_id == obj_id,
                FollowupRequest.status.notilike("deleted%"),
                Allocation.id.in_(Allocation.select(user, columns=[Allocation.id])),
            )
            .distinct()
        )
    ).all()
    return [
        {
            "id": allocation_id,
            "proposal_id": proposal_id,
            "pi": pi,
            "instrument": instrument,
        }
        for allocation_id, proposal_id, pi, instrument in rows
        if proposal_id or pi
    ]


def assemble_text(site, filters, facilities, programs, origin=None):
    """Join the parts into the paragraph a paper would paste."""
    parts = []
    if site:
        parts.append(_sentence(site))

    brokers = sorted({f["broker"] for f in filters if f["broker"]})
    filter_names = sorted({f["filter"] for f in filters if f["filter"]})
    origin_text = (origin or "").strip()
    cited = {b.lower() for b in brokers} | {
        name.lower()
        for f in facilities
        for name in (f["instrument"], f["telescope"])
        if name
    }
    if origin_text and origin_text.lower() not in cited:
        parts.append(_sentence(f"This object originated from {origin_text}"))

    if filter_names:
        named = ", ".join(f'"{name}"' for name in filter_names)
        plural = "s" if len(filter_names) > 1 else ""
        clause = f"This object was selected by the {named} filter{plural}"
        if brokers:
            clause += f" on the {', '.join(brokers)} broker"
            clause += "s" if len(brokers) > 1 else ""
        parts.append(_sentence(clause))

    broker_acks = [
        f["broker_acknowledgment"] for f in filters if f.get("broker_acknowledgment")
    ]
    parts.extend(_sentence(text) for text in dict.fromkeys(broker_acks))

    # A facility's own sentence is used verbatim; the rest are named together.
    described = [f["acknowledgment"] for f in facilities if f["acknowledgment"]]
    plain = [
        f"{f['instrument']} on the {f['telescope']}"
        for f in facilities
        if not f["acknowledgment"]
    ]
    parts.extend(_sentence(text) for text in dict.fromkeys(described))
    if plain:
        parts.append(_sentence(f"Data were obtained with {', '.join(plain)}"))

    for program in programs:
        proposal = program["proposal_id"]
        pi = program["pi"]
        clause = "Observations were carried out"
        if proposal:
            clause += f" under proposal {proposal}"
        if pi:
            clause += f" (PI: {pi})"
        parts.append(_sentence(clause))

    return " ".join(part for part in parts if part)


def _excluding(items, ids):
    """Drop the components the caller does not want cited.

    Stated as exclusions, not inclusions: an omitted parameter then means "cite
    everything", and "cite none" is a non-empty list rather than an empty one --
    which query strings cannot carry.
    """
    if not ids:
        return items
    unwanted = set(ids)
    return [item for item in items if item["id"] not in unwanted]


async def build_acknowledgment(
    session,
    user,
    obj_id,
    exclude_filter_ids=None,
    exclude_instrument_ids=None,
    exclude_allocation_ids=None,
    exclude_origin=False,
):
    """The acknowledgment block for one source, plus the parts it was built from.

    `components` always lists everything detected, so a caller can offer the
    full set to choose from, while `text` reflects the selection. Which filter
    the science actually came from is a human judgement -- an object routinely
    passes many -- so the caller decides and the phrasing stays here.
    """
    filters = await _filters_used(session, user, obj_id)
    facilities = await _facilities_used(session, user, obj_id)
    programs = await _programs_used(session, user, obj_id)
    raw_origin = await session.scalar(sa.select(Obj.origin).where(Obj.id == obj_id))
    origin = (raw_origin or "").strip() or None
    site = cfg.get("app.acknowledgment") or ""

    return {
        "text": assemble_text(
            site,
            _excluding(filters, exclude_filter_ids),
            _excluding(facilities, exclude_instrument_ids),
            _excluding(programs, exclude_allocation_ids),
            origin=None if exclude_origin else origin,
        ),
        "components": {
            "site": _sentence(site),
            "origin": origin,
            "filters": filters,
            "facilities": facilities,
            "programs": programs,
        },
    }


def build_campaign_acknowledgment(session, campaign):
    """Assemble facility, program, broker, and archive credits for a campaign."""
    step_defs = (campaign.plan.definition or {}).get("steps") or []
    observed = {step.key for step in campaign.steps if step.state == "observed"}
    allocation_ids = {
        step["allocation_id"] for step in step_defs if step["key"] in observed
    }
    product_inst_ids = {
        p.instrument_id for p in (campaign.data_products or []) if p.instrument_id
    }

    allocations = (
        session.execute(
            sa.select(
                Allocation.id,
                Allocation.proposal_id,
                Allocation.pi,
                Instrument.id,
                Instrument.name,
                Instrument.acknowledgment,
                Telescope.name,
                Telescope.nickname,
                Telescope.acknowledgment,
            )
            .join(Instrument, Allocation.instrument_id == Instrument.id)
            .join(Telescope, Instrument.telescope_id == Telescope.id)
            .where(Allocation.id.in_(allocation_ids))
            .order_by(Instrument.name)
        ).all()
        if allocation_ids
        else []
    )

    facilities_by_id = {}
    programs = []
    for (
        alloc_id,
        proposal_id,
        pi,
        inst_id,
        inst_name,
        inst_ack,
        tel_name,
        tel_nick,
        tel_ack,
    ) in allocations:
        facilities_by_id[inst_id] = {
            "id": inst_id,
            "instrument": inst_name,
            "telescope": tel_nick or tel_name,
            "acknowledgment": inst_ack or tel_ack,
        }
        if proposal_id or pi:
            programs.append(
                {
                    "id": alloc_id,
                    "proposal_id": proposal_id,
                    "pi": pi,
                    "instrument": inst_name,
                }
            )

    extra_inst_ids = product_inst_ids - set(facilities_by_id)
    if extra_inst_ids:
        extra_rows = session.execute(
            sa.select(
                Instrument.id,
                Instrument.name,
                Instrument.acknowledgment,
                Telescope.name,
                Telescope.nickname,
                Telescope.acknowledgment,
            )
            .join(Telescope, Instrument.telescope_id == Telescope.id)
            .where(Instrument.id.in_(extra_inst_ids))
            .order_by(Instrument.name)
        ).all()
        for inst_id, inst_name, inst_ack, tel_name, tel_nick, tel_ack in extra_rows:
            facilities_by_id[inst_id] = {
                "id": inst_id,
                "instrument": inst_name,
                "telescope": tel_nick or tel_name,
                "acknowledgment": inst_ack or tel_ack,
            }

    facilities = sorted(facilities_by_id.values(), key=lambda f: f["instrument"])

    matches = [(campaign.activation or {}).get("broker_match")] + [
        (step.context or {}).get("counterpart") for step in campaign.steps
    ]
    broker_ids = {m["broker_id"] for m in matches if m and m.get("broker_id")}
    brokers = (
        [
            {"id": broker_id, "broker": name, "acknowledgment": acknowledgment}
            for broker_id, name, acknowledgment in session.execute(
                sa.select(Broker.id, Broker.name, Broker.acknowledgment)
                .where(Broker.id.in_(broker_ids))
                .order_by(Broker.name)
            )
        ]
        if broker_ids
        else []
    )

    archives = []
    dois = []
    extra_credits = []
    for prod in campaign.data_products or []:
        if prod.archive_name and prod.archive_name not in archives:
            archives.append(prod.archive_name)
        if prod.doi and prod.doi not in dois:
            dois.append(prod.doi)
        if prod.facility_credit and prod.facility_credit not in extra_credits:
            extra_credits.append(prod.facility_credit)

    site = cfg.get("app.acknowledgment") or ""
    parts = []
    if site:
        parts.append(_sentence(site))
    if brokers:
        names = ", ".join(b["broker"] for b in brokers)
        plural = "s" if len(brokers) > 1 else ""
        parts.append(
            _sentence(
                f"Counterpart candidates were flagged via the {names} broker{plural}"
            )
        )
        broker_acks = [b["acknowledgment"] for b in brokers if b["acknowledgment"]]
        parts.extend(_sentence(t) for t in dict.fromkeys(broker_acks))

    described = [f["acknowledgment"] for f in facilities if f["acknowledgment"]]
    plain = [
        f"{f['instrument']} on the {f['telescope']}"
        for f in facilities
        if not f["acknowledgment"]
    ]
    parts.extend(_sentence(text) for text in dict.fromkeys(described))
    if plain:
        parts.append(_sentence(f"Follow-up observations used {', '.join(plain)}"))
    for program in programs:
        clause = "Observations were carried out"
        if program["proposal_id"]:
            clause += f" under proposal {program['proposal_id']}"
        if program["pi"]:
            clause += f" (PI: {program['pi']})"
        parts.append(_sentence(clause))
    parts.extend(_sentence(c) for c in extra_credits)
    if archives:
        parts.append(
            _sentence(f"Released data products are hosted by {', '.join(archives)}")
        )
    if dois:
        parts.append(_sentence(f"Associated DOIs: {', '.join(dois)}"))

    return {
        "text": " ".join(p for p in parts if p),
        "components": {
            "site": _sentence(site),
            "facilities": facilities,
            "programs": programs,
            "brokers": brokers,
            "archives": archives,
            "dois": dois,
            "extra_credits": extra_credits,
        },
    }
