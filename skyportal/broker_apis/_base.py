def _password_paths(ui_schema, prefix=""):
    """Dotted paths of every field a ui schema renders as a password."""
    paths = []
    for key, value in (ui_schema or {}).items():
        if not isinstance(value, dict):
            continue
        path = f"{prefix}{key}"
        if value.get("ui:widget") == "password":
            paths.append(path)
        else:
            paths.extend(_password_paths(value, f"{path}."))
    return paths


class _Base:
    # The operations a broker provider may implement. A concrete provider
    # overrides only the ones it supports; the rest stay as the base stub and
    # are reported as unimplemented so handlers/frontend can gate on them.
    _methods = (
        "query_alerts",
        "query_alerts_batch",
        "query_skymap",
        "get_alert",
        "get_hosts",
        "get_cutouts",
        "cone_search",
        "gaia_cone_search",
        "similar_objects",
        "get_filters",
        "create_filter",
        "update_filter",
        "delete_filter",
        "test_filter",
        "validate_filter",
        "filter_modules",
        "run_ingestion",
        "validate_config",
        "test_connection",
    )

    max_cone_radius_deg = float("inf")

    # None hides the credentials tab: the provider has no per-user account.
    user_credential_schema = None
    user_credential_ui_schema = None

    # subclasses should not modify this
    @classmethod
    def _isimplemented(cls, method_name):
        from .interface import BrokerAPI

        # a method is "implemented" only if the subclass overrode the
        # BrokerAPI stub (compare method identity, as facility_apis does).
        func = getattr(cls, method_name)
        default_implementation = getattr(BrokerAPI, method_name)
        return func is not default_implementation

    # subclasses should not modify this
    @classmethod
    def implements(cls):
        caps = {name: cls._isimplemented(name) for name in cls._methods}
        # save_as_source and get_photometry are base defaults (interface.py) for
        # any provider that can fetch an object, so gate both on get_alert.
        caps["save_as_source"] = cls._isimplemented("get_alert")
        caps["get_photometry"] = (
            cls._isimplemented("get_alert") and cls.photometry_passthrough
        )
        # Data-semantics flag (not a method): does cone_search return reference
        # catalogs for the centroid cross-match overlay?
        caps["cross_match_catalogs"] = cls.cross_match_catalogs
        caps["backfill"] = cls.supports_backfill
        caps["replay"] = cls.supports_replay
        caps["filter_pipeline"] = cls.filter_pipeline
        return caps

    @classmethod
    def configured_surveys(cls, altdata):
        """Surveys a *configured* broker record serves, for per-record routing.

        Defaults to every survey the provider supports (``cls.surveys``): most
        providers serve all their surveys from one connection (e.g. BOOM picks
        the survey per query). A provider whose instance is survey-specific — one
        deployment/endpoint/token per survey, like Lasair — overrides this to
        narrow it to the deployment's survey.
        """
        return list(cls.surveys)

    @classmethod
    def secret_config_fields(cls):
        """Dotted ``altdata`` paths that must never be sent.

        Defaults to every field the config form renders as a password; a
        provider whose secret uses another widget overrides this.
        """
        return _password_paths(cls.ui_json_schema)

    @classmethod
    def user_credential_secret_fields(cls):
        """Keys of the per-user credential form that hold secrets."""
        return _password_paths(cls.user_credential_ui_schema)

    # subclasses should not modify this
    @classmethod
    def frontend_render_api_info(cls):
        return {
            "methodsImplemented": cls.implements(),
            "formSchemaConfig": cls.form_json_schema_config,
            "uiSchema": cls.ui_json_schema,
            "userCredentialSchema": cls.user_credential_schema,
            "userCredentialUiSchema": cls.user_credential_ui_schema,
            "aliasLookup": cls.alias_lookup,
            "surveys": list(cls.surveys),
            "filterKind": cls.filter_kind,
        }
