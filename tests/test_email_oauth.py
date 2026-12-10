from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.email.imap import ImapPoller
from app.email.oauth import OAuthError, OAuthTokenProvider
from app.email.sender import EmailSender


def oauth_settings(**overrides) -> Settings:
    data = {
        "email_enabled": True,
        "email_address": "support@example.com",
        "email_oauth_provider": "gmail",
        "oauth_client_id": "client-id",
        "oauth_client_secret": "client-secret",
        "oauth_refresh_token": "refresh-token",
        "smtp_host": "smtp.example.com",
        "smtp_starttls": False,
        "smtp_username": "support@example.com",
        "imap_host": "imap.example.com",
        "imap_username": "support@example.com",
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)


def test_oauth_token_refresh_and_cache():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"access_token": "token-1", "expires_in": 3600})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OAuthTokenProvider(oauth_settings(), client=client)

    assert provider.access_token() == "token-1"
    assert provider.access_token() == "token-1"
    assert len(calls) == 1
    assert b"grant_type=refresh_token" in calls[0].content
    assert provider.xoauth2_string("me") == "user=me\x01auth=Bearer token-1\x01\x01"
    client.close()


def test_graph_token_url_uses_tenant():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"access_token": "graph-token", "expires_in": 3600})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OAuthTokenProvider(
        oauth_settings(email_oauth_provider="graph", oauth_tenant_id="contoso"),
        client=client,
    )
    assert provider.access_token() == "graph-token"
    assert seen["url"] == "https://login.microsoftonline.com/contoso/oauth2/v2.0/token"
    client.close()


def test_oauth_refresh_failure_raises():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(400)))
    provider = OAuthTokenProvider(oauth_settings(), client=client)
    with pytest.raises(OAuthError):
        provider.access_token()
    client.close()


class FakeTokenProvider:
    def xoauth2_string(self, username: str) -> str:
        return f"user={username}\x01auth=Bearer fake-token\x01\x01"


def test_smtp_uses_xoauth2(monkeypatch):
    seen = {}

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def starttls(self):
            pass

        def auth(self, mechanism, callback):
            seen["mechanism"] = mechanism
            seen["string"] = callback(b"")

        def login(self, username, password):
            raise AssertionError("password auth should not run for OAuth")

        def send_message(self, message):
            seen["sent"] = True

    monkeypatch.setattr("app.email.sender.smtplib.SMTP", FakeSMTP)
    sender = EmailSender(oauth_settings(), token_provider=FakeTokenProvider())
    sender.send(
        {
            "type": "auto_reply",
            "to": "customer@example.com",
            "subject": "Hello",
            "body": "Body",
        }
    )

    assert seen["mechanism"] == "XOAUTH2"
    assert seen["string"].startswith("user=support@example.com\x01auth=Bearer fake-token")
    assert seen["sent"] is True


def test_imap_uses_xoauth2(monkeypatch):
    seen = {}

    class FakeIMAP:
        def __init__(self, host, port):
            seen["host"] = host

        def authenticate(self, mechanism, callback):
            seen["mechanism"] = mechanism
            seen["string"] = callback(b"")

        def login(self, username, password):
            raise AssertionError("password auth should not run for OAuth")

    monkeypatch.setattr("app.email.imap.imaplib.IMAP4_SSL", FakeIMAP)
    poller = ImapPoller(oauth_settings(), token_provider=FakeTokenProvider())
    client = poller._connect()

    assert isinstance(client, FakeIMAP)
    assert seen["mechanism"] == "XOAUTH2"
    assert seen["string"] == (b"user=support@example.com\x01auth=Bearer fake-token\x01\x01")
