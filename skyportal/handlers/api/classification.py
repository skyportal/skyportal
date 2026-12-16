from typing import Annotated

import arrow
import sqlalchemy as sa
from marshmallow.exceptions import ValidationError
from pydantic import Field
from skyportal_py_models.classifications import (
    ClassificationDeleteBody,
    ClassificationGetQuery,
    ClassificationPostBody,
    ClassificationPutBody,
    ClassificationVotePostBody,
    ObjClassificationGetQuery,
    ObjClassificationQueryGetQuery,
)
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ...models import (
    Classification,
    ClassificationEdit,
    ClassificationVote,
    Group,
    Obj,
    SuperObj,
    Taxonomy,
    User,
)
from ...utils.data_access import auto_classification_publishing_async
from ...utils.sync_marker import (
    SyncMarkerRefused,
    assert_marker_scoped_to_link,
    expect_marker_kind,
    refuse_own_marker,
    reject_edit_on_copy,
    require_bot_for_marker,
    resolve_sync_bot_link,
)
from ..base import BaseHandler
from .followup_request import withdraw_classified_requests
from .source_labels import add_source_labels

_, cfg = load_env()
log = make_log("api/classification")

MAX_CLASSIFICATIONS_PER_PAGE = 500


async def post_classification(data, user_id, session):
    """Post classification to database (async).

    data : dict
        Classification dictionary
    user_id : int
        SkyPortal ID of User posting the Classification
    session : sqlalchemy.ext.asyncio.AsyncSession
        Async database session for this transaction
    """

    user = await session.scalar(sa.select(User).where(User.id == user_id))
    obj_id = data["obj_id"]

    obj = await session.scalar(
        Obj.select(session.user_or_token).where(Obj.id == obj_id)
    )
    if obj is None:
        raise ValueError(f"Cannot find object with ID {obj_id}.")

    group_ids = data.pop("group_ids", [])
    if not isinstance(group_ids, list) or len(group_ids) == 0:
        public_group = await session.scalar(
            sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
        )
        if public_group is None:
            raise ValueError(
                f'No group_ids were specified and the public group "{cfg["misc.public_group_name"]}" does not exist. Cannot post classification'
            )
        group_ids = [public_group]

    origin = data.get("origin")

    ml = data.get("ml", False)
    if ml in [True, "True", "t", "true"]:
        ml = True
    elif ml in [False, "False", "f", "false"]:
        ml = False
    else:
        raise ValueError(
            f"If provided, ml must be one of True, False, 'True', 'False', 't', 'f', 'true', 'false' (got {ml})"
        )

    taxonomy_id = data["taxonomy_id"]
    taxonomy = await session.scalar(
        Taxonomy.select(session.user_or_token).where(Taxonomy.id == taxonomy_id)
    )
    if taxonomy is None:
        raise ValueError(f"Cannot find a taxonomy with ID: {taxonomy_id}.")

    def allowed_classes(hierarchy):
        if "class" in hierarchy:
            yield hierarchy["class"]
        if "subclasses" in hierarchy:
            for item in hierarchy.get("subclasses", []):
                yield from allowed_classes(item)

    if data["classification"] not in allowed_classes(taxonomy.hierarchy):
        raise ValueError(
            f"That classification ({data['classification']}) "
            "is not in the allowed classes for the chosen "
            f"taxonomy (id={taxonomy_id}"
        )

    probability = data.get("probability")
    if probability is not None:
        if probability < 0 or probability > 1:
            raise ValueError(
                f"That probability ({probability}) is outside "
                "the allowable range (0-1)."
            )

    groups_result = await session.scalars(
        Group.select(user).where(Group.id.in_(group_ids))
    )
    groups = list(groups_result.all())
    if {g.id for g in groups} != set(group_ids):
        raise ValueError(f"Cannot find one or more groups with IDs: {group_ids}.")

    marker = data.get("sync_marker")
    classification = None
    if marker is not None:
        bot_link = await resolve_sync_bot_link(session, session.user_or_token)
        try:
            require_bot_for_marker(marker, bot_link)
            refuse_own_marker(marker)
            expect_marker_kind(marker, "classification")
            assert_marker_scoped_to_link(marker, bot_link)
        except SyncMarkerRefused as exc:
            raise ValueError(str(exc)) from exc
        classification = await session.scalar(
            sa.select(Classification).where(Classification.sync_marker == marker)
        )
        if classification is not None:
            classification.classification = data["classification"]
            classification.origin = origin
            classification.probability = probability
            classification.ml = ml
            classification.taxonomy_id = data["taxonomy_id"]

    if classification is None:
        classification = Classification(
            classification=data["classification"],
            obj_id=obj_id,
            origin=origin,
            probability=probability,
            ml=ml,
            taxonomy_id=data["taxonomy_id"],
            author_id=user.id,
            author_name=user.username,
            groups=groups,
            sync_marker=marker,
        )
        session.add(classification)

    # Sync copies: no vote, no label. The owner instance already recorded
    # both on its side, and we'd re-add a vote per retry.
    if marker is None and data.get("vote") is not False:
        session.add(
            ClassificationVote(classification=classification, voter_id=user.id, vote=1)
        )

    if marker is None and data.get("label") is not False:
        await add_source_labels(session, obj_id, group_ids, user_id)

    await session.commit()

    flow = Flow()
    flow.push(
        "*",
        "skyportal/REFRESH_SOURCE",
        payload={"obj_key": obj.internal_key},
    )

    return classification.id


class ClassificationHandler(BaseHandler):
    async def _process_new_classifications(self, classification_ids):
        IOLoop.current().spawn_callback(
            withdraw_classified_requests,
            classification_ids,
            self.associated_user_object.id,
        )

        # A session of its own per classification, so a failure here neither
        # fails the request nor leaves its session unusable
        for classification_id in classification_ids:
            try:
                async with self.AsyncSession() as session:
                    await auto_classification_publishing_async(
                        session, classification_id
                    )
            except Exception as e:
                log(
                    "Error queuing a TNS classification report for "
                    f"classification {classification_id}: {e}"
                )

    @auth_or_token
    async def get(
        self,
        classification_id: int | None = None,
        *,
        query: ClassificationGetQuery = None,
    ):
        """
        ---
        single:
          summary: Get a classification
          description: Retrieve a classification
          tags:
            - classifications
          responses:
            200:
              content:
                application/json:
                  schema: SingleClassification
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get all classifications
          description: Retrieve all classifications
          tags:
            - classifications
          responses:
            200:
              content:
                application/json:
                  schema:
                    allOf:
                      - $ref: '#/components/schemas/Success'
                      - type: object
                        properties:
                          data:
                            type: object
                            properties:
                              sources:
                                type: array
                                items:
                                  $ref: '#/components/schemas/Classification'
                              totalMatches:
                                type: integer
            400:
              content:
                application/json:
                  schema: Error

        """
        query = self.parse_query(ClassificationGetQuery)

        page_number = query.pageNumber
        n_per_page = min(query.numPerPage, MAX_CLASSIFICATIONS_PER_PAGE)

        start_date = query.startDate
        end_date = query.endDate
        include_taxonomy = query.includeTaxonomy

        async with self.AsyncSession() as session:
            if classification_id is not None:
                options = []
                if include_taxonomy:
                    options.append(selectinload(Classification.taxonomy))
                classification = await session.scalar(
                    Classification.select(session.user_or_token, options=options).where(
                        Classification.id == classification_id
                    )
                )
                if classification is None:
                    return self.error(
                        f"Cannot find classification with ID: {classification_id}."
                    )
                data_out = classification.to_dict()
                if include_taxonomy:
                    data_out["taxonomy"] = classification.taxonomy.to_dict()
                return self.success(data=data_out)

            classifications = Classification.select(session.user_or_token)
            if include_taxonomy:
                classifications = classifications.options(
                    selectinload(Classification.taxonomy)
                )

            if start_date:
                start_date = arrow.get(start_date.strip()).naive
                classifications = classifications.where(
                    Classification.created_at >= start_date
                )
            if end_date:
                end_date = arrow.get(end_date.strip()).naive
                classifications = classifications.where(
                    Classification.created_at <= end_date
                )

            classifications = filter_by_origin(classifications, query.origin)

            count_stmt = sa.select(func.count()).select_from(classifications.subquery())
            total_matches = await session.scalar(count_stmt)
            classifications = classifications.limit(n_per_page).offset(
                (page_number - 1) * n_per_page
            )
            result = await session.scalars(classifications)
            classifications_list = result.unique().all()

            data_out = []
            for classification in classifications_list:
                req = classification.to_dict()
                if include_taxonomy:
                    req["taxonomy"] = classification.taxonomy.to_dict()
                data_out.append(req)

            info = {}
            info["classifications"] = data_out
            info["totalMatches"] = int(total_matches)
            return self.success(data=info)

    @permissions(["Classify"])
    async def post(self, *, body: ClassificationPostBody = None):
        """
        ---
        summary: Post a classification
        description: |
          Post a classification. Unless it is a machine learning one, the open
          follow-up requests and observing run assignments of the source tagged
          for classification are withdrawn.
        tags:
          - classifications
        responses:
          200:
            content:
              application/json:
                schema:
                  allOf:
                    - $ref: '#/components/schemas/Success'
                    - type: object
                      properties:
                        data:
                          type: object
                          properties:
                            classification_id:
                              type: integer
                              description: New classification ID
        """
        body = self.parse_body(ClassificationPostBody)

        async with self.AsyncSession() as session:
            if body.classifications is not None:
                classification_ids = []
                # Sync copies must not re-report to TNS: the owner already did
                # on its side. Only queue TNS reports for locally-authored rows.
                locally_authored_ids = []
                for classification in body.classifications:
                    item_data = classification.model_dump(exclude_unset=True)
                    try:
                        classification_id = await post_classification(
                            item_data,
                            self.associated_user_object.id,
                            session,
                        )
                    except Exception as e:
                        return self.error(f"Error posting classification: {str(e)}")
                    classification_ids.append(classification_id)
                    if item_data.get("sync_marker") is None:
                        locally_authored_ids.append(classification_id)
                await self._process_new_classifications(locally_authored_ids)
                return self.success(data={"classification_ids": classification_ids})
            else:
                data = body.model_dump(exclude_unset=True)
                data.pop("classifications", None)
                try:
                    classification_id = await post_classification(
                        data, self.associated_user_object.id, session
                    )
                except Exception as e:
                    return self.error(f"Error posting classification: {str(e)}")
                if data.get("sync_marker") is None:
                    await self._process_new_classifications([classification_id])
                return self.success(data={"classification_id": classification_id})

    @permissions(["Classify"])
    async def put(self, classification_id: int, *, body: ClassificationPutBody = None):
        """
        ---
        summary: Update a classification
        description: Update a classification
        tags:
          - classifications
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(ClassificationPutBody)

        async with self.AsyncSession() as session:
            c = await session.scalar(
                Classification.select(session.user_or_token, mode="update")
                .options(
                    selectinload(Classification.obj),
                    selectinload(Classification.groups),
                )
                .where(Classification.id == classification_id)
            )
            if c is None:
                return self.error(
                    f"Cannot find a classification with ID: {classification_id}."
                )
            if c.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(c.sync_marker, "edit", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)

            data = body.model_dump(exclude_unset=True)
            group_ids = data.pop("group_ids", None)
            data["id"] = classification_id

            if "ml" in data:
                ml = data["ml"]
                if ml in [True, "True", "t", "true"]:
                    ml = True
                elif ml in [False, "False", "f", "false"]:
                    ml = False
                else:
                    return self.error(
                        f"If provided, ml must be one of True, False, 'True', 'False', 't', 'f', 'true', 'false' (got {ml})"
                    )
                data["ml"] = ml

            schema = Classification.__schema__()
            try:
                schema.load(data, partial=True)
            except ValidationError as e:
                return self.error(
                    f"Invalid/missing parameters: {e.normalized_messages()}"
                )

            old_probability = c.probability
            for k in data:
                setattr(c, k, data[k])

            if c.probability != old_probability:
                session.add(
                    ClassificationEdit(
                        classification_id=c.id,
                        editor_id=self.associated_user_object.id,
                        editor_name=self.associated_user_object.username,
                        old_probability=old_probability,
                        new_probability=c.probability,
                    )
                )

            if group_ids is not None:
                groups_result = await session.scalars(
                    Group.select(self.current_user).where(Group.id.in_(group_ids))
                )
                groups = list(groups_result.all())
                if {g.id for g in groups} != set(group_ids):
                    return self.error(
                        f"Cannot find one or more groups with IDs: {group_ids}."
                    )

                c.groups = groups

            await session.commit()
            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": c.obj.internal_key},
            )
            self.push_all(
                action="skyportal/REFRESH_CANDIDATE",
                payload={"id": c.obj.internal_key},
            )
            return self.success()

    @permissions(["Classify"])
    async def delete(
        self, classification_id: int, *, body: ClassificationDeleteBody = None
    ):
        """
        ---
        summary: Delete a classification
        description: Delete a classification
        tags:
          - classifications
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(ClassificationDeleteBody)

        try:
            classification_id = int(classification_id)
        except (ValueError, TypeError):
            return self.error(f"Invalid classification ID: {classification_id}")

        async with self.AsyncSession() as session:
            c = await session.scalar(
                Classification.select(session.user_or_token, mode="delete")
                .options(
                    selectinload(Classification.obj),
                    selectinload(Classification.groups),
                )
                .where(Classification.id == classification_id)
            )
            if c is None:
                return self.error(
                    f"Cannot find a classification with ID: {classification_id}."
                )
            if c.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(c.sync_marker, "delete", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)

            obj_key = c.obj.internal_key
            obj_id = c.obj.id
            group_ids = [group.id for group in c.groups]
            await session.delete(c)

            if body.label:
                await add_source_labels(
                    session,
                    obj_id,
                    group_ids,
                    self.associated_user_object.id,
                    labeller_groups_only=True,
                )

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj_key},
            )
            self.push_all(
                action="skyportal/REFRESH_CANDIDATE",
                payload={"id": obj_key},
            )

            await session.commit()

            return self.success()


class ObjClassificationHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, *, query: ObjClassificationGetQuery = None):
        """
        ---
        summary: Get an object's classifications
        description: Retrieve an object's classifications
        tags:
          - classifications
          - sources
        responses:
          200:
            content:
              application/json:
                schema: ArrayOfClassifications
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(ObjClassificationGetQuery)
        include_super_objs = query.includeSuperObjs

        async with self.AsyncSession() as session:
            # Meta-object aggregation: expand to every obj linked through a
            # SuperObj. RLS still applies via Classification.select(user).
            obj_ids = {obj_id}
            if include_super_objs:
                super_objs_result = await session.scalars(
                    sa.select(SuperObj)
                    .options(selectinload(SuperObj.objs))
                    .where(SuperObj.objs.any(Obj.id == obj_id))
                )
                for super_obj in super_objs_result.unique().all():
                    obj_ids.update({linked_obj.id for linked_obj in super_obj.objs})

            result = await session.scalars(
                Classification.select(session.user_or_token)
                .options(
                    selectinload(Classification.votes),
                    selectinload(Classification.edits),
                )
                .where(Classification.obj_id.in_(obj_ids))
            )
            classifications = result.unique().all()
            if include_super_objs:
                # Most-recent-first across the union; obj_id preserves provenance.
                classifications = sorted(
                    classifications, key=lambda c: c.created_at, reverse=True
                )

            classifications_json = []
            for classification in classifications:
                classification_dict = classification.to_dict()
                classification_dict["votes"] = [
                    v.to_dict() for v in classification.votes
                ]
                classification_dict["edits"] = [
                    e.to_dict() for e in classification.edits
                ]
                classifications_json.append(classification_dict)

            return self.success(data=classifications_json)

    @auth_or_token
    async def delete(self, obj_id: str, *, body: ClassificationDeleteBody = None):
        """
        ---
        summary: Delete all classifications for an object
        description: Delete all of an object's classifications
        tags:
          - classifications
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(ClassificationDeleteBody)

        async with self.AsyncSession() as session:
            result = await session.scalars(
                Classification.select(session.user_or_token, mode="delete")
                .options(
                    selectinload(Classification.obj),
                    selectinload(Classification.groups),
                )
                .where(Classification.obj_id == obj_id)
            )
            classifications = result.unique().all()

            # Sync copies are owned remotely; skip them and delete the rest.
            classifications = [c for c in classifications if c.sync_marker is None]

            obj_key = None
            for c in classifications:
                obj_key = c.obj.internal_key
                obj_id_local = c.obj.id
                group_ids = [group.id for group in c.groups]
                await session.delete(c)

                if body.label:
                    await add_source_labels(
                        session,
                        obj_id_local,
                        group_ids,
                        self.associated_user_object.id,
                        labeller_groups_only=True,
                    )

            await session.commit()

            if obj_key is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj_key},
                )
                self.push_all(
                    action="skyportal/REFRESH_CANDIDATE",
                    payload={"id": obj_key},
                )

            return self.success()


def filter_by_origin(stmt, origin):
    """Restrict a Classification select to a comma separated list of origins.

    Matched on lowercase, as the annotation origin filter is, so an origin given
    in any case finds its classifications. A classification whose origin is null
    matches nothing, so asking for an origin never returns the ones without one.
    """
    if not origin:
        return stmt
    origins = [o.strip().lower() for o in str(origin).split(",") if o.strip()]
    if not origins:
        return stmt
    return stmt.where(func.lower(Classification.origin).in_(origins))


class ObjClassificationQueryHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: ObjClassificationQueryGetQuery = None):
        """
        ---
        summary: Find sources with classifications
        description: find the sources with classifications
        tags:
          - sources
        responses:
            200:
              content:
                application/json:
                  schema:
                    allOf:
                      - $ref: '#/components/schemas/Success'
                      - type: object
                        properties:
                          data:
                            type: array
                            items:
                              type: integer
                            description: |
                              List of obj IDs with classifications
            400:
              content:
                application/json:
                  schema: Error
        """
        query = self.parse_query(ObjClassificationQueryGetQuery)

        start_date = query.startDate
        end_date = query.endDate

        async with self.AsyncSession() as session:
            classifications = Classification.select(session.user_or_token)

            if start_date:
                start_date = arrow.get(start_date.strip()).naive
                classifications = classifications.where(
                    Classification.created_at >= start_date
                )
            if end_date:
                end_date = arrow.get(end_date.strip()).naive
                classifications = classifications.where(
                    Classification.created_at <= end_date
                )

            classifications = filter_by_origin(classifications, query.origin)

            classifications_subquery = classifications.subquery()

            stmt = sa.select(Obj.id).join(
                classifications_subquery, classifications_subquery.c.obj_id == Obj.id
            )
            result = await session.scalars(stmt.distinct())
            obj_ids = result.all()

            return self.success(data=obj_ids)


class ClassificationVotesHandler(BaseHandler):
    @auth_or_token
    async def post(
        self,
        classification_id: Annotated[
            int, Field(description="ID of classification to indicate the vote for")
        ],
        *,
        body: ClassificationVotePostBody = None,
    ):
        """
        ---
        summary: Vote for a classification
        description: Vote for a classification.
        tags:
          - classifications
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(ClassificationVotePostBody)
        vote = body.vote
        if vote is None:
            return self.error("Missing required parameter: `vote`")

        async with self.AsyncSession() as session:
            classification = await session.scalar(
                Classification.select(session.user_or_token)
                .options(
                    selectinload(Classification.obj),
                    selectinload(Classification.groups),
                )
                .where(Classification.id == classification_id)
            )
            if classification is None:
                return self.error(
                    f"Cannot find classification with ID {classification_id}"
                )

            classification_vote = await session.scalar(
                ClassificationVote.select(session.user_or_token).where(
                    ClassificationVote.classification_id == classification_id,
                    ClassificationVote.voter_id == self.associated_user_object.id,
                )
            )
            if classification_vote is None:
                new_vote = ClassificationVote(
                    classification_id=classification_id,
                    voter_id=self.associated_user_object.id,
                    vote=vote,
                )
                session.add(new_vote)
            else:
                classification_vote.vote = vote

            await add_source_labels(
                session,
                classification.obj.id,
                [group.id for group in classification.groups],
                self.associated_user_object.id,
                labeller_groups_only=True,
            )

            await session.commit()

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": classification.obj.internal_key},
            )
            return self.success()

    @auth_or_token
    async def delete(self, classification_id: int):
        """
        ---
        summary: Delete a classification vote
        description: Delete classification vote.
        tags:
          - classifications
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        async with self.AsyncSession() as session:
            classification = await session.scalar(
                Classification.select(session.user_or_token)
                .options(
                    selectinload(Classification.obj),
                    selectinload(Classification.groups),
                )
                .where(Classification.id == classification_id)
            )
            if classification is None:
                return self.error(
                    f"Cannot find classification with ID {classification_id}"
                )

            classification_vote = await session.scalar(
                ClassificationVote.select(session.user_or_token, mode="delete").where(
                    ClassificationVote.classification_id == classification_id,
                    ClassificationVote.voter_id == self.associated_user_object.id,
                )
            )
            if classification_vote is not None:
                await session.delete(classification_vote)

            await add_source_labels(
                session,
                classification.obj.id,
                [group.id for group in classification.groups],
                self.associated_user_object.id,
                labeller_groups_only=True,
            )

            await session.commit()

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": classification.obj.internal_key},
            )

            return self.success()
