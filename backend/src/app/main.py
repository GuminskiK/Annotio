import asyncio
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from src.app.core.config import settings
from src.app.core.health import check_db, check_disk, check_redis
from src.app.core.logger import get_logger, setup_logging
from src.app.core.logging_middleware import StructlogMiddleware
from src.app.core.rate_limiting import custom_rate_limit_handler, limiter
from src.app.deps.dbs import db_deps, db_session, redis_client
from src.app.modules.audit.routers import ranking
from src.app.modules.auth.routers import apikeys, auth, sessions, two_fa, users
from src.app.modules.auth.services.session_service import (
    getSessionDataFromCookie,
    verifyCsrfToken,
)
from src.app.modules.campaigns.routers import campaigns
from src.app.modules.finance.routers import (
    payment_operations,
    stripe_connect,
    transactions,
    wallet,
)
from src.app.modules.monitoring.routers import docker, privacy
from src.app.modules.notifications.routers import notifications
from src.app.modules.tasks.routers import (
    export,
    stats,
    task_assignments,
    tasks,
    uploads,
)

setup_logging(json_logs=False, log_level="INFO")  # SET json_logs=True for Sentry/Loki!
main_logger = get_logger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    import json

    from sqlalchemy.orm import selectinload
    from sqlmodel import select

    from src.app.modules.audit.services.quality_worker import quality_worker
    from src.app.modules.auth.models.BackupCodes import BackupCode
    from src.app.modules.auth.models.Users import Role, User
    from src.app.modules.auth.utils.auth_utils import get_password_hash
    from src.app.modules.auth.utils.email_crypto import encrypt_email
    from src.app.modules.auth.utils.users_utils import get_blind_index
    from src.app.modules.finance.services.reconciliation_worker import reconciliation_worker
    from src.app.modules.monitoring.services.privacy_worker import privacy_worker
    from src.app.modules.tasks.models.ResourceFile import ResourceFile
    from src.app.modules.tasks.models.TaskAssignments import TaskAssignment
    from src.app.modules.tasks.services.export_jobs import export_worker
    from src.app.modules.tasks.services.file_upload_worker import file_upload_worker

    async with db_deps.AsyncSessionLocal() as session:
        query = select(User).options(selectinload(User.api_keys)) # type: ignore[arg-type]
        result = await session.exec(query)
        users_with_keys = result.all()

        for user in users_with_keys:
            for api_key in user.api_keys or []:
                if user.is_blocked or user.is_anonymized or not user.is_activated:
                    await db_deps.get_redis().delete(f"apikey:{api_key.hashed_key}")
                    continue
                await db_deps.get_redis().set(
                    f"apikey:{api_key.hashed_key}",
                    json.dumps({
                        "id": str(api_key.user_id),
                        "session_id": f"api-key:{api_key.id}",
                        "username": user.username,
                        "roles": [getattr(role, "value", role) for role in user.roles],
                        "is_superuser": user.is_superuser,
                        "is_totp_enabled": user.is_totp_enabled,
                        "avatar_url": "/api/users/me/avatar" if user.avatar_url else None,
                        "is_blocked": user.is_blocked,
                    }),
                )

        query_users = select(User)
        result_users = await session.exec(query_users)

        if not result_users.first():
            admin_email = f"{settings.ADMIN_USERNAME}@example.com"

            admin_user = User(
                username=settings.ADMIN_USERNAME,
                email=encrypt_email(admin_email),

                is_superuser=True,
                is_activated=True,
                hashed_password=get_password_hash(settings.ADMIN_PASSWORD),
                email_blind_index=get_blind_index(admin_email),
                is_totp_enabled=False,
            )

            session.add(admin_user)
            await session.commit()
            main_logger.info("initial_admin_created", username=admin_user.username)

    quality_worker_task = asyncio.create_task(quality_worker())
    privacy_worker_task = asyncio.create_task(privacy_worker())
    file_upload_worker_task = asyncio.create_task(file_upload_worker())
    export_worker_task = asyncio.create_task(export_worker())
    reconciliation_worker_task = asyncio.create_task(reconciliation_worker())
    app.state.quality_worker_task = quality_worker_task
    app.state.privacy_worker_task = privacy_worker_task
    app.state.file_upload_worker_task = file_upload_worker_task
    app.state.export_worker_task = export_worker_task
    app.state.reconciliation_worker_task = reconciliation_worker_task
    main_logger.info(
        "application_started",
        quality_worker_interval_seconds=settings.QUALITY_WORKER_INTERVAL_SECONDS,
        privacy_worker_interval_seconds=settings.PRIVACY_WORKER_INTERVAL_SECONDS,
        upload_cleanup_interval_seconds=settings.UPLOAD_CLEANUP_INTERVAL_SECONDS,
    )

    try:
        yield
    finally:
        quality_worker_task.cancel()
        privacy_worker_task.cancel()
        file_upload_worker_task.cancel()
        export_worker_task.cancel()
        reconciliation_worker_task.cancel()
        await asyncio.gather(
            quality_worker_task,
            privacy_worker_task,
            file_upload_worker_task,
            export_worker_task,
            reconciliation_worker_task,
            return_exceptions=True,
        )
        main_logger.info("application_shutdown")

app = FastAPI(
    lifespan=lifespan,     
    title=settings.APP_NAME,
    root_path="/api")

@app.middleware("http")
async def apply_security_headers_and_check_origin(request: Request, call_next):
    unsafe_methods = {"POST", "PUT", "PATCH", "DELETE"}
    session_cookie = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if request.method in unsafe_methods:
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin is None and referer:
            parsed_referer = urlsplit(referer)
            origin = f"{parsed_referer.scheme}://{parsed_referer.netloc}"

        fetch_site = request.headers.get("sec-fetch-site")
        origin_is_untrusted = (
            origin is not None
            and origin.rstrip("/") not in settings.allowed_origins
        )
        origin_is_missing_for_cross_site = (
            origin is None and fetch_site in {"cross-site", "same-site"}
        )
        if origin_is_untrusted or origin_is_missing_for_cross_site:
            return JSONResponse(
                status_code=403,
                content={"detail": "Untrusted request origin"},
            )

        if session_cookie:
            redis = db_deps.get_redis()
            session_data = await getSessionDataFromCookie(redis, session_cookie)
            if session_data and not await verifyCsrfToken(
                redis,
                session_data.session_id,
                request.headers.get("x-csrf-token"),
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "CSRF token missing or invalid"},
                )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if settings.SESSION_SECURE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, custom_rate_limit_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(StructlogMiddleware)

app.include_router(users.router)
app.include_router(auth.router)
app.include_router(apikeys.router)
app.include_router(two_fa.router)
app.include_router(sessions.router)
app.include_router(payment_operations.router)
app.include_router(stripe_connect.router)
app.include_router(stripe_connect.webhook_router)
app.include_router(transactions.router)
app.include_router(wallet.router)
app.include_router(campaigns.router)
app.include_router(tasks.router)
app.include_router(task_assignments.router)
app.include_router(uploads.router)
app.include_router(stats.router)
app.include_router(export.router)
app.include_router(ranking.router)
app.include_router(notifications.router)
app.include_router(docker.router)
app.include_router(privacy.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "Origin",
        "X-API-Key",
        "X-CSRF-Token",
        "X-Request-ID",
        "X-Requested-With",
    ],
)

@app.get("/")
def read_root():
    return {"Hello": "World"}

@app.get("/health")
async def health(redis: redis_client, db: db_session):
    result = {"status": "ok", "checks": {}}

    # Disk usage
    disk_ok, disk_info = check_disk()
    result["checks"]["disk"] = disk_info
    if not disk_ok:
        result["status"] = "degraded"

    # DB Check
    db_ok, db_info = await check_db(db)
    result["checks"]["db"] = {"ok": db_ok, "info": db_info}
    if not db_ok:
        result["status"] = "down"

    # Redis Check
    redis_ok, redis_info = await check_redis(redis)
    result["checks"]["redis"] = {"ok": redis_ok, "info": redis_info}
    if not redis_ok:
        result["status"] = "down"

    return result
