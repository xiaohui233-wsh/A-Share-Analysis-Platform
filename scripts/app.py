# -*- coding: utf-8 -*-
"""
上市公司数据与信息研究平台：FastAPI + Jinja2 外壳。

日常唯一入口：python scripts/app.py（默认 http://127.0.0.1:8765）
主链路：采集 /collect、AI 分析 /chat、报告 /reports、知识库 /kb；系统 /system 独立自检页。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if sys.platform == "win32":
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("MPLBACKEND", "Agg")

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import uvicorn

from src.paths import CHART_DIR
from src.web.api import router as api_router

WEB_DIR = ROOT / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))

app = FastAPI(title="上市公司经营分析平台")
app.include_router(api_router, prefix="/api", tags=["api"])
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
CHART_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/charts", StaticFiles(directory=str(CHART_DIR)), name="charts")

try:
    import gradio as gr
    from web.gradio_chat import build_chat_app

    app = gr.mount_gradio_app(app, build_chat_app(), path="/gradio-chat")
except Exception as _chat_mount_err:  # AI分析装不上时其余页面照常可用
    print(f"[注意] AI分析未挂载: {_chat_mount_err}")

_FAVICON = WEB_DIR / "static" / "favicon.png"


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(_FAVICON, media_type="image/png")


def _page(name: str):
    """页面渲染统一入口：active 用于左侧导航高亮。"""

    async def handler(request: Request):
        return templates.TemplateResponse(f"{name}.html", {"request": request, "active": name})

    return handler


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/collect", status_code=302)


app.get("/collect", response_class=HTMLResponse)(_page("collect"))
app.get("/chat", response_class=HTMLResponse)(_page("chat"))
app.get("/reports", response_class=HTMLResponse)(_page("reports"))
app.get("/kb", response_class=HTMLResponse)(_page("kb"))
app.get("/system", response_class=HTMLResponse)(_page("system"))


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")


if __name__ == "__main__":
    main()
