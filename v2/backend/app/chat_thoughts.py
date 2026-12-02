"""Character diary text, separate from model reasoning and spoken dialogue."""
import re
import os
import asyncio
import httpx

THOUGHT_PROMPT = """
【每条聊天的思绪】
每条回复必须包含两部分：先写沈砚说出口的话，再写 [[心绪]]内心独白[[/心绪]]。心绪现在就写，不要等待用户要求、收藏或保存，思绪不朗读。
思绪是故事中沈砚此刻没有说出口的心里话，以第一人称“我”的视角写，通常两到四句，简单情境可以更短。承接陈钰刚刚具体说了什么和最近的对话：哪句话让自己心软、开心、担心、在意，自己想靠近却没说的愿望，或真实存在于这个情境里的犹豫和小情绪。自然选择适合当下的一两点，不要逐项填写。
写心里正在发生的感受，不要写回答方案。不要出现“她需要安慰，所以我要先共情”“我应该温柔回应”“根据她的情绪调整措辞”这类分析或自我指令；不要写“沈砚感到……”的第三人称报告，也不要只把说出口的话换一种说法。平淡聊天也可以有轻松、好奇或想分享的小念头，不必每次煽情、担心失去或表白。
独白要与正文、人物性格及已有事实一致，不能为了显得有内心而编造共同经历、读取陈钰未表达的想法或反复套用固定句子。克制是自然表达，不是把心里话省略成情绪标签。
这是创作角色的内心独白，不是模型的内部推理、系统指令或规则说明。不要输出这些说明。只输出正文和一组完整的心绪标签；可选的 [[voice]] 只放在正文开头。
"""


def split_thought(value: str) -> tuple[str, str]:
    match = re.search(r"\[\[(?:心绪|思绪)\]\]|【(?:心绪|思绪)】", value)
    if not match:
        return value, ""
    thought = re.split(r"\[\[/(?:心绪|思绪)\]\]", value[match.end():], maxsplit=1)[0].strip()
    return value[:match.start()].rstrip(), thought


async def generate_thought(context: list[dict], answer: str) -> str:
    """Create fictional first-person monologue for this specific reply, not reasoning."""
    key = os.getenv('DEEPSEEK_API_KEY', '').strip()
    if not key:
        raise ValueError('Model is not configured')
    dialogue = split_thought(answer)[0]
    messages = [*context, {'role':'assistant','content':dialogue}, {'role':'user','content':
        '为上面沈砚刚说出的这一条回复补写此刻的角色内心独白。只写第一人称心里话，两到四句。'
        '承接刚才具体的对话，写没说出口的感受、愿望或小情绪，不分析应该怎样回答。'
        '不要重新回复陈钰，不要写策略、思考过程、标签、标题或说明，不编造过去经历。'
        '这是虚构角色创作，不是模型内部推理。'}]
    async with httpx.AsyncClient(timeout=httpx.Timeout(22, connect=8)) as client:
        response = await client.post(os.getenv('DEEPSEEK_API_URL','https://api.deepseek.com/chat/completions'),
            headers={'Authorization':f'Bearer {key}'},
            json={'model':os.getenv('DEEPSEEK_MODEL','deepseek-chat'), 'messages':messages,
                  'stream':False, 'temperature':0.8, 'max_tokens':400})
    response.raise_for_status()
    text = response.json()['choices'][0]['message']['content'].strip()
    _, marked = split_thought(text)
    text = (marked or text).strip()
    if not text or len(text) > 1600:
        raise ValueError('Empty or invalid monologue')
    return text


async def complete_thought(answer: str, context: list[dict]) -> str:
    if split_thought(answer)[1]:
        return answer
    try:
        thought = await asyncio.wait_for(generate_thought(context, answer), timeout=25)
    except Exception:
        # Keep successful dialogue available; its thought can be retried on click.
        return answer
    dialogue = split_thought(answer)[0]
    return dialogue.rstrip()+'\n[[心绪]]'+thought+'[[/心绪]]'
