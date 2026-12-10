from __future__ import annotations

import pytest
from sqlalchemy import select

from app.config import Settings
from app.core.security import hash_password, verify_password
from app.models import User
from app.services.users import (
    UserError,
    authenticate,
    create_user,
    ensure_bootstrap_admin,
)


def test_password_hash_round_trip():
    encoded = hash_password("correct horse battery staple")
    assert encoded != "correct horse battery staple"
    assert verify_password("correct horse battery staple", encoded) is True
    assert verify_password("wrong password", encoded) is False


def test_password_verification_rejects_corrupt_hash():
    assert verify_password("anything", "not-a-valid-hash") is False


def test_create_and_authenticate_user(client):
    with client.app.state.session_factory() as session:
        user = create_user(
            session,
            email=" New.Agent@Example.com ",
            name="New Agent",
            password="password-123",
            role="agent",
        )
        assert user.email == "new.agent@example.com"

        authenticated = authenticate(session, "new.agent@example.com", "password-123")
        assert authenticated is not None
        assert authenticated.last_login_at is not None

        assert authenticate(session, "new.agent@example.com", "wrong") is None
        assert authenticate(session, "missing@example.com", "password-123") is None


def test_user_validation(client):
    with client.app.state.session_factory() as session:
        with pytest.raises(UserError, match="valid email"):
            create_user(session, email="nope", name="", password="password-123")
        with pytest.raises(UserError, match="at least 8"):
            create_user(session, email="short@example.com", name="", password="short")
        with pytest.raises(UserError, match="role"):
            create_user(
                session,
                email="role@example.com",
                name="",
                password="password-123",
                role="superadmin",
            )

        create_user(session, email="dup@example.com", name="", password="password-123")
        with pytest.raises(UserError, match="already exists"):
            create_user(session, email="dup@example.com", name="", password="password-123")


def test_bootstrap_only_runs_when_empty(client):
    with client.app.state.session_factory() as session:
        count = len(list(session.scalars(select(User))))
        assert count == 1

        settings = Settings(
            _env_file=None,
            bootstrap_admin_email="second@example.com",
            bootstrap_admin_password="password-123",
        )
        assert ensure_bootstrap_admin(session, settings) is None
        assert len(list(session.scalars(select(User)))) == 1
