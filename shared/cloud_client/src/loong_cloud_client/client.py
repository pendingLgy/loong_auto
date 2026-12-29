"""HTTPX 云端 SDK：按调用传入令牌，禁止自动重试。"""

from typing import List, TypeVar
from urllib.parse import quote

import httpx
from loong_contracts.agent.models import LoopEvent
from loong_contracts.request.login import (
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
)
from loong_contracts.request.message import AddMessageRequest
from loong_contracts.request.session import CreateSessionRequest, UpdateSessionRequest
from loong_contracts.request.tool_execution import UpdateToolExecutionRequest
from loong_contracts.request.working_directory import (
    CreateWorkingDirectoryRequest,
    UpdateWorkingDirectoryRequest,
)
from loong_contracts.response.base import BasePageResponse, BaseResponse
from loong_contracts.response.login import LoginResponse, UserInfoResponse
from loong_contracts.response.message import RawMessageResponse
from loong_contracts.response.session import SessionSimpleResponse
from loong_contracts.response.supplier import SupplierResponse
from loong_contracts.response.tool_execution import ToolExecutionResponse
from loong_contracts.response.workspace import WorkspaceResponse
from pydantic import BaseModel, SecretStr, TypeAdapter

T = TypeVar("T")
HeadersLike = httpx.Headers | dict[str, str] | list[tuple[str, str]] | None


def _wire(value):
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    if isinstance(value, BaseModel):
        return {name: _wire(getattr(value, name)) for name in type(value).model_fields}
    if isinstance(value, dict):
        return {key: _wire(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_wire(item) for item in value]
    return value


def _segment(value: str) -> str:
    if not value or value in {".", ".."}:
        raise ValueError("路径标识不能为空或为相对路径")
    return quote(value, safe="")


class CloudClient:
    def __init__(self, client: httpx.AsyncClient, prefix: str = ""):
        self.http = client
        self.auth = AuthAPI(self, prefix)
        self.messages = MessagesAPI(self, prefix)
        self.complete = ChatCompleteAPI(self, prefix)
        self.events = EventsAPI(self, prefix)
        self.workspaces = WorkspacesAPI(self, prefix)
        self.sessions = SessionsAPI(self, prefix)
        self.supplier = SupplierAPI(self, prefix)
        self.tool_executions = ToolExecutionsAPI(self, prefix)
        self.prefix = prefix

    def build_request(self, method, path, **kwargs):
        return self.http.build_request(method, path, **kwargs)

    async def send(self, request, *, stream=False):
        return await self.http.send(request, stream=stream)

    async def request(
        self,
        method: str,
        path: str,
        response_type: type[T],
        *,
        body=None,
        params=None,
        headers: HeadersLike = None,
    ) -> T:
        request = self.build_request(
            method,
            path,
            json=_wire(body) if body is not None else None,
            params=params,
            headers=headers,
        )
        response = await self.send(request)
        response.raise_for_status()
        data = response.json()
        return TypeAdapter(response_type).validate_python(data)

    async def stream_response(
        self,
        method: str,
        path: str,
        *,
        body=None,
        headers: HeadersLike = None,
    ) -> httpx.Response:
        """
        发送 SSE 流式请求，返回打开的 httpx.Response 对象。
        【注意】关闭连接的责任完全交由调用方（在消费完流或发生异常后调用 response.aclose()）。
        """
        req_headers = httpx.Headers(headers) if headers is not None else httpx.Headers()
        req_headers.setdefault("Accept", "text/event-stream")
        request = self.build_request(
            method,
            path,
            headers=req_headers,
            json=_wire(body) if body else None,
        )
        response = await self.send(request, stream=True)
        try:
            response.raise_for_status()
            if not response.headers.get("content-type", "").startswith("text/event-stream"):
                raise ValueError("云端未返回 SSE 响应")
            return response
        except Exception:
            await response.aclose()
            raise


class AuthAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def login(self, body: LoginRequest, *, headers: HeadersLike = None):
        return await self.client.request(
            "POST", f"{self.prefix}/api/auth/login", BaseResponse[LoginResponse], body=body, headers=headers
        )

    async def register(self, body: RegisterRequest, *, headers: HeadersLike = None):
        return await self.client.request(
            "POST", f"{self.prefix}/api/auth/register", BaseResponse[UserInfoResponse], body=body, headers=headers
        )

    async def refresh_token(self, body: RefreshTokenRequest, *, headers: HeadersLike = None):
        return await self.client.request(
            "POST", f"{self.prefix}/api/auth/refresh_token", BaseResponse[str], body=body, headers=headers
        )

    async def me(self, *, headers: HeadersLike = None):
        return await self.client.request(
            "GET", f"{self.prefix}/api/auth/me", BaseResponse[UserInfoResponse], headers=headers
        )

    async def logout(self, *, headers: HeadersLike = None):
        return await self.client.request(
            "POST", f"{self.prefix}/api/auth/logout", BaseResponse[None], headers=headers
        )


class MessagesAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def list(
        self,
        session_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        headers: HeadersLike = None,
    ) -> BasePageResponse[list[RawMessageResponse]]:
        return await self.client.request(
            "GET",
            f"{self.prefix}/api/messages",
            BasePageResponse[list[RawMessageResponse]],
            params={"session_id": session_id, "page": page, "page_size": page_size},
            headers=headers,
        )

    async def list_tree(
        self,
        session_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
        headers: HeadersLike = None,
    ) -> BasePageResponse[List[RawMessageResponse]]:
        return await self.client.request(
            "GET",
            f"{self.prefix}/api/messages/{session_id}/tree",
            BasePageResponse[List[RawMessageResponse]],
            params={"page": page, "page_size": page_size},
            headers=headers,
        )


class ChatCompleteAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def chat_complete(
        self,
        client_id: str,
        session_id: str,
        body: AddMessageRequest,
        *,
        headers: HeadersLike = None,
    ):
        """非流式对话：提交消息并同步返回一轮结果。"""
        return await self.client.request(
            "POST",
            f"{self.prefix}/api/complete/chat/{_segment(client_id)}/complete/{_segment(session_id)}",
            BaseResponse[LoopEvent],
            body=body,
            headers=headers,
        )


class EventsAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def subscribe(self, *, headers: HeadersLike = None) -> httpx.Response:
        """返回事件订阅的 SSE 响应对象，由调用方管理生命周期。"""
        return await self.client.stream_response(
            "GET", f"{self.prefix}/api/events/chat/sse_sub", headers=headers
        )

    async def submit(
        self,
        sub_id: str,
        session_id: str,
        body: AddMessageRequest,
        *,
        headers: HeadersLike = None,
    ) -> BaseResponse[None]:
        """向已订阅的连接提交一轮消息。"""
        return await self.client.request(
            "POST",
            f"{self.prefix}/api/events/chat/{_segment(sub_id)}/messages/{_segment(session_id)}",
            BaseResponse[None],
            body=body,
            headers=headers,
        )

    async def retry(
        self,
        sub_id: str,
        session_id: str,
        body: AddMessageRequest,
        *,
        headers: HeadersLike = None,
    ) -> BaseResponse[None]:
        """向已订阅的连接提交一轮消息。"""
        return await self.client.request(
            "POST",
            f"{self.prefix}/api/events/chat/{_segment(sub_id)}/messages/{_segment(session_id)}/retry",
            BaseResponse[None],
            body=body,
            headers=headers,
        )

    async def stop(
        self,
        session_id: str,
        *,
        headers: HeadersLike = None,
    ) -> BaseResponse[None]:
        """向已订阅的连接提交一轮消息。"""
        return await self.client.request(
            "POST",
            f"{self.prefix}/api/events/chat/{_segment(session_id)}/stop",
            BaseResponse[None],
            headers=headers,
        )

class WorkspacesAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def list(self, *, page: int = 1, page_size: int = 20, headers: HeadersLike = None):
        return await self.client.request(
            "GET",
            f"{self.prefix}/api/workspace",
            BasePageResponse[list[WorkspaceResponse]],
            params={"page": page, "page_size": page_size},
            headers=headers,
        )

    async def create(
        self, body: CreateWorkingDirectoryRequest, *, headers: HeadersLike = None
    ) -> BaseResponse[WorkspaceResponse]:
        return await self.client.request(
            "POST", f"{self.prefix}/api/workspace", BaseResponse[WorkspaceResponse], body=body, headers=headers
        )

    async def get(self, workspace_id: int, *, headers: HeadersLike = None):
        return await self.client.request(
            "GET", f"{self.prefix}/api/workspace/{workspace_id}", BaseResponse[WorkspaceResponse], headers=headers
        )

    async def update(
        self, workspace_id: int, body: UpdateWorkingDirectoryRequest, *, headers: HeadersLike = None
    ) -> BaseResponse[WorkspaceResponse]:
        return await self.client.request(
            "PUT",
            f"{self.prefix}/api/workspace/{workspace_id}",
            BaseResponse[WorkspaceResponse],
            body=body,
            headers=headers,
        )

    async def delete(self, workspace_id: int, *, headers: HeadersLike = None):
        return await self.client.request(
            "DELETE", f"{self.prefix}/api/workspace/{workspace_id}", BaseResponse[dict], headers=headers
        )


class SessionsAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def list(
        self,
        *,
        workspace_id: int,
        page: int = 1,
        page_size: int = 20,
        headers: HeadersLike = None,
    ):
        params = {"page": page, "page_size": page_size}
        if workspace_id is not None:
            params["workspace_id"] = workspace_id
        return await self.client.request(
            "GET",
            f"{self.prefix}/api/sessions",
            BasePageResponse[list[SessionSimpleResponse]],
            params=params,
            headers=headers,
        )

    async def create(self, body: CreateSessionRequest, *, headers: HeadersLike = None):
        return await self.client.request(
            "POST", f"{self.prefix}/api/sessions", BaseResponse[SessionSimpleResponse], body=body, headers=headers
        )

    async def get(self, session_id: str, workspace_id: int, *, headers: HeadersLike = None):
        return await self.client.request(
            "GET",
            f"{self.prefix}/api/sessions/{_segment(session_id)}",
            BaseResponse[SessionSimpleResponse],
            params={"workspace_id": workspace_id},
            headers=headers,
        )

    async def update(self, session_id: str, body: UpdateSessionRequest, *, headers: HeadersLike = None):
        return await self.client.request(
            "PUT",
            f"{self.prefix}/api/sessions/{_segment(session_id)}",
            BaseResponse[SessionSimpleResponse],
            body=body,
            headers=headers,
        )


class SupplierAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def get(self, *, headers: HeadersLike = None) -> BaseResponse[SupplierResponse]:
        """获取按 view 过滤后的模型供应商目录。"""
        return await self.client.request(
            "GET", f"{self.prefix}/api/supplier", BaseResponse[SupplierResponse], headers=headers
        )


class ToolExecutionsAPI:
    def __init__(self, client: CloudClient, prefix: str = ""):
        self.client = client
        self.prefix = prefix

    async def update(
        self, execution_id: int, body: UpdateToolExecutionRequest, *, headers: HeadersLike = None
    ) -> BaseResponse[ToolExecutionResponse]:
        return await self.client.request(
            "PUT",
            f"{self.prefix}/api/tool-executions/{execution_id}",
            BaseResponse[ToolExecutionResponse],
            body=body,
            headers=headers,
        )
