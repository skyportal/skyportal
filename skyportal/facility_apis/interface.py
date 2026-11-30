from baselayer.app.flow import Flow

from ._base import _Base, _ListenerBase


class Listener(_ListenerBase):
    """An interface that User-contributed remote facility message listeners
    must provide. User-contributed classes must subclass this."""

    # JSON schema of the incoming messages. All user-contributed fields
    # should go here (followup-request ID is added automatically in the base
    # class and does not need to be added here).
    schema = {}

    # subclasses *must* implement the method below
    @staticmethod
    def receive_message(handler_instance):
        """Handle a POSTed message from a remote facility.

        Parameters
        ----------
        handler_instance: skyportal.handlers.FacilityMessageHandler
           The instance of the handler that received the request.
        """
        raise NotImplementedError


class FollowUpAPI(_Base):
    """An interface that User-contributed remote facility APIs must provide."""

    # subclasses *must* implement the method below
    @staticmethod
    async def submit(request):
        """Submit a follow-up request to a remote observatory.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to submit.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def update(request):
        """Update an already submitted request.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The updated request.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def get(request):
        """Check the status of a submitted request.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to check the status of.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def delete(request):
        """Delete a submitted request from the facility's queue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def send(request):
        """Send an observation plan to the facility's queue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to add to the queue and the SkyPortal database.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def remove(request):
        """Remove an observation plan from the facility's queue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to remove from the queue and the SkyPortal database.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def retrieve():
        """Retrieve the status of executed observations."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def queued():
        """Retrieve the status of planned observations."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def remove_queue():
        """Remove a particular queue by name."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def send_skymap():
        """Post a skymap-based trigger."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def queued_skymap():
        """Retrieve skymap-based triggers."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def remove_skymap():
        """Remove a skymap-based trigger."""
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    def prepare_payload(payload, existing_payload=None):
        """Format the payload for submission to the facility.

        Parameters
        ----------
        payload: dict
            The payload to format.
        """
        raise NotImplementedError

    # subclasses should implement this if desired
    @staticmethod
    async def retrieve_log():
        """Retrieve the log of an instrument."""
        raise NotImplementedError

    @staticmethod
    async def update_status():
        """Retrieve the latest status of an instrument."""
        raise NotImplementedError

    @staticmethod
    def validate_altdata():
        """Validate the altdata for the allocation information."""
        raise NotImplementedError

    # jsonschema outlining the schema of the frontend form. See
    # https://github.com/rjsf-team/react-jsonschema-form
    # for examples.
    form_json_schema = None

    # A form completed on the facility's website instead of through submit().
    external_followup_form = None

    manual_status = False

    # jsonschema outlining the schema of the frontend form for forced photometry.
    # See https://github.com/rjsf-team/react-jsonschema-form
    # for examples.
    form_json_schema_forced_photometry = None

    # jsonschema outlining the schema of the frontend form for an allocation altdata
    # It contains credentials to access the facility's API
    form_json_schema_altdata = None

    # ui dictionary outlining any ui overrides for the form. See
    # https://react-jsonschema-form.readthedocs.io/en/latest/api-reference/uiSchema/
    # for documentation
    ui_json_schema = None

    # mapping of any jsonschema property names to how they shoud be rendered
    # on the frontend. example - {"observation_mode": "Observation Mode"}
    alias_lookup = {}

    # the order of the priority if it is a parameter of the form:
    # - "asc" means that higher priority is more urgent (default if not provided),
    # - "desc" means that lower priority is more urgent
    priorityOrder = "asc"


def push_followup_refresh(
    obj_key, user_id, flow=None, refresh_source=False, refresh_requests=False, **kwargs
):
    """Push the refreshes requested through a facility API method's kwargs:
    the source page to everyone and/or the follow-up requests to the user."""
    if refresh_source:
        (flow or Flow()).push(
            "*", "skyportal/REFRESH_SOURCE", payload={"obj_key": obj_key}
        )
    if refresh_requests:
        (flow or Flow()).push(user_id, "skyportal/REFRESH_FOLLOWUP_REQUESTS")
