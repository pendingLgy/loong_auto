"""公共工具参数 Schema 构造与多厂商适配。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, TypeVar

from pydantic import BaseModel, model_validator

from loong_local.tools.base_tool import BaseToolParameters

InputT = TypeVar("InputT", bound=BaseToolParameters)


def normalize_provider(provider: str | None) -> str:
    """将模型厂商名称归一化；未匹配时默认返回 'openai'。"""
    normalized = (provider or "").strip().lower()
    if normalized in {"anthropic", "claude"}:
        return "anthropic"
    if normalized in {"gemini", "google", "vertex", "vertex_ai"}:
        return "gemini"
    return "openai"


def _inline_defs(schema: dict[str, Any]) -> dict[str, Any]:
    """将 Pydantic 导出的 $defs 内联展开，减少各厂商对 $ref 的兼容差异。"""
    defs: dict[str, Any] = schema.pop("$defs", {}) or {}

    def _resolve(node: Any, seen: set[str]) -> Any:
        if isinstance(node, list):
            return [_resolve(item, seen) for item in node]
        if not isinstance(node, dict):
            return node

        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            name = ref.removeprefix("#/$defs/")
            if name in defs and name not in seen:
                target = deepcopy(defs[name])
                for meta_key in ("description", "title"):
                    if meta_key in node and meta_key not in target:
                        target[meta_key] = node[meta_key]
                return _resolve(target, seen | {name})

        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "$defs":
                continue
            out[key] = _resolve(value, seen)
        return out

    resolved = _resolve(schema, set())
    return resolved if isinstance(resolved, dict) else {}


def _walk_and_adapt(node: Any, provider_kind: str) -> Any:
    """按目标厂商递归清洗与补全 JSON Schema 节点。"""
    if isinstance(node, list):
        return [_walk_and_adapt(item, provider_kind) for item in node]
    if not isinstance(node, dict):
        return node

    node.pop("$schema", None)

    if provider_kind == "gemini":
        for key in ("title", "additionalProperties"):
            node.pop(key, None)
    elif provider_kind == "openai":
        if node.get("type") == "object" and isinstance(node.get("properties"), dict):
            node.setdefault("additionalProperties", False)

    if isinstance(node.get("properties"), dict):
        for prop_schema in node["properties"].values():
            _walk_and_adapt(prop_schema, provider_kind)

    if "items" in node:
        _walk_and_adapt(node["items"], provider_kind)

    for key in ("anyOf", "oneOf", "allOf"):
        if isinstance(node.get(key), list):
            for branch in node[key]:
                _walk_and_adapt(branch, provider_kind)

    return node


def build_parameters_schema_from_model(
    request_model: type[InputT],
    provider: str | None = None,
) -> dict[str, Any]:
    """按 provider 构造参数模型的 JSON Schema；未匹配时默认走 openai。"""
    kind = normalize_provider(provider)
    fallback: dict[str, Any] = {"type": "object", "properties": {}}
    if kind == "openai":
        fallback["additionalProperties"] = False

    raw = request_model.model_json_schema()
    if not isinstance(raw, dict):
        return fallback

    schema = _inline_defs(deepcopy(raw))
    schema.setdefault("type", "object")
    schema.setdefault("properties", {})

    if kind == "anthropic":
        schema.pop("$schema", None)
    else:
        _walk_and_adapt(schema, kind)

    return schema


class ToolParametersMixin(BaseModel):
    """参数基类 Mixin：提供 None 兜底与类级别 Schema 构造。"""

    @model_validator(mode="before")
    @classmethod
    def _coerce_none_to_dict(cls, value: Any) -> Any:
        return {} if value is None else value

    @classmethod
    def build_parameters_schema_from_model(
        cls: type[InputT],
        provider: str | None = None,
    ) -> dict[str, Any]:
        """按 provider 构造当前参数模型的 JSON Schema；未匹配时默认走 openai。"""
        return build_parameters_schema_from_model(cls, provider)
