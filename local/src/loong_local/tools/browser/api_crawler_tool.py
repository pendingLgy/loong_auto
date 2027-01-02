"""接口爬取工具：直接请求接口或读取浏览器捕获的 XHR/fetch 响应。"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from loong_local.tools.base_tool import (
    ABSTool,
    BaseToolParameters,
    ToolContext,
    ToolExecutionError,
)
from loong_local.tools.browser.browser_session import (
    MAX_CAPTURE_BODY,
    CapturedRequest,
    close_browser,
    ensure_page,
    get_captures,
)
from loong_local.tools.tool_schema import build_parameters_schema_from_model


class HeaderItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="请求头名称")
    value: str = Field(description="请求头值")


class ApiCrawlerParameters(BaseToolParameters):
    model_config = ConfigDict(extra="forbid")

    action: Literal["api", "requests", "close"] = Field(
        description=(
            "api=直接请求接口；"
            "requests=读取已捕获的 XHR/fetch 接口；"
            "close=关闭当前会话的浏览器"
        ),
    )
    url: str | None = Field(
        default=None,
        description="action=api 时必填的目标完整 URL",
    )
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"] = Field(
        default="GET",
        description="action=api 时的 HTTP 方法",
    )
    headers: list[HeaderItem] | None = Field(
        default=None,
        description="action=api 时的请求头列表（键值对）",
    )
    request_body: str | None = Field(
        default=None,
        description=(
            "action=api 时的请求体字符串。"
            "若发送 JSON 对象或数组，请传入合法的 JSON 字符串；纯文本则原样传入"
        ),
    )
    body_as_json: bool = Field(
        default=True,
        description="当 request_body 非空时，是否按 JSON 解析后发送；false 则按纯文本发送",
    )
    url_filter: str | None = Field(
        default=None,
        description="action=requests 时按 URL 子串过滤已捕获接口",
    )
    limit: int = Field(
        default=50,
        ge=1,
        le=200,
        description="action=requests 时最多返回条数（1-200）",
    )
    wait_ms: int = Field(
        default=0,
        ge=0,
        le=30_000,
        description="action=requests 前等待响应完成的时间（毫秒，0-30000）",
    )
    headless: bool | None = Field(
        default=None,
        description="首次启动浏览器时是否无头；true 无头，false 有头，null 使用默认无头",
    )
    restart: bool = Field(
        default=False,
        description="为 true 时强制重启当前会话的浏览器（常用于切换有头/无头模式）",
    )
    timeout: float = Field(
        default=30.0,
        gt=0,
        le=120.0,
        description="操作超时时间（秒，大于 0 且不超过 120）",
    )


class ApiCrawlerResult(BaseModel):
    action: str
    url: str | None = None
    title: str | None = None
    method: str | None = None
    status: int | None = None
    headers: dict[str, str] | None = None
    content: str | None = None
    items: list[CapturedRequest] | None = None


def _headers_to_dict(headers: list[HeaderItem] | None) -> dict[str, str] | None:
    if not headers:
        return None
    result: dict[str, str] = {}
    for item in headers:
        name = item.name.strip()
        if name:
            result[name] = item.value
    return result or None


def _build_request_data(
    request_body: str | None,
    body_as_json: bool,
) -> str | dict[str, Any] | list[Any] | None:
    if request_body is None:
        return None
    if not body_as_json:
        return request_body
    try:
        return json.loads(request_body)
    except json.JSONDecodeError as exc:
        raise ToolExecutionError(f"request_body 不是合法的 JSON：{exc}") from exc


class ApiCrawlerTool(ABSTool[ApiCrawlerParameters, ApiCrawlerResult]):
    tool_name = "api_crawler"
    request_model = ApiCrawlerParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("action", "url", "url_filter")

    @classmethod
    def description(cls, provider: str | None = None) -> str:
        """按模型厂商（provider）返回工具描述，并附带各 action 的调用示例；未匹配时默认使用 openai。"""
        base = (
            "直接请求 HTTP 接口（action='api'）、读取浏览器已捕获的 XHR/fetch 响应"
            "（action='requests'），或关闭当前会话的浏览器（action='close'）。"
            "同一会话内共享浏览器上下文与捕获记录；传入 restart=true 可切换有头/无头模式。"
        )
        examples = (
            "Examples:\n"
            "- API POST: "
            '{"action":"api","url":"https://example.com/api/search","method":"POST",'
            '"headers":[{"name":"Authorization","value":"Bearer <token>"}],'
            '"request_body":"{\\"page\\":1}","body_as_json":true}\n'
            "- Captured XHR/fetch: "
            '{"action":"requests","url_filter":"/api/","wait_ms":1000,"limit":20}\n'
            "- Close session: "
            '{"action":"close"}'
        )

        normalized = (provider or "").strip().lower()
        if normalized in {"anthropic", "claude"}:
            return (
                f"{base}\n"
                "<usage>\n"
                "- 优先用 action='api' 做确定性接口调用；需等页面动态请求时用 action='requests'。\n"
                "- 整轮抓取结束后调用 action='close' 释放浏览器。\n"
                "</usage>\n"
                f"{examples}"
            )

        # 未指定或未匹配到特定厂商时，默认走 openai 规范
        return (
            f"{base} "
            "参数约束：headers 传键值对列表；JSON 请求体传合法 JSON 字符串并设 body_as_json=true；"
            "action='requests' 时无需传 url/method。\n"
            f"{examples}"
        )

    @classmethod
    def build_parameters_schema(cls, provider: str | None = None) -> dict[str, Any]:
        """按模型厂商（provider）生成参数 JSON Schema；默认走 request_model，可由子类覆写。"""
        return build_parameters_schema_from_model( cls.request_model, provider)

    async def execute(
        self,
        session_id: str,
        context: ToolContext,
        request: ApiCrawlerParameters,
    ) -> ApiCrawlerResult:
        if request.action == "close":
            try:
                await close_browser(session_id=session_id)
                return ApiCrawlerResult(action="close", content="浏览器会话已关闭")
            except Exception as exc:
                raise ToolExecutionError(f"关闭浏览器失败：{exc}") from exc

        try:
            page = await ensure_page(
                request.headless,
                session_id=session_id,
                restart=request.restart,
            )
        except ImportError as exc:
            raise ToolExecutionError(
                "Playwright 未安装，请安装 playwright 并执行 playwright install chromium",
            ) from exc
        except Exception as exc:
            raise ToolExecutionError(f"启动 Playwright 浏览器失败：{exc}") from exc

        timeout_ms = request.timeout * 1000
        try:
            if request.action == "api":
                if not request.url:
                    raise ToolExecutionError("api 操作必须提供 url")

                headers_dict = _headers_to_dict(request.headers)
                payload = _build_request_data(request.request_body, request.body_as_json)

                fetch_kwargs: dict[str, object] = {
                    "method": request.method,
                    "timeout": timeout_ms,
                }
                if headers_dict is not None:
                    fetch_kwargs["headers"] = headers_dict
                if payload is not None:
                    if isinstance(payload, (dict, list)):
                        fetch_kwargs["data"] = json.dumps(payload, ensure_ascii=False)
                        if not headers_dict or not any(
                            k.lower() == "content-type" for k in headers_dict
                        ):
                            merged_headers = dict(headers_dict or {})
                            merged_headers["Content-Type"] = "application/json"
                            fetch_kwargs["headers"] = merged_headers
                    else:
                        fetch_kwargs["data"] = payload

                response = await page.context.request.fetch(request.url, **fetch_kwargs)
                content = await response.text()
                title = await page.title()
                return ApiCrawlerResult(
                    action="api",
                    url=response.url,
                    title=title,
                    method=request.method,
                    status=response.status,
                    headers=dict(response.headers),
                    content=content[:MAX_CAPTURE_BODY],
                )

            if request.action == "requests":
                if request.wait_ms > 0:
                    await asyncio.sleep(request.wait_ms / 1000)
                items = [
                    item
                    for item in get_captures(session_id=session_id)
                    if not request.url_filter or request.url_filter in item.url
                ]
                return ApiCrawlerResult(
                    action="requests",
                    url=page.url,
                    title=await page.title(),
                    items=items[-request.limit :],
                )

            raise ToolExecutionError(f"不支持的接口爬取操作：{request.action}")
        except ToolExecutionError:
            raise
        except Exception as exc:
            raise ToolExecutionError(f"接口爬取失败：{exc}") from exc
