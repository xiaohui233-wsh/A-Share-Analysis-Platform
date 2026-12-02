---
name: investment-research
description: "投研分析技能索引 -- 根据用户需求选择合适的技能组合。当不确定使用哪个技能时先读取此文件。"
---

# 投研分析技能索引

## 按场景选择技能

| 用户需求 | 主要技能 | 辅助技能 |
|---------|---------|---------|
| 写研报/深度分析/五步法 | write-report | read-pdf, financial-analysis |
| 查公司行情/财务/同业分位 | 工具 `query_company_data` | financial-analysis |
| 搜最新新闻/政策/评级 | 工具 `web_search` | 工具 `search_local_news` |
| 读财报PDF/查报告原文 | read-pdf | 工具 `search_knowledge_base` |
| 分析财务指标/ROE/负债率 | financial-analysis | read-pdf(获取数据) |
| 跨期对比/同行对比 | compare-reports | read-pdf(需要索引) |
| 舆情监控/事件驱动 | sentiment-analysis | write-report |
| 出一份落库报告 | 工具 `run_report` | write-report |

## 技能协同规则

1. **写研报优先用 write-report**: 它包含完整的五步法框架和五种场景指南
2. **本地数据先用工具取**: 行情、财务、同业、公告、新闻一律走 `query_company_data` / `search_local_news`，不要用脚本重复造数
3. **知识库原文用 `search_knowledge_base`**: 年报、研报、公告 PDF 统一索引，返回片段与页码；引用必须标注文档名与页码
4. **联网补充用 `web_search`**: 本地库没覆盖的时效信息才联网；引用给出链接
5. **定量分析用 financial-analysis**: 单季与 TTM 的口径要写清楚，累计数不可直接当单季用
6. **出报告用 `run_report`**: 用户明确要求生成报告时调用，产物会落库并可在网页端导出 Word / PDF

## 通用执行提示

- 工具优先于脚本：能用工具取到的数据不要自己跑脚本重算
- 数据口径写全：报告期、单位（亿元/百分比）、单季还是 TTM
- 多轮检索是核心: 不要一次搜完就停，根据发现追加检索
- 不做买卖建议、不生成建议单、不记账本
