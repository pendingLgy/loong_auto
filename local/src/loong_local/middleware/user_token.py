"""校验除健康检查与公共转发外的请求是否携带用户身份令牌。"""
from loong_contracts.utils import Response
from loong_contracts.utils.ant_url import CompiledUrlMatcher
from starlette import status
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class UserTokenMiddleware:
    """从 ``X-User-Token`` 读取用户身份，缺失时返回用户身份错误。"""

    def __init__(self, app: ASGIApp):
        self.app = app

    @staticmethod
    def _reject(request: Request, msg: str) -> JSONResponse:
        body = Response.fail(
            request,
            code=status.HTTP_401_UNAUTHORIZED,
            msg=msg,
        )
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content=body.model_dump(mode="json"),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)

        matcher: CompiledUrlMatcher | None = getattr(request.app.state, "white_url_matcher", None)
        if matcher is not None and matcher.match(scope["path"]):
            await self.app(scope, receive, send)
            return

        sub_id = request.headers.get("x-sub-id", "").strip()
        if not sub_id:
            await self._reject(request, "缺少请求头 x-sub-id")(scope, receive, send)
            return

        token = request.headers.get("authorization", "").strip()
        if not token:
            await self._reject(request, "缺少请求头 authorization")(scope, receive, send)
            return

        tenant_id = request.headers.get("x-tenant-id", "").strip()
        if not tenant_id:
            await self._reject(request, "缺少请求头 x-tenant-id")(scope, receive, send)
            return

        user_id = request.headers.get("x-user-id", "").strip()
        if not user_id:
            await self._reject(request, "缺少请求头 x-user-id")(scope, receive, send)
            return

        request.state.tenant_id = tenant_id
        request.state.user_id = user_id
        request.state.sub_id = sub_id
        request.state.token = token

        platform = request.headers.get("x-platform", "").strip()
        if platform:
            request.state.platform = platform

        await self.app(scope, receive, send)
