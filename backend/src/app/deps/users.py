import hashlib
import json
from typing import Annotated
from uuid import UUID

import redis.asyncio as redis
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import APIKeyHeader
from sqlmodel import select
from src.app.core.config import settings
from src.app.core.exceptions import (
    AdminNeededException,
    ForbiddenException,
    NoSessionAndNoAPIKey,
)
from src.app.deps.dbs import db_deps, db_session, redis_pure
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.auth.services.session_service import (
    deleteSession,
    getSessionDataFromCookie,
)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

def _hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()

class AuthDependency:
    def __init__(self, session_cookie_name: str, session_ttl: int, redis: redis.Redis):
        self.session_cookie_name = session_cookie_name
        self.SESSION_TTL = session_ttl
        self.redis = redis

    async def get_current_session(
        self,
        request: Request,
        response: Response,
        db: db_session,
    ) -> CurrentUserContext:
        if not request.cookies.get(self.session_cookie_name) and request.headers.get("X-API-Key"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API keys cannot access this endpoint",
            )
        return await self._authenticate(request, response, db, None)

    async def get_requester_integration_user(
        self,
        request: Request,
        response: Response,
        db: db_session,
        api_key: str | None = Depends(api_key_header),
    ) -> CurrentUserContext:
        user = await self._authenticate(request, response, db, api_key)
        if not user.is_superuser and Role.REQUESTER not in user.roles:
            raise ForbiddenException("The requester role is required")
        return user

    async def get_authenticated_integration_user(
        self,
        request: Request,
        response: Response,
        db: db_session,
        api_key: str | None = Depends(api_key_header),
    ) -> CurrentUserContext:
        return await self._authenticate(request, response, db, api_key)

    async def _authenticate(
        self,
        request: Request,
        response: Response,
        db: db_session,
        api_key: str | None,
    ) -> CurrentUserContext:
        session_cookie = request.cookies.get(self.session_cookie_name)
        if session_cookie:
            session_data = await getSessionDataFromCookie(self.redis, session_cookie)
            if not session_data:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Sesja wygasła lub nie istnieje",
                )

            session_id = session_data.session_id
            redis_key = f"session:{session_id}"
            if session_data.is_blocked:
                await deleteSession(self.redis, session_id)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Konto jest zablokowane",
                )

            user = await db.get(User, session_data.user_id)
            if user is None or user.is_blocked or user.is_anonymized or not user.is_activated:
                await deleteSession(self.redis, session_id)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Konto jest zablokowane lub nieaktywne",
                )

            session_ttl = (
                settings.SESSION_REMEMBER_TTL
                if session_data.remember_me
                else self.SESSION_TTL
            )
            await self.redis.expire(redis_key, session_ttl)
            await self.redis.expire(f"session_csrf:{session_id}", session_ttl)
            
            response.set_cookie(
                key=self.session_cookie_name,
                value=session_cookie,
                max_age=session_ttl,
                httponly=settings.SESSION_HTTP_ONLY,
                secure=settings.SESSION_SECURE,
                samesite=settings.SESSION_SAME_SITE,
            )

            return CurrentUserContext(
                    session_id=session_data.session_id,

                    user_id=user.id,
                    username=user.username,
                    roles=user.roles,
                    is_superuser=user.is_superuser,
                    is_totp_enabled=user.is_totp_enabled,

                    avatar_url="/api/users/me/avatar" if user.avatar_url else None,
            )
        
        if api_key:
            hashed_key = _hash_api_key(api_key)
            redis_cache_key = f"apikey:{hashed_key}"
            
            cached_key_data = await self.redis.get(redis_cache_key)
            if cached_key_data:
                key_data = json.loads(cached_key_data)
                try:
                    user_id = UUID(key_data["id"])
                except (KeyError, TypeError, ValueError):
                    await self.redis.delete(redis_cache_key)
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid API key",
                    )

                user = await db.get(User, user_id)
                key_result = await db.exec(
                    select(APIKey).where(
                        APIKey.hashed_key == hashed_key,
                        APIKey.user_id == user_id,
                    )
                )
                if (
                    user is None
                    or user.is_blocked
                    or user.is_anonymized
                    or not user.is_activated
                    or key_result.one_or_none() is None
                ):
                    await self.redis.delete(redis_cache_key)
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="API key is revoked or the account is inactive",
                    )

                if user.is_superuser or Role.REQUESTER not in user.roles:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="API keys are restricted to requester accounts",
                    )

                return CurrentUserContext(
                    session_id=key_data.get("session_id", f"api-key:{hashed_key}"),

                    user_id=user.id,
                    username=user.username,
                    roles=user.roles,
                    is_superuser=user.is_superuser,
                    is_totp_enabled=user.is_totp_enabled,

                    avatar_url="/api/users/me/avatar" if user.avatar_url else None,
                    auth_method="api_key",
                )

        raise NoSessionAndNoAPIKey()
    
    def get_current_admin_session(self):
        async def _get_current_admin_user(
            current_user: CurrentUserContext = Depends(self.get_current_session)
        ) -> CurrentUserContext:
            if not current_user.is_superuser:
                raise AdminNeededException()
            return current_user
        return _get_current_admin_user


session = db_deps.AsyncSessionLocal()

auth_dependency = AuthDependency(
    session_cookie_name=settings.SESSION_COOKIE_NAME,
    session_ttl=settings.SESSION_TTL,
    redis=redis_pure,
)

CurrentUser = Annotated[CurrentUserContext, Depends(auth_dependency.get_current_session)]
RequesterIntegrationUser = Annotated[
    CurrentUserContext,
    Depends(auth_dependency.get_requester_integration_user),
]
AuthenticatedIntegrationUser = Annotated[
    CurrentUserContext,
    Depends(auth_dependency.get_authenticated_integration_user),
]
AdminUser = Annotated[CurrentUserContext, Depends(auth_dependency.get_current_admin_session())]


def _require_business_role(role: Role):
    async def dependency(user: CurrentUser) -> CurrentUserContext:
        if not user.is_superuser and role not in user.roles:
            raise ForbiddenException(f"The {role.value} role is required")
        return user

    return dependency

WorkerUser = Annotated[
    CurrentUserContext,
    Depends(_require_business_role(Role.WORKER)),
]
AuditorUser = Annotated[
    CurrentUserContext,
    Depends(_require_business_role(Role.AUDITOR)),
]
RequesterUser = Annotated[
    CurrentUserContext,
    Depends(_require_business_role(Role.REQUESTER)),
]