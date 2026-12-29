import asyncio

from skyportal_py_models.sharing_services import TNSValuesGetQuery, TNSValuesResponse

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env

from ....utils.tns import get_tns_values
from ...base import BaseHandler

env, cfg = load_env()


class TNSValuesHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: TNSValuesGetQuery = None) -> TNSValuesResponse:
        """
        ---
        summary: Get the TNS lists of groups, instruments, filters and object types
        description: |
          The lists TNS accepts in reports, each mapping a TNS ID to its name.
          They are cached on the server for app.tns.values_cache_hours.
        tags:
          - external sharing service
        """
        query = self.parse_query(TNSValuesGetQuery)
        if not all(
            cfg.get(f"app.tns.{key}")
            for key in ("endpoint", "bot_id", "bot_name", "api_key")
        ):
            return self.error("TNS is not configured on this instance")
        try:
            values = await asyncio.to_thread(get_tns_values, query.refresh_cache)
        except Exception as e:
            return self.error(f"Could not get the lists from TNS: {e}")
        return self.success(data=values)
