"""简单模型循环：本地工具直接处理，远程工具返回客户端。"""
import copy
import time
from collections.abc import Awaitable, Callable
from contextlib import aclosing

from loong_cloud.agent.adapters import ModelError
from loong_cloud.agent.executor import ModelExecutor
from loong_cloud.agent.message_handler import build_tool_call_message
from loong_cloud.config.config_model import ModelConfig
from loong_contracts.agent.models import LoopEvent, Message, ModelRequest, ToolCall
from loong_contracts.common.llm_message_constant import GlobalMessageRole, GlobalMessageStatus
from loong_contracts.utils import uuid_util


class AgentLoop:
    """每次请求新建实例；消息历史由调用方保存并在下次调用时传入。"""

    def __init__(
        self,
        executor: ModelExecutor,
        config: ModelConfig,
        local_executor: dict[str, Callable[[ToolCall], Awaitable[str]]] | None,
        request: ModelRequest,
    ):
        self.executor = executor
        self.config = config
        self.local_executors = local_executor
        self.request = request

        self.client_id = request.client_id
        self.sub_id = request.sub_id
        self.session_id = request.session_id
        self.enable_summary = request.enable_summary

    async def _execute_local(self, call: ToolCall) -> str:
        """从本地执行器集合中选择支持该工具的执行器。"""
        if not self.local_executors:
            raise ValueError(f"未配置本地工具执行器: {call.name}")

        executor = self.local_executors.get(call.name)
        if executor is None:
            raise ValueError(f"未找到本地工具执行器: {call.name}")
        return await executor(call)

    async def run_stream(self, messages: list[Message]):
        """返回模型增量事件，最后返回 tool_calls 或 completed 的 LoopEvent。"""
        all_messages = copy.deepcopy(messages)

        last_message = all_messages[-1]
        message_id, parent_id = uuid_util.uuid_str() , last_message.parent_message_id

        max_loop = 5
        loop = 0

        try:
            while True and (loop < max_loop):
                loop += 1

                response: Message | None = None
                async with aclosing(self.executor.stream(self.config, self.request)) as events:
                    async for event in events:

                        if isinstance(event, Message):
                            message_id = event.id
                            parent_id = event.parent_message_id

                        if isinstance(event, Message) and event.status in [
                            GlobalMessageStatus.STOP.value]:
                            response = event

                            last_message_event = event.status
                            message = event
                            yield LoopEvent(
                                client_id=self.client_id,
                                sub_id=self.sub_id,
                                session_id=self.session_id,
                                messages=[message],
                                tool_call_messages=None,
                                tool_calls=None,
                                remote_tool_calls=None,
                                last_message_event=last_message_event,
                            )

                        elif isinstance(event, Message) and event.status in [
                            GlobalMessageStatus.THINKING_END.value]:
                            all_messages.append(event)
                            last_message_event = event.status
                            yield LoopEvent(client_id=self.client_id,
                                            sub_id=self.sub_id,
                                            session_id=self.session_id,
                                            messages=[event], tool_calls=None,
                                            remote_tool_calls=None,
                                            last_message_event=last_message_event)

                        elif isinstance(event, Message) and event.status in [
                            GlobalMessageStatus.TOOL_CALLING.value]:
                            response = event

                            last_message_event = event.status
                            message = event

                            tool_call_messages: list[Message] = []
                            remote_calls: list[ToolCall] = []
                            tool_calls: list[ToolCall] = message.tool_calls or []

                            for call in tool_calls:
                                if call.location == "local":
                                    ...
                                    # tool_response = await self._execute_local(call)
                                    # tool_call_messages.append(
                                    #     Message(
                                    #         id=uuid_util.uuid_str(),
                                    #         created=int(time.time()),
                                    #         role=GlobalMessageRole.TOOL,
                                    #         status=GlobalMessageStatus.TOOL_CALLED,
                                    #         tool_call_id=call.id,
                                    #         content=tool_response,
                                    #     )
                                    # )
                                else:
                                    remote_calls.append(call)

                            if remote_calls:
                                yield LoopEvent(
                                    client_id=self.client_id,
                                    sub_id=self.sub_id,
                                    session_id=self.session_id,
                                    messages=[message],
                                    tool_call_messages=tool_call_messages,
                                    tool_calls=tool_calls,
                                    remote_tool_calls=remote_calls,
                                    last_message_event=last_message_event,
                                )

                            else:
                                all_messages = build_tool_call_message(messages, tool_call_messages,
                                                                       tool_calls)

                                loop_event = LoopEvent(
                                    client_id=self.client_id,
                                    sub_id=self.sub_id,
                                    session_id=self.session_id,
                                    messages=[event],
                                    tool_calls=None,
                                    remote_tool_calls=None,
                                    last_message_event=last_message_event
                                )
                                yield loop_event

                        else:
                            last_message_event = event.status
                            loop_event = LoopEvent(client_id=self.client_id,
                                                   sub_id=self.sub_id,
                                                   session_id=self.session_id,
                                                   messages=[event],
                                                   tool_calls=None, remote_tool_calls=None,
                                                   last_message_event=last_message_event)
                            yield loop_event

                if response is None:
                    yield LoopEvent(
                        last_message_event=GlobalMessageStatus.ERROR,
                        client_id=self.client_id,
                        sub_id=self.sub_id,
                        session_id=self.session_id,
                        error=False,
                        messages=[
                            Message(
                                id=message_id,
                                parent_message_id=parent_id,
                                status=GlobalMessageStatus.ERROR,
                                role=GlobalMessageRole.ASSISTANT,
                                content="Response Error",
                            )
                        ],
                    )

                    return

                if not self.enable_summary:
                    yield LoopEvent(client_id=self.client_id,
                                    sub_id=self.sub_id,
                                    session_id=self.session_id,
                                    summary=False,
                                    tool_calls=None,
                                    last_message_event=GlobalMessageStatus.DONE)

                    return

                summary_messages = [msg for msg in all_messages if
                                    msg.id.startswith("cloud_sys") is False]
                if response:
                    summary_messages.append(response)

                yield LoopEvent(client_id=self.client_id,
                                sub_id=self.sub_id,
                                session_id=self.session_id,
                                summary=True,
                                messages=summary_messages,
                                tool_calls=None,
                                last_message_event=GlobalMessageStatus.ALL_MESSAGES)

                yield LoopEvent(client_id=self.client_id,
                                sub_id=self.sub_id,
                                session_id=self.session_id,
                                summary=False,
                                tool_calls=None,
                                last_message_event=GlobalMessageStatus.DONE)

                return
        except Exception as e:
            error_content = str(e) if isinstance(e, ModelError) else "system error"

            yield LoopEvent(
                last_message_event=GlobalMessageStatus.ERROR,
                client_id=self.client_id,
                sub_id=self.sub_id,
                session_id=self.session_id,
                error=True,
                messages=[
                    Message(
                        id=message_id,
                        parent_message_id=parent_id,
                        status=GlobalMessageStatus.ERROR,
                        role=GlobalMessageRole.ASSISTANT,
                        content=error_content,
                    )
                ],
            )


    async def run_sse(self):
        """供 StreamingResponse 使用；调用结束或取消时关闭上游生成器。"""
        async with aclosing(self.run_stream(self.request.messages)) as events:
            async for event in events:
                yield event.to_sse()

    async def run(self, messages: list[Message]) -> LoopEvent:
        all_messages = copy.deepcopy(messages)

        last_message = all_messages[-1]
        message_id, parent_id = uuid_util.uuid_str(), last_message.parent_message_id


        tool_call_messages: list[Message] = []
        remote_calls: list[ToolCall] = []
        tool_calls: list[ToolCall] = []

        try:
            message = await self.executor.complete(
                self.config,
                ModelRequest(messages=all_messages, tools=self.request.tools),
            )

            message_id = message.id
            parent_id = message.parent_message_id

            tool_calls.extend(message.tool_calls or [])

            for call in tool_calls:
                if call.location == "local":
                    tool_response = await self._execute_local(call)
                    tool_call_messages.append(
                        Message(id=uuid_util.uuid_str(), created=int(time.time()),
                                role=GlobalMessageRole.TOOL,
                                status=GlobalMessageStatus.TOOL_CALLED, tool_call_id=call.id,
                                content=tool_response)
                    )
                else:
                    remote_calls.append(call)

        except Exception as e:
            error_content = str(e) if isinstance(e, ModelError) else "system error"

            return LoopEvent(
                last_message_event=GlobalMessageStatus.ERROR,
                client_id=self.client_id,
                session_id=self.session_id,
                error=True,
                messages=[
                    Message(
                        id=message_id,
                        parent_message_id=parent_id,
                        status=GlobalMessageStatus.ERROR,
                        role=GlobalMessageRole.ASSISTANT,
                        content=error_content,
                    )
                ],
            )

        if not self.enable_summary:
            return LoopEvent(
                client_id=self.client_id,
                session_id=self.session_id,
                messages=[message],
                tool_call_messages=tool_call_messages,
                tool_calls=tool_calls,
                remote_tool_calls=remote_calls,
                last_message_event=GlobalMessageStatus.STOP,
            )

        all_messages.append(message)

        # filter system prompt
        summary_messages = [msg for msg in all_messages if
                            msg.id.startswith("cloud_sys") is False]


        return LoopEvent(
            client_id=self.client_id,
            session_id=self.session_id,
            messages=summary_messages,
            tool_call_messages=tool_call_messages,
            tool_calls=tool_calls,
            remote_tool_calls=remote_calls,
            summary=True,
            last_message_event=GlobalMessageStatus.STOP,
        )
