import uuid

import requests
import sqlalchemy as sa
from tdtax import __version__, taxonomy

from skyportal.model_util import create_token, delete_token
from skyportal.models import Comment, DBSession, Role, Source, Spectrum, User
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
