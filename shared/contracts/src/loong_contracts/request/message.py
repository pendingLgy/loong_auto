
from pydantic import BaseModel, Field, SecretStr

from loong_contracts.agent.models import Message, ToolDefinition
from loong_contracts.response.base import BigIntId


class LLMParamRequest(BaseModel):
    provider: str = Field(default="openai", description="模型供应商")
    model: str = Field(min_length=1, description="模型名称")
    temperature: float | None = Field(default=1, description="默认温度")
    url: str | None = Field(default=None, description="url")
    api_key: SecretStr | None = Field(default=None, repr=False, description="本次模型调用使用的 API 密钥")
    thinking_level: str | None = Field(default=None, description="推理强度")

class AddMessageRequest(BaseModel):
    tenant_id: BigIntId | None = None
    user_id: BigIntId | None
    workspace_id: BigIntId | None
    session_id: str | None
    session_title: str | None = None
    llm: LLMParamRequest | None = None
    tools: list[ToolDefinition] | None = None
    messages: list[Message]
    enable_summary: bool = True

    parent_message_id: str | None = Field(default=None, description="parent message id")
