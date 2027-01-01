from loong_contracts.agent.models import Message
from loong_contracts.common.llm_message_constant import GlobalMessageRole
from loong_contracts.utils.uuid_util import uuid_str
from prompt.sys_prompt import role_prompt, file_markdown_prompt, exception_handle_prompt


def load_sys_prompt(messages: list[Message]):
    messages.insert(
        0,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=role_prompt(),
        ),
    )
    messages.insert(
        1,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=file_markdown_prompt(),
        ),
    )
    messages.insert(
        2,
        Message(
            id=f"cloud_sys_{uuid_str()}",
            role=GlobalMessageRole.SYSTEM,
            content=exception_handle_prompt(),
        ),
    )
