"""Per-user NASA GCN OAuth2 Authorization Code (+ PKCE) handlers for GCN Circular submission."""

from __future__ import annotations

import secrets
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import sqlalchemy as sa
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ...models import PublicationCredential
from ...utils.app import get_app_base_url
from ...utils.gcn_circulars import (
    DEFAULT_GCN_AUTHORIZE_URL,
    DEFAULT_GCN_BASE_URL,
    DEFAULT_GCN_OAUTH_SCOPES,
    DEFAULT_GCN_TOKEN_URL,
    GcnCircularError,
    build_gcn_authorize_url,
    exchange_gcn_authorization_code,
    generate_pkce_pair,
    resolve_valid_gcn_access_token,
    sign_oauth_state,
    verify_oauth_state,
)
from ..base import BaseHandler

_, cfg = load_env()
log = make_log("api/gcn_circular_auth")

GCN_CREDENTIAL_PROVIDER = "gcn"
GCN_AUTH_CALLBACK_PATH = "/api/gcn_circulars/auth/callback"
GCN_REPORTS_UI_PATH = "/sharing_services/publication_reports"


def get_gcn_submitter_config() -> dict[str, Any]:
    """Read NASA GCN Circular submitter OAuth2 settings from SkyPortal config."""
    raw = cfg.get("gcn.circular_submitter") or {}
    if not isinstance(raw, dict):
        raw = {}
    client_id = str(raw.get("client_id") or "").strip() or None
    client_secret = str(raw.get("client_secret") or "").strip() or None
    base_url = str(raw.get("base_url") or DEFAULT_GCN_BASE_URL).strip()
    authorize_url = str(raw.get("authorize_url") or DEFAULT_GCN_AUTHORIZE_URL).strip()
    token_url = str(raw.get("token_url") or DEFAULT_GCN_TOKEN_URL).strip()
    raw_scopes = raw.get("scopes") or list(DEFAULT_GCN_OAUTH_SCOPES)
    scopes = [str(s).strip() for s in raw_scopes if str(s).strip()] or list(
        DEFAULT_GCN_OAUTH_SCOPES
    )
    callback_url = f"{get_app_base_url().rstrip('/')}{GCN_AUTH_CALLBACK_PATH}"
    return {
        "configured": bool(client_id),
        "client_id": client_id,
        "client_secret": client_secret,
        "base_url": base_url,
        "authorize_url": authorize_url,
        "token_url": token_url,
        "scopes": scopes,
        "callback_url": callback_url,
    }


def _select_gcn_credential(session, user_id: int):
    return session.scalar(
        sa.select(PublicationCredential).where(
            PublicationCredential.user_id == user_id,
            PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
        )
    )


def _gcn_credential_usable(cred) -> bool:
    alt = cred.altdata if cred is not None else {}
    if not alt.get("access_token"):
        return False
    if alt.get("refresh_token") or cred.expires_at is None:
        return True
    return cred.expires_at > datetime.now(UTC).replace(tzinfo=None)


async def load_or_refresh_user_gcn_token(
    Session, user_id: int
) -> tuple[str, str | None]:
    """Load and transparently refresh the stored GCN OAuth2 access token for ``user_id``.

    Returns ``(access_token, username)`` or raises ``GcnCircularError``.
    """
    with Session() as session:
        cred = _select_gcn_credential(session, user_id)
        stored = cred.altdata if cred is not None else None
        username = cred.account_username if cred is not None else None
    if not stored or not stored.get("access_token"):
        raise GcnCircularError(
            "No linked NASA GCN account found. Connect NASA GCN on the Publication Reports page "
            "or use the zero-credential GCN Web Form link.",
            status_code=401,
        )
    gcn_cfg = get_gcn_submitter_config()
    try:
        access_token, updated = await IOLoop.current().run_in_executor(
            None,
            lambda: resolve_valid_gcn_access_token(
                stored,
                client_id=gcn_cfg["client_id"],
                client_secret=gcn_cfg["client_secret"],
                token_url=gcn_cfg["token_url"],
            ),
        )
    except GcnCircularError as exc:
        if exc.status_code not in (400, 401, 403):
            raise
        with Session() as session:
            cred = _select_gcn_credential(session, user_id)
            if cred is not None:
                session.delete(cred)
                session.commit()
        raise GcnCircularError(
            f"The linked NASA GCN account can no longer be used ({exc}). "
            "Connect NASA GCN again on the Publication Reports page.",
            status_code=401,
        ) from exc
    if updated is not None:
        with Session() as session:
            cred = _select_gcn_credential(session, user_id)
            if cred is not None:
                cred.altdata = updated
                cred.account_username = updated.get("username") or cred.account_username
                if updated.get("expires_at") is not None:
                    cred.expires_at = datetime.fromtimestamp(
                        float(updated["expires_at"]), tz=UTC
                    ).replace(tzinfo=None)
                username = cred.account_username
                session.commit()
    return access_token, username


class GcnCircularAuthHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Retrieve current user's NASA GCN Circular OAuth2 connection status
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        gcn_cfg = get_gcn_submitter_config()
        user_id = self.associated_user_object.id
        with self.Session() as session:
            cred = session.scalar(
                PublicationCredential.select(session.user_or_token, mode="read").where(
                    PublicationCredential.user_id == user_id,
                    PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
                )
            )
            alt = cred.altdata if cred is not None else {}
            connected = _gcn_credential_usable(cred)
            expires_at = (
                cred.expires_at.replace(tzinfo=UTC).isoformat()
                if cred is not None and cred.expires_at is not None
                else None
            )
            return self.success(
                data={
                    "configured": gcn_cfg["configured"],
                    "connected": connected,
                    "username": cred.account_username if connected else None,
                    "expires_at": expires_at if connected else None,
                    "has_refresh_token": bool(connected and alt.get("refresh_token")),
                    "base_url": gcn_cfg["base_url"],
                    "callback_url": gcn_cfg["callback_url"],
                }
            )

    @auth_or_token
    async def delete(self):
        """
        ---
        summary: Disconnect current user's stored NASA GCN Circular OAuth2 credentials
        tags:
          - gcn events
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        user_id = self.associated_user_object.id
        with self.Session() as session:
            cred = session.scalar(
                PublicationCredential.select(
                    session.user_or_token, mode="delete"
                ).where(
                    PublicationCredential.user_id == user_id,
                    PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
                )
            )
            if cred is not None:
                session.delete(cred)
                session.commit()
        return self.success(data={"connected": False})


class GcnCircularAuthAuthorizeHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Initiate NASA GCN OAuth2 Authorization Code (+ PKCE) login for circular submission
        tags:
          - gcn events
        parameters:
          - in: query
            name: format
            schema:
              type: string
              enum: [redirect, json]
        responses:
          200:
            content:
              application/json:
                schema: Success
          302:
            description: Redirect to NASA GCN OAuth2 authorization screen
        """
        gcn_cfg = get_gcn_submitter_config()
        if not gcn_cfg["configured"]:
            return self.error(
                "NASA GCN OAuth2 submitter client_id is not configured on this instance "
                "(set gcn.circular_submitter.client_id in config.yaml).",
                status=503,
            )

        user_id = self.associated_user_object.id
        verifier, challenge = generate_pkce_pair()
        nonce = secrets.token_urlsafe(24)
        state = sign_oauth_state(user_id, nonce, cfg["app.secret_key"])

        with self.Session() as session:
            cred = session.scalar(
                sa.select(PublicationCredential).where(
                    PublicationCredential.user_id == user_id,
                    PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
                )
            )
            pending_pkce = {
                "verifier": verifier,
                "nonce": nonce,
                "expires_at": int(time.time()) + 600,
            }
            if cred is None:
                cred = PublicationCredential(
                    user_id=user_id,
                    provider=GCN_CREDENTIAL_PROVIDER,
                )
                cred.altdata = {"pending_pkce": pending_pkce}
                session.add(cred)
            else:
                cred.altdata = {**cred.altdata, "pending_pkce": pending_pkce}
            session.commit()

        authorize_url = build_gcn_authorize_url(
            client_id=gcn_cfg["client_id"],
            redirect_uri=gcn_cfg["callback_url"],
            state=state,
            code_challenge=challenge,
            authorize_url=gcn_cfg["authorize_url"],
            scopes=gcn_cfg["scopes"],
        )
        if str(self.get_query_argument("format", "")).strip().lower() == "json":
            return self.success(
                data={
                    "authorize_url": authorize_url,
                    "callback_url": gcn_cfg["callback_url"],
                }
            )
        return self.redirect(authorize_url)


class GcnCircularAuthCallbackHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Complete NASA GCN OAuth2 Authorization Code callback and store encrypted user tokens
        tags:
          - gcn events
        parameters:
          - in: query
            name: code
            schema:
              type: string
          - in: query
            name: state
            schema:
              type: string
          - in: query
            name: error
            schema:
              type: string
          - in: query
            name: error_description
            schema:
              type: string
        responses:
          302:
            description: Redirect back to the Publication Reports page with status
        """

        def _redirect_error(msg: str):
            qs = urlencode({"gcn_auth": "error", "message": msg[:240]})
            return self.redirect(f"{GCN_REPORTS_UI_PATH}?{qs}")

        oauth_error = self.get_query_argument("error", None)
        if oauth_error:
            desc = self.get_query_argument("error_description", oauth_error)
            return _redirect_error(f"NASA GCN authorization declined: {desc}")

        code = self.get_query_argument("code", None)
        state = self.get_query_argument("state", None)
        if not code or not state:
            return _redirect_error("Missing OAuth2 code or state parameter.")

        parsed_state = verify_oauth_state(state, cfg["app.secret_key"])
        user_id = self.associated_user_object.id
        if parsed_state is None or int(parsed_state["user_id"]) != int(user_id):
            return _redirect_error(
                "Invalid or expired OAuth2 state token. Please try connecting again."
            )

        gcn_cfg = get_gcn_submitter_config()
        if not gcn_cfg["configured"]:
            return _redirect_error("NASA GCN OAuth2 client is not configured.")

        with self.Session() as session:
            cred = session.scalar(
                sa.select(PublicationCredential).where(
                    PublicationCredential.user_id == user_id,
                    PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
                )
            )
            alt = cred.altdata if cred is not None else {}
            pending = alt.get("pending_pkce") if isinstance(alt, dict) else None
            if (
                not isinstance(pending, dict)
                or pending.get("nonce") != parsed_state["nonce"]
                or float(pending.get("expires_at") or 0) < time.time()
                or not pending.get("verifier")
            ):
                return _redirect_error(
                    "OAuth2 PKCE session expired or mismatched. Please try connecting again."
                )
            code_verifier = str(pending["verifier"])

        try:
            token_data = await IOLoop.current().run_in_executor(
                None,
                lambda: exchange_gcn_authorization_code(
                    code,
                    client_id=gcn_cfg["client_id"],
                    redirect_uri=gcn_cfg["callback_url"],
                    code_verifier=code_verifier,
                    client_secret=gcn_cfg["client_secret"],
                    token_url=gcn_cfg["token_url"],
                ),
            )
        except GcnCircularError as exc:
            log(f"GCN OAuth2 exchange failed for user {user_id}: {exc}")
            return _redirect_error(str(exc))
        except Exception as exc:
            log(
                f"GCN OAuth2 exchange unexpected error for user {user_id}: {type(exc).__name__}"
            )
            return _redirect_error("Failed to exchange NASA GCN authorization code.")

        with self.Session() as session:
            cred = session.scalar(
                sa.select(PublicationCredential).where(
                    PublicationCredential.user_id == user_id,
                    PublicationCredential.provider == GCN_CREDENTIAL_PROVIDER,
                )
            )
            if cred is None:
                cred = PublicationCredential(
                    user_id=user_id, provider=GCN_CREDENTIAL_PROVIDER
                )
                session.add(cred)
            cred.account_username = token_data.get("username") or None
            if token_data.get("expires_at") is not None:
                cred.expires_at = datetime.fromtimestamp(
                    float(token_data["expires_at"]), tz=UTC
                ).replace(tzinfo=None)
            else:
                cred.expires_at = None
            cred.altdata = {
                "access_token": token_data["access_token"],
                "refresh_token": token_data.get("refresh_token"),
                "username": token_data.get("username"),
                "scope": token_data.get("scope"),
                "expires_at": token_data.get("expires_at"),
                "connected_at": datetime.now(UTC).isoformat(),
            }
            session.commit()

        qs = urlencode(
            {
                "gcn_auth": "connected",
                "username": token_data.get("username") or "",
            }
        )
        return self.redirect(f"{GCN_REPORTS_UI_PATH}?{qs}")
