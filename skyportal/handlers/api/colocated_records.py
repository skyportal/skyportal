from baselayer.app.access import auth_or_token

from ...models import Obj
from ...utils.colocated_records import (
    COLOCATED_RADIUS_ARCSEC,
    colocated_records,
    is_richer,
    record_counts,
)
from ..base import BaseHandler


class SourceColocatedRecordsHandler(BaseHandler):
    @auth_or_token
    def get(self, obj_id):
        """
        ---
        summary: Get the other records of a source's transient
        description: |
          Objects within 5 arcseconds of the source, saved or not, with how
          many classifications, detections and comments the caller can see on
          each. is_richer marks one holding a redshift, classifications or
          comments this source lacks, or a much longer light curve. A TNS-named
          record and the survey's own record of a transient are often separate.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
        responses:
          200:
            content:
              application/json:
                schema: Success
          404:
            content:
              application/json:
                schema: Error
        """
        with self.Session() as session:
            obj = session.scalar(
                Obj.select(session.user_or_token, mode="read").where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Source not found", status=404)
            base = {"redshift": obj.redshift, **record_counts(obj_id, [], session)}
            records = (
                []
                if obj.is_roid
                else colocated_records(obj_id, obj.ra, obj.dec, [], session)
            )
            for record in records:
                record["is_richer"] = is_richer(record, base)
            return self.success(
                data={
                    "obj_id": obj_id,
                    "radius_arcsec": COLOCATED_RADIUS_ARCSEC,
                    "counts": base,
                    "records": records,
                }
            )
