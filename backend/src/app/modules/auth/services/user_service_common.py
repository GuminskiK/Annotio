import redis.asyncio as redis
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.Users import (
    User,
    UserRead,
)
from src.app.modules.auth.services.session_service import (
    deleteSession,
    getSessionsByUserId,
)
from src.app.modules.auth.utils.users_utils import (
    get_plaintext_email,
)


def _user_read_with_plaintext_email(user: User) -> UserRead:
    response = UserRead.model_validate(user)
    response.email = get_plaintext_email(user)
    return response


async def _revoke_user_access(
    session: AsyncSession,
    redis_client: redis.Redis,
    user: User,
) -> None:
    for session_id in await getSessionsByUserId(redis_client, user.id):
        await deleteSession(redis_client, session_id)

    result = await session.exec(select(APIKey).where(APIKey.user_id == user.id))
    for api_key in result.all():
        await redis_client.delete(f"apikey:{api_key.hashed_key}")
        await session.delete(api_key)
    await session.commit()
