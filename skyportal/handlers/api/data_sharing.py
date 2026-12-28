import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import selectinload

from baselayer.app.access import permissions
from baselayer.log import make_log

from ...models import Group, GroupPhotometry, GroupUser, Obj, Photometry, Spectrum
from ...utils.naive_datetime import utcnow_naive
from ...utils.sync_enqueue import enqueue_sync
from ..base import BaseHandler

log = make_log("api/data_sharing")

# Supported data types -> (association table, data-id column, data table).
# Whitelist only; these values are interpolated into SQL, so they must never
# come from the client.
DATA_TYPES = {
    "spectra": ("group_spectra", "spectr_id", "spectra"),
    "photometry": ("group_photometry", "photometr_id", "photometry"),
    "photometric_series": (
        "group_photometric_series",
        "photometric_serie_id",
        "photometric_series",
    ),
}


class BulkDataShareBody(BaseModel):
    """Add or remove target group(s) across data selected by a source group or a
    set of objects. Provide exactly one of `from_group_id` or `obj_ids`, and
    exactly one of `to_group_id` or `to_group_ids`."""

    model_config = ConfigDict(extra="forbid")

    from_group_id: int | None = Field(
        default=None,
        description="Group whose existing data-shares define the set to act on. "
        "Mutually exclusive with obj_ids.",
    )
    obj_ids: list[str] | None = Field(
        default=None,
        description="Objects whose data (in any group) to act on. Mutually "
        "exclusive with from_group_id.",
    )
    to_group_id: int | None = Field(
        default=None,
        description="Single group to grant (or revoke) access for on that data. "
        "Mutually exclusive with to_group_ids.",
    )
    to_group_ids: list[int] | None = Field(
        default=None,
        description="Groups to grant (or revoke) access for on that data. "
        "Mutually exclusive with to_group_id.",
    )
    data_types: list[str] = Field(
        default_factory=lambda: ["spectra", "photometry", "photometric_series"],
        description='Data to act on: any of "spectra", "photometry", "photometric_series".',
    )
    action: str = Field(
        default="add", description='"add" to share, "remove" to unshare.'
    )


class BulkDataShareHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self):
        """
        ---
        summary: Bulk-share spectra/photometry/photometric series with group(s)
        description: |
            Grant (or revoke) target group(s)' access to every spectrum,
            photometry point, and/or photometric series selected either by a
            source group (`from_group_id`) or by a set of objects (`obj_ids`),
            in one set-based operation. Additive and idempotent: it only inserts
            or deletes group associations and never touches the data itself.
            System admins may run any action or scope; admins of `from_group_id`
            may share (`action: "add"`) to target groups they are members of.
        tags:
          - groups
        requestBody:
          content:
            application/json:
              schema:
                type: object
                properties:
                  from_group_id:
                    type: integer
                    description: Source group; mutually exclusive with obj_ids.
                  obj_ids:
                    type: array
                    items:
                      type: string
                    description: Source objects; mutually exclusive with from_group_id.
                  to_group_id:
                    type: integer
                    description: Single target group; mutually exclusive with to_group_ids.
                  to_group_ids:
                    type: array
                    items:
                      type: integer
                    description: Target groups; mutually exclusive with to_group_id.
                  data_types:
                    type: array
                    items:
                      type: string
                      enum: [spectra, photometry, photometric_series]
                  action:
                    type: string
                    enum: [add, remove]
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
          403:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BulkDataShareBody)
        if body.action not in ("add", "remove"):
            return self.error('`action` must be "add" or "remove".')
        if not body.data_types:
            return self.error("`data_types` must not be empty.")
        data_types = list(dict.fromkeys(body.data_types))
        unknown = set(data_types) - set(DATA_TYPES)
        if unknown:
            return self.error(
                f"Unknown data_types {sorted(unknown)}; allowed: {sorted(DATA_TYPES)}."
            )
        has_objs = body.obj_ids is not None
        has_from_group = body.from_group_id is not None
        if has_objs == has_from_group:
            return self.error("Provide exactly one of `from_group_id` or `obj_ids`.")
        if has_objs and len(body.obj_ids) == 0:
            return self.error("`obj_ids` must not be empty.")
        scope_by_objs = has_objs

        has_single_target = body.to_group_id is not None
        has_multi_target = body.to_group_ids is not None
        if has_single_target == has_multi_target:
            return self.error("Provide exactly one of `to_group_id` or `to_group_ids`.")
        if has_multi_target and len(body.to_group_ids) == 0:
            return self.error("`to_group_ids` must not be empty.")
        target_group_ids = (
            [body.to_group_id]
            if has_single_target
            else list(dict.fromkeys(body.to_group_ids))
        )
        if not scope_by_objs and body.from_group_id in target_group_ids:
            return self.error("`from_group_id` and target group(s) must differ.")

        is_system_admin = self.current_user.is_system_admin
        if not is_system_admin:
            if body.action != "add":
                return self.error(
                    "Only system admins can bulk-unshare data.", status=403
                )
            if scope_by_objs:
                return self.error(
                    "Only system admins can bulk-share data by obj_ids.", status=403
                )

        async with self.AsyncSession() as session:
            if not is_system_admin:
                user_id = self.associated_user_object.id
                is_from_admin = await session.scalar(
                    sa.select(GroupUser.id).where(
                        GroupUser.group_id == body.from_group_id,
                        GroupUser.user_id == user_id,
                        GroupUser.admin.is_(True),
                    )
                )
                if is_from_admin is None:
                    return self.error(
                        "Only system admins or admins of the source group can bulk-share its data.",
                        status=403,
                    )
                member_target_ids = set(
                    (
                        await session.scalars(
                            sa.select(GroupUser.group_id).where(
                                GroupUser.user_id == user_id,
                                GroupUser.group_id.in_(target_group_ids),
                            )
                        )
                    ).all()
                )
                if any(gid not in member_target_ids for gid in target_group_ids):
                    return self.error(
                        "You must be a member of all target groups to bulk-share data to them.",
                        status=403,
                    )

            group_ids = list(target_group_ids)
            if not scope_by_objs:
                group_ids.append(body.from_group_id)
            accessible_groups = (
                (
                    await session.scalars(
                        Group.select(session.user_or_token).where(
                            Group.id.in_(group_ids)
                        )
                    )
                )
                .unique()
                .all()
            )
            accessible_ids = {g.id for g in accessible_groups}
            for gid in group_ids:
                if gid not in accessible_ids:
                    return self.error(f"Cannot find or access group {gid}.")

            now = utcnow_naive()
            counts = {}
            for data_type in data_types:
                assoc, col, data_table = DATA_TYPES[data_type]
                # "add" paths only: a sync copy stays visible solely to the
                # group it arrived in; never share it to another local group.
                copies = {
                    "photometry": "SELECT 1 FROM photometry_sync_copies c "
                    "WHERE c.photometry_id = {id}",
                    "spectra": "SELECT 1 FROM spectra c "
                    "WHERE c.sync_marker IS NOT NULL AND c.id = {id}",
                }.get(data_type)
                copy_exclusion = src_copy_exclusion = ""
                if copies:
                    copy_exclusion = f"AND NOT EXISTS ({copies.format(id='d.id')})"
                    src_copy_exclusion = (
                        f"AND NOT EXISTS ({copies.format(id=f'src.{col}')})"
                    )
                total_rows = 0
                for to_gid in target_group_ids:
                    if scope_by_objs and body.action == "add":
                        # Share every point/spectrum of the given objects, whatever
                        # group it currently sits in. NOT EXISTS keeps it idempotent.
                        stmt = sa.text(
                            f"INSERT INTO {assoc} (group_id, {col}, created_at, modified) "  # noqa: S608
                            f"SELECT :to, d.id, :now, :now FROM {data_table} d "
                            f"WHERE d.obj_id = ANY(:obj_ids) {copy_exclusion} AND NOT EXISTS "
                            f"(SELECT 1 FROM {assoc} x WHERE x.{col} = d.id "
                            f"AND x.group_id = :to)"
                        )
                        params = {
                            "to": to_gid,
                            "obj_ids": body.obj_ids,
                            "now": now,
                        }
                    elif scope_by_objs:
                        stmt = sa.text(
                            f"DELETE FROM {assoc} x USING {data_table} d "  # noqa: S608
                            f"WHERE x.{col} = d.id AND x.group_id = :to "
                            f"AND d.obj_id = ANY(:obj_ids)"
                        )
                        params = {"to": to_gid, "obj_ids": body.obj_ids}
                    elif body.action == "add":
                        # NOT EXISTS keeps it idempotent regardless of the table's
                        # PK shape (group_spectra has a surrogate id; group_photometry
                        # a composite key), so a re-run adds nothing.
                        stmt = sa.text(
                            f"INSERT INTO {assoc} (group_id, {col}, created_at, modified) "  # noqa: S608
                            f"SELECT :to, src.{col}, :now, :now FROM {assoc} src "
                            f"WHERE src.group_id = :from_ {src_copy_exclusion} "
                            f"AND NOT EXISTS "
                            f"(SELECT 1 FROM {assoc} x WHERE x.{col} = src.{col} "
                            f"AND x.group_id = :to)"
                        )
                        params = {
                            "to": to_gid,
                            "from_": body.from_group_id,
                            "now": now,
                        }
                    else:
                        stmt = sa.text(
                            f"DELETE FROM {assoc} WHERE group_id = :to AND {col} IN "  # noqa: S608
                            f"(SELECT {col} FROM {assoc} WHERE group_id = :from_)"
                        )
                        params = {"to": to_gid, "from_": body.from_group_id}
                    result = await session.execute(stmt, params)
                    total_rows += result.rowcount
                counts[data_type] = total_rows
            await session.commit()

        source = (
            f"objs={len(body.obj_ids)}"
            if scope_by_objs
            else f"group {body.from_group_id}"
        )
        target_desc = (
            target_group_ids[0] if len(target_group_ids) == 1 else target_group_ids
        )
        log(f"bulk data {body.action}: {source} -> {target_desc}: {counts}")
        return self.success(data={"action": body.action, "counts": counts})


class SpectrumGroupsHandler(BaseHandler):
    @permissions(["System admin"])
    async def delete(self, spectrum_id, group_id):
        """
        ---
        summary: Remove a group from a spectrum
        description: |
            Revoke a single group's access to one spectrum. Used to undo an
            accidental over-share; refuses to remove a spectrum's only group.
        tags:
          - spectra
        parameters:
          - in: path
            name: spectrum_id
            required: true
            schema:
              type: integer
          - in: path
            name: group_id
            required: true
            schema:
              type: integer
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
        try:
            spectrum_id = int(spectrum_id)
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error("spectrum_id and group_id must be integers.")

        async with self.AsyncSession() as session:
            spectrum = await session.scalar(
                Spectrum.select(session.user_or_token, mode="update")
                .options(selectinload(Spectrum.groups))
                .where(Spectrum.id == spectrum_id)
            )
            if spectrum is None:
                return self.error(
                    f"Cannot find spectrum {spectrum_id}, or you lack permission "
                    f"to modify it."
                )
            group_ids = {g.id for g in spectrum.groups}
            if group_id not in group_ids:
                return self.success(
                    data={"message": f"Group {group_id} is not on this spectrum."}
                )
            if len(group_ids) <= 1:
                return self.error("Refusing to remove a spectrum's only group.")
            spectrum.groups = [g for g in spectrum.groups if g.id != group_id]
            await enqueue_sync(session, "spectrum", spectrum, [group_id])
            await session.commit()

        return self.success()


class PhotometryGroupsHandler(BaseHandler):
    @permissions(["Upload data"])
    async def delete(self, photometry_id, group_id):
        """
        ---
        summary: Remove a group from a photometry point
        description: |
            Revoke a single group's access to one photometry point. Mirrors the
            share path's permission model: the owner, a system admin, or a user
            with ``can_share_photometry`` in one of the point's current groups
            may unshare. Refuses to remove the point's only group.
        tags:
          - photometry
        parameters:
          - in: path
            name: photometry_id
            required: true
            schema:
              type: integer
          - in: path
            name: group_id
            required: true
            schema:
              type: integer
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
        try:
            photometry_id = int(photometry_id)
            group_id = int(group_id)
        except (TypeError, ValueError):
            return self.error("photometry_id and group_id must be integers.")

        async with self.AsyncSession() as session:
            phot = await session.scalar(
                Photometry.select(session.user_or_token)
                .options(selectinload(Photometry.groups))
                .where(Photometry.id == photometry_id)
            )
            if phot is None:
                return self.error(
                    f"Cannot find photometry {photometry_id}, or you lack "
                    f"permission to access it."
                )

            existing_group_ids = {g.id for g in phot.groups}
            if group_id not in existing_group_ids:
                return self.success(
                    data={"message": f"Group {group_id} is not on this photometry."}
                )
            if len(existing_group_ids) <= 1:
                return self.error("Refusing to remove a photometry point's only group.")

            is_system_admin = "System admin" in self.associated_user_object.permissions
            if phot.owner_id != self.associated_user_object.id and not is_system_admin:
                memberships = (
                    await session.execute(
                        sa.select(
                            GroupUser.group_id, GroupUser.can_share_photometry
                        ).where(GroupUser.user_id == self.associated_user_object.id)
                    )
                ).all()
                member_group_ids = {gid for gid, _ in memberships}
                shareable_group_ids = {
                    gid for gid, can_share in memberships if can_share
                }
                if not existing_group_ids & shareable_group_ids:
                    return self.error(
                        f"Cannot unshare photometry id {phot.id}: you are not the "
                        f"owner and do not have sharing rights in any of its groups."
                    )
                # Mirror POST /api/sharing: a non-owner may only touch groups
                # they themselves belong to.
                if group_id not in member_group_ids:
                    return self.error(
                        f"Cannot unshare photometry id {phot.id} from group "
                        f"{group_id}: you are not a member of that group."
                    )

            # Bypass ORM access rules; the checks above are the permission boundary.
            await session.execute(
                sa.delete(GroupPhotometry.__table__).where(
                    GroupPhotometry.__table__.c.photometr_id == phot.id,
                    GroupPhotometry.__table__.c.group_id == group_id,
                )
            )
            obj_internal_key = await session.scalar(
                sa.select(Obj.internal_key).where(Obj.id == phot.obj_id)
            )
            await session.commit()

        if obj_internal_key is not None:
            self.push(
                action="skyportal/REFRESH_SOURCE_PHOTOMETRY",
                payload={"obj_key": obj_internal_key},
            )
        return self.success()
