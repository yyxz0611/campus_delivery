"""楼栋名归一：数字与文字写法统一（梅园1栋 = 梅园一栋 = 梅园1号楼 = 梅园 1 栋）。

园区名本身不带编号时（如「梅园」）保持原样；带编号的统一为「园区名 + 阿拉伯数字 + 栋」。
写入侧在入库前归一，读取侧在比对前归一，以兼容历史存量数据。
"""
from __future__ import annotations

import re

CN_DIGITS = {
    "零": "0", "一": "1", "二": "2", "两": "2", "三": "3", "四": "4",
    "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
}

_CN_NUM_RE = re.compile(r"[零一二两三四五六七八九十]+")
_TRAILING_DIGIT_RE = re.compile(r"\d$")


def cn_number_to_arabic(text: str) -> str:
    """把连续中文数字串转成阿拉伯数字串（支持 一~九十九 的常见写法）。"""
    if not text:
        return text
    if text in CN_DIGITS:
        return CN_DIGITS[text]
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = CN_DIGITS.get(head, "1") if head else "1"
        ones = CN_DIGITS.get(tail, "0") if tail else "0"
        return str(int(tens) * 10 + int(ones))
    return text


def normalize_building(name: str | None) -> str:
    """归一楼栋名；空值返回空串。"""
    if not name:
        return ""
    text = re.sub(r"\s+", "", str(name).strip())
    if not text:
        return ""
    text = _CN_NUM_RE.sub(lambda m: cn_number_to_arabic(m.group(0)), text)
    text = text.replace("号楼", "栋").replace("单元", "")
    if _TRAILING_DIGIT_RE.search(text):
        text += "栋"
    return text


def same_building(left: str | None, right: str | None) -> bool:
    """判断两个楼栋名是否指同一栋（归一后比较；双方都为空时视为一致）。"""
    return normalize_building(left) == normalize_building(right)