"""校验除健康检查与公共转发外的请求是否携带用户身份令牌。"""
from loong_contracts.utils import Response
from starlette import status
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from loong_contracts.utils.ant_url import CompiledUrlMatcher


class UserTokenMiddleware:
    """从 ``X-User-Token`` 读取用户身份，缺失时返回用户身份错误。"""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)

        matcher: CompiledUrlMatcher = request.app.state.white_url_matcher
        if matcher.match(scope["path"]):
            await self.app(scope, receive, send)
            return

        user_token = request.headers.get("x-user-token", "").strip()
        if not user_token:
            body = Response.fail(
                request,
                code=status.HTTP_401_UNAUTHORIZED,
                msg="用户身份错误",
            )
            response = JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=body.model_dump(mode="json"),
            )
            await response(scope, receive, send)
            return

        request.state.user_token = user_token
        await self.app(scope, receive, send)
