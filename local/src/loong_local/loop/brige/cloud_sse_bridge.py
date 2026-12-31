"""Cloud SSE 连接桥接：同步建连校验、后台 Task 持续读流、写入内存 stream 缓存并安全关闭。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress

import httpx
from httpx import Headers
from loguru import logger

from loong_contracts.agent.models import LoopEvent
from loong_local.loop.brige.sse_event import SSESubscription


class CloudSSEBridge:
    def __init__(self, cloud_client, client_id: str) -> None:
        self.cloud_client = cloud_client
        self.client_id = client_id

        self._response = None
        self._stream: SSESubscription = SSESubscription(client_id)
        self._lock = asyncio.Lock()
        self._connected: bool = False
        self._reader_task: asyncio.Task | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    def subscribe(self) -> SSESubscription:
        if self._stream.closed:
            self._stream = SSESubscription(self.client_id)
        return self._stream

    async def start(self, headers: Headers) -> None:
        """同步建立 SSE 连接并校验状态码，随后启动后台 Task 持续读取流。"""
        async with self._lock:
            if (
                self._connected
                and self._reader_task is not None
                and not self._reader_task.done()
            ):
                return
            if self._stream.closed:
                self._stream = SSESubscription(self.client_id)

        response = None
        try:
            response = await self.cloud_client.events.subscribe(headers=headers)
            response.raise_for_status()
        except Exception:
            if response is not None:
                with suppress(Exception):
                    await response.aclose()
            async with self._lock:
                self._connected = False
                self._response = None
            raise

        async with self._lock:
            self._response = response
            self._connected = True
            self._reader_task = asyncio.create_task(
                self._read_stream_loop(response),
                name=f"cloud-sse-reader:{self.client_id}",
            )

    async def close(self) -> None:
        """关闭后台读流任务、响应流与内存 SSE 订阅。"""
        async with self._lock:
            self._connected = False
            task = self._reader_task
            self._reader_task = None
            response = self._response
            self._response = None

        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

        if response is not None:
            with suppress(Exception):
                await response.aclose()

        await self._stream.close()

    async def _mark_failed(self, response=None) -> None:
        async with self._lock:
            self._connected = False
            if self._response is response or response is None:
                self._response = None

    async def _iter_sse_events(self, response) -> AsyncIterator[LoopEvent]:
        buffer = ""
        data_lines: list[str] = []

        async for chunk in response.aiter_text():
            if not chunk:
                continue
            buffer += chunk
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                stripped = line.rstrip("\r").strip()
                if not stripped:
                    if data_lines:
                        yield LoopEvent.model_validate_json("\n".join(data_lines))
                        data_lines.clear()
                    continue
                if stripped.startswith("data:"):
                    data_lines.append(stripped[5:].lstrip())

        tail = buffer.rstrip("\r").strip()
        if tail.startswith("data:"):
            data_lines.append(tail[5:].lstrip())
        if data_lines:
            yield LoopEvent.model_validate_json("\n".join(data_lines))

    async def _read_stream_loop(self, response) -> None:
        try:
            async for event in self._iter_sse_events(response):
                if not self._connected or self._stream.closed:
                    break
                self._stream.enqueue(event)
        except asyncio.CancelledError:
            raise
        except httpx.HTTPStatusError as exc:
            err_response = exc.response
            body = await self._read_error_body(err_response)
            logger.error(
                "cloud sse http status error client_id={} status={} headers={} body={} error={}",
                self.client_id,
                err_response.status_code,
                dict(err_response.headers),
                body,
                exc,
            )
        except httpx.HTTPError as exc:
            headers_info = dict(response.headers) if response is not None else None
            status_code = response.status_code if response is not None else None
            body = await self._read_error_body(response) if response is not None else ""
            logger.error(
                "cloud sse http error client_id={} status={} headers={} body={} error={}",
                self.client_id,
                status_code,
                headers_info,
                body,
                exc,
            )
        except Exception as exc:
            logger.exception("cloud sse stream error client_id={}: {}", self.client_id, exc)
        finally:
            async with self._lock:
                if self._response is response:
                    self._response = None
                if self._reader_task is asyncio.current_task():
                    self._reader_task = None
                self._connected = False
            if response is not None:
                with suppress(Exception):
                    await response.aclose()

    @staticmethod
    async def _read_error_body(response, max_bytes: int = 4096) -> str:
        if response is None:
            return ""
        with suppress(Exception):
            aread = getattr(response, "aread", None)
            if callable(aread):
                raw = await aread()
                if isinstance(raw, bytes):
                    return raw[:max_bytes].decode("utf-8", errors="replace")
                return str(raw)[:max_bytes]
        with suppress(Exception):
            text = getattr(response, "text", None)
            if isinstance(text, str):
                return text[:max_bytes]
        return ""
