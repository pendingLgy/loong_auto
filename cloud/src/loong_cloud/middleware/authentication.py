"""HTTP Bearer 认证；白名单支持大小写敏感的 glob 路径匹配。"""

from fastapi import HTTPException, Request

from core.context import RequestContext
from loong_contracts.response.login import UserInfoResponse
from loong_contracts.utils import Response
from loong_contracts.utils.ant_url import CompiledUrlMatcher
from starlette import status
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from loong_cloud.storage.token_service import TokenService
from loong_cloud.storage.user_store import UserStore


class AuthenticationMiddleware:
    def __init__(self, app: ASGIApp, token_service: TokenService, user_store: UserStore):
        self.app = app
        self.token_service = token_service
        self.user_store = user_store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)

        matcher: CompiledUrlMatcher = request.app.state.white_url_matcher
        if matcher.match(scope["path"]):
            await self.app(scope, receive, send)
            return

        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        try:
            if scheme.lower() != "bearer" or not token or " " in token:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, "缺少有效的 Bearer 令牌")
            identity: UserInfoResponse = await self.token_service.authenticate(token)
        except HTTPException as exc:
            body = Response.fail(request, code=exc.status_code, msg=exc.detail)
            response = JSONResponse(status_code=exc.status_code, content=body.model_dump(mode="json"), headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return

        platform = request.headers.get("X-Platform", "web")

        request.state.request_context = RequestContext(supplier=request.app.state.supplier,
                                                       tenant_id=identity.tenant_id,
                                                       user_id=identity.id,
                                                       identity=identity,
                                                       access_token=token,
                                                       platform=platform)

        await self.app(scope, receive, send)
