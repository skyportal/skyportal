import asyncio

from skyportal_py_models.objs import ObjTNSGetQuery

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ....models import Obj, TNSRetrievalRequest
from ....utils.tns import (
    _tns_request,
    get_tns_headers,
    tns_designation,
    tns_error_message,
)
from ...base import BaseHandler

env, cfg = load_env()
log = make_log("api/obj_tns")


class ObjTNSHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, *, query: ObjTNSGetQuery = None):
        """
        ---
        summary: Get TNS info for an object
        description: >
            Queue a search of TNS around an object. With tns_name, check that
            name on TNS instead and link the object to it at once: a name TNS
            does not know is refused, and when TNS cannot be reached the name
            is saved unchecked with a warning.
        tags:
          - tns
          - objs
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

        query = self.parse_query(ObjTNSGetQuery)

        radius = query.radius
        if radius < 0:
            return self.error("radius must be non-negative")
        tns_name = " ".join((query.tns_name or "").split())

        configured = all(
            cfg.get(f"app.tns.{key}")
            for key in ("endpoint", "bot_id", "bot_name", "api_key")
        )
        if not configured and not tns_name:
            return self.error("TNS is not configured on this instance")

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(f"No object available with ID {obj_id}")

            if tns_name:
                if "Upload data" not in session.user_or_token.permissions:
                    return self.error("Inadequate permissions.")
                reply, text, warning = None, "", "TNS is not set up on this instance"
                if configured:
                    try:
                        response = await asyncio.to_thread(
                            _tns_request,
                            cfg["app.tns.api_key"],
                            get_tns_headers(
                                cfg["app.tns.bot_id"], cfg["app.tns.bot_name"]
                            ),
                            {
                                "objname": tns_designation(tns_name),
                                "photometry": 1,
                                "spectra": 1,
                            },
                            url_type="object",
                            max_retries=1,
                            retry_delay=0,
                        )
                        warning = tns_error_message(response.status_code)
                        if response.status_code == 200:
                            text = response.text
                            reply = response.json().get("data") or {}
                            warning = "TNS sent an unexpected answer"
                    except Exception as e:
                        log(f"Could not check {tns_name} on TNS: {e}")
                        warning = "TNS could not be reached"

                if reply and reply.get("name_prefix"):
                    designation = reply.get("objname") or tns_designation(tns_name)
                    obj.tns_name = f"{reply['name_prefix']} {designation}"
                    obj.tns_info = reply
                    warning = None
                elif "No results found" in text:
                    return self.error(f"{tns_name} not found on TNS")
                else:
                    obj.tns_name, obj.tns_info = tns_name, None
                await session.commit()
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj.internal_key},
                )
                return self.success(data={"tns_name": obj.tns_name, "warning": warning})

            request = await session.scalar(
                TNSRetrievalRequest.select(session.user_or_token).where(
                    TNSRetrievalRequest.obj_id == obj.id,
                    TNSRetrievalRequest.status.in_(["pending", "processing"]),
                )
            )
            if request is None:
                request = TNSRetrievalRequest(
                    obj_id=obj.id,
                    user_id=self.associated_user_object.id,
                    radius=radius,
                )
                session.add(request)
                await session.commit()
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj.internal_key},
                )

            return self.success(data={"id": request.id})
