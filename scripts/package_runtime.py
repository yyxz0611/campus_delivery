"""可运行交付包：带本地库、依赖清单与启动说明；不含文档/测试/运维脚本/真实 .env。

用法（在项目根目录执行）：
    python scripts/package_runtime.py
产物：output/campus_delivery_runtime_YYYYMMDD.zip
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import zipfile
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUTPUT = BASE / "output"
STAGE = BASE / "_package_stage"

START_GUIDE = """校园外卖配送对接平台 — 运行说明

一、环境要求
  - Python 3.10 及以上
  - 可联网安装依赖（pip）

二、安装与启动
  1. 解压本压缩包到任意目录
  2. 安装依赖：pip install -r requirements.txt
  3. 在本目录下启动服务：
     python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  4. 浏览器打开：http://127.0.0.1:8000

三、内置账号（密码均为 Pass1234，管理员为 Admin123）
  管理员：        13800000000 / Admin123
  学生：          13711100001（张伟 · 致远居1栋 512）
                  13711100002（李娜 · 致远居2栋 503）
                  13711100003（王强 · 致远居3栋 201）
                  12312312312（思 · 致远居6栋 6525）
  运输车配送员：  13722200001（刘师傅）
  楼下站点人员：  13722200002（陈师傅 · 负责致远居2栋）
                  12345678901（瓦 · 负责致远居6栋）

  角色可见范围：管理员看全部；站点人员只看自己负责楼栋的订单；
  运输车配送员只看自己车次的订单；学生只看自己的订单。

四、演示数据
  包内已带数据库文件 campus_delivery.db，内容与打包时本地运行状态一致。

五、可选配置（不配置也能运行）
  复制 .env.example 为 .env 后按需填写：
  - AMAP_KEY：高德地图 Web 服务 Key（未配置时调度按直线距离计算）
  - MINIMAX_API_KEY：图片内容理解与 AI 助手（未配置时标记「未核验」，不阻断上传）
  - HW_OCR_ENABLED / HW_AK / HW_SK：华为云 OCR（可选）
  前端地图使用内置的高德 JS API Key（受域名/IP 白名单限制，若地图不显示需在您的高德账号下替换）。

六、主要功能入口
  /                 主应用（10 个功能页，按角色过滤）
  /space-twin       致远居 6 栋三维数字孪生（Three.js，需联网或本地 lib）
  /docs             FastAPI 接口文档

  异常处置为五阶段工单：受理 → 核查 → 处置 → 结案 → 复盘；
  校外交接与到寝交付两个环节必须上传现场照片才能推进。

七、停止服务
  在运行窗口按 Ctrl+C

"""

# 打包白名单：只收运行必需内容
ALLOWED_DIRS = ["app", "frontend", "static/fonts", "static/lib"]
EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache"}
EXCLUDE_FILE_PATTERNS = [
    re.compile(r"^_.*"),          # _ 开头中间产物
    re.compile(r".*\.pyc$"),
    re.compile(r".*\.log$"),
]


def _db_photo_refs() -> set[str]:
    con = sqlite3.connect(BASE / "campus_delivery.db")
    try:
        rows = con.execute("SELECT file_path FROM photo_records").fetchall()
    finally:
        con.close()
    return {r[0] for r in rows}


def _copy_tree(src: Path, dst: Path) -> None:
    for p in src.rglob("*"):
        if p.is_dir():
            continue
        rel = p.relative_to(BASE)
        if any(part in EXCLUDE_DIR_NAMES for part in rel.parts):
            continue
        if any(pat.match(p.name) for pat in EXCLUDE_FILE_PATTERNS):
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)


def build_stage() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)

    for d in ALLOWED_DIRS:
        _copy_tree(BASE / d, STAGE)

    # static/uploads：只带数据库实际引用的照片（隐私：历史真实业务照片一律不进包）
    refs = _db_photo_refs()
    for ref in refs:
        src = BASE / "static" / ref
        if src.exists():
            target = STAGE / "static" / ref
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)

    # 运行必需文件
    shutil.copy2(BASE / "campus_delivery.db", STAGE / "campus_delivery.db")
    shutil.copy2(BASE / "requirements.txt", STAGE / "requirements.txt")
    shutil.copy2(BASE / ".env.example", STAGE / ".env.example")
    (STAGE / "启动说明.txt").write_text(START_GUIDE, encoding="utf-8")


def audit_stage() -> list[str]:
    problems: list[str] = []
    # 只拦顶层目录（app/agents/tools 是业务代码，不能因目录名叫 tools 就误杀）
    forbidden_top = {"docs", "tests", "scripts", "tools", ".vscode", ".arts", ".codeartsdoer",
                     "samples", "output", "_pb_build", "_package_stage"}
    forbidden_file_names = {
        "AGENTS.md", "README.md", ".env", "test_tmp.db", "demo_guard.db",
        ".gitignore", "Dockerfile", "nav.txt", "nul", ".merkle-snapshot.json",
    }
    for p in STAGE.rglob("*"):
        if p.is_dir():
            continue
        rel = p.relative_to(STAGE)
        if rel.parts[0] in forbidden_top:
            problems.append(f"违禁顶层目录: {rel}")
        if p.name in forbidden_file_names or p.name.startswith("campus_delivery.db.bak"):
            problems.append(f"违禁文件: {rel}")
        if any(part in EXCLUDE_DIR_NAMES for part in rel.parts):
            problems.append(f"缓存目录: {rel}")

    # 本机绝对路径 / 用户目录
    for p in STAGE.rglob("*"):
        if p.suffix not in (".py", ".js", ".html", ".css", ".txt", ".md"):
            continue
        if p.name == "campus_delivery.db":
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for kw in ["C:\\Users\\", "D:\\CodeArtsData", ".venv", "Lenovo"]:
            if kw in text:
                problems.append(f"本机路径泄漏: {p.relative_to(STAGE)} 含 {kw!r}")
    return problems


def make_zip() -> Path:
    OUTPUT.mkdir(exist_ok=True)
    zip_path = OUTPUT / f"campus_delivery_runtime_{date.today().strftime('%Y%m%d')}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in STAGE.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(STAGE))
    return zip_path


def main() -> None:
    build_stage()
    problems = audit_stage()
    if problems:
        print("AUDIT FAILED:")
        for x in problems:
            print(" -", x)
        raise SystemExit(1)

    zip_path = make_zip()
    files = [p for p in STAGE.rglob("*") if p.is_file()]
    size_mb = zip_path.stat().st_size / 1024 / 1024
    print(f"包生成: {zip_path}")
    print(f"文件数: {len(files)} | 体积: {size_mb:.2f} MB")
    print("audit: passed（无文档/无 .env/无备份库/无缓存/无本机路径）")


if __name__ == "__main__":
    main()