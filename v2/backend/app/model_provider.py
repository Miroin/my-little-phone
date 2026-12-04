"""Server-only provider configuration shared across model clients."""
import os
import json
import httpx
from fastapi import HTTPException

def model_key():
    return os.getenv('MLP_MODEL_API_KEY') or os.getenv('DEEPSEEK_API_KEY', '')

def model_url():
    return os.getenv('MLP_MODEL_API_URL') or os.getenv('DEEPSEEK_API_URL', 'https://api.deepseek.com/chat/completions')

def model_name():
    return os.getenv('MLP_MODEL_NAME') or os.getenv('DEEPSEEK_MODEL', 'deepseek-chat')

async def structured_reply(messages):
    if not model_key():
        raise HTTPException(503, '服务端尚未配置模型接口')
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(model_url(), headers={'Authorization': f'Bearer {model_key()}'},
                json={'model': model_name(), 'messages': messages, 'temperature': .7,
                      'response_format': {'type':'json_object'}})
            response.raise_for_status()
            value = json.loads(response.json()['choices'][0]['message']['content'])
            if not isinstance(value, dict):
                raise ValueError()
            return value
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError):
        raise HTTPException(502, '模型暂时没有返回有效结果，请重试；未保存未确认的人格资料')
