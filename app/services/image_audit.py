"""照片审核：黑图/花图/模糊检测（PIL+numpy 真实计算）+ 单号/寝室号识别（华为云 OCR）+ 外卖内容识别（主 MiniMax 多模态 / 备本地 moondream）。

审核三态（均允许上传保存，不阻断）：
- passed：质量正常，单号/寝室号核验通过，可见外卖内容（视觉服务未启用时不阻塞）
- pending：已保存，待人工复核（OCR 缺单号/寝室号、画面清晰但未见外卖内容）
- rejected：质量问题（黑图/花图/模糊），已保存但审核不通过

OCR / 视觉识别缺漏不拒绝上传，只降级为 pending 并计入订单风险权重；
云服务未配置或调用失败时降级为 unverified，不视为识别失败。
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
from PIL import Image, ImageStat



def _open(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def _entropy(img: Image.Image) -> float:
    """灰度直方图熵。"""
    gray = img.convert("L")
    hist = gray.histogram()
    total = sum(hist)
    e = 0.0
    for h in hist:
        if h == 0:
            continue
        p = h / total
        e -= p * math.log2(p)
    return e


def _laplacian_variance(img: Image.Image) -> float:
    """拉普拉斯方差（清晰度指标），模糊图显著偏低。"""
    gray = np.asarray(img.convert("L"), dtype=np.float64)
    lap = np.zeros_like(gray)
    lap[1:-1, 1:-1] = (
        gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:] - 4 * gray[1:-1, 1:-1]
    )
    return float(np.var(lap))


def _color_entropy(img: Image.Image) -> float:
    """量化 RGB 后的颜色熵，随机噪声花图该值接近 9（log2 512），真实照片通常 < 6。"""
    arr = np.asarray(img)
    q = (arr >> 3).astype(np.int32)  # 每通道 5 bit -> 0-31
    idx = (q[:, :, 0] << 10) | (q[:, :, 1] << 5) | q[:, :, 2]  # 15 bit -> 0-32767
    hist = np.bincount(idx.ravel(), minlength=32768)
    total = idx.size
    probs = hist[hist > 0] / total
    return float(-np.sum(probs * np.log2(probs)))


def analyze_image(data: bytes) -> dict[str, float]:
    img = _open(data)
    gray = img.convert("L")
    brightness = ImageStat.Stat(gray).mean[0]
    edge_variance = _laplacian_variance(img)
    entropy = _entropy(img)
    color_entropy = _color_entropy(img)
    return {
        "brightness": round(brightness, 2),
        "edge_variance": round(edge_variance, 2),
        "entropy": round(entropy, 3),
        "color_entropy": round(color_entropy, 3),
    }


def _extract_room_numbers(text: str) -> list[str]:
    """从 OCR 文本里提取疑似寝室号。

    归一化规则：去掉字母前缀与连字符（A502 / 5-02 / 502 都归一为 502），
    只保留数字串，便于与订单寝室号比对。
    """
    import re

    raw = re.findall(r"[A-Za-z]?\d[\d\-]{1,6}", text or "")
    out = set()
    for token in re.findall(r"[A-Za-z0-9\-]+", text or ""):
        digits = re.sub(r"\D", "", token)
        if not digits:
            continue
        # 含字母且数字部分较长的串（如 FW2026092901）是订单号/编号，不参与寝室号比对
        if re.search(r"[A-Za-z]", token) and len(digits) > 4:
            continue
        # 只保留 3–4 位候选，避免订单号、手机号混入
        if 3 <= len(digits) <= 4:
            out.add(digits)
    return sorted(out)


def _levenshtein(a: str, b: str) -> int:
    """编辑距离（用于识别 OCR 误读：如 502 被读成 50Z / 5O2 / S02）。"""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[lb]


def judge_room_mismatch(expected: str, ocr_numbers: list[str]) -> tuple[bool, str]:
    """区分「没读到」与「读到但不符」，并把疑似 OCR 误读降级为转人工。

    返回 (是否确定不一致, 说明)：
    - 没读到 → 不判不一致（走缺字 +10 分支）
    - 读到且一致 → 不判不一致
    - 读到但编辑距离很近（≤1）→ 疑似误读，转人工，不判不一致
    - 读到且明显不同 → 判不一致（实际送错房间，计高风险）
    """
    if not expected or not ocr_numbers:
        return False, "未读到寝室号，不判不一致"
    if expected in ocr_numbers:
        return False, "寝室号一致"
    for n in ocr_numbers:
        # 只有「缺位/多位」（长度与订单号不同）才像 OCR 误读；
        # 同长度但数字不同（如 503 vs 502）是真实不同房间，必须判不符。
        if _levenshtein(expected, n) <= 1 and len(n) != len(expected):
            return False, f"疑似 OCR 误读（识别为 {n}，订单为 {expected}），转人工复核"
    return True, f"识别到 {'、'.join(ocr_numbers)}，与订单寝室号 {expected} 不符"


def audit_image(
    data: bytes,
    expected_order_no: str = "",
    expected_room: str = "",
) -> tuple[str, dict[str, Any], str]:
    """返回 (审核状态 passed/pending/rejected, 审核结果, 原因说明)。"""
    metrics = analyze_image(data)

    is_black = metrics["brightness"] < 30
    is_blurry = metrics["edge_variance"] < 60
    is_flower_noise = metrics["color_entropy"] > 7.0

    result: dict[str, Any] = {
        "is_black": bool(is_black),
        "is_blurry": bool(is_blurry),
        "is_flower_noise": bool(is_flower_noise),
        "has_order_no": "unverified",
        "has_room": "unverified",
        "has_food": "unverified",
        "vision_mode": "disabled",
        "ocr_mode": "quality_only",
    }

    reject_reasons: list[str] = []
    review_reasons: list[str] = []

    if is_black:
        reject_reasons.append("黑图（亮度不足），视为无效上传")
    if is_flower_noise:
        reject_reasons.append("花图（色彩噪声异常），视为无效上传")
    if is_blurry:
        reject_reasons.append("图片过度模糊，无法辨认")

    # 华为云 OCR 校验单号与寝室号：缺字只降级为待复核，不拒绝上传
    if _ocr_enabled():
        ocr_text = huawei_ocr_extract(data)
        if ocr_text is not None:
            result["ocr_mode"] = "huawei_ocr"
            result["ocr_text"] = ocr_text[:200]
            result["has_order_no"] = bool(expected_order_no and expected_order_no in ocr_text)
            result["has_room"] = bool(expected_room and expected_room in ocr_text)
            # 保留实际识别到的号码，并区分「没读到」与「读到但不符」
            result["ocr_room_nos"] = _extract_room_numbers(ocr_text)
            mismatch, mismatch_reason = judge_room_mismatch(expected_room, result["ocr_room_nos"])
            result["room_mismatch"] = mismatch
            if mismatch or mismatch_reason.startswith("疑似"):
                result["room_mismatch_reason"] = mismatch_reason
                review_reasons.append(mismatch_reason)
            if expected_order_no and expected_order_no not in ocr_text:
                review_reasons.append("照片中未识别到清晰的外卖单号")
            if expected_room and expected_room not in ocr_text:
                review_reasons.append("照片中未识别到寝室号/环境背景")

    # 视觉识别外卖内容（主 MiniMax 多模态 / 备本地 moondream）：仅对质量正常的图片调用
    if not (is_black or is_flower_noise or is_blurry):
        import base64

        from . import vision_service

        vision = vision_service.analyze_food(base64.b64encode(data).decode())
        result["vision_mode"] = vision["source"]
        if vision.get("detail"):
            result["vision_detail"] = vision["detail"]
        if vision["has_food"] != "unverified":
            result["has_food"] = vision["has_food"]
            if vision["has_food"] is False:
                review_reasons.append("画面清晰但未识别到外卖内容")

    if reject_reasons:
        status = "rejected"
        reasons = reject_reasons
    elif review_reasons:
        status = "pending"
        reasons = review_reasons
    else:
        status = "passed"
        reasons = []

    return status, result, "；".join(reasons)


def _ocr_enabled() -> bool:
    from ..config import settings

    return settings.huawei_ocr_enabled and settings.huawei_credentials_ready



def huawei_ocr_extract(data: bytes) -> str | None:
    """调用华为云 OCR 提取文字；网络/凭证异常时返回 None（降级不判定）。"""
    import base64

    from .. import huawei

    try:
        return huawei.ocr_extract_text(base64.b64encode(data).decode())
    except Exception:
        return None
