import json
from pathlib import Path

import pytest

from loong_local.tools.base_tool import ToolContext, ToolExecutionError
from loong_local.tools.security import WorkspaceMode, WorkspacePolicy
from loong_local.tools.web_auto.auto_model import FlowConfig
from loong_local.tools.web_auto.flow_tool_register import (
    WebAutoFlowParameters,
    load_flow_config,
)


def _payload() -> dict:
    return {
        "flow_name": "load_flow_unit_test",
        "version": "1.0.0",
        "description": "unit test flow",
        "web_url": "https://example.com",
        "session_persistence": {
            "storage_dir": "./session_cookies",
            "default_domain_allowlist": ["example.com"],
            "cookie_ttl_seconds": 3600,
            "atomic_write": True,
        },
        "speed": {
            "speed": 1.0,
            "action_delay_ms": 1000,
            "after_delay_ms": 1000,
        },
        "nodes": [
            {
                "node_id": "n_login",
                "node_name": "登录",
                "url": "https://example.com/login",
                "fill_rules": {
                    "username": {
                        "selectors": ["input[name='username']"],
                        "value": "{username}",
                        "clear_first": True,
                        "required": True,
                        "secret": False,
                    }
                },
                "extract_rules": {
                    "title": {
                        "selectors": ["h1"],
                        "attr": "text",
                        "transform": "trim",
                        "required": True,
                    }
                },
            }
        ],
    }


def make_context(workspace: Path, flow_path: Path) -> ToolContext:
    return ToolContext(
        workspaces=(workspace,),
        policy=WorkspacePolicy(mode=WorkspaceMode.READ_ONLY),
        paths={"flow": flow_path},
    )


def test_load_flow_reads_flow_config_from_context_path(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    flow_path = workspace / "flow.json"
    flow_path.write_text(json.dumps(_payload(), ensure_ascii=False), encoding="utf-8")

    params = WebAutoFlowParameters(
        action="run",
        flow="flow.json",
        session_id="unit-test-session",
    )
    result = params.load_flow(make_context(workspace, flow_path))

    assert isinstance(result, FlowConfig)
    assert result.flow_name == "load_flow_unit_test"
    assert result.web_url == "https://example.com"
    assert result.nodes[0].node_id == "n_login"
    assert result.nodes[0].fill_rules["username"].value == "{username}"
    assert result.nodes[0].extract_rules["title"].attr == "text"
    assert result.nodes[0].extract_rules["title"].transform == "trim"


def test_load_flow_requires_flow_path(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    params = WebAutoFlowParameters(action="run", session_id="unit-test-session")

    with pytest.raises(ToolExecutionError, match="flow 文件路径"):
        params.load_flow(make_context(workspace, workspace / "missing.json"))


def test_load_flow_reports_invalid_flow_json(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    flow_path = workspace / "invalid.json"
    flow_path.write_text('{"flow_name": "invalid", "nodes": "not-a-list"}', encoding="utf-8")
    params = WebAutoFlowParameters(
        action="run",
        flow="invalid.json",
        session_id="unit-test-session",
    )

    with pytest.raises(ToolExecutionError, match="FlowConfig JSON 校验失败"):
        params.load_flow(make_context(workspace, flow_path))


def test_load_flow_config_function(tmp_path):
    flow_path = tmp_path / "flow.json"
    flow_path.write_text(json.dumps(_payload(), ensure_ascii=False), encoding="utf-8")

    result = load_flow_config(flow_path)

    assert isinstance(result, FlowConfig)
    assert result.nodes[0].node_name == "登录"
