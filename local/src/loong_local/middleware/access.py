"""限制本地 Host 和浏览器来源。"""
from loong_contracts.utils import Response
from starlette import status
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from loong_contracts.utils.ant_url import CompiledUrlMatcher
from loong_contracts.utils.ip_matcher import IpMatcher


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp, allowed_hosts: list[str]):
        self.app, self.allowed_hosts = app, frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            request = Request(scope)

            ip_matcher: IpMatcher = request.app.state.ip_matcher
            if not ip_matcher.match(request.url.hostname):
                body = Response.fail(request, code=status.HTTP_400_BAD_REQUEST, msg="不允许的 Host")
                response = JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=body.model_dump(mode="json"))
                await response(scope, receive, send)
                return

            matcher: CompiledUrlMatcher = request.app.state.white_url_matcher
            if matcher.match(scope["path"]):
                await self.app(scope, receive, send)
                return

            if request.app.state.enable_security_token:
                security_token = request.headers.get("x-security-token", "")
                if security_token != request.app.state.security_token:
                    body = Response.fail(request, code=status.HTTP_403_FORBIDDEN,
                                         msg="Security Token错误")
                    response = JSONResponse(status_code=status.HTTP_403_FORBIDDEN,
                                            content=body.model_dump(mode="json"))
                    await response(scope, receive, send)
                    return

        await self.app(scope, receive, send)
