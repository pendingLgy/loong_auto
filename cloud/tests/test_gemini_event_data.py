import json
import re
import time
from typing import Any

from agent.adapters import GeminiAdapter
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


def test_gemini_thinking_message():
    origin_data = r"""
   : keep-alive

: keep-alive

: keep-alive

: keep-alive

event: interaction.created
data: {"interaction":{"id":"v1_ChcyYWNlYTlxb0NiYU4zTFVQdzdLeTBRcxIXMmFjZWE5cW9DYmFOM0xVUHc3S3kwUXM","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.created"}

event: interaction.status_update
data: {"interaction_id":"v1_ChcyYWNlYTlxb0NiYU4zTFVQdzdLeTBRcxIXMmFjZWE5cW9DYmFOM0xVUHc3S3kwUXM","status":"in_progress","event_type":"interaction.status_update"}

event: step.start
data: {"index":0,"step":{"type":"thought"},"event_type":"step.start"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Scheduling the engineering team**\n\nI am mapping out the Monday through Friday roster, ensuring each of the five engineers is assigned a unique daily duty. I am currently aligning their availability with the daily constraints to finalize a balanced and efficient schedule.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Uncovering a scheduling contradiction**\n\nI just realized a logical paradox in the constraints. With five days and five engineers who must each work at least once, everyone must be assigned exactly once. However, this directly conflicts with the rule requiring B to work strictly more shifts than D. I need to re-evaluate the parameters.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Re-evaluating the shift constraints**\n\nI am questioning the exact interpretation of the shift rules, suspecting a strict inequality conflict. If everyone works at least once and B works more than D, the total required shifts exceed the five available weekdays, forcing me to check for misreadings in the workload conditions.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Analyzing the scheduling contradiction**\n\nI am scrutinizing the phrasing of the shift requirements. The mandate that each engineer works at least once clashes mathematically with the inequality dictating that B must exceed D, given the five-day limit, suggesting I must reinterpret the underlying Chinese prompt terms to resolve this paradox.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Investigating potential translation nuances**\n\nI am translating and re-examining the original text for subtle semantic clues. By questioning whether specific conditions apply to daily counts or overall totals, I aim to dissolve the apparent mathematical contradiction and uncover the intended logic behind the assignments.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Spotting the impossible staffing total**\n\nI calculated the minimum required shifts based on the rules and found a glaring discrepancy. Requiring everyone to work at least once while forcing B to exceed D demands at least six shifts, yet I only have five days on the weekly roster, signaling an apparent mathematical impossibility.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Revisiting the original Chinese phrasing**\n\nI am scrutinizing the exact wording of the prompt, particularly the phrase about the daily roster and shift limits. Realizing that the restriction on a person working at most once per day would be redundant if only one person worked daily, I suspect a misunderstanding of the staffing structure.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Dissecting ambiguous shift phrasing**\n\nI am weighing whether the text implies multiple staff per day or if this is a classic paradoxical AI benchmark. By analyzing the translation of the duty roster and unique constraints, I aim to determine if a valid assignment exists or if the puzzle is fundamentally unsolvable.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Resolving the impossible puzzle**\n\nI am checking my knowledge base for this exact problem, suspecting it might be an unresolvable benchmark. Since every engineer must work at least once over the five days, B working more than D creates a mathematical contradiction, pointing strongly toward a trick question with no valid solution.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Parsing civil service exam logic**\n\nI am examining the structural hallmarks of a classic civil service exam logic puzzle. By cross-referencing these specific constraints—such as E's restricted days and C's avoidance of Wednesday—I am determining how these administrative rules fit standard test frameworks to uncover the intended puzzle mechanics.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Investigating daily staffing capacity**\n\nI am analyzing whether multiple engineers can work on the same day to resolve the numerical paradox. By scrutinizing the phrasing around daily limits, I am testing the hypothesis that more than one person may be assigned per shift, which could reconcile the total shift requirements with the five-day limit.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Deciding the exact shift counts**\n\nI am locking in the exact arithmetic for the five slots. With five days and five individuals each working at least once, every person must hold precisely one duty, leaving me to confront how this strict equality interacts with the remaining comparative constraints.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Exposing the impossible prompt**\n\nI am confirming that this is a deliberate trick question designed to test for hallucination. Since the pigeonhole principle mathematically guarantees a contradiction when everyone must work at least once while B exceeds D over five days, I will definitively conclude that no valid solution exists.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Deconstructing the unique roster**\n\nI am reassessing the phrase \"唯一值班表\" to determine if it refers to a single unique schedule rather than a unique person per day. By re-evaluating this translation, I am testing whether multiple interpretations of the wording can eliminate the mathematical conflict and salvage a viable solution.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Probing daily staffing limitations**\n\nI am testing whether multiple engineers can share a single shift to bypass the pigeonhole paradox. By closely analyzing the Chinese phrasing regarding daily duties and personnel restrictions, I am evaluating how overlapping assignments might reconcile the conflicting shift counts into a coherent schedule.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Probing redundant constraint wording**\n\nI am analyzing why the prompt includes seemingly contradictory clauses regarding daily and weekly shift limits. By evaluating whether these redundant rules stem from copied benchmark templates or flawed template generation, I am determining if the constraints represent a logical slip by the author rather than an intentional puzzle.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Detecting a fundamental logical flaw**\n\nI am evaluating the mathematical impossibility of the schedule using the pigeonhole principle, as assigning each of the five engineers at least one of the five weekday slots directly conflicts with the comparative rule that B must work more shifts than D.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Identifying potential benchmark trick questions**\n\nI am weighing the probability that this prompt is an intentionally flawed benchmark designed to test my ability to detect paradoxes. Since asking for all solutions to a potentially unconstrained or contradictory puzzle points toward a trick question, I am preparing to formally conclude that no valid schedule exists.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Protesting flawed puzzle constraints**\n\nI am actively working around the paradoxical minimum shift requirements by assuming the author may have intended a forgiving interpretation of the rules, tentatively testing if I can simulate a working roster by setting D to zero shifts to bypass the impossible math.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Analyzing strict shift prerequisites**\n\nI am finally piecing together the constraints by recognizing that D's mandatory placement before E—combined with E's restriction to Tuesday or Thursday—forces D to work at least once, which in turn mathematically drives B's shift count up and unlocks the actual chronological dependencies for the remaining days.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Detecting the inescapable contradiction**\n\nI am verifying the definitive mathematical clash between the five available weekdays and the requirement that all five engineers work at least once while B exceeds D, proving that the prompt contains an absolute paradox and no valid schedule can possibly satisfy all the constraints.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Parsing the unique schedule phrasing**\n\nI am translating the Chinese phrase \"每日唯一值班表\" to determine if \"唯一\" modifies the roster itself as a single unique output rather than restricting each day to a single person, which could help me navigate the underlying mathematical paradox.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Investigating single-person shift interpretations**\n\nI am scrutinizing the exact meaning of the Chinese phrasing regarding daily duty limits to see if multiple staff per day are permitted. By evaluating whether \"unique schedule\" allows for overlapping assignments, I am determining if this can dissolve the mathematical paradox and unlock a viable roster.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Identifying benchmark evaluation traps**\n\nI am evaluating the high probability that this puzzle originates from an automated LLM evaluation set designed specifically to test contradiction detection. By recognizing the classic prompt patterns of adversarial logic benchmarks, I am preparing to state that the contradictory constraints intentionally trigger a trap.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Confirming the definitive schedule paradox**\n\nI am finalizing my mathematical analysis by confirming that the pigeonhole principle strictly forbids any valid schedule, as five available weekdays cannot accommodate five mandatory individual shifts while simultaneously satisfying the strict inequality that B must work more shifts than D.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Calculating minimum shift totals**\n\nI am auditing the strict arithmetic limits by tallying the required shifts for B, D, and E alongside the mandatory individual participation rule, confirming that the math inevitably demands at least six shifts for the five available weekdays and solidifying my conclusion regarding this inescapable logical paradox.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"content":{"text":"**Deciphering single-person daily constraints**\n\nI am dissecting the phrase \"每日唯一值班\" to confirm that each weekday is restricted to exactly one person on duty. By verifying this literal interpretation, I am reinforcing my mathematical proof that the puzzle's constraints form an unresolvable paradox.\n\n","type":"text"},"type":"thought_summary"},"event_type":"step.delta"}

event: step.delta
data: {"index":0,"delta":{"signature":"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","type":"thought_signature"},"event_type":"step.delta"}

event: step.stop
data: {"index":0,"event_type":"step.stop"}

event: step.start
data: {"index":1,"step":{"type":"model_output"},"event_type":"step.start"}

event: step.delta
data: {"index":1,"delta":{"text":" B 或 D\"\n        *   Look at the complexity","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" and precision of constraints 1 to 6:\n            - Condition 1: A not Mon, A not Fri. A","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" is followed immediately by C (A -> C).\n            - Condition 3: C cannot be two consecutive days, C not Wed","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":".\n              - If A -> C:\n                - If A is Tue, C is Wed. But C cannot","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" be Wed! So A CANNOT be Tue!\n                - If A is Wed, C is Thu.\n                - If","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" A is Thu, C is Fri.\n                - So A can only be Wed or Thu!\n            - Condition 4: D","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" before E at least once. D not Mon.\n            - Condition 5: E only Tue or Thu. Day","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" before E cannot be B.\n              - If E is Tue: Day before is Mon, so Mon cannot be B. Also","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" D must be before E, so D must be Mon. But \"D 不能在周一值班\"! CONTRADICTION!\n                ","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":"Wait! LOOK AT THAT!\n                Let's re-read that!\n                \"4. D 必须在 E","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" 之前至少完成一次值班，但 D 不能在周一值班。\"\n                \"5. E 只能在周二或","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":"周四值班，且 E 值班的当天，前一天不能是 B。\"\n                LOOK AT CONDITION 4","type":"text"},"event_type":"step.delta"}

event: step.delta
data: {"index":1,"delta":{"text":" AND 5 TOGETHER:\n                - E can only be Tuesday or Thursday.\n                - Suppose E is on","type":"text"},"event_type":"step.delta"}

event: step.stop
data: {"index":1,"event_type":"step.stop"}

event: interaction.completed
data: {"interaction":{"id":"v1_ChcyYWNlYTlxb0NiYU4zTFVQdzdLeTBRcxIXMmFjZWE5cW9DYmFOM0xVUHc3S3kwUXM","status":"incomplete","usage":{"total_tokens":8394,"total_input_tokens":206,"input_tokens_by_modality":[{"modality":"text","tokens":206}],"total_cached_tokens":0,"total_output_tokens":326,"total_tool_use_tokens":0,"total_thought_tokens":7862,"initial_input_tokens":206},"created":"2026-12-13T14:14:52Z","updated":"2026-12-13T14:14:52Z","service_tier":"standard","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.completed"}

event: done
data: [DONE]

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

    for data in event_data:

        last_created += 1
        messages = GeminiAdapter._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created)

        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")


def test_gemini_normal_message():
    origin_data = r"""
    : keep-alive

: keep-alive

: keep-alive

event: interaction.created
data: {"interaction":{"id":"v1_ChctbjBlYTZDTUhOT2EwUG9QcU8yUjRRNBIXLW4wZWE2Q01ITk9hMFBvUHFPMlI0UTQ","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.created"}

event: interaction.status_update
data: {"interaction_id":"v1_ChctbjBlYTZDTUhOT2EwUG9QcU8yUjRRNBIXLW4wZWE2Q01ITk9hMFBvUHFPMlI0UTQ","status":"in_progress","event_type":"interaction.status_update"}

event: step.start
data: {"index":0,"step":{"type":"thought"},"event_type":"step.start"}

event: step.delta
data: {"index":0,"delta":{"signature":"ErwHCrkHAVjVB3v1W5Mwaosg/jFqnVaIwhtOyZFWwN6sGzMk+HKlPfTSj9yyRbjw7Y+VtJmv2l+wznwSRMrFHI62sxcz4o5dRY8jGNQi0rY+xSK5Xpzs8vg6gV4x6Y6kYC+ajq9/kLKt2zku9ScAIzo6cry8sIFN8UplUyBfPh7IJhT1FRwbvLRKW6KD5GruUr0eG7k8hwjIrXWKle0zjEdkyBl0hgOS78Ek4ptLslLFObEiFvoLq5K4t4rVOq8129v/kLve+27TG5laV5IUaD2rdtQkhOjsuhFC9RJuyQ8ls114XzHE9dWf1Wgw4o9mp6bj+xGl6F3oaeGHi/aTIubsw8Ce5JVhm4OrSZFDq7o2TCUvjYJzpV/TQ+m2NZYWi8poR7KDhBg3kZaps2lXT5dSaFU9+bTl4F4WfmlPKvgxf5qI+isY/n5uPF8yVB9VBFQHwU2YJA+odpjTDgz3q+PFc5V6aLRBJe9jaAHs4urDGF0Re3azb1nZTIClXdVsbE3zVUYdi+hHPmwmhCArtdZSw0FFUS+udeb6V4+2mbUIXPyl3YkKDtPX5ANB+EUOhv6ims0/sJK5Aa7ZVZy4SyXdTqa1LF3SdDPjDmr3a1oPZsAyXTtuj+oa5i6SitWMSsNbW6iTdV8jiPFE4hrNCoy4rYYWNwAohWxSf2zhUSYkiaKUm4iiS2Zt9E/PkZvSzJ2hijCZcWBKIpsOCkLzmSb/wBPqjG62AVFjinvB+jgTv5+6a0w2+KPJx+X64sKk//iO5HLfTRWwG628ZfBkWMI+EGzicm5C8hRxeTMEskTsTIamr5HtAXdP1jgitPoXWCEEL3r+HEKrVDQRkekgV6SzLewfWDsAfj1F2ZA6LLsZjfy0OUQqbcqRU1odXaiuyVlrJd3UvbwRqlbWO2UYNxq0erQHtUiuwVn62WjHdydDZzxloXE3dJa0wqcJXPV5Eqpc0PykU5rwTcQmA/g1N9D2THxyxuYIEfwlfJxnBI/zkXV3g/ysfaJRtHCKgIX5U4Yfs8Cjwd/aXcWv9dU5jv8+Kg9/i06ESZ+YDkz39DYm99+Mo8hixPKGVqCNT8mUawHNNkTmGelD2ZAd0FqD43nIk5wQ7n7tKD58v5UfrHT/ziK1DLPSqzvDeXBQp2ab9LtN4qfeeKyp7klTtg9TY450Qjs3eqlmF78K9Q3u9fyVuAhjBKjaQTH8z1QNfbzP0hwcTrQz2RLGZSJ1sidfAuFg8uR7N9dl4PRX20yS9Ndl3ihpzryBDhCSEu0TMs4=","type":"thought_signature"},"event_type":"step.delta"}

event: step.stop
data: {"index":0,"event_type":"step.stop"}

event: step.start
data: {"index":1,"step":{"type":"model_output"},"event_type":"step.start"}

event: step.delta
data: {"index":1,"delta":{"text":"你好！很高兴见到你。请问有什么我可以帮你的吗？","type":"text"},"event_type":"step.delta"}

event: step.stop
data: {"index":1,"event_type":"step.stop"}

event: interaction.completed
data: {"interaction":{"id":"v1_ChctbjBlYTZDTUhOT2EwUG9QcU8yUjRRNBIXLW4wZWE2Q01ITk9hMFBvUHFPMlI0UTQ","status":"completed","usage":{"total_tokens":199,"total_input_tokens":2,"input_tokens_by_modality":[{"modality":"text","tokens":2}],"total_cached_tokens":0,"total_output_tokens":15,"total_tool_use_tokens":0,"total_thought_tokens":182,"initial_input_tokens":2},"created":"2026-12-13T11:14:54Z","updated":"2026-12-13T11:14:54Z","service_tier":"standard","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.completed"}

event: done
data: [DONE]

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

    for data in event_data:

        last_created += 1
        messages = GeminiAdapter._handler_event(data=data,
                                                text=text_parts,
                                                active_blocks=active_blocks,
                                                completed_tool_uses=completed_tool_uses,
                                                completed_thinking_blocks=completed_thinking_blocks,
                                                model=config_model,
                                                request=request,
                                                response_id=response_id,
                                                last_created=last_created)

        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")


def test_gemini_tools_message():
    origin_data = r'''
    : keep-alive

: keep-alive

: keep-alive

: keep-alive

: keep-alive

event: interaction.created
data: {"interaction":{"id":"v1_Chd5N0llYTluTEthM1RtTk1QMmFuTjhRbxIXeTdJZWE5bkxLYTNUbU5NUDJhbk44UW8","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.created"}

event: interaction.status_update
data: {"interaction_id":"v1_Chd5N0llYTluTEthM1RtTk1QMmFuTjhRbxIXeTdJZWE5bkxLYTNUbU5NUDJhbk44UW8","status":"in_progress","event_type":"interaction.status_update"}

event: step.start
data: {"index":0,"step":{"type":"thought"},"event_type":"step.start"}

event: step.delta
data: {"index":0,"delta":{"signature":"EoUDCoIDAVjVB3urtr5acEcfXYAr1saw7P3YzMIGni8xRO2IZ0+l8EU6v3d4P5zihFPCsqVqoCmitrrjJok34J+Yuge1Z9D1DhCD1tSRHokeC5o4wIjGjtW4Cgm5wqzfd0PSpjUfu6tWlpTSM2DYxD0NDCKy5LFsP8mar99sp3kFM37y72KE7zTD3wiG6AiZt+5naw99pgFKyDfYnAaQKaX0ccqjv7oOlciRtDWQKtM8y2WVC3eEDQfDrYFnzAMdZOdHAfYCoaEcSN/Z79MA8W3xrDHqcZXmyPc/CokvPoxvChZtBsRZW/Bj6ihyfKfP4KlGfaLciXAtS3VxnBF2rTgFPu5tEbkN8EcqY2XkV8SCb+pYfnXegZ5BeDel7R1gN+R+rDZ3wKMzfKQG2FNAmf4FstbanRcbswVtW8rQduzSXpCz75XitZstwtkWjXU9bC00pcKkwgyF/cgfQBR6CVzBtVY49Z4nK8frIT24OkTBdK4sColStNhEaqfs0PGSLm9p9gZP53g=","type":"thought_signature"},"event_type":"step.delta"}

event: step.stop
data: {"index":0,"event_type":"step.stop"}

event: step.start
data: {"index":1,"step":{"id":"call_12532024346973067286","type":"function_call","name":"get_weather","arguments":{}},"event_type":"step.start"}

event: step.delta
data: {"index":1,"delta":{"arguments":"{\"location\":\"Paris, France\"}","type":"arguments_delta"},"event_type":"step.delta"}

event: step.stop
data: {"index":1,"event_type":"step.stop"}

event: interaction.completed
data: {"interaction":{"id":"v1_Chd5N0llYTluTEthM1RtTk1QMmFuTjhRbxIXeTdJZWE5bkxLYTNUbU5NUDJhbk44UW8","status":"requires_action","usage":{"total_tokens":135,"total_input_tokens":73,"input_tokens_by_modality":[{"modality":"text","tokens":73}],"total_cached_tokens":0,"total_output_tokens":18,"total_tool_use_tokens":0,"total_thought_tokens":44,"initial_input_tokens":73},"created":"2026-12-13T15:00:47Z","updated":"2026-12-13T15:00:47Z","service_tier":"standard","object":"interaction","model":"gemini-3.8-flash"},"event_type":"interaction.completed"}

event: done
data: [DONE]

'''

    event_data = parse_sse_multiline(origin_data)
    config = ModelConfig(provider="anthropic", model="test")
    request = ModelRequest(
        tools=[
            ToolDefinition(
                name="get_weather",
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

    for data in event_data:
        messages = GeminiAdapter._handler_event(data=data,
                                        text=text_parts,
                                        active_blocks=active_blocks,
                                        completed_tool_uses=completed_tool_uses,
                                        completed_thinking_blocks=completed_thinking_blocks,
                                        model=config_model,
                                        request=request,
                                        response_id=response_id,
                                        last_created=last_created)

        if messages:
            for message in messages:
                print(f"\nevent:{message.status}\n{message.model_dump_json(ensure_ascii=False)}")

