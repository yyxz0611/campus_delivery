"""图片内容理解验证：调用 vision_service（主 MiniMax 多模态 / 备本地 moondream）。

用法：
    python scripts/verify_vision.py [图片路径]
不指定图片时使用一张内置演示图。只输出识别结论与来源，不输出任何凭证。
"""
from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))

from app.config import settings  # noqa: E402
from app.services import vision_service  # noqa: E402


def main() -> int:
    if not settings.vision_enabled:
        print("视觉识别未启用（VISION_ENABLED=0）。请在 .env 中设置 VISION_ENABLED=1")
        return 2
    print(f"MiniMax 已配置：{settings.minimax_enabled}，模型：{settings.minimax_model}")
    print(f"moondream 地址：{settings.ollama_vision_url}")

    if len(sys.argv) > 1:
        image_path = Path(sys.argv[1])
        if not image_path.is_absolute():
            image_path = BASE / image_path
        image_base64 = base64.b64encode(image_path.read_bytes()).decode()
    else:
        from io import BytesIO

        from PIL import Image, ImageDraw

        im = Image.new("RGB", (320, 240), (255, 255, 255))
        d = ImageDraw.Draw(im)
        d.text((20, 120), "FW0001", fill=(0, 0, 0))
        buf = BytesIO()
        im.save(buf, "PNG")
        image_base64 = base64.b64encode(buf.getvalue()).decode()
        print("使用内置演示图")

    result = vision_service.analyze_food(image_base64)
    print(f"识别结论：has_food={result['has_food']}")
    print(f"识别来源：{result['source']}")
    print(f"详情：{result.get('detail', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())