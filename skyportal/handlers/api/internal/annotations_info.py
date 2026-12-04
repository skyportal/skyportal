from baselayer.app.access import auth_or_token
from baselayer.log import make_log

from ....utils.annotations_info import get_annotations_info
from ....utils.data_access import accessible_group_ids_async
from ...base import BaseHandler

log = make_log("api/annotations_info")


class AnnotationsInfoHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        description: Collects valid annotation origin/key pairs to filter on for scanning
        parameters:
          - in: query
            name: groupIDs
            nullable: true
            schema:
              type: string
            description: |
              Comma-separated group IDs; only annotations shared with one of these
              groups are considered.
          - in: query
            name: includeGroups
            nullable: true
            schema:
              type: boolean
            description: |
              If true, return { keys, groups }, where groups maps each origin to the
              IDs of the user's groups its annotations are shared with.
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
                            description: |
                                An object in which each key is an annotation origin, and
                                the values are arrays of { key: value_type } objects
        """
        # This query gets the origin/keys present in the accessible annotaions
        # for an Obj, as well as the data type for the values for each key.
        # This information is used to generate the front-end form for selecting
        # filters to apply on the auto-annotations column on the scanning page.
        # For example, if given that an annotation field is numeric we should
        # have min/max fields on the form.

        group_ids = self.get_query_argument("groupIDs", None)
        try:
            group_ids = {int(g) for g in group_ids.split(",")} if group_ids else set()
        except ValueError:
            return self.error(f"Invalid groupIDs: {group_ids}")
        include_groups = (
            self.get_query_argument("includeGroups", "false").lower() == "true"
        )

        try:
            async with self.AsyncSession() as session:
                info = await get_annotations_info(session)
                user_group_ids = set(
                    await accessible_group_ids_async(self.current_user, session)
                )

            origin_keys, origin_groups = {}, {}
            for origin, entries in info.items():
                groups, types = set(), {}
                for keys, entry_groups in entries:
                    if entry_groups & user_group_ids:
                        groups |= entry_groups & user_group_ids
                        for key, value_type in keys:
                            types.setdefault(key, value_type)
                if not groups or (group_ids and not groups & group_ids):
                    continue
                origin_keys[origin] = [{key: t} for key, t in types.items()]
                origin_groups[origin] = sorted(groups)

            if not include_groups:
                return self.success(data=origin_keys)
            return self.success(data={"keys": origin_keys, "groups": origin_groups})
        except Exception as e:
            log(f"Failed to get annotations info: {e}")
            return self.error(f"Failed to get annotations info: {e}")
