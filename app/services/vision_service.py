"""图片内容理解：识别交接照片中是否可见外卖内容。

主备双链路：
1. 主：MiniMax 多模态（MiniMax-M3.1-Flash），OpenAI 兼容端点，content 带 image_url(base64)
2. 备：本地 moondream（Ollama），/api/generate 带 images
3. 兜底：unverified（不加风险分，不伪造识别结果）
"""
from __future__ import annotations

import logging

import requests

from ..config import settings

logger = logging.getLogger(__name__)

PROMPT = "这张图片里是否有外卖、餐食、餐盒或餐饮包装？只回答 yes 或 no。"
MOONDREAM_PROMPT = "Is there food, takeout, or meal packaging in this image? Answer yes or no."


def analyze_food(image_base64: str) -> dict:
    """返回 {has_food: True/False/'unverified', source: str, detail: str}。"""
    if not settings.vision_enabled:
        return {"has_food": "unverified", "source": "disabled", "detail": "视觉识别未启用"}

    result = _minimax_vision(image_base64)
    if result is not None:
        return result
    result = _moondream_vision(image_base64)
    if result is not None:
        return result
    return {"has_food": "unverified", "source": "unavailable", "detail": "视觉识别暂不可用"}


def _parse_yes_no(text: str) -> bool | None:
    t = (text or "").strip().lower()
    if not t:
        return None
    if t.startswith("yes") or t.startswith("是"):
        return True
    if t.startswith("no") or t.startswith("否"):
        return False
    if "yes" in t:
        return True
    if "no" in t:
        return False
    return None


def _minimax_vision(image_base64: str) -> dict | None:
    if not settings.minimax_enabled:
        return None
    try:
        url = settings.minimax_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": settings.minimax_model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                        },
                    ],
                }
            ],
            "max_tokens": 50,
            "temperature": 0,
        }
        resp = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {settings.minimax_api_key}"},
            timeout=30,
        )
        if resp.status_code != 200:
            logger.warning("MiniMax 视觉调用失败: %s", resp.status_code)
            return None
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        answer = _parse_yes_no(text)
        if answer is None:
            return None
        return {"has_food": answer, "source": "minimax", "detail": text[:100]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("MiniMax 视觉异常: %s", exc)
        return None


def _moondream_vision(image_base64: str) -> dict | None:
    try:
        url = settings.ollama_vision_url.rstrip("/") + "/api/generate"
        payload = {
            "model": "moondream",
            "prompt": MOONDREAM_PROMPT,
            "images": [image_base64],
            "stream": False,
        }
        resp = requests.post(url, json=payload, timeout=60)
        if resp.status_code != 200:
            return None
        text = resp.json().get("response", "")
        answer = _parse_yes_no(text)
        if answer is None:
            return None
        return {"has_food": answer, "source": "moondream", "detail": text[:100]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("moondream 视觉异常: %s", exc)
        return None