"""工具执行记录接口：编辑。"""

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, Request
from loong_contracts.request.tool_execution import UpdateToolExecutionRequest
from loong_contracts.response import BaseResponse
from loong_contracts.response.tool_execution import ToolExecutionResponse
from loong_contracts.utils import Response

from loong_cloud.storage.tool_execution_store import ToolExecutionStore

router = APIRouter(prefix="/tool-executions", tags=["工具执行记录"])


@router.put("/{execution_id}", response_model=BaseResponse[ToolExecutionResponse], summary="编辑工具执行记录")
@inject
async def update_tool_execution(
    request: Request,
    execution_id: int,
    body: UpdateToolExecutionRequest,
    store: ToolExecutionStore = Depends(Provide["ToolExecutionStore"]),
):
    item = await store.update(
        request.state.tenant_id,
        request.state.identity.id,
        execution_id,
        parent_message_id=body.parent_message_id,
        tool_call_id=body.tool_call_id,
        approval_status=body.approval_status,
        run_status=body.run_status,
        completed_at=body.completed_at,
        completed_at_set="completed_at" in body.model_fields_set,
    )
    return Response.ok(request, item)
