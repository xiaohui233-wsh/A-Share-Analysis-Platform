# -*- coding: utf-8 -*-
"""
REST API 聚合器：按功能域拆到各模块，这里只负责挂载。

- system_api    自检、运行记录、后台任务进度
- company_api   公司代码检索（输入联想）
- collect_api   采集项与采集任务
- report_api    报告列表、保存、导出与下载
- kb_api        知识库上传与自动入库
"""
from __future__ import annotations

from fastapi import APIRouter

from src.web import collect_api, company_api, kb_api, report_api, system_api

router = APIRouter()
router.include_router(system_api.router)
router.include_router(company_api.router)
router.include_router(collect_api.router)
router.include_router(report_api.router)
router.include_router(kb_api.router)
