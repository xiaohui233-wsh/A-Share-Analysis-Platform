-- ============================================================
-- 采集层：Tushare 未覆盖、由 AKShare / DeepSeek 补齐的外部数据
-- 与镜像层统一 trade_ 前缀，便于按前缀集中查询
-- ============================================================

-- 月度宏观指标（AKShare）
CREATE TABLE IF NOT EXISTS trade_macro_indicator (
    indicator_date  DATE          NOT NULL COMMENT '指标月份(月末日期)',
    cpi_yoy         DECIMAL(10,2) COMMENT '美国CPI同比(%)',
    cpi_mom         DECIMAL(10,2) COMMENT '美国CPI环比(%)',
    ppi_yoy         DECIMAL(10,2) COMMENT '美国核心PPI同比(%)',
    ppi_mom         DECIMAL(10,2) COMMENT '美国PPI环比(%)',
    pmi             DECIMAL(10,2) COMMENT '中国制造业PMI',
    m2_yoy          DECIMAL(10,2) COMMENT 'M2同比(%)',
    m1_yoy          DECIMAL(10,2) COMMENT 'M1同比(%)',
    shrzgm          DECIMAL(20,2) COMMENT '社融规模增量(亿元)',
    lpr_1y          DECIMAL(6,2)  COMMENT 'LPR 1年期(%)',
    lpr_5y          DECIMAL(6,2)  COMMENT 'LPR 5年期(%)',
    data_source     VARCHAR(32)   COMMENT 'akshare接口名',
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (indicator_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='月度宏观指标';

-- 日频利率（AKShare 中国/美国10年、2年期国债收益率）
CREATE TABLE IF NOT EXISTS trade_rate_daily (
    rate_date    DATE         NOT NULL,
    cn_bond_10y  DECIMAL(8,4) COMMENT '中国10年期国债收益率(%)',
    cn_bond_2y   DECIMAL(8,4) COMMENT '中国2年期国债收益率(%)',
    us_bond_10y  DECIMAL(8,4) COMMENT '美国10年期国债收益率(%)',
    spread_10y_2y DECIMAL(8,4) COMMENT '中国10Y-2Y期限利差(%)',
    data_source  VARCHAR(32),
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (rate_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='日频利率指标';

-- 个股/ETF 新闻（AKShare 东财个股新闻 + DeepSeek 情感标注）
CREATE TABLE IF NOT EXISTS trade_stock_news (
    id              INT AUTO_INCREMENT,
    ts_code         VARCHAR(16)  NOT NULL COMMENT '股票或ETF代码',
    news_type       VARCHAR(16)  NOT NULL COMMENT 'news/announcement/report',
    title           VARCHAR(512) NOT NULL,
    content         TEXT         COMMENT '正文摘要，截断保存',
    sentiment       VARCHAR(12)  COMMENT 'positive/negative/neutral，LLM输出',
    sentiment_score DECIMAL(5,2) COMMENT '-1到1，LLM输出',
    is_important    TINYINT DEFAULT 0 COMMENT '是否重大事件，LLM判定',
    event_category  VARCHAR(32)  COMMENT '业绩/监管/股权/经营/其他，LLM归类',
    ai_model        VARCHAR(32)  COMMENT '标注模型，如 deepseek-chat',
    source          VARCHAR(32)  COMMENT 'eastmoney/cailianshe',
    source_url      VARCHAR(768),
    published_at    DATETIME     COMMENT '发布时间',
    collected_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_trade_news_title (ts_code, title(191)),
    KEY idx_trade_news_pub (published_at),
    KEY idx_trade_news_important (is_important)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='个股新闻与LLM情感标注';

-- 研报一致预期（AKShare 东财机构评级 + 同花顺盈利预测）
CREATE TABLE IF NOT EXISTS trade_report_consensus (
    id                   INT AUTO_INCREMENT,
    ts_code              VARCHAR(16) NOT NULL,
    broker               VARCHAR(64) NOT NULL COMMENT '券商/来源机构',
    report_date          DATE        NOT NULL,
    rating               VARCHAR(16) COMMENT '买入/增持/中性/减持',
    target_price         DECIMAL(12,4),
    eps_forecast_current DECIMAL(12,4) COMMENT '当年EPS预测',
    eps_forecast_next    DECIMAL(12,4) COMMENT '次年EPS预测',
    revenue_forecast     DECIMAL(20,2) COMMENT '营收预测(亿元)',
    profit_forecast      DECIMAL(20,2) COMMENT '净利润预测(亿元)',
    report_title         VARCHAR(512),
    source               VARCHAR(32)   COMMENT 'eastmoney/ths',
    collected_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_trade_consensus (ts_code, broker(32), report_date),
    KEY idx_trade_consensus_code (ts_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='研报一致预期';

-- 财经日历（AKShare 百度财经日历，结构化实际值）
CREATE TABLE IF NOT EXISTS trade_calendar_event (
    id              INT AUTO_INCREMENT,
    event_date      DATE         NOT NULL COMMENT '事件日期',
    event_time      VARCHAR(16)  COMMENT '时间 HH:MM，跨国事件保留原文',
    country         VARCHAR(16)  NOT NULL DEFAULT '中国',
    category        VARCHAR(24)  COMMENT 'rate/inflation/employment/gdp/pmi/trade/policy/other',
    title           VARCHAR(255) NOT NULL,
    importance      TINYINT DEFAULT 2 COMMENT '1=低 2=中 3=高',
    previous_value  VARCHAR(64),
    forecast_value  VARCHAR(64),
    actual_value    VARCHAR(64),
    unit            VARCHAR(32),
    source          VARCHAR(32)  COMMENT 'baidu/eastmoney',
    status          VARCHAR(16) DEFAULT 'upcoming' COMMENT 'upcoming/released',
    collected_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_trade_calendar (event_date, title(191)),
    KEY idx_trade_calendar_date (event_date),
    KEY idx_trade_calendar_importance (importance)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='财经日历事件';

-- 关键催化剂（模型按日程提候选 + 网页检索取证，与日历分表：日历是已排期事实，催化剂分已取证/待取证）
CREATE TABLE IF NOT EXISTS trade_catalyst_event (
    id              INT AUTO_INCREMENT,
    event_date      DATE         NOT NULL COMMENT '发生日期（verified 行以证据公告日为准）',
    title           VARCHAR(255) NOT NULL,
    country         VARCHAR(16)  DEFAULT '中国',
    category        VARCHAR(24),
    importance      TINYINT DEFAULT 2,
    rationale       TEXT         COMMENT '为何构成催化剂，verified 行写明依据来源',
    affected_sectors VARCHAR(255) COMMENT '受影响板块，逗号分隔',
    ai_prompt       TEXT         COMMENT '事件当天可直接发送的提问',
    ai_model        VARCHAR(32),
    source          VARCHAR(32)  DEFAULT 'deepseek',
    source_url      VARCHAR(512) COMMENT '取证来源链接，仅 status=verified 行有值',
    source_site     VARCHAR(64)  COMMENT '来源站点名',
    authority       TINYINT      COMMENT '来源权威度（检索接口评级）',
    evidence_date   DATE         COMMENT '来源网页发布日期（接口原值，UTC）',
    status          VARCHAR(16)  DEFAULT 'upcoming' COMMENT 'upcoming=按日程推演未取证 verified=检索证据已确认',
    collected_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_trade_catalyst (event_date, title(191)),
    KEY idx_trade_catalyst_date (event_date),
    KEY idx_trade_catalyst_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='关键催化剂事件（推演候选+检索取证）';

-- 股东增减持（Tushare stk_holdertrade，按公告日增量；晨报按国家队/内部人合计）
CREATE TABLE IF NOT EXISTS trade_holder_trade (
    ts_code       VARCHAR(16)  NOT NULL,
    ann_date      DATE         NOT NULL COMMENT '公告日期',
    holder_name   VARCHAR(255) NOT NULL,
    holder_type   VARCHAR(32)  COMMENT '股东类型',
    in_de         VARCHAR(8)   NOT NULL COMMENT 'IN增持 DE减持',
    change_vol    DECIMAL(20,2) COMMENT '变动数量(股)',
    change_ratio  DECIMAL(12,4) COMMENT '占流通比(%)',
    after_share   DECIMAL(20,2) COMMENT '变动后持股',
    avg_price     DECIMAL(12,4) COMMENT '均价',
    begin_date    DATE         NOT NULL COMMENT '变动起始日，缺则 1900-01-01',
    close_date    DATE         COMMENT '变动截止日',
    name_hit      TINYINT      NOT NULL DEFAULT 0 COMMENT '是否命中汇金/社保等关键词',
    updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, holder_name, in_de, begin_date),
    KEY idx_holder_ann (ann_date),
    KEY idx_holder_hit (name_hit, ann_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='股东增减持披露';

-- 股票回购公告（Tushare repurchase，按公告日增量）
CREATE TABLE IF NOT EXISTS trade_repurchase (
    ts_code     VARCHAR(16)  NOT NULL,
    ann_date    DATE         NOT NULL,
    proc        VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '进度：预案/实施/完成等',
    vol         DECIMAL(20,4) COMMENT '回购数量',
    amount      DECIMAL(20,4) COMMENT '回购金额',
    end_date    DATE,
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, proc),
    KEY idx_repo_ann (ann_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='上市公司回购披露';

-- 股票增发落地（东财 RPT_SEO_DETAIL，按发行日）
CREATE TABLE IF NOT EXISTS trade_share_issue (
    ts_code      VARCHAR(16)  NOT NULL,
    issue_date   DATE         NOT NULL,
    seo_type     VARCHAR(16)  NOT NULL DEFAULT '' COMMENT '定向增发/公开增发',
    issue_num    DECIMAL(20,4) COMMENT '发行股数',
    issue_price  DECIMAL(12,4) COMMENT '发行价格(元)',
    amount       DECIMAL(20,4) COMMENT '募集资金(元)',
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, issue_date, seo_type),
    KEY idx_issue_date (issue_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='上市公司增发披露';

-- 各情报源上次成功拉取时间，只给 cadence 判断
CREATE TABLE IF NOT EXISTS trade_intel_fetch (
    source_id   VARCHAR(64) NOT NULL,
    last_ok_at  DATETIME    NOT NULL,
    PRIMARY KEY (source_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='情报源拉取游标';

-- 官方政策口径（白名单域名检索，晨报提醒用）
CREATE TABLE IF NOT EXISTS trade_policy_item (
    url           VARCHAR(768) NOT NULL,
    item_date     DATE         COMMENT '来源日期，缺则采集日',
    title         VARCHAR(512) NOT NULL,
    site          VARCHAR(64),
    summary       VARCHAR(512),
    query_tag     VARCHAR(64)  COMMENT '格子 id，如 cn_monetary',
    collected_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (url(191)),
    KEY idx_policy_date (item_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='中美经济金融政策口径';

-- 国际现货日线（金投网/集金号），与 A 股日线分表：日历、单位、无复权均不同
CREATE TABLE IF NOT EXISTS trade_spot_daily (
    ts_code     VARCHAR(16)   NOT NULL COMMENT '研究代码，如 XAUUSD.SPOT',
    trade_date  DATE          NOT NULL,
    `open`      DECIMAL(16,6),
    `high`      DECIMAL(16,6),
    `low`       DECIMAL(16,6),
    `close`     DECIMAL(16,6),
    pre_close   DECIMAL(16,6),
    `vol`       DECIMAL(20,4) COMMENT '来源成交量，口径随品种',
    unit        VARCHAR(32)   COMMENT '报价单位，如 美元/盎司',
    data_source VARCHAR(32)   COMMENT 'jijinhao',
    quote_code  VARCHAR(32)   COMMENT '来源品种代码，如 JO_92233',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date),
    KEY idx_spot_daily_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='国际现货日线';

-- ============================================================
-- 研究平台层：公告、知识库文档、报告、运行记录
-- 与镜像层分开，因为这部分是平台自身产生与维护的数据
-- ============================================================

-- 公司公告：列表来源于公告接口，PDF 落地到 data/kb/docs/<ts_code>/announce/
CREATE TABLE IF NOT EXISTS co_announcement (
    id          INT AUTO_INCREMENT,
    ts_code     VARCHAR(16)  NOT NULL,
    ann_date    DATE         NOT NULL,
    title       VARCHAR(512) NOT NULL,
    ann_type    VARCHAR(32)  COMMENT '年报/半年报/季报/临时公告等',
    url         VARCHAR(1024),
    pdf_path    VARCHAR(512) COMMENT 'PDF 相对路径，未下载为空',
    doc_id      INT          COMMENT '关联 co_document.doc_id，未入库为 NULL',
    source      VARCHAR(32)  COMMENT 'cninfo/eastmoney',
    fetched_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_co_ann (ts_code, ann_date, title(191)),
    KEY idx_co_ann_code (ts_code, ann_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='公司公告';

-- 知识库文档：一份 PDF 一行，解析与建索引后回写状态
CREATE TABLE IF NOT EXISTS co_document (
    doc_id      INT AUTO_INCREMENT,
    ts_code     VARCHAR(16)  NOT NULL,
    doc_type    VARCHAR(16)  NOT NULL COMMENT 'annual/report/announce/other',
    title       VARCHAR(512) NOT NULL,
    source_path VARCHAR(512) NOT NULL COMMENT '原始 PDF 相对路径',
    parsed_path VARCHAR(512) COMMENT '解析文本相对路径',
    page_count  INT,
    chunk_count INT,
    status      VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/parsed/indexed/failed',
    error_text  VARCHAR(512),
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (doc_id),
    UNIQUE KEY uk_co_doc (ts_code, source_path(191)),
    KEY idx_co_doc_code (ts_code, doc_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='知识库文档';

-- 报告：内容以 Markdown 存库，docx/pdf 为导出副本
CREATE TABLE IF NOT EXISTS co_report (
    report_id   INT AUTO_INCREMENT,
    ts_code     VARCHAR(16)  NOT NULL,
    report_type VARCHAR(24)  NOT NULL COMMENT 'financial/announce/news/depth',
    title       VARCHAR(255) NOT NULL,
    content_md  MEDIUMTEXT   NOT NULL,
    docx_path   VARCHAR(512),
    pdf_path    VARCHAR(512),
    workflow    VARCHAR(32),
    asof_date   DATE         COMMENT '数据截止日',
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (report_id),
    KEY idx_co_report_code (ts_code, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='分析报告';

-- 运行记录：采集与分析工作流的步骤日志
CREATE TABLE IF NOT EXISTS co_analysis_run (
    run_id      INT AUTO_INCREMENT,
    kind        VARCHAR(32)  NOT NULL COMMENT 'collect/analysis/workflow',
    name        VARCHAR(64)  NOT NULL COMMENT '任务或工作流名',
    ts_code     VARCHAR(16),
    params_json TEXT,
    status      VARCHAR(16)  NOT NULL DEFAULT 'running' COMMENT 'running/done/error',
    log_text    MEDIUMTEXT,
    started_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    finished_at DATETIME,
    PRIMARY KEY (run_id),
    KEY idx_co_run_time (started_at),
    KEY idx_co_run_code (ts_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='采集与分析运行记录';
