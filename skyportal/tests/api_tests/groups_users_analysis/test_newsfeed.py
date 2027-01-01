import uuid
from datetime import UTC, datetime, timedelta

import requests
import sqlalchemy as sa
from tdtax import __version__, taxonomy

from skyportal.model_util import create_token, delete_token
from skyportal.models import (
    WEEKLY_HIGHLIGHT_BUDGET,
    AstroNoteHighlight,
    Comment,
    DBSession,
    GcnEvent,
    GcnEventExtraction,
    GcnEventHighlight,
    GcnTag,
    Role,
    Source,
    SourceHighlight,
    SourceReaction,
    Spectrum,
    TNSAstroNote,
    User,
)
from skyportal.tests import api, cfg
from skyportal.tests.fixtures import UserFactory

MAIN_CATEGORIES = ("sources", "comments", "classifications", "spectra", "photometry")


def test_retrieve_newsfeed(view_only_token, public_group, upload_data_token):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 235.22,
            "dec": -23.33,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    params = {"numItems": 1000}
    status, data = api("GET", "newsfeed", token=view_only_token, params=params)

    assert status == 200
    data = data["data"]
    assert any(d["type"] == "source" for d in data)
    assert any(
        d["source_id"] == obj_id
        and d["message"].endswith(f"saved to {public_group.name}")
        for d in data
    )


def test_newsfeed_hides_bot_spectra(
    user, upload_data_token, view_only_token, public_group, public_source, lris
):
    bot = UserFactory(
        groups=[public_group],
        roles=[
            DBSession()
            .execute(sa.select(Role).filter(Role.id == "Full user"))
            .scalars()
            .first()
        ],
        is_bot=True,
    )
    bot_id = bot.id
    bot_token = create_token(
        ACLs=["Upload data"], user_id=bot_id, name=str(uuid.uuid4())
    )
    try:
        for token in (upload_data_token, bot_token):
            status, data = api(
                "POST",
                "spectrum",
                data={
                    "obj_id": public_source.id,
                    "observed_at": "2020-01-10T00:00:00",
                    "instrument_id": lris.id,
                    "wavelengths": [664, 665, 666],
                    "fluxes": [234.3, 232.1, 235.3],
                    "group_ids": [public_group.id],
                },
                token=token,
            )
            assert status == 200, data

        status, data = api(
            "GET", "newsfeed", token=view_only_token, params={"numItems": 1000}
        )
        assert status == 200, data
        uploaders = {
            d["author_info"]["id"]
            for d in data["data"]
            if d["type"] == "spectrum" and d["source_id"] == public_source.id
        }
        assert user.id in uploaders
        assert bot_id not in uploaders
    finally:
        DBSession().execute(sa.delete(Spectrum).where(Spectrum.owner_id == bot_id))
        DBSession().commit()
        delete_token(bot_token)
        UserFactory.teardown(bot_id)


def newsfeed_with_preferences(user, categories):
    """Read the feed as a logged-in user, since preferences don't apply to tokens."""
    DBSession().execute(
        sa.update(User)
        .where(User.id == user.id)
        .values(preferences={"newsFeed": {"categories": categories}})
    )
    DBSession().commit()
    host = f"http://localhost:{cfg['ports.app']}"
    with requests.Session() as session:
        response = session.get(f"{host}/become_user/{user.id}")
        assert response.status_code == 200, response.text
        response = session.get(f"{host}/api/newsfeed", params={"numItems": 1000})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_newsfeed_automatic_options_on_their_own(
    user, upload_data_token, comment_token, public_group, lris
):
    bot = UserFactory(
        groups=[public_group],
        roles=[
            DBSession()
            .execute(sa.select(Role).filter(Role.id == "Full user"))
            .scalars()
            .first()
        ],
        is_bot=True,
    )
    bot_id = bot.id
    bot_token = create_token(
        ACLs=["Upload data", "Comment"], user_id=bot_id, name=str(uuid.uuid4())
    )
    obj_ids = {"bot": str(uuid.uuid4()), "human": str(uuid.uuid4())}
    try:
        for who, token in (("bot", bot_token), ("human", upload_data_token)):
            status, data = api(
                "POST",
                "sources",
                data={
                    "id": obj_ids[who],
                    "ra": 235.22,
                    "dec": -23.33,
                    "group_ids": [public_group.id],
                },
                token=token,
            )
            assert status == 200, data
            status, data = api(
                "POST",
                "spectrum",
                data={
                    "obj_id": obj_ids[who],
                    "observed_at": "2020-01-10T00:00:00",
                    "instrument_id": lris.id,
                    "wavelengths": [664, 665, 666],
                    "fluxes": [234.3, 232.1, 235.3],
                    "group_ids": [public_group.id],
                },
                token=token,
            )
            assert status == 200, data
            status, data = api(
                "POST",
                f"sources/{obj_ids[who]}/comments",
                data={"text": f"{who} comment"},
                token=bot_token if who == "bot" else comment_token,
            )
            assert status == 200, data
        # Comments posted with a token are flagged as bot comments.
        DBSession().execute(
            sa.update(Comment)
            .where(Comment.obj_id == obj_ids["human"])
            .values(bot=False)
        )
        DBSession().commit()

        who_by_obj_id = {obj_id: who for who, obj_id in obj_ids.items()}

        def ours(categories):
            """(item type, who) for this test's items, with only `categories` on."""
            items = newsfeed_with_preferences(
                user, dict.fromkeys(MAIN_CATEGORIES, False) | categories
            )
            return {
                (item["type"], who_by_obj_id[item["source_id"]])
                for item in items
                if item["source_id"] in who_by_obj_id
            }

        assert ours({"includeAutomaticSaves": True}) == {("source", "bot")}
        assert ours({"includeCommentsFromBots": True}) == {("comment", "bot")}
        assert ours({"includeAutomaticUploads": True}) == {("spectrum", "bot")}
        assert ours({"comments": True}) == {("comment", "human")}
        assert ours({"comments": True, "includeCommentsFromBots": True}) == {
            ("comment", "bot"),
            ("comment", "human"),
        }
        assert ours({"spectra": True, "includeAutomaticUploads": True}) == {
            ("spectrum", "bot"),
            ("spectrum", "human"),
        }
    finally:
        DBSession().execute(sa.delete(Spectrum).where(Spectrum.owner_id == bot_id))
        DBSession().execute(sa.delete(Source).where(Source.saved_by_id == bot_id))
        DBSession().commit()
        delete_token(bot_token)
        UserFactory.teardown(bot_id)


def test_newsfeed_classification_label_respects_groups(
    upload_data_token,
    super_admin_token,
    view_only_token,
    view_only_token_two_groups,
    public_group,
    public_group2,
):
    """A source's feed label only comes from classifications the reader can see."""
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 235.22,
            "dec": -23.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": f"test taxonomy {uuid.uuid4()}",
            "hierarchy": taxonomy,
            "group_ids": [public_group.id, public_group2.id],
            "provenance": f"tdtax_{__version__}",
            "version": __version__,
            "isLatest": True,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id,
            "classification": "Algol",
            "taxonomy_id": data["data"]["taxonomy_id"],
            "probability": 1.0,
            "group_ids": [public_group2.id],
        },
        token=super_admin_token,
    )
    assert status == 200, data

    def source_label(token):
        status, data = api("GET", "newsfeed", token=token, params={"numItems": 1000})
        assert status == 200, data
        items = [
            d
            for d in data["data"]
            if d["type"] == "source" and d["source_id"] == obj_id
        ]
        assert items, data["data"]
        return items[0]["classification"]

    assert source_label(view_only_token_two_groups) == "Algol"
    assert source_label(view_only_token) is None


def test_fail_newsfeed_request_too_many(
    view_only_token,
):
    params = {"numItems": 1001}
    status, data = api("GET", "newsfeed", token=view_only_token, params=params)
    assert status == 400
    assert "numItems should be between 0 and 1000." in data["message"]


def test_newsfeed_activity_multi_user_and_filters(
    user,
    super_admin_user,
    upload_data_token,
    super_admin_token,
    view_only_token,
    view_only_token_group2,
    public_group,
    public_group2,
):
    """All-users activity returns items across users with author, media, and filters."""
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 235.22,
            "dec": -23.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    comment_text = f"activity_comment_{uuid.uuid4()}"
    status, data = api(
        "POST",
        f"sources/{obj_id}/comments",
        data={"text": comment_text, "group_ids": [public_group.id]},
        token=super_admin_token,
    )
    assert status == 200, data
    # Mark comment as human so it appears without includeBots.
    DBSession().execute(
        sa.update(Comment).where(Comment.obj_id == obj_id).values(bot=False)
    )
    DBSession().commit()

    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"limit": 50},
    )
    assert status == 200, data
    payload = data["data"]
    assert obj_id in payload["objs"]
    assert "thumbnails" in payload["objs"][obj_id]
    assert "photometry" in payload["objs"][obj_id]

    for_obj = [i for i in payload["items"] if i["obj_id"] == obj_id]
    kinds_and_authors = {(i["kind"], i["author"]["id"]) for i in for_obj}
    assert ("sources_saved", user.id) in kinds_and_authors
    assert ("comments", super_admin_user.id) in kinds_and_authors

    # Kind filter isolates comments only.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"kind": "comments", "limit": 50},
    )
    assert status == 200, data
    assert all(i["kind"] == "comments" for i in data["data"]["items"])
    assert any(i["detail"] == comment_text for i in data["data"]["items"])

    # Group filter excludes items outside the requested group.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=super_admin_token,
        params={"groupIDs": str(public_group2.id), "limit": 50},
    )
    assert status == 200, data
    assert not any(i["obj_id"] == obj_id for i in data["data"]["items"])

    # Access scoping hides public_group activity from a group2-only viewer.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token_group2,
        params={"limit": 50},
    )
    assert status == 200, data
    assert not any(i["obj_id"] == obj_id for i in data["data"]["items"])

    # Cursor pagination walks items without repeats and rejects bad cursors.
    status, p1 = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"limit": 1},
    )
    assert status == 200, p1
    assert len(p1["data"]["items"]) == 1
    assert p1["data"]["has_more"] is True
    assert p1["data"]["next_cursor"]

    status, p2 = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"limit": 1, "cursor": p1["data"]["next_cursor"]},
    )
    assert status == 200, p2
    assert len(p2["data"]["items"]) == 1
    i1, i2 = p1["data"]["items"][0], p2["data"]["items"][0]
    assert (i1["kind"], i1["obj_id"], i1["created_at"], i1["detail"]) != (
        i2["kind"],
        i2["obj_id"],
        i2["created_at"],
        i2["detail"],
    )

    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"cursor": "not-a-valid-cursor"},
    )
    assert status == 400, data


def test_newsfeed_activity_cursor_preserves_same_timestamp_rows(
    upload_data_token,
    view_only_token,
    public_group,
):
    """Rows sharing an exact created_at timestamp are all visited without skips."""
    obj_ids = [str(uuid.uuid4()) for _ in range(3)]
    for obj_id in obj_ids:
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 235.22,
                "dec": -23.33,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data

    # Stamp all three saves with the same timestamp to exercise (created_at, kind, id) tie-breaking.
    shared_ts = DBSession().scalar(
        sa.select(Source.created_at).where(Source.obj_id == obj_ids[0]).limit(1)
    )
    DBSession().execute(
        sa.update(Source).where(Source.obj_id.in_(obj_ids)).values(created_at=shared_ts)
    )
    DBSession().commit()

    seen = []
    cursor = None
    for _ in range(10):
        params = {"kind": "sources_saved", "limit": 1}
        if cursor:
            params["cursor"] = cursor
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params=params,
        )
        assert status == 200, data
        items = data["data"]["items"]
        if not items:
            break
        if items[0]["obj_id"] in obj_ids:
            seen.append(items[0]["obj_id"])
        if len(seen) == len(obj_ids) or not data["data"]["has_more"]:
            break
        cursor = data["data"]["next_cursor"]

    assert set(seen) == set(obj_ids)
    assert len(seen) == len(obj_ids)


def test_newsfeed_activity_for_you_ranking(
    super_admin_token,
    view_only_token,
    public_group,
):
    """For-you mode boosts favorited sources ahead of newer unranked saves."""
    fav_obj = str(uuid.uuid4())
    newer_obj = str(uuid.uuid4())
    for obj_id in (fav_obj, newer_obj):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 235.22,
                "dec": -23.33,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    status, data = api(
        "POST",
        "listing",
        data={"obj_id": fav_obj, "list_name": "favorites"},
        token=view_only_token,
    )
    assert status == 200, data

    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"mode": "for_you", "kind": "sources_saved", "limit": 50},
    )
    assert status == 200, data
    items = data["data"]["items"]
    by_obj = {item["obj_id"]: (idx, item) for idx, item in enumerate(items)}
    assert fav_obj in by_obj and newer_obj in by_obj
    assert by_obj[fav_obj][0] < by_obj[newer_obj][0]
    assert by_obj[fav_obj][1]["reason"] == "Favorited"

    # Rank cursor pages cleanly and invalid mode/cursor return 400.
    status, p1 = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"mode": "for_you", "kind": "sources_saved", "limit": 1},
    )
    assert status == 200, p1
    assert p1["data"]["has_more"] is True
    assert p1["data"]["next_cursor"].startswith("rank:1|")

    status, p2 = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={
            "mode": "for_you",
            "kind": "sources_saved",
            "limit": 1,
            "cursor": p1["data"]["next_cursor"],
        },
    )
    assert status == 200, p2
    assert p2["data"]["items"][0]["obj_id"] != p1["data"]["items"][0]["obj_id"]

    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"mode": "bogus"},
    )
    assert status == 400, data

    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"mode": "for_you", "cursor": "bad"},
    )
    assert status == 400, data


def test_newsfeed_activity_bot_toggle(
    upload_data_token,
    view_only_token,
    public_group,
):
    """Bot saves and bot comments are hidden unless includeBots=true."""
    bot = UserFactory(
        groups=[public_group],
        roles=[
            DBSession()
            .execute(sa.select(Role).filter(Role.id == "Full user"))
            .scalars()
            .first()
        ],
        is_bot=True,
    )
    bot_id = bot.id
    bot_token = create_token(
        ACLs=["Upload data", "Comment"], user_id=bot_id, name=str(uuid.uuid4())
    )
    bot_obj_id = str(uuid.uuid4())
    human_obj_id = str(uuid.uuid4())
    try:
        for obj_id, token in (
            (bot_obj_id, bot_token),
            (human_obj_id, upload_data_token),
        ):
            status, data = api(
                "POST",
                "sources",
                data={
                    "id": obj_id,
                    "ra": 235.22,
                    "dec": -23.33,
                    "group_ids": [public_group.id],
                },
                token=token,
            )
            assert status == 200, data

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "limit": 50},
        )
        assert status == 200, data
        default_objs = {i["obj_id"] for i in data["data"]["items"]}
        assert human_obj_id in default_objs
        assert bot_obj_id not in default_objs

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "limit": 50, "includeBots": "true"},
        )
        assert status == 200, data
        with_bots_objs = {i["obj_id"] for i in data["data"]["items"]}
        assert human_obj_id in with_bots_objs
        assert bot_obj_id in with_bots_objs
    finally:
        DBSession().execute(sa.delete(Source).where(Source.saved_by_id == bot_id))
        DBSession().commit()
        delete_token(bot_token)
        UserFactory.teardown(bot_id)


def test_source_highlight_budget_and_for_you_boost(
    user,
    super_admin_token,
    view_only_token,
    public_group,
):
    """Highlight enforces a weekly budget, filters highlightedOnly, and boosts For-you ranking."""
    obj_ids = [str(uuid.uuid4()) for _ in range(WEEKLY_HIGHLIGHT_BUDGET + 2)]
    for obj_id in obj_ids:
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 235.22,
                "dec": -23.33,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    # obj_ids[0] is older than obj_ids[-1]; highlighting it should lift it ahead in For you.
    highlighted_obj = obj_ids[0]
    unhighlighted_newer_obj = obj_ids[-1]
    extra_obj = obj_ids[-2]

    try:
        status, data = api(
            "GET", f"sources/{highlighted_obj}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["count"] == 0
        assert data["data"]["highlighted_by_me"] is False
        assert data["data"]["remaining"] == WEEKLY_HIGHLIGHT_BUDGET

        # Post is idempotent on the same source and spends one weekly slot.
        for _ in range(2):
            status, data = api(
                "POST", f"sources/{highlighted_obj}/highlight", token=view_only_token
            )
            assert status == 200, data
            assert data["data"]["count"] == 1
            assert data["data"]["highlighted_by_me"] is True
            assert data["data"]["remaining"] == WEEKLY_HIGHLIGHT_BUDGET - 1

        # Spend the remaining weekly slots; the next distinct source must be rejected.
        for obj_id in obj_ids[1:WEEKLY_HIGHLIGHT_BUDGET]:
            status, data = api(
                "POST", f"sources/{obj_id}/highlight", token=view_only_token
            )
            assert status == 200, data
        assert data["data"]["remaining"] == 0

        status, data = api(
            "POST", f"sources/{extra_obj}/highlight", token=view_only_token
        )
        assert status == 400, data
        assert "Weekly highlight limit reached" in data["message"]

        # Removing a highlight frees a slot so extra_obj can be highlighted.
        status, data = api(
            "DELETE", f"sources/{obj_ids[1]}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["highlighted_by_me"] is False
        assert data["data"]["remaining"] == 1

        status, data = api(
            "POST", f"sources/{extra_obj}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["remaining"] == 0

        # highlightedOnly includes highlighted sources and excludes unhighlighted ones, with highlight metadata.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "highlightedOnly": "true", "limit": 50},
        )
        assert status == 200, data
        payload = data["data"]
        returned_objs = {i["obj_id"] for i in payload["items"]}
        assert highlighted_obj in returned_objs
        assert unhighlighted_newer_obj not in returned_objs
        assert payload["objs"][highlighted_obj]["highlight"]["count"] == 1
        assert (
            payload["objs"][highlighted_obj]["highlight"]["highlighted_by_me"] is True
        )
        assert payload["highlight_budget"]["remaining"] == 0
        assert payload["highlight_budget"]["limit"] == WEEKLY_HIGHLIGHT_BUDGET
        assert any(
            entry["obj_id"] == highlighted_obj for entry in payload["top_highlighted"]
        )

        # For-you boosts the older highlighted source ahead of the newer unhighlighted save.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"mode": "for_you", "kind": "sources_saved", "limit": 50},
        )
        assert status == 200, data
        by_obj = {
            item["obj_id"]: (idx, item)
            for idx, item in enumerate(data["data"]["items"])
        }
        assert highlighted_obj in by_obj and unhighlighted_newer_obj in by_obj
        assert by_obj[highlighted_obj][0] < by_obj[unhighlighted_newer_obj][0]
        assert by_obj[highlighted_obj][1]["reason"] == "Highlighted by 1 person"
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(SourceHighlight).where(SourceHighlight.user_id == user.id)
        )
        DBSession().commit()


def test_newsfeed_activity_kinds_auto_and_muted_origins(
    upload_data_token,
    annotation_token,
    comment_token,
    view_only_token,
    public_group,
):
    """Multi-kind selection, standalone bot checkboxes, and mutedOrigins work together."""
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 235.22,
            "dec": -23.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    human_comment = f"human_comment_{uuid.uuid4()}"
    bot_comment = f"bot_comment_{uuid.uuid4()}"
    for text in (human_comment, bot_comment):
        status, data = api(
            "POST",
            f"sources/{obj_id}/comments",
            data={"text": text, "group_ids": [public_group.id]},
            token=comment_token,
        )
        assert status == 200, data
    DBSession().execute(
        sa.update(Comment).where(Comment.text == human_comment).values(bot=False)
    )
    DBSession().commit()

    noisy_origin = f"noisy_origin_{uuid.uuid4().hex[:8]}"
    keep_origin = f"keep_origin_{uuid.uuid4().hex[:8]}"
    for origin in (noisy_origin, keep_origin):
        status, data = api(
            "POST",
            f"sources/{obj_id}/annotations",
            data={
                "origin": origin,
                "data": {"score": 0.9},
                "group_ids": [public_group.id],
            },
            token=annotation_token,
        )
        assert status == 200, data

    # Multi-kind filter returns saves and annotations, excluding comments.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"kinds": "sources_saved,annotations", "limit": 50},
    )
    assert status == 200, data
    for_obj = [i for i in data["data"]["items"] if i["obj_id"] == obj_id]
    assert {i["kind"] for i in for_obj} == {"sources_saved", "annotations"}

    # Empty kinds with no auto checkboxes returns an empty stream.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={"kinds": "", "limit": 50},
    )
    assert status == 200, data
    assert data["data"]["items"] == []

    # mutedOrigins hides annotations from the muted origin while keeping others.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={
            "kinds": "annotations",
            "mutedOrigins": noisy_origin,
            "limit": 50,
        },
    )
    assert status == 200, data
    origins = {i["detail"] for i in data["data"]["items"] if i["obj_id"] == obj_id}
    assert keep_origin in origins
    assert noisy_origin not in origins

    # includeCommentsFromBots without comments checked shows bot comments only.
    status, data = api(
        "GET",
        "newsfeed/activity",
        token=view_only_token,
        params={
            "kinds": "sources_saved",
            "includeCommentsFromBots": "true",
            "limit": 50,
        },
    )
    assert status == 200, data
    comments_seen = {
        i["detail"]
        for i in data["data"]["items"]
        if i["obj_id"] == obj_id and i["kind"] == "comments"
    }
    assert bot_comment in comments_seen
    assert human_comment not in comments_seen


def test_newsfeed_gcn_events_circex_and_widget_for_you(
    user,
    super_admin_user,
    super_admin_token,
    view_only_token,
    public_group,
):
    """GCN events & Circex notes surface in both /api/newsfeed and /api/newsfeed/activity,
    and /api/newsfeed?mode=for_you ranks highlighted sources first."""
    dateobs = datetime.now(UTC).replace(tzinfo=None)
    alias = f"GRB_{uuid.uuid4().hex[:6]}"
    circular_id = int(uuid.uuid4().int % 900_000) + 100_000
    highlighted_obj = str(uuid.uuid4())
    newer_obj = str(uuid.uuid4())

    for obj_id in (highlighted_obj, newer_obj):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 235.22,
                "dec": -23.33,
                "redshift": 0.042,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    event = GcnEvent(
        dateobs=dateobs,
        sent_by_id=super_admin_user.id,
        aliases=[alias],
        groups=[public_group],
    )
    DBSession().add(event)
    DBSession().flush()
    from skyportal.models import GcnCircular

    DBSession().add(GcnTag(dateobs=dateobs, text="GW", sent_by_id=super_admin_user.id))
    DBSession().add(
        GcnCircular(
            dateobs=dateobs,
            circular_id=circular_id,
            subject=f"{alias}: optical kilonova counterpart detected",
            submitter="Jane Doe at Caltech <jdoe@caltech.edu>",
            body=(
                "SUBJECT: ignored header\n\n"
                "We report rapid optical follow-up of a fading red counterpart."
            ),
        )
    )
    extraction = GcnEventExtraction(
        dateobs=dateobs,
        sent_by_id=super_admin_user.id,
        circular_id=circular_id,
        origin="circex",
        data={
            "classification": {"classification": "Kilonova"},
            "redshift": {"redshift": 0.031},
            "photometry": [{"bandpass": "r", "is_detection": True}],
        },
    )
    DBSession().add(extraction)
    DBSession().commit()

    try:
        # Full-page activity stream includes both GCN events and Circex notes.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kinds": "gcn_events,gcn_extractions", "limit": 50},
        )
        assert status == 200, data
        items = data["data"]["items"]
        event_items = [
            i
            for i in items
            if i["kind"] == "gcn_events" and i.get("gcn", {}).get("aliases") == [alias]
        ]
        ext_items = [
            i
            for i in items
            if i["kind"] == "gcn_extractions"
            and i.get("gcn", {}).get("circular_id") == circular_id
        ]
        assert event_items, items
        assert "GW" in event_items[0]["gcn"]["tags"]
        assert any(
            note["circular_id"] == circular_id
            for note in event_items[0]["gcn"]["extractions"]
        )
        assert ext_items, items
        assert ext_items[0]["gcn"]["extraction"]["classification"] == "Kilonova"
        assert (
            ext_items[0]["gcn"]["subject"]
            == f"{alias}: optical kilonova counterpart detected"
        )
        assert ext_items[0]["gcn"]["submitter"] == "Jane Doe at Caltech"
        assert (
            ext_items[0]["gcn"]["body"]
            == "We report rapid optical follow-up of a fading red counterpart."
        )

        # Highlight the older source and check front-page /api/newsfeed?mode=for_you.
        status, data = api(
            "POST", f"sources/{highlighted_obj}/highlight", token=view_only_token
        )
        assert status == 200, data

        status, data = api(
            "GET",
            "newsfeed",
            token=view_only_token,
            params={"numItems": 50, "mode": "for_you"},
        )
        assert status == 200, data
        wf_items = data["data"]
        assert any(
            i["type"] == "gcn_event" and i.get("gcn", {}).get("aliases") == [alias]
            for i in wf_items
        )
        assert any(
            i["type"] == "gcn_extraction"
            and i.get("gcn", {}).get("circular_id") == circular_id
            and i.get("gcn", {}).get("subject")
            == f"{alias}: optical kilonova counterpart detected"
            and i.get("gcn", {}).get("submitter") == "Jane Doe at Caltech"
            for i in wf_items
        )
        by_obj = {
            i["source_id"]: (idx, i)
            for idx, i in enumerate(wf_items)
            if i.get("source_id") in (highlighted_obj, newer_obj)
        }
        assert highlighted_obj in by_obj and newer_obj in by_obj
        assert by_obj[highlighted_obj][0] < by_obj[newer_obj][0]
        assert by_obj[highlighted_obj][1]["redshift"] == 0.042
        assert by_obj[highlighted_obj][1]["reason"] == "Highlighted by 1 person"

        # Reactions CRUD + feed enrichment.
        status, data = api(
            "POST",
            f"sources/{highlighted_obj}/reactions",
            data={"reaction": "telescope"},
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["reactions"]["telescope"] == {
            "count": 1,
            "reacted_by_me": True,
        }

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "limit": 50},
        )
        assert status == 200, data
        assert data["data"]["objs"][highlighted_obj]["reactions"]["telescope"] == {
            "count": 1,
            "reacted_by_me": True,
        }

        status, data = api(
            "DELETE",
            f"sources/{highlighted_obj}/reactions",
            params={"reaction": "telescope"},
            token=view_only_token,
        )
        assert status == 200, data
        assert "telescope" not in data["data"]["reactions"]
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(SourceReaction).where(SourceReaction.user_id == user.id)
        )
        DBSession().execute(
            sa.delete(SourceHighlight).where(SourceHighlight.user_id == user.id)
        )
        DBSession().execute(
            sa.delete(GcnCircular).where(GcnCircular.circular_id == circular_id)
        )
        DBSession().execute(
            sa.delete(GcnEventExtraction).where(GcnEventExtraction.dateobs == dateobs)
        )
        DBSession().execute(sa.delete(GcnTag).where(GcnTag.dateobs == dateobs))
        DBSession().execute(sa.delete(GcnEvent).where(GcnEvent.dateobs == dateobs))
        DBSession().commit()


def test_parse_tns_astronotes_index_html():
    from skyportal.utils.astronotes import parse_tns_astronotes_index_html

    sample_html = """
    <div id="note-2026-396" class="note note-public" note-id="2026-396">
      <div class="note-header">
        <a class="note-link" href="/astronotes/astronote/2026-396">2026-396</a>
        <a class="note-type-link">Object/s-Discovery/Classification</a>
        <span class="note-lastmodified">2026-12-19 13:47:07</span>
      </div>
      <div class="note-title">AT 2026aoeh: a candidate fading infrared transient</div>
      <div class="note-coauthors">Chulmin Pyo (AI3 Discovery)</div>
      <div class="note-keywords">
        <a class="link-keyword">Time-domain</a>
        <a class="link-keyword">Infra-Red</a>
      </div>
      <div class="note-objects">
        <a class="link-object" href="/object/2026aoeh">
          <span class="object-tooltip-link">2026aoeh</span>
        </a>
      </div>
      <div class="note-abstract">We report a fading infrared transient associated with AT 2026aoeh.</div>
    </div>
    """
    notes = parse_tns_astronotes_index_html(sample_html)
    assert len(notes) == 1
    note = notes[0]
    assert note["astronote_id"] == "2026-396"
    assert note["url"] == "https://www.wis-tns.org/astronotes/astronote/2026-396"
    assert note["title"] == "AT 2026aoeh: a candidate fading infrared transient"
    assert note["note_type"] == "Object/s-Discovery/Classification"
    assert note["authors"] == "Chulmin Pyo (AI3 Discovery)"
    assert note["keywords"] == ["Time-domain", "Infra-Red"]
    assert note["related_tns_names"] == ["2026aoeh"]
    assert note["released_at"] == datetime(2026, 12, 19, 13, 47, 7)
    assert "fading infrared transient" in note["abstract"]

    # Sidebar sections ("Most Viewed" and "Recent Released Tools") must be ignored
    # by both the lxml parser and the stdlib HTMLParser fallback.
    from skyportal.utils.astronotes import _TNSAstroNoteIndexFallbackParser

    full_page_html = f"""
    <div id="astronotoes-main">
      <div id="notes-wrapper">
        {sample_html}
      </div>
    </div>
    <div id="most-viewd">
      <div id="most-viewd-notes-wrapper">
        <div id="note-2023-136" class="note" note-id="2023-136">
          <img src="/logo.png" />
          <a class="note-link" href="/astronotes/astronote/2023-136">AstroNote 2023-136</a>
          <div class="note-title">Early multiband light curve of SN 2023ixf</div>
          <span class="note-lastmodified">2023-05-23</span>
        </div>
      </div>
    </div>
    <div id="tech-pub">
      <div id="tech-pub-notes-wrapper">
        <div id="note-2026-260" class="note" note-id="2026-260">
          <a class="note-link" href="/astronotes/astronote/2026-260">2026-260</a>
          <div class="note-title">Automated host galaxy associations for TNS objects</div>
          <span class="note-lastmodified">2026-08-31</span>
        </div>
      </div>
    </div>
    """
    lxml_ids = [
        n["astronote_id"] for n in parse_tns_astronotes_index_html(full_page_html)
    ]
    assert lxml_ids == ["2026-396"]

    fallback = _TNSAstroNoteIndexFallbackParser("https://www.wis-tns.org")
    fallback.feed(full_page_html)
    assert [n["astronote_id"] for n in fallback.notes] == ["2026-396"]

    # Detail page parser extracts full abstract & authors cleanly (both lxml & fallback).
    from skyportal.utils.astronotes import (
        _TNSAstroNoteDetailFallbackParser,
        parse_tns_astronote_detail_html,
    )

    detail_html = """
    <div class="note-coauthors"><span class="note-top-title">Authors: </span>Daniel Yoo (Princeton University)</div>
    <div class="note-abstract">
      <span class="note-top-title">Abstract: </span>
      <div class="abstract-wraapper">All four appeared between 2026 November 6 and December 1.<br>Deeper spectroscopy is encouraged.</div>
    </div>
    """
    parsed_detail = parse_tns_astronote_detail_html(detail_html)
    assert parsed_detail["authors"] == "Daniel Yoo (Princeton University)"
    assert parsed_detail["abstract"] == (
        "All four appeared between 2026 November 6 and December 1. "
        "Deeper spectroscopy is encouraged."
    )
    fb_detail = _TNSAstroNoteDetailFallbackParser()
    fb_detail.feed(detail_html)
    assert fb_detail.authors == parsed_detail["authors"]
    assert fb_detail.abstract == parsed_detail["abstract"]


def test_newsfeed_tns_astronotes_crosslink(
    public_group, upload_data_token, view_only_token
):
    from skyportal.models import Obj, TNSAstroNote
    from skyportal.utils.astronotes import upsert_tns_astronotes

    obj_id = str(uuid.uuid4())
    tns_bare = f"2026{uuid.uuid4().hex[:4]}"
    an_id = f"2026-{uuid.uuid4().int % 80000 + 1000}"

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 215.2,
            "dec": 32.4,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    try:
        DBSession().execute(
            sa.update(Obj).where(Obj.id == obj_id).values(tns_name=f"AT {tns_bare}")
        )
        DBSession().commit()

        now = datetime.now(UTC).replace(tzinfo=None)
        count = upsert_tns_astronotes(
            [
                {
                    "astronote_id": an_id,
                    "url": f"https://www.wis-tns.org/astronotes/astronote/{an_id}",
                    "title": f"AT {tns_bare}: rapid blue transient",
                    "note_type": "Object/s-Discovery/Classification",
                    "authors": "Test Team",
                    "abstract": "Fast optical rise detected.",
                    "keywords": ["Transient", "Optical"],
                    "related_tns_names": [tns_bare],
                    "released_at": now,
                }
            ],
            session=DBSession(),
        )
        assert count == 1

        # A subsequent index poll carrying a truncated ellipsis snippet must not
        # overwrite the fuller abstract/authors already stored.
        upsert_tns_astronotes(
            [
                {
                    "astronote_id": an_id,
                    "url": f"https://www.wis-tns.org/astronotes/astronote/{an_id}",
                    "title": f"AT {tns_bare}: rapid blue transient",
                    "note_type": "Object/s-Discovery/Classification",
                    "authors": "Test…",
                    "abstract": "Fast optical…",
                    "keywords": ["Transient", "Optical"],
                    "related_tns_names": [tns_bare],
                    "released_at": now,
                }
            ],
            session=DBSession(),
        )
        stored = DBSession().scalar(
            sa.select(TNSAstroNote).where(TNSAstroNote.astronote_id == an_id)
        )
        assert stored.abstract == "Fast optical rise detected."
        assert stored.authors == "Test Team"

        # Full-page activity feed cross-links to Obj.tns_name.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "tns_astronotes", "limit": 20},
        )
        assert status == 200, data
        items = data["data"]["items"]
        matched_items = [
            i for i in items if i.get("astronote", {}).get("astronote_id") == an_id
        ]
        assert len(matched_items) == 1
        item = matched_items[0]
        assert item["obj_id"] == obj_id
        assert item["astronote"]["matched_objs"] == [
            {"obj_id": obj_id, "tns_name": f"AT {tns_bare}"}
        ]
        assert obj_id in data["data"]["objs"]

        # Front-page NewsFeed widget includes TNS AstroNotes in both latest and for_you.
        status, data = api(
            "GET",
            "newsfeed",
            token=view_only_token,
            params={"numItems": 50, "mode": "for_you"},
        )
        assert status == 200, data
        widget_matches = [
            i
            for i in data["data"]
            if i["type"] == "tns_astronote"
            and i.get("astronote", {}).get("astronote_id") == an_id
        ]
        assert len(widget_matches) == 1
        assert widget_matches[0]["source_id"] == obj_id
        assert widget_matches[0]["reason"] == "TNS AstroNote for a tracked source"

        # A years-old AstroNote (e.g. from an earlier scrape) must not surface in For you.
        old_an_id = f"2023-{uuid.uuid4().int % 80000 + 1000}"
        old_ts = now - timedelta(days=365 * 3)
        upsert_tns_astronotes(
            [
                {
                    "astronote_id": old_an_id,
                    "url": f"https://www.wis-tns.org/astronotes/astronote/{old_an_id}",
                    "title": f"AT {tns_bare}: old sidebar note",
                    "note_type": "Object/s-Discovery/Classification",
                    "authors": "Old Team",
                    "abstract": "Published years ago.",
                    "keywords": ["Supernova"],
                    "related_tns_names": [tns_bare],
                    "released_at": old_ts,
                }
            ],
            session=DBSession(),
        )
        try:
            status, data = api(
                "GET",
                "newsfeed/activity",
                token=view_only_token,
                params={"kind": "tns_astronotes", "mode": "for_you", "limit": 50},
            )
            assert status == 200, data
            seen_ids = {
                i.get("astronote", {}).get("astronote_id")
                for i in data["data"]["items"]
            }
            assert an_id in seen_ids
            assert old_an_id not in seen_ids

            status, data = api(
                "GET",
                "newsfeed",
                token=view_only_token,
                params={"numItems": 50, "mode": "for_you"},
            )
            assert status == 200, data
            widget_ids = {
                i.get("astronote", {}).get("astronote_id")
                for i in data["data"]
                if i["type"] == "tns_astronote"
            }
            assert an_id in widget_ids
            assert old_an_id not in widget_ids
        finally:
            DBSession().rollback()
            DBSession().execute(
                sa.delete(TNSAstroNote).where(TNSAstroNote.astronote_id == old_an_id)
            )
            DBSession().commit()
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(TNSAstroNote).where(TNSAstroNote.astronote_id == an_id)
        )
        DBSession().commit()


def test_ml_disagreement_helpers():
    from skyportal.utils.calculations import downsample_spectrum
    from skyportal.utils.embedding_store import parse_vector
    from skyportal.utils.similarity import normalize_class_key

    assert normalize_class_key("SN Ia-91T") == "ia 91t"
    assert normalize_class_key("Type Ia_91T") == "ia 91t"
    assert normalize_class_key("Ia-02cx like") == "ia 02cx"
    assert normalize_class_key("Nova-like") == "nova like"

    pts = downsample_spectrum([4000, 5000, 6000], [10.0, 20.0, 15.0])
    assert pts == [[4000.0, 0.0], [5000.0, 1.0], [6000.0, 0.5]]
    assert parse_vector("[0.1, 0.2, 0.3]") == [0.1, 0.2, 0.3]


def test_newsfeed_ml_disagreement_and_early_spotter_payoff(
    public_group, upload_data_token, view_only_token, super_admin_token, user
):
    from skyportal.models import SourceHighlight, SourceReaction

    clash_obj = str(uuid.uuid4())
    compat_obj = str(uuid.uuid4())

    for oid in (clash_obj, compat_obj):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": oid,
                "ra": 180.0,
                "dec": 20.0,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data

    mini_hierarchy = {
        "class": "Transient",
        "subclasses": [
            {
                "class": "Supernova",
                "subclasses": [
                    {"class": "Ia", "subclasses": [{"class": "Ia-91T"}]},
                    {"class": "II"},
                ],
            },
            {"class": "TDE"},
        ],
    }
    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": f"ml disagreement taxonomy {uuid.uuid4()}",
            "hierarchy": mini_hierarchy,
            "group_ids": [public_group.id],
            "provenance": "test",
            "version": "1.0",
            "isLatest": True,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    tax_id = data["data"]["taxonomy_id"]

    try:
        # Incompatible high-confidence ML predictions on clash_obj (Ia vs TDE).
        for cls_name, prob in (("Ia", 0.91), ("TDE", 0.84)):
            status, data = api(
                "POST",
                "classification",
                data={
                    "obj_id": clash_obj,
                    "classification": cls_name,
                    "taxonomy_id": tax_id,
                    "probability": prob,
                    "ml": True,
                    "group_ids": [public_group.id],
                },
                token=super_admin_token,
            )
            assert status == 200, data

        # Compatible parent/child ML predictions on compat_obj (Supernova & Ia-91T).
        for cls_name, prob in (("Supernova", 0.95), ("Ia-91T", 0.88)):
            status, data = api(
                "POST",
                "classification",
                data={
                    "obj_id": compat_obj,
                    "classification": cls_name,
                    "taxonomy_id": tax_id,
                    "probability": prob,
                    "ml": True,
                    "group_ids": [public_group.id],
                },
                token=super_admin_token,
            )
            assert status == 200, data

        # disagreementOnly returns clash_obj and excludes compat_obj.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={
                "kind": "sources_saved",
                "disagreementOnly": "true",
                "limit": 50,
            },
        )
        assert status == 200, data
        returned_objs = {item["obj_id"] for item in data["data"]["items"]}
        assert clash_obj in returned_objs
        assert compat_obj not in returned_objs
        dis = data["data"]["objs"][clash_obj]["ml_disagreement"]
        assert dis["classes"] == ["Ia", "TDE"]
        assert dis["needs_human"] is True
        assert dis["tier"] == "wild_1"

        # For-you mode boosts the ML clash with an explicit reason.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "mode": "for_you", "limit": 50},
        )
        assert status == 200, data
        clash_item = next(i for i in data["data"]["items"] if i["obj_id"] == clash_obj)
        assert clash_item["reason"] == "ML models disagree: Ia vs TDE"

        # Closed-loop Early Spotter payoff: highlight clash_obj, then classify it as a human.
        status, data = api(
            "POST",
            f"sources/{clash_obj}/highlight",
            token=view_only_token,
        )
        assert status == 200, data

        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": clash_obj,
                "classification": "TDE",
                "taxonomy_id": tax_id,
                "probability": 1.0,
                "ml": False,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "limit": 20},
        )
        assert status == 200, data
        spotter_hits = [
            h for h in data["data"]["early_spotter"] if h["obj_id"] == clash_obj
        ]
        assert len(spotter_hits) == 1
        assert spotter_hits[0]["new_classification"] == "TDE"
        assert spotter_hits[0]["first_highlighter"] is True
        assert spotter_hits[0]["via"] == "highlight"
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(SourceReaction).where(SourceReaction.user_id == user.id)
        )
        DBSession().execute(
            sa.delete(SourceHighlight).where(SourceHighlight.user_id == user.id)
        )
        DBSession().commit()


def test_chocolate_bet_preset_and_grading_helpers():
    from tdtax import taxonomy

    from skyportal.utils.similarity import normalized_class_lineages
    from skyportal.utils.source_predictions import (
        infer_prediction_preset,
        prediction_matches_classification,
    )

    assert infer_prediction_preset(180.0, 40.0, ml_classes=["TDE"]) == "nuclear"
    assert infer_prediction_preset(180.0, 40.0, is_gcn_linked=True) == "fast"
    assert infer_prediction_preset(266.4, -29.0) == "variable"  # Galactic center
    assert infer_prediction_preset(180.0, 40.0) == "extragalactic"

    assert prediction_matches_classification("SN Ia", "Ia-91T") is True
    assert prediction_matches_classification("SN II", "II-P") is True
    assert prediction_matches_classification("SN Ib/c", "Ic-BL") is True
    assert prediction_matches_classification("CV", "Dwarf Nova") is True
    assert prediction_matches_classification("Nova", "Supernova") is False
    assert prediction_matches_classification("Nova", "Dwarf Nova") is False
    assert prediction_matches_classification("Nova", "Classical Nova") is True
    assert prediction_matches_classification("Other", "LBV") is True
    assert prediction_matches_classification("Other", "SN Ia") is False

    lineages = normalized_class_lineages([taxonomy])
    assert prediction_matches_classification("CV", "Ia", lineages) is False
    assert prediction_matches_classification("CV", "U Gem", lineages) is True
    assert prediction_matches_classification("SN Ia", "Supernova", lineages) is None


def test_newsfeed_chocolate_bets_lifecycle(
    public_group,
    upload_data_token,
    view_only_token,
    view_only_token_two_groups,
    super_admin_token,
    user,
):
    from skyportal.models import SourcePrediction

    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 195.0,
            "dec": 35.0,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": f"chocolate bet taxonomy {uuid.uuid4()}",
            "hierarchy": {
                "class": "Transient",
                "subclasses": [
                    {
                        "class": "Supernova",
                        "subclasses": [
                            {"class": "Ia", "subclasses": [{"class": "Ia-91T"}]},
                            {"class": "II"},
                        ],
                    },
                    {"class": "TDE"},
                ],
            },
            "group_ids": [public_group.id],
            "provenance": "test",
            "version": "1.0",
            "isLatest": True,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    tax_id = data["data"]["taxonomy_id"]

    try:
        # Place a bet as `user` and update it before classification.
        status, data = api(
            "POST",
            f"sources/{obj_id}/prediction",
            data={"prediction": "TDE"},
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["prediction"]["my_prediction"] == "TDE"
        assert data["data"]["prediction"]["counts"] == {"TDE": 1}

        status, data = api(
            "POST",
            f"sources/{obj_id}/prediction",
            data={"prediction": "SN Ia"},
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["prediction"]["my_prediction"] == "SN Ia"
        assert data["data"]["prediction"]["counts"] == {"SN Ia": 1}

        # Another user who has NOT bet sees total=1 but hidden counts (anti-bias).
        status, data = api(
            "GET",
            f"sources/{obj_id}/prediction",
            token=view_only_token_two_groups,
        )
        assert status == 200, data
        assert data["data"]["prediction"]["total"] == 1
        assert data["data"]["prediction"]["my_prediction"] is None
        assert data["data"]["prediction"]["counts"] is None

        # Human classification arrives -> locks betting and grades SN Ia as winning on Ia-91T.
        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": obj_id,
                "classification": "Ia-91T",
                "taxonomy_id": tax_id,
                "probability": 1.0,
                "ml": False,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

        # Betting and withdrawal are now closed.
        status, _ = api(
            "POST",
            f"sources/{obj_id}/prediction",
            data={"prediction": "SN II"},
            token=view_only_token_two_groups,
        )
        assert status == 400
        status, _ = api(
            "DELETE",
            f"sources/{obj_id}/prediction",
            token=view_only_token,
        )
        assert status == 400

        # News feed activity reflects resolved win & payoff card.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kind": "sources_saved", "limit": 20},
        )
        assert status == 200, data
        pred = data["data"]["objs"][obj_id]["prediction"]
        assert pred["closed"] is True
        assert pred["my_prediction"] == "SN Ia"
        assert pred["my_won"] is True
        assert pred["actual_classification"] == "Ia-91T"
        assert data["data"]["prediction_payoffs"]["wins"] >= 1
        assert any(
            r["obj_id"] == obj_id and r["won"] is True
            for r in data["data"]["prediction_payoffs"]["resolved"]
        )

        # TopContributors predictors leaderboard includes the winning user.
        status, data = api(
            "GET",
            "internal/top_contributors",
            params={"mode": "predictors"},
            token=view_only_token,
        )
        assert status == 200, data
        by_uid = {row["author"]["id"]: row for row in data["data"]}
        assert user.id in by_uid
        assert by_uid[user.id]["wins"] >= 1
        assert by_uid[user.id]["resolved"] >= 1
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(SourcePrediction).where(SourcePrediction.obj_id == obj_id)
        )
        DBSession().commit()


def test_newsfeed_astronote_and_gcn_highlights(
    super_admin_user,
    view_only_token,
    public_group,
):
    """AstroNotes and GCN events can be highlighted directly, share the weekly
    budget, boost in For you, filter via highlightedOnly, and appear in
    top_highlighted with their own links."""
    an_id = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    other_an_id = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    while other_an_id == an_id:
        other_an_id = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    dateobs = now - timedelta(seconds=int(uuid.uuid4().int % 300) + 1)
    alias = f"GRB_{uuid.uuid4().hex[:6]}"
    an_url = f"https://www.wis-tns.org/astronotes/astronote/{an_id}"

    note = TNSAstroNote(
        astronote_id=an_id,
        url=an_url,
        title="First SEDM-FTW AstroNote",
        note_type="Object/s-Discovery/Classification",
        authors="A. Astronomer",
        abstract="Automated classification of rapid transients.",
        released_at=now,
    )
    other_note = TNSAstroNote(
        astronote_id=other_an_id,
        url=f"https://www.wis-tns.org/astronotes/astronote/{other_an_id}",
        title="Un-highlighted AstroNote",
        note_type="General",
        authors="B. Observer",
        abstract="Routine notice.",
        released_at=now,
    )
    event = GcnEvent(
        dateobs=dateobs,
        sent_by_id=super_admin_user.id,
        aliases=[alias],
        groups=[public_group],
    )
    DBSession().add_all([note, other_note, event])
    DBSession().commit()

    dateobs_iso = dateobs.isoformat()
    try:
        # Highlight the AstroNote directly.
        status, data = api(
            "POST", f"astronotes/{an_id}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["astronote_id"] == an_id
        assert data["data"]["count"] == 1
        assert data["data"]["highlighted_by_me"] is True
        after_an_remaining = data["data"]["remaining"]

        status, data = api(
            "GET", f"astronotes/{an_id}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["count"] == 1
        assert data["data"]["highlighted_by_me"] is True
        assert len(data["data"]["users"]) == 1

        # Highlight the GCN event — shares the same weekly highlight budget.
        status, data = api(
            "POST", f"gcn_event/{dateobs_iso}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["dateobs"] == dateobs_iso
        assert data["data"]["count"] == 1
        assert data["data"]["highlighted_by_me"] is True
        assert data["data"]["remaining"] == max(after_an_remaining - 1, 0)

        status, data = api(
            "GET", f"gcn_event/{dateobs_iso}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["count"] == 1
        assert data["data"]["highlighted_by_me"] is True
        assert len(data["data"]["users"]) == 1

        # News feed activity attaches highlight payloads, boosts in For you,
        # and lists both in top_highlighted with AstroNote/GCN metadata.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={
                "kinds": "tns_astronotes,gcn_events",
                "mode": "for_you",
                "limit": 50,
            },
        )
        assert status == 200, data
        payload = data["data"]
        top = payload.get("top_highlighted") or []
        an_top = [
            entry
            for entry in top
            if entry.get("kind") == "astronote" and entry.get("astronote_id") == an_id
        ]
        gcn_top = [
            entry
            for entry in top
            if entry.get("kind") == "gcn" and entry.get("dateobs") == dateobs_iso
        ]
        assert an_top and an_top[0]["url"] == an_url
        assert an_top[0]["label"] == f"AstroNote {an_id}"
        assert gcn_top and gcn_top[0]["label"] == alias

        an_items = [
            i
            for i in payload["items"]
            if i["kind"] == "tns_astronotes"
            and i.get("astronote", {}).get("astronote_id") == an_id
        ]
        gcn_items = [
            i
            for i in payload["items"]
            if i["kind"] == "gcn_events" and i.get("gcn", {}).get("aliases") == [alias]
        ]
        assert an_items
        assert an_items[0]["astronote"]["highlight"]["count"] == 1
        assert an_items[0]["astronote"]["highlight"]["highlighted_by_me"] is True
        assert an_items[0]["reason"] == "Highlighted by 1 person"
        assert gcn_items
        assert gcn_items[0]["gcn"]["highlight"]["count"] == 1
        assert gcn_items[0]["gcn"]["highlight"]["highlighted_by_me"] is True
        assert gcn_items[0]["reason"] == "Highlighted by 1 person"

        # highlightedOnly=true keeps the highlighted AstroNote & GCN event and
        # excludes the un-highlighted AstroNote.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={
                "kinds": "tns_astronotes,gcn_events",
                "highlightedOnly": "true",
                "limit": 50,
            },
        )
        assert status == 200, data
        hl_an_ids = {
            i["astronote"]["astronote_id"]
            for i in data["data"]["items"]
            if i["kind"] == "tns_astronotes"
        }
        hl_gcn_aliases = {
            tuple(i["gcn"]["aliases"])
            for i in data["data"]["items"]
            if i["kind"] == "gcn_events"
        }
        assert an_id in hl_an_ids
        assert other_an_id not in hl_an_ids
        assert (alias,) in hl_gcn_aliases

        # Removing both highlights frees both weekly slots.
        status, data = api(
            "DELETE", f"astronotes/{an_id}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["count"] == 0
        assert data["data"]["highlighted_by_me"] is False

        status, data = api(
            "DELETE", f"gcn_event/{dateobs_iso}/highlight", token=view_only_token
        )
        assert status == 200, data
        assert data["data"]["count"] == 0
        assert data["data"]["highlighted_by_me"] is False
        assert data["data"]["remaining"] == min(
            after_an_remaining + 1, WEEKLY_HIGHLIGHT_BUDGET
        )
    finally:
        DBSession().rollback()
        DBSession().execute(
            sa.delete(AstroNoteHighlight).where(
                AstroNoteHighlight.astronote_id.in_([an_id, other_an_id])
            )
        )
        DBSession().execute(
            sa.delete(GcnEventHighlight).where(GcnEventHighlight.dateobs == dateobs)
        )
        DBSession().execute(
            sa.delete(TNSAstroNote).where(
                TNSAstroNote.astronote_id.in_([an_id, other_an_id])
            )
        )
        DBSession().execute(sa.delete(GcnEvent).where(GcnEvent.dateobs == dateobs))
        DBSession().commit()


def test_newsfeed_impressions_demote_seen_and_reset_on_new_activity(
    user,
    super_admin_token,
    view_only_token,
    public_group,
):
    """Scroll-past impressions demote already-seen items in For you while
    keeping Latest chronological and resurfacing items when new activity lands."""
    unseen_obj = str(uuid.uuid4())
    seen_obj = str(uuid.uuid4())
    for obj_id in (unseen_obj, seen_obj):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 210.1,
                "dec": 15.2,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    unseen_an = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    seen_an = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    while seen_an == unseen_an:
        seen_an = f"2026-{uuid.uuid4().int % 80000 + 10000}"
    now = datetime.now(UTC).replace(tzinfo=None)
    DBSession().add_all(
        [
            TNSAstroNote(
                astronote_id=unseen_an,
                url=f"https://www.wis-tns.org/astronotes/astronote/{unseen_an}",
                title="Older unseen AstroNote",
                note_type="General",
                released_at=now - timedelta(minutes=2),
                created_at=now - timedelta(minutes=2),
            ),
            TNSAstroNote(
                astronote_id=seen_an,
                url=f"https://www.wis-tns.org/astronotes/astronote/{seen_an}",
                title="Newer seen AstroNote",
                note_type="General",
                released_at=now - timedelta(seconds=5),
                created_at=now - timedelta(seconds=5),
            ),
        ]
    )
    DBSession().commit()

    try:
        # Invalid payload rejected cleanly.
        status, _ = api(
            "POST",
            "newsfeed/impressions",
            data={"items": "not-a-list"},
            token=view_only_token,
        )
        assert status == 400

        # Record scroll-past impressions on the newer source and newer AstroNote.
        status, data = api(
            "POST",
            "newsfeed/impressions",
            data={
                "items": [
                    {"key": f"source:{seen_obj}", "dwell_ms": 2200},
                    {"key": f"astronote:{seen_an}", "dwell_ms": 4800},
                    {"key": "invalid:ignored", "dwell_ms": 5000},
                ]
            },
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["recorded"] == 2

        # Same-session duplicate updates max dwell without double-counting.
        status, data = api(
            "POST",
            "newsfeed/impressions",
            data={"items": [{"key": f"source:{seen_obj}", "dwell_ms": 5100}]},
            token=view_only_token,
        )
        assert status == 200, data
        DBSession().expire_all()
        stored = DBSession().scalar(
            sa.select(User.preferences).where(User.id == user.id)
        )
        impressions = (stored or {}).get("newsFeedImpressions") or {}
        assert impressions[f"source:{seen_obj}"]["count"] == 1
        assert impressions[f"source:{seen_obj}"]["dwell_ms"] == 5100

        # For you ranks the unseen source and unseen AstroNote above the seen ones.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kinds": "sources_saved", "mode": "for_you", "limit": 50},
        )
        assert status == 200, data
        src_pos = {
            i["obj_id"]: idx
            for idx, i in enumerate(data["data"]["items"])
            if i["obj_id"] in (unseen_obj, seen_obj)
        }
        assert unseen_obj in src_pos and seen_obj in src_pos
        assert src_pos[unseen_obj] < src_pos[seen_obj]

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kinds": "tns_astronotes", "mode": "for_you", "limit": 50},
        )
        assert status == 200, data
        an_pos = {
            i["astronote"]["astronote_id"]: idx
            for idx, i in enumerate(data["data"]["items"])
            if i.get("astronote")
            and i["astronote"]["astronote_id"] in (unseen_an, seen_an)
        }
        assert unseen_an in an_pos and seen_an in an_pos
        assert an_pos[unseen_an] < an_pos[seen_an]

        # Latest mode stays strictly chronological regardless of impressions.
        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kinds": "tns_astronotes", "mode": "latest", "limit": 50},
        )
        assert status == 200, data
        latest_an_pos = {
            i["astronote"]["astronote_id"]: idx
            for idx, i in enumerate(data["data"]["items"])
            if i.get("astronote")
            and i["astronote"]["astronote_id"] in (unseen_an, seen_an)
        }
        assert latest_an_pos[seen_an] < latest_an_pos[unseen_an]

        # New activity arriving after the impression resets the seen penalty.
        status, data = api(
            "POST",
            f"sources/{seen_obj}/comments",
            data={"text": "Fresh spectrum just arrived!"},
            token=super_admin_token,
        )
        assert status == 200, data
        DBSession().execute(
            sa.update(Comment).where(Comment.obj_id == seen_obj).values(bot=False)
        )
        DBSession().commit()

        status, data = api(
            "GET",
            "newsfeed/activity",
            token=view_only_token,
            params={"kinds": "comments", "mode": "for_you", "limit": 50},
        )
        assert status == 200, data
        fresh_items = [
            i
            for i in data["data"]["items"]
            if i["kind"] == "comments" and i["obj_id"] == seen_obj
        ]
        assert fresh_items
        assert fresh_items[0]["reason"] == "New since you saw it"
    finally:
        DBSession().rollback()
        db_user = DBSession().get(User, user.id)
        if db_user is not None and isinstance(db_user.preferences, dict):
            prefs = dict(db_user.preferences)
            prefs.pop("newsFeedImpressions", None)
            db_user.preferences = prefs
        DBSession().execute(
            sa.delete(TNSAstroNote).where(
                TNSAstroNote.astronote_id.in_([unseen_an, seen_an])
            )
        )
        DBSession().commit()


def test_newsfeed_guided_tour_briefing_and_audio(
    public_group,
    super_admin_token,
    view_only_token,
    ztf_camera,
):
    """POST /api/newsfeed/briefing builds structured guided-tour beats enriched
    with photometry trends and never speaks raw 18-digit LSST IDs aloud."""
    from skyportal.handlers.api.news_feed import (
        _parse_briefing_json,
        _photometry_trend_text,
    )

    lsst_id = f"169984823{uuid.uuid4().int % 10**9:09d}"
    status, data = api(
        "POST",
        "sources",
        data={
            "id": lsst_id,
            "ra": 180.5,
            "dec": 22.1,
            "redshift": 0.045,
            "group_ids": [public_group.id],
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": lsst_id,
            "instrument_id": ztf_camera.id,
            "mjd": [60500.0, 60503.0],
            "mag": [19.6, 18.4],
            "magerr": [0.05, 0.04],
            "limiting_mag": [20.5, 20.5],
            "magsys": "ab",
            "filter": "ztfr",
            "group_ids": [public_group.id],
        },
        token=super_admin_token,
    )
    assert status == 200, data

    # Rejects empty items cleanly.
    status, _ = api(
        "POST",
        "newsfeed/briefing",
        data={"mode": "for_you", "items": []},
        token=view_only_token,
    )
    assert status == 400

    # Generates structured tour beats (fallback when no LLM key in test env).
    status, data = api(
        "POST",
        "newsfeed/briefing",
        data={
            "mode": "for_you",
            "items": [
                {
                    "key": f"source:{lsst_id}",
                    "kind": "sources_saved",
                    "obj_id": lsst_id,
                    "reason": "Highlighted by 2 people",
                },
                {
                    "key": "astronote:2026-386",
                    "kind": "tns_astronotes",
                    "astronote_id": "2026-386",
                    "title": "Four blue transients in Roman WFI commissioning images",
                },
            ],
        },
        token=view_only_token,
    )
    assert status == 200, data
    payload = data["data"]
    assert payload["mode"] in ("llm", "fallback")
    assert payload["beats"][0]["key"] is None
    assert len(payload["beats"]) >= 3
    src_beat = next(
        (b for b in payload["beats"] if b["key"] == f"source:{lsst_id}"), None
    )
    assert src_beat is not None
    assert lsst_id not in src_beat["spoken"]
    assert "brightened" in src_beat["spoken"]

    # Audio endpoint rejects blank text and returns 503 when TTS is unconfigured.
    status, _ = api(
        "POST",
        "newsfeed/briefing/audio",
        data={"text": ""},
        token=view_only_token,
    )
    assert status == 400
    status, _ = api(
        "POST",
        "newsfeed/briefing/audio",
        data={"text": "Quick astronomy update."},
        token=view_only_token,
    )
    assert status == 503

    # Unit checks for LLM JSON parsing (code fences, key validation, ID scrubbing).
    parsed = _parse_briefing_json(
        f'```json\n{{"title": "Morning tour", "beats": ['
        f'{{"key": null, "headline": "Overview", "spoken": "Quiet night overall."}}, '
        f'{{"key": "source:{lsst_id}", "headline": "Rising candidate", '
        f'"spoken": "Check out {lsst_id} brightening fast."}}, '
        f'{{"key": "source:not_in_feed", "headline": "Bogus key", "spoken": "Extra note."}}'
        f"]}}\n```",
        {f"source:{lsst_id}"},
    )
    assert parsed is not None
    assert parsed["title"] == "Morning tour"
    assert len(parsed["beats"]) == 3
    assert lsst_id not in parsed["beats"][1]["spoken"]
    assert "LSST" in parsed["beats"][1]["spoken"]
    assert parsed["beats"][2]["key"] is None
    assert "faded" in _photometry_trend_text(
        [(60500.0, 18.0, "ztfr"), (60504.0, 19.1, "ztfr")]
    )
