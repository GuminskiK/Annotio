from typing import Any, cast
from uuid import UUID

from sqlmodel import select
from sqlalchemy.orm import selectinload
from src.app.deps.dbs import db_session
from src.app.modules.auth.models.Users import User
from src.app.modules.auth.utils.email_crypto import (
    decrypt_email,
    get_email_blind_index,
)


async def get_user_by_id(session: db_session, id: UUID) -> User | None:
    result = await session.exec(
        select(User)
        .options(selectinload(cast(Any, User.backup_codes)))
        .options(selectinload(cast(Any, User.wallet)))
        .where(User.id == id)
    )
    user = result.one_or_none()
    return user

async def get_user_by_username(session: db_session, username: str) -> User | None:
    result = await session.exec(select(User).where(User.username == username))
    user = result.one_or_none()
    return user

async def get_user_by_email(session: db_session, email: str) -> User | None:
    blind_index = get_email_blind_index(email)
    result = await session.exec(select(User).where(User.email_blind_index == blind_index))
    return result.one_or_none()


def get_blind_index(data: str) -> str:
    return get_email_blind_index(data)


def get_plaintext_email(user: User) -> str:
    return decrypt_email(str(user.email))