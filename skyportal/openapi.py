import os
import re
from functools import cache
from os.path import join as pjoin

from apispec import APISpec
from apispec.ext.marshmallow import MarshmallowPlugin
from tornado.routing import URLSpec

from . import __version__
from .models import schema
from .utils.api_validate import (
    body_model_from,
    path_parameters_from,
    query_model_from,
    query_parameters_from,
    register_pydantic_schema,
    response_model_from,
)

HTTP_METHODS = ("head", "get", "post", "put", "patch", "delete", "options")

api_description = pjoin(os.path.dirname(__file__), "api_description.md")


def _inject_path_parameters(subspec, method, path):
    """Document `path`'s placeholders from the handler signature, dropping any
    hand-written `in: path` entries so the two cannot drift apart."""
    parameters = path_parameters_from(method, path) + [
        parameter
        for parameter in subspec.get("parameters", [])
        if parameter.get("in") != "path"
    ]
    if parameters:
        subspec["parameters"] = parameters
    else:
        subspec.pop("parameters", None)


def spec_from_handlers(handlers, exclude_internal=True, metadata=None):
    """Generate an OpenAPI spec from Tornado handlers.

    The docstrings of the various http methods of the Tornado handlers
    (`get`, `put`, etc.), should contain OpenAPI yaml after three
    dashed.  E.g.:

    ```yaml
    ---
    summary: Get a source
    description: Retrieve a source
    parameters:
      - in: path
        name: obj_id
        required: false
        schema:
          type: integer
          required: false
    responses:
      200:
        content:
          application/json:
            schema:
              oneOf:
                - SingleSource
                - Error
    ```

    The yaml snippet may contain two top-level keywords, `single` and
    `multiple`, that can be used to disambiguate the OpenAPI spec for
    a single URL that is meant to return both single and multiple
    objects.  E.g., `/api/sources/{obj_id}` may return multiple
    objects if `{obj_id}` is left unspecified.  If these keywords
    are not specified, the OpenAPI snippet is used as is.

    Schemas are automatically resolved to matching Marshmallow objects
    in the `spec` module.  E.g., in the above example we use
    `SingleSource` and `Error`, which refer to `spec.SingleSource` and
    `spec.Error`.  All schemas in `schema` are added to the OpenAPI definition.

    """
    meta = {
        "title": "SkyPortal",
        "version": __version__,
        "openapi_version": "3.0.2",
        "info": {
            "description": open(api_description).read(),
            "x-logo": {
                "url": "https://raw.githubusercontent.com/skyportal/skyportal/main/static/images/skyportal_logo.png",
                "backgroundColor": "#FFFFFF",
                "altText": "SkyPortal logo",
                "href": "https://docs.skyportal.io",
            },
        },
        "security": [{"token": []}],
    }
    if metadata is not None:
        meta.update(metadata)

    openapi_spec = APISpec(
        **meta,
        plugins=[MarshmallowPlugin()],
    )

    token_scheme = {
        "type": "apiKey",
        "in": "header",
        "name": "Authorization",
        "description": "Header should be in the format 'token abcd-efgh-0000-1234'",
    }
    openapi_spec.components.security_scheme("token", token_scheme)

    schema.register_components(openapi_spec)
    import inspect

    from apispec import yaml_utils

    handlers = [
        handler
        for handler in handlers
        if not isinstance(handler, URLSpec) and len(handler) == 2
    ]
    if exclude_internal:
        handlers = [
            (route, handler_cls)
            for (route, handler_cls) in handlers
            if "/internal/" not in route
        ]
    for endpoint, handler in handlers:
        for http_method in HTTP_METHODS:
            method = getattr(handler, http_method)
            if method.__doc__ is None:
                continue

            path_template = endpoint
            path_template = re.sub(r"\(.*?\)\??", "/{}", path_template)
            path_template = re.sub(r"(/)+", "/", path_template)
            path_parameters = path_template.count("{}")

            spec = yaml_utils.load_yaml_from_docstring(method.__doc__)
            # keyword-only parameters (e.g. validated request bodies) and
            # "ignored_args" are not path parameters
            parameters = [
                name
                for name, param in list(inspect.signature(method).parameters.items())[
                    1:
                ]
                if name != "ignored_args"
                and param.kind is not inspect.Parameter.KEYWORD_ONLY
            ]
            parameters = [f"{{{param}}}" for param in parameters]
            parameters = parameters + (path_parameters - len(parameters)) * [
                "",
            ]

            if parameters[-1:] == [""] and path_template.endswith("/{}"):
                path_template = path_template[:-3]

            # `single`/`multiple` docstrings hold one operation spec each;
            # everything else is a single top-level operation. Injections below
            # must target the subspecs, not the (possibly empty) top level.
            multiple_spec = spec.pop("multiple", {})
            single_spec = spec.pop("single", {})
            other_spec = spec

            query_model = query_model_from(method)
            body_model = body_model_from(method)
            response_model = response_model_from(method)

            for subspec in [single_spec, multiple_spec, other_spec]:
                if not subspec:
                    continue

                if not getattr(method, "__authenticated__", False):
                    subspec["security"] = [{}]

                if getattr(method, "__permissions__", None):
                    subspec["description"] = (
                        f"<b>Permission(s) required:</b> <em>{', '.join(method.__permissions__)} (or System admin)</em><br><br>"
                        + subspec.get("description", "")
                    )

                # pydantic models in the method's type hints (keyword-only
                # body/query params, return annotation) override any
                # hand-written docstring sections, so docs match validation
                if query_model is not None:
                    # `single` shares the handler's model but not all its fields
                    fields = (
                        getattr(query_model, "single_fields", None)
                        if subspec is single_spec
                        else None
                    )
                    # a docstring `parameters:` with no entries loads as None
                    subspec["parameters"] = (subspec.get("parameters") or []) + (
                        query_parameters_from(query_model, fields)
                    )

                if body_model is not None:
                    subspec["requestBody"] = {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": register_pydantic_schema(
                                    openapi_spec, body_model
                                )
                            }
                        },
                    }

                if response_model is not None:
                    subspec.setdefault("responses", {})["200"] = {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "allOf": [
                                        {"$ref": "#/components/schemas/Success"},
                                        {
                                            "type": "object",
                                            "properties": {
                                                "data": register_pydantic_schema(
                                                    openapi_spec, response_model
                                                )
                                            },
                                        },
                                    ]
                                }
                            }
                        }
                    }

            for subspec in [single_spec, other_spec]:
                if subspec:
                    path = path_template.format(*parameters)
                    _inject_path_parameters(subspec, method, path)
                    openapi_spec.path(path=path, operations={http_method: subspec})

            if multiple_spec:
                multiple_path_template = path_template.rsplit("/", 1)[0]
                multiple_path = multiple_path_template.format(*parameters[:-1])
                _inject_path_parameters(multiple_spec, method, multiple_path)
                openapi_spec.path(
                    path=multiple_path, operations={http_method: multiple_spec}
                )

    return openapi_spec


@cache
def public_reference():
    from baselayer.app.app_server import handlers as baselayer_handlers

    from .app_server import skyportal_handlers

    return spec_from_handlers(baselayer_handlers + skyportal_handlers).to_dict()


def _reference_score(terms, primary, secondary):
    primary = primary.casefold()
    secondary = secondary.casefold()
    return sum(3 if term in primary else int(term in secondary) for term in terms)


def search_reference(document, query, limit=5):
    """Search the same operations and schemas published by the API reference."""
    query = query.strip().casefold()
    parts = query.split(maxsplit=1)
    method_filter = parts[0] if len(parts) == 2 and parts[0] in HTTP_METHODS else None
    if method_filter:
        query = parts[1]
    terms = set(re.findall(r"[a-z0-9]+", query))

    operations = []
    for path, methods in document.get("paths", {}).items():
        for method, definition in methods.items():
            if method not in HTTP_METHODS or (
                method_filter and method != method_filter
            ):
                continue
            exact = path.casefold() == query
            operation_id = definition.get("operationId") or ""
            summary = definition.get("summary") or ""
            description = definition.get("description") or ""
            parameter_names = [
                parameter["name"]
                for parameter in (definition.get("parameters") or [])
                if "name" in parameter
            ]
            score = _reference_score(
                terms,
                " ".join(
                    [path, operation_id, summary, *(definition.get("tags") or [])]
                ),
                " ".join([description, *parameter_names]),
            )
            if not exact and not score:
                continue

            match = {
                "method": method.upper(),
                "path": path,
                "summary": summary,
                "description": description if exact else description[:300],
                "parameter_names": parameter_names,
            }
            if exact:
                match.update(
                    (key, definition[key])
                    for key in ("parameters", "requestBody", "responses")
                    if key in definition
                )
                match["security"] = definition.get("security", document.get("security"))
            operations.append((exact, score, path, method, match))

    operations.sort(key=lambda row: (-row[0], -row[1], row[2], row[3]))
    if operations and operations[0][0]:
        operations = [row for row in operations if row[0]]

    result = {
        "reference_url": "https://skyportal.io/docs/api.html",
        "operations": [match for *_, match in operations[:limit]],
    }
    if method_filter:
        return result

    schemas = document.get("components", {}).get("schemas", {})
    exact_schema = next((name for name in schemas if name.casefold() == query), None)
    if exact_schema:
        result["schema"] = {"name": exact_schema, "definition": schemas[exact_schema]}

    schema_matches = []
    for name, schema_definition in schemas.items():
        if name == exact_schema:
            continue
        score = _reference_score(
            terms, name, " ".join((schema_definition.get("properties") or {}).keys())
        )
        if score:
            schema_matches.append((-score, name))
    result["schema_matches"] = [name for _, name in sorted(schema_matches)[:limit]]
    return result
