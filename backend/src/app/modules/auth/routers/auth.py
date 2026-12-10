from fastapi import APIRouter, Body, Form, Request, Response
from src.app.core.config import settings
from src.app.core.exceptions import InvalidCredentialsException
from src.app.core.rate_limiting import limiter
from src.app.deps.dbs import db_session, redis_client
from src.app.modules.auth.services.auth_service import login, login_mfa, logout
from src.app.modules.auth.services.session_service import getCsrfToken

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/csrf")
async def csrf_token(
    request: Request,
    response: Response,
    redis: redis_client,
):
    response.headers["Cache-Control"] = "no-store"
    token = await getCsrfToken(
        redis,
        request.cookies.get(settings.SESSION_COOKIE_NAME),
    )
    if token is None:
        response.status_code = 204
        return response
    return {"csrf_token": token}


@router.post("/login")
@limiter.limit("5/minute")
async def login_route(    
    request: Request,
    response: Response,
    redis: redis_client,
    session: db_session,
    username: str | None = Form(None),
    password: str | None = Form(None),
    remember_me: bool = Form(False),
    ):
    
    login_response = await login(
        request=request,
        response=response,
        redis=redis,
        session=session,
        username=username,
        password=password,
        remember_me=remember_me,
    )
    
    return login_response

@router.post("/login/mfa")
@limiter.limit("5/minute")
async def login_mfa_route(
    request: Request,
    response: Response,
    redis: redis_client,
    session: db_session,
    mfa_token: str = Body(...),
    mfa_code: str = Body(...),
    remember_me: bool = Body(False),
):
    login_mfa_response = await login_mfa(        
        request=request,
        response=response,
        redis=redis,
        session=session,
        mfa_token=mfa_token,
        mfa_code=mfa_code,
        remember_me=remember_me,
    )

    return login_mfa_response

@router.post("/logout")
async def logout_route(
    request: Request, 
    response: Response, 
    redis: redis_client):

    logout_response = await logout(
        request=request, 
        response=response, 
        redis=redis
    )

    return logout_response