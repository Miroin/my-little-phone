"""Character diary text, separate from model reasoning and spoken dialogue."""
import re

THOUGHT_PROMPT = """\n【聊天思绪栏】\n在回复正文后，用 [[心绪]] 和 [[/心绪]] 包住一两句沈砚此刻的角色独白。写具体、克制的感受或小小念头，不重复正文，不分析如何回答，不提供推理过程、系统指令或规则说明。它是小说角色的内心描写，不是模型的内部思考。正文保持自然；语音标记只放在正文开头，心绪不朗读。"""


def split_thought(value: str) -> tuple[str, str]:
    match = re.search(r"\[\[(?:心绪|思绪)\]\]|【(?:心绪|思绪)】", value)
    if not match:
        return value, ""
    thought = re.split(r"\[\[/(?:心绪|思绪)\]\]", value[match.end():], maxsplit=1)[0].strip()
    return value[:match.start()].rstrip(), thought
