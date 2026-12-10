from __future__ import annotations

import time

import httpx

from app.config import Settings

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GRAPH_TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"

GOOGLE_SCOPE = "https://mail.google.com/"
GRAPH_SCOPE = (
    "https://outlook.office.com/IMAP.AccessAsUser.All "
    "https://outlook.office.com/SMTP.Send offline_access"
)


class OAuthError(RuntimeError):
    pass


class OAuthTokenProvider:
    """Refresh-token cache for Gmail / Microsoft Graph XOAUTH2."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=10.0)
        self._token: str | None = None
        self._expires_at: float = 0.0

    def access_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        self._refresh()
        assert self._token is not None
        return self._token

    def _refresh(self) -> None:
        settings = self.settings
        provider = settings.email_oauth_provider
        if provider not in {"gmail", "graph"}:
            raise OAuthError("EMAIL_OAUTH_PROVIDER must be gmail or graph")
        if not (
            settings.oauth_client_id
            and settings.oauth_client_secret
            and settings.oauth_refresh_token
        ):
            raise OAuthError("OAuth client id, secret, and refresh token are required")

        data = {
            "grant_type": "refresh_token",
            "client_id": settings.oauth_client_id,
            "client_secret": settings.oauth_client_secret,
            "refresh_token": settings.oauth_refresh_token,
        }
        scope = settings.oauth_scope or (GOOGLE_SCOPE if provider == "gmail" else GRAPH_SCOPE)
        if scope:
            data["scope"] = scope

        try:
            response = self._client.post(_token_url(settings), data=data)
        except httpx.HTTPError as exc:
            raise OAuthError("OAuth token request failed") from exc

        if response.status_code >= 400:
            raise OAuthError(f"OAuth token request returned HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise OAuthError("OAuth token response was not JSON") from exc

        token = payload.get("access_token")
        if not token:
            raise OAuthError("OAuth token response had no access_token")

        self._token = str(token)
        self._expires_at = time.time() + int(payload.get("expires_in") or 3600)

    def xoauth2_string(self, username: str) -> str:
        return f"user={username}\x01auth=Bearer {self.access_token()}\x01\x01"

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


def _token_url(settings: Settings) -> str:
    if settings.oauth_token_url:
        return settings.oauth_token_url
    if settings.email_oauth_provider == "graph":
        tenant = settings.oauth_tenant_id or "common"
        return GRAPH_TOKEN_URL.format(tenant=tenant)
    return GOOGLE_TOKEN_URL


def build_oauth_provider(settings: Settings) -> OAuthTokenProvider | None:
    if not settings.email_oauth_provider or not settings.oauth_refresh_token:
        return None
    return OAuthTokenProvider(settings)
