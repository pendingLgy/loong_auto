import json
import re
import time
from typing import Any

from agent.adapters import OpenAIAdapter, ClaudeCodeAdapter
from config.config_model import ModelConfig
from loong_contracts.agent.models import ModelRequest, Message, ToolDefinition
from loong_contracts.utils.uuid_util import uuid_str


def parse_sse_multiline(raw_text: str) -> list[dict[str, Any]]:
    """
    从多行 SSE 响应字符串中无损提取所有 JSON 事件字典。
    不破坏内部的 \"、\\n、\\\\ 等转义字符。
    """
    events: list[dict[str, Any]] = []

    # 1. 按行首的 `event:` 切分每一帧（避免正文出现 \n\n 或 "event" 单词被误切）
    frames = re.split(r"(?:^|\r?\n)event:\s*", raw_text.strip())

    for frame in frames:
        start = frame.find("{")
        end = frame.rfind("}")

        if start == -1 or end == -1 or start >= end:
            continue

        # 2. 原样截取第一个 { 到最后一个 }，不做任何字符替换
        json_str = frame[start: end + 1]

        # 3. 直接用标准库解析（strict=False 允许存在未转义的换行符）
        parsed = json.loads(json_str, strict=False)
        if isinstance(parsed, dict):
            events.append(parsed)

    return events


def test_anthropic_thinking_message():
    origin_data = r"""
    event: message_start
data: {"type":"message_start","message":{"model":"claude-opus-5-5","id":"msg_011ChwRz5u6Q5lFFF6ZbCK8e","type":"message","role":"assistant","content":[],"container":null,"stop_reason":null,"stop_sequence":null,"stop_details":null,"usage":{"input_tokens":26,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":0},"output_tokens":1,"service_tier":"standard","inference_geo":"global","speed":"standard"},"diagnostics":null}}


event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}             }


event: ping
data: {"type": "ping"}


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":""}            }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"15 × 360"}      }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" comes to 5400,"}           }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" which"} }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" I get"}         }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" by splitting 360 into 300"}  }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" and"} }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" 60, so"}         }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" 15"}               }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" × 300 = 4500"}     }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" and"}   }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" 15 × 60 = 900,"}              }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":" giving 5400 in total."}            }


event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"CAQSvgUq2wTMKpRg9YJogoTd3DXL92N2uZL30964fAxXjj2zBjqfpiiiIpPhmdgPov5NGnGvZeGIYElHXZGdnnL200VVk58khr6fuCjX1Mw5K82qHPq/EHE0/f4sgoKdVLe7LPec+ubWdKUS3SPd8XX42r2jNHaldkPNDqKFr68Ew66pBcl/1877RPU1GgTX6ygKk4oTTsdprAd0x9O+IWgio8jw2Ekn+FLQh1zGFIIKRz5klvzx14cseaxSu/ZjLB2xENt1ctH0tSPkXYqmII5zf6rntC6yh2OZSrmplz+B7bcjIVRPc2qb+KshHlOPMMWMjHC3uPifE0hOtFmjYEweUsTtrSRjKzXOQs/h5uaYpL7gmH4CktGlGpz2+OxeeA3RLediMjL5lhK1htIoaJfE0fDDinGmeBTRJtdmLTaKQV2dinJnE8gT5rx93WfvjQbLpDMyvIh76g8bD3sL4dF+ir3GwQQaUSHgzYZMaib/PaVM7I/MjAb11JiyyF8blt4KPxkmKcYhHuhd+X4jC1ENVCBzRuG78QbDRMs0ottpN82Grmw363aMlbQVRMOCm1n+3MuQB+cBN+HFKlMnc+V7qsGMMaYQSpSjjZhtXkH+MrALmnVq5ln4RJQvb1NYmjZ11BD//sp9brXdiA3UK7zlLoozgaOD4hwtSks5uCjh00PUGjHvE24iHDoxptnT1e8PQK4S4xuiZX9PtN2bhRx6Sj/cY/4rKwYWa1UCANJlKHptJki7CWPGqfRCTIQlaB95+idchvexFXq51m4Gy2dIK9uP5KinG0WFTwpXjswxeWUKEAgTGAI4AUIIdGhpbmtpbmciMJHylbEvSTULPFpMplFldZ7OvhMkop7/oZWB+CnSg16WPpsHzXXSf2DAS90YOJ3/pRIM4wXfIu3ZxB9k8BweGgwq2h7yLeuLQApp4SUYASIlBDE35mIbQdevFAMAMKceJG4uJnJrhr33PQ1cebyUvtrjyJ9wMA=="}             }


event: content_block_stop
data: {"type":"content_block_stop","index":0          }


event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"15 × 360 ="}  }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" "}          }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"15"}               }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" × 36"}      }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" × 10。\n\n15 ×"}       }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 36 = 15 × 30 + 15"}               }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" × 6 ="}               }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 450 + 90 ="}              }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 540\n\n再乘"}          }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 10："}       }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"540 ×"}     }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 10 = **5"}        }


event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"400**"}            }


event: content_block_stop
data: {"type":"content_block_stop","index":1   }


event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null,"stop_details":null,"container":null},"usage":{"input_tokens":26,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"output_tokens":137,"output_tokens_details":{"thinking_tokens":65}}          }


event: message_stop
data: {"type":"message_stop"            }

    """

    event_data = parse_sse_multiline(origin_data)

    config = ModelConfig(provider="anthropic", model="test")
    request = ModelRequest()

    config_model = config.model

    text_parts: list[str] = []
    active_blocks: dict[int, dict[str, Any]] = {}
    completed_thinking_blocks: list[dict[str, str]] = []  # the struct see _prepare
    completed_tool_uses: list[dict[str, Any]] = []

    response_id = uuid_str()
    last_created = int(time.time())
    thinking_end_flag = {}

    for data in event_data:
        messages = ClaudeCodeAdapter._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created,
                                        thinking_end_flag=thinking_end_flag)

        last_created += 1
        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")


def test_anthropic_normal_message():
    origin_data = r"""
    event: message_start
data: {"type":"message_start","message":{"model":"claude-opus-5-5","id":"msg_011ChwPBNWxZmJbuVMK2t4P3","type":"message","role":"assistant","content":[],"container":null,"stop_reason":null,"stop_sequence":null,"stop_details":null,"usage":{"input_tokens":26,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":0},"output_tokens":1,"service_tier":"standard","inference_geo":"global","speed":"standard"},"diagnostics":null}}

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""} }

event: ping
data: {"type": "ping"}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":""}           }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"CAQShAcSDO2ZUlsBFktnMOkuiSIwmakCvOJuH7/V8mPRN3PnGrmD8ATnIJU0BOVAjiZIDIf4hczFv4TRwE+ybOzCeBLuKqEGZQp/NU6kvif6T0y0IgtQVuKLV5Moyp+ivQAeQ76Q87Aj+4C+HBThk7XTcN97KTzDK3h9u2X5guUpDeFBl1WIKkmvx9TW1ZwtMn/eQpxqKL8W48b/Q7LzPjg08IqNKCy8ERoSXvleEuDaHiSM0hITXHbvfdx/8SwwYdI6ijqrMCcFACXsmj18UGjVZsg6eCRSOl9rDB8zL0a3nSyZB2nxgKEL8i+hB9KmvJfDgL5gguDQrg6J8nvb4zDPcP4j2zE88W9bUlGfeZ9MFpSWXweymsoPMzOPNKR5JCZIxc8V6aOtwvDNNFtgh1X4KFEYyux5C3iwr8WgEfX+00kR7S8lA9mjHTR5K8M3rWntQxpEonAdgQaIfKPeJjpeKD/3NZO4tBWCMpfKSp4wQw3cg8qyeLXtlG3JTcDPT4nBf7FNv7H7QSQk4G8SEFgMR25tU2+4X9E4d+bWaZ3XKoSTpGUy5UblrMH1hH0mrL596v+r8UTpbRKqp+wm6lW40LdeGlhOfaOXlz4Ih4ZGS/w3fm5Wb8mTnuynLa9iPbBBvSCwAGySWTQBLviQRZEP2xiffkrsLvIXdgpIVcqfjQ9AkEuDfEHw2Sb+lXQOkHIX9C/Qu94dM4f8LOgoOEX1XzmSwMV57hXTvOBAYcPSt6KfYMvXOU+m7SwNPMFpiO65CMKLTx72p6Wjaya4PivYsS7uGkWpaATuZouhbdlfftgqBoKkKtBOCGTESQDrg+zZNJQ1WTX/O8VRL/BrXJhkCj6QJHQW/b892NOuVID7jBPX/m44JEsypK7HhdYO8gGDC1/Xx7ZomBANOEfAmVF34JzhQY7uzO6Tsf93TAAc7BTNmO/rlQBliK8vsw7Uktw0HI/KzfOp+IaZ+x3tFkX3uUFz/cgeEDQvS5fYbd+yuC4vwnxN/VA3Z6n/ECe15ryPOXKI13LQJy5XMLM+GMdvzKpqNS/5D+M03VRDkAda3vbfFkUIxsBA2qURhpe2Th1Afn9YAqMj2s6bAKuwKJgpH1zuIZNorV8xF7/SdUoVHJxKh8Mpe/OkHsEcUjfSjO49MfHv6qeHChAIExgCOAFCCHRoaW5raW5nGgwaQLs5YtEdW77iOO0YAQ=="}           }

event: content_block_stop
data: {"type":"content_block_stop","index":0  }

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}        }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"15 × 3"}          }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"60 "}   }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"= 15 "}  }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"× 36 "}  }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"× "}  }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"10。"}      }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"\n"}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"\n"}   }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"先算 15 "}   }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"×"}   }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 36："}           }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"36 × "}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"10 "}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"="}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 360，"}   }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"再加上 "}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"36 × "}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"5 = "}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"1"}     }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"80，得 "}           }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"540。\n"}           }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"再"}           }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"乘 10："}    }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"540 ×"} }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":" 10 = "}               }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"5400。"}               }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"\n\n**"}  }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"答案："}          }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"5400**"}  }

event: content_block_stop
data: {"type":"content_block_stop","index":1              }

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null,"stop_details":null,"container":null},"usage":{"input_tokens":26,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"output_tokens":184,"output_tokens_details":{"thinking_tokens":100}}  }

event: message_stop
data: {"type":"message_stop"         }

    """

    event_data = parse_sse_multiline(origin_data)

    config = ModelConfig(provider="anthropic", model="test")
    request = ModelRequest()

    config_model = config.model

    text_parts: list[str] = []
    active_blocks: dict[int, dict[str, Any]] = {}
    completed_thinking_blocks: list[dict[str, str]] = []  # the struct see _prepare
    completed_tool_uses: list[dict[str, Any]] = []

    response_id = uuid_str()
    last_created = int(time.time())
    thinking_end_flag = {}

    for data in event_data:
        messages = ClaudeCodeAdapter._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created,
                                        thinking_end_flag=thinking_end_flag)
        last_created += 1
        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")


def test_anthropic_tools_message():
    origin_data = r'''
    event: message_start
data: {"type":"message_start","message":{"model":"claude-opus-5-5","id":"msg_011Cha7HR7bwnr9Tl8P6a1p1","type":"message","role":"assistant","content":[],"stop_reason":null,"stop_sequence":null,"stop_details":null,"usage":{"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"input_tokens":383,"output_tokens":0,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":0},"service_tier":"standard","inference_geo":"global"}}}

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}        }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":""}        }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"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"}               }

event: content_block_stop
data: {"type":"content_block_stop","index":0             }

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"text":"","type":"text"}         }

event: ping
data: {"type": "ping"}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"我先看"}    }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"看工作区里有"}          }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"什么。"}          }

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"\n\n"}       }

event: content_block_stop
data: {"type":"content_block_stop","index":1              }

event: content_block_start
data: {"type":"content_block_start","index":2,"content_block":{"id":"toolu_01xWJMkbYvoO28jUxGj3PIjk","input":{},"name":"read_file","type":"tool_use","caller":{"type":"direct"}}  }

event: content_block_delta
data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":""}            }

event: content_block_delta
data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\"path\": \".\"}"}   }

event: content_block_stop
data: {"type":"content_block_stop","index":2        }

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"tool_use","stop_sequence":null,"stop_details":null},"usage":{"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"input_tokens":383,"output_tokens":284,"cache_creation":{"ephemeral_5m_input_tokens":0,"ephemeral_1h_input_tokens":0},"service_tier":"standard","inference_geo":"global","output_tokens_details":{"thinking_tokens":219}},"context_management":null}

event: message_stop
data: {"type":"message_stop"         }

'''

    event_data = parse_sse_multiline(origin_data)
    config = ModelConfig(provider="anthropic", model="test")
    request = ModelRequest(
        tools=[
            ToolDefinition(
                name="read_file",
                location="remote",
                description="读取工作区文件",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            ),
        ])

    config_model = config.model
    text_parts: list[str] = []
    active_blocks: dict[int, dict[str, Any]] = {}
    completed_thinking_blocks: list[dict[str, str]] = []  # the struct see _prepare
    completed_tool_uses: list[dict[str, Any]] = []

    response_id = uuid_str()
    last_created = int(time.time())
    thinking_end_flag = {}

    for data in event_data:
        messages = ClaudeCodeAdapter._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created,
                                        thinking_end_flag=thinking_end_flag)
        last_created += 1
        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")

