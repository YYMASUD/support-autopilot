from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.config import Settings
from app.core.security import hash_password, verify_password
from app.models import User, utcnow

logger = logging.getLogger(__name__)

# Used when the account does not exist so bad email and bad password take similar time.
_DUMMY_HASH = hash_password("not-a-real-password")


class UserError(ValueError):
    pass


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def create_user(
    session: Session,
    *,
    email: str,
    name: str,
    password: str,
    role: str = "agent",
) -> User:
    address = normalize_email(email)
    if "@" not in address or len(address) > 320:
        raise UserError("a valid email address is required")
    if role not in c.USER_ROLES:
        raise UserError(f"role must be one of {c.USER_ROLES}")
    if len(password) < 8:
        raise UserError("password must be at least 8 characters")
    if session.scalar(select(User).where(User.email == address)) is not None:
        raise UserError("a user with that email already exists")

    user = User(
        email=address,
        name=(name or address).strip()[:200],
        password_hash=hash_password(password),
        role=role,
        active=True,
    )
    session.add(user)
    session.commit()
    return user


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not user.active:
        return None

    user.last_login_at = utcnow()
    session.commit()
    return user


def ensure_bootstrap_admin(session: Session, settings: Settings) -> User | None:
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        return None
    existing = session.scalar(select(func.count(User.id))) or 0
    if existing:
        return None
    try:
        user = create_user(
            session,
            email=settings.bootstrap_admin_email,
            name=settings.bootstrap_admin_name,
            password=settings.bootstrap_admin_password,
            role="owner",
        )
    except UserError:
        logger.exception("Could not create bootstrap admin")
        return None
    logger.info("Created bootstrap owner %s", user.email)
    return user
