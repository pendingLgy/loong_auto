"""接口爬取工具：直接请求接口或读取浏览器捕获的 XHR/fetch 响应。"""
import asyncio
from typing import Any, Literal
from pydantic import BaseModel, Field

from loong_local.tools.base_tool import ABSTool, BaseToolParameters, ToolContext, ToolExecutionError
from loong_local.tools.browser.browser_session import (
    CapturedRequest,
    MAX_CAPTURE_BODY,
    ensure_page,
    get_captures,
)


class ApiCrawlerParameters(BaseToolParameters):
    action: Literal["api", "requests"] = Field(
        description="api=直接请求接口，requests=读取已捕获的 XHR/fetch 接口",
    )
    url: str | None = Field(default=None, description="api 请求地址")
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"] = Field(
        default="GET",
        description="api 请求方法",
    )
    headers: dict[str, str] | None = Field(default=None, description="api 请求头")
    request_body: str | dict[str, Any] | list[Any] | None = Field(
        default=None,
        description="api 请求体；字符串原样发送，对象/数组按 JSON 发送",
    )
    url_filter: str | None = Field(
        default=None,
        description="requests 时按 URL 子串过滤已捕获接口",
    )
    limit: int = Field(default=50, ge=1, le=200, description="requests 最多返回条数")
    wait_ms: int = Field(
        default=0,
        ge=0,
        le=30_000,
        description="requests 前等待响应完成的时间（毫秒）",
    )
    headless: bool | None = Field(
        default=None,
        description="首次启动浏览器时是否无头；true 无头，false 有头，不传默认无头",
    )
    timeout: float = Field(default=30, gt=0, le=120, description="操作超时时间（秒）")


class ApiCrawlerResult(BaseModel):
    action: str
    url: str | None = None
    title: str | None = None
    method: str | None = None
    status: int | None = None
    headers: dict[str, str] | None = None
    content: str | None = None
    items: list[CapturedRequest] | None = None


class ApiCrawlerTool(ABSTool[ApiCrawlerParameters, ApiCrawlerResult]):
    tool_name = "api_crawler"
    description = "直接请求接口，或读取浏览器页面已捕获的 XHR/fetch 接口响应"
    request_model = ApiCrawlerParameters
    requires_approval = True
    uses_sandbox = True
    summary_fields = ("action", "url", "url_filter")

    async def execute(self, context: ToolContext, request: ApiCrawlerParameters) -> ApiCrawlerResult:
        try:
            page = await ensure_page(request.headless)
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
                response = await page.context.request.fetch(
                    request.url,
                    method=request.method,
                    headers=request.headers,
                    data=request.request_body,
                    timeout=timeout_ms,
                )
                content = await response.text()
                return ApiCrawlerResult(
                    action="api",
                    url=response.url,
                    title=await page.title(),
                    method=request.method,
                    status=response.status,
                    headers=dict(response.headers),
                    content=content[:MAX_CAPTURE_BODY],
                )

            if request.action == "requests":
                if request.wait_ms > 0:
                    await asyncio.sleep(request.wait_ms / 1000)
                items = [
                    item for item in get_captures()
                    if not request.url_filter or request.url_filter in item.url
                ]
                return ApiCrawlerResult(
                    action="requests",
                    url=page.url,
                    title=await page.title(),
                    items=items[-request.limit:],
                )

            raise ToolExecutionError(f"不支持的接口爬取操作：{request.action}")
        except ToolExecutionError:
            raise
        except Exception as exc:
            raise ToolExecutionError(f"接口爬取失败：{exc}") from exc
