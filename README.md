# 上市公司经营分析平台

面向 A 股研究的经营分析平台：把分散的行情、财务、公告、舆情、研报信息，加工成可复用、可溯源的研究报告。

> 源码地址：[https://github.com/xiaohui233-wsh/A-Share-Analysis-Platform](https://github.com/xiaohui233-wsh/A-Share-Analysis-Platform)

## 一句话定位

`数据采集入库 + 知识库检索 + 工具型 LLM Agent + 报告自动化`，一条链路完成「采集 → 分析 → 成稿」。

## 功能特性

- **数据采集**：覆盖 5000+ A 股公司，支持行情、财务、公告、新闻舆情、券商一致预期等 6 类数据；按库内水位增量更新、标题去重，自动解析公告 PDF 并向量化入库。
- **知识库 RAG**：PDF/TXT/MD/Word 解析 → 文本分块 → BGE-M3 向量化 → FAISS 检索，引用可溯源到文档与页码。
- **AI 分析（LLM Agent）**：基于工具调用的研究助手，串联本地 MySQL 查询、本地舆情检索、知识库检索、联网搜索四类原子工具；本地数据优先，缺失才联网；支持流式输出、过程可视化和任务停止。
- **报告自动化**：按「报告段」整理多轮问答（从最近一次报告请求到当前回答），自动去重、消解前后矛盾，生成「公司代码 + 公司名称 + 类型报告 + 简明结论」规范标题，一键导出 Word / PDF；不同报告不会互相合并。

## 界面预览

| 数据采集 | 采集结果 |
|---|---|
| ![数据采集](docs/images/collect.png) | ![采集结果](docs/images/collect-result.png) |

| AI 分析 | 报告管理 |
|---|---|
| ![AI 分析](docs/images/chat.png) | ![报告管理](docs/images/reports.png) |

| 知识库 |
|---|
| ![知识库](docs/images/kb.png) |

## 架构

```text
数据源（Tushare / AkShare / 东方财富）
        ↓ 采集 · 增量 · 去重
MySQL 数仓（行情 / 财务 / 公告 / 新闻 / 同业 / 一致预期）
        ↓ 解析 · 向量化
知识库（PDF → 分块 → BGE-M3 → FAISS）
        ↓ 检索
LLM 研究 Agent（工具调用：本地数据 / 舆情 / 知识库 / 联网）
        ↓ 多轮整理
报告（规范标题 → Word / PDF）
        ↑
FastAPI + Jinja2 + Alpine.js / Gradio 前端
```

## 技术栈

`Python · FastAPI · MySQL · pandas · Tushare · AkShare · LangChain + FAISS · BGE-M3 · DeepSeek LLM · Gradio · Jinja2 · Alpine.js`

## 快速开始

```bash
# 0. 克隆仓库
git clone https://github.com/xiaohui233-wsh/A-Share-Analysis-Platform.git
cd A-Share-Analysis-Platform

# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量（.env，均不入库）
#    TUSHARE_TOKEN=xxx
#    DEEPSEEK_API_KEY=xxx
#    SILICONFLOW_API_KEY=xxx
#    DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME

# 3. 初始化库表
python scripts/init_db.py

# 4. 启动
python scripts/app.py
```

浏览器打开 `http://127.0.0.1:8765`：

- `/collect` 数据采集
- `/chat` AI 分析
- `/reports` 报告
- `/kb` 知识库
- `/system` 系统自检

## 目录结构

```text
src/
  collect/       公司采集与向量化入口
  data/          数据源客户端与增量更新
  db/            数据仓库连接与采集落库
  kb/            知识库解析、索引与检索
  agent/         研究 Agent 构建与流式封装
  report/        报告整理、落库与导出
  web/           FastAPI 路由
web/
  templates/     Jinja2 页面
  static/        样式与前端脚本
  gradio_chat.py AI 分析（Gradio）
scripts/
  app.py         启动入口
  init_db.py     初始化库表
config/
  settings.yaml  平台配置
third_party/
  charles_bundle/  研究引擎（nanobot 框架 + charles 工作区）
```

## 第三方依赖

- `third_party/charles_bundle/nanobot-main`：nanobot Agent 框架，MIT License，版权归 nanobot contributors。
- `third_party/charles_bundle/charles-nanobot`：Agent 工作区，包含 `AGENTS.md`、`skills/`、`config.json`；其中 `data/`、`sessions/`、`reports/` 为运行时与个人数据，未入库。
- 仓库已包含上述依赖，克隆后可直接运行；首次启动会在 `charles-nanobot/memory/` 写入当前日期与检索策略。
- 为控制仓库体积，未上传 nanobot 的 `tests/` 与 `case/` 示例数据，不影响运行。

## 说明

- 运行产生的数据、报告、密钥均不入库，`.gitignore` 已排除 `.env`、`outputs/`、`data/`、`__pycache__/`。
