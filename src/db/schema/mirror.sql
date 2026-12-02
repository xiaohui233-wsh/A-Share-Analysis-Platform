-- ============================================================
-- 镜像层：行情/财务主数据，读写映射唯一定义见 src/data/warehouse.py::SPECS
-- 字段名与含义保持与 Tushare 一致，不做重命名，便于双向核对
-- 主键 = 采集源主键，写入统一走 ON DUPLICATE KEY UPDATE
-- ============================================================

-- 股票名录
CREATE TABLE IF NOT EXISTS trade_stock_basic (
    ts_code      VARCHAR(16)  NOT NULL COMMENT 'TS代码',
    symbol       VARCHAR(16)  COMMENT '代码',
    name         VARCHAR(64)  COMMENT '名称',
    area         VARCHAR(32)  COMMENT '地域',
    industry     VARCHAR(32)  COMMENT '所属行业',
    market       VARCHAR(16)  COMMENT '市场类型',
    exchange     VARCHAR(8)   COMMENT '交易所',
    list_date    DATE         COMMENT '上市日期',
    delist_date  DATE         COMMENT '退市日期',
    list_status  VARCHAR(8)   COMMENT '上市状态 L/D/P',
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code),
    KEY idx_stock_basic_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='股票名录';

-- 日线行情：不复权现价，前复权在读取侧按 adj_factor 计算
CREATE TABLE IF NOT EXISTS trade_stock_daily (
    ts_code     VARCHAR(16)   NOT NULL,
    trade_date  DATE          NOT NULL,
    `open`      DECIMAL(12,4),
    `high`      DECIMAL(12,4),
    `low`       DECIMAL(12,4),
    `close`     DECIMAL(12,4),
    pre_close   DECIMAL(12,4) COMMENT '昨收价',
    `vol`       BIGINT        COMMENT '成交量(手)',
    `amount`    DECIMAL(20,4) COMMENT '成交额(千元)',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date),
    KEY idx_stock_daily_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='日线行情(不复权)';

-- 每日指标
CREATE TABLE IF NOT EXISTS trade_stock_daily_basic (
    ts_code       VARCHAR(16)   NOT NULL,
    trade_date    DATE          NOT NULL,
    `close`       DECIMAL(12,4),
    pe_ttm        DECIMAL(16,4) COMMENT '市盈率TTM',
    pb            DECIMAL(16,4) COMMENT '市净率',
    turnover_rate DECIMAL(10,4) COMMENT '换手率(%)',
    total_mv      DECIMAL(20,4) COMMENT '总市值(万元)',
    circ_mv       DECIMAL(20,4) COMMENT '流通市值(万元)',
    updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date),
    KEY idx_daily_basic_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='每日指标';

-- 财务指标（45列取项目实际用到的）
-- 数值列统一 DOUBLE：Tushare 同比/金额存在极端离群值(如 dt_netprofit_yoy 达数十亿)，
-- DECIMAL 定宽易溢出；读取侧本就转 float，存 DOUBLE 语义一致且免范围报错。
CREATE TABLE IF NOT EXISTS trade_stock_fina_indicator (
    ts_code             VARCHAR(16) NOT NULL,
    ann_date            DATE        NOT NULL COMMENT '公告日期',
    end_date            DATE        NOT NULL COMMENT '报告期',
    eps                 DOUBLE  COMMENT '基本每股收益',
    dt_eps              DOUBLE  COMMENT '扣非每股收益',
    bps                 DOUBLE  COMMENT '每股净资产',
    ocfps               DOUBLE  COMMENT '每股现金流',
    undist_profit_ps    DOUBLE  COMMENT '每股未分配利润',
    total_revenue_ps    DOUBLE  COMMENT '每股营收',
    roe                 DOUBLE  COMMENT '净资产收益率(%)',
    roe_waa             DOUBLE  COMMENT '加权平均净资产收益率(%)',
    roe_dt              DOUBLE  COMMENT '扣非股东净资产收益率(%)',
    roa                 DOUBLE  COMMENT '总资产报酬率(%)',
    grossprofit_margin  DOUBLE  COMMENT '销售毛利率(%)',
    netprofit_margin    DOUBLE  COMMENT '销售净利率(%)',
    profit_to_gr        DOUBLE  COMMENT '利润率(%)',
    op_of_gr            DOUBLE  COMMENT '营业利润率(%)',
    ebit_of_gr          DOUBLE  COMMENT 'EBIT利润率(%)',
    debt_to_assets      DOUBLE  COMMENT '资产负债率(%)',
    current_ratio       DOUBLE  COMMENT '流动比率',
    quick_ratio         DOUBLE  COMMENT '速动比率',
    cash_ratio          DOUBLE  COMMENT '现金负债率(%)',
    netprofit_yoy       DOUBLE  COMMENT '归属净利润同比增长(%)',
    dt_netprofit_yoy    DOUBLE  COMMENT '扣非净利润同比增长(%)',
    or_yoy              DOUBLE  COMMENT '营收同比增长(%)',
    op_yoy              DOUBLE  COMMENT '营业利润同比增长(%)',
    ocf_yoy             DOUBLE  COMMENT '经营现金流同比增长(%)',
    bps_yoy             DOUBLE  COMMENT '每股净资产同比增长(%)',
    assets_yoy          DOUBLE  COMMENT '总资产同比增长(%)',
    eqt_yoy             DOUBLE  COMMENT '净资产同比增长(%)',
    assets_turn         DOUBLE  COMMENT '总资产周转率',
    inv_turn            DOUBLE  COMMENT '存货周转率',
    ar_turn             DOUBLE  COMMENT '应收账款周转率',
    ocf_to_opincome     DOUBLE  COMMENT '经营现金流/经营活动净收益',
    op_income           DOUBLE  COMMENT '经营活动净收益(元)',
    ebit                DOUBLE  COMMENT '息税前利润(元)',
    ebitda              DOUBLE  COMMENT '息税折旧摊销前利润(元)',
    updated_at          DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, end_date),
    KEY idx_fina_end (end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='财务指标';

-- 现金流量表关键项（用于现金流质量因子）
CREATE TABLE IF NOT EXISTS trade_stock_cashflow (
    ts_code          VARCHAR(16)  NOT NULL,
    ann_date         DATE         NOT NULL,
    end_date         DATE         NOT NULL,
    n_cashflow_act   DECIMAL(22,2) COMMENT '经营活动现金流量净额(元)',
    net_profit       DECIMAL(22,2) COMMENT '净利润(元)',
    updated_at       DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='现金流量表';

-- 申万行业成分：行业中性化与金融股豁免用
CREATE TABLE IF NOT EXISTS trade_sw_member (
    ts_code     VARCHAR(16) NOT NULL,
    l1_code     VARCHAR(16) NOT NULL,
    in_date     DATE        NOT NULL COMMENT '进入日期',
    name        VARCHAR(64),
    l1_name     VARCHAR(64) COMMENT '一级行业',
    l2_code     VARCHAR(16),
    l2_name     VARCHAR(64),
    l3_code     VARCHAR(16),
    l3_name     VARCHAR(64),
    out_date    DATE        COMMENT '退出日期，NULL表示仍属于该行业',
    is_new      TINYINT     COMMENT '是否最新成分 1=在册 0=已退出（Tushare 侧为 Y/N）',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, l1_code, in_date),
    KEY idx_sw_l1 (l1_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='申万行业成分';

-- 指数日线：基准与择时用
CREATE TABLE IF NOT EXISTS trade_index_daily (
    ts_code     VARCHAR(16)   NOT NULL,
    trade_date  DATE          NOT NULL,
    `open`      DECIMAL(16,4),
    `high`      DECIMAL(16,4),
    `low`       DECIMAL(16,4),
    `close`     DECIMAL(16,4),
    pre_close   DECIMAL(16,4),
    `change`    DECIMAL(16,4) COMMENT '涨跌额',
    pct_chg     DECIMAL(10,4) COMMENT '涨跌幅(%)',
    `vol`       DECIMAL(24,4) COMMENT '成交量(手)',
    `amount`    DECIMAL(24,4) COMMENT '成交额(千元)',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='指数日线';

-- 场内基金名录：ETF 名称/类型/T+0 判定依据
CREATE TABLE IF NOT EXISTS trade_fund_basic (
    ts_code        VARCHAR(16) NOT NULL,
    name           VARCHAR(128) COMMENT '基金简称，QDII 标识用于 T+0 判定',
    management     VARCHAR(64)  COMMENT '管理公司',
    custodian      VARCHAR(64)  COMMENT '托管银行',
    fund_type      VARCHAR(32)  COMMENT '基金类型',
    found_date     DATE         COMMENT '成立日期',
    list_date      DATE         COMMENT '上市日期',
    delist_date    DATE,
    issue_amount   DECIMAL(20,4) COMMENT '初始规模(亿份)',
    m_fee          DECIMAL(10,4) COMMENT '管理费率',
    c_fee          DECIMAL(10,4) COMMENT '托管费率',
    duration_year  DECIMAL(10,4),
    p_value        DECIMAL(10,4) COMMENT '面值',
    min_amount     DECIMAL(20,4) COMMENT '起购金额',
    exp_return     DECIMAL(10,4) COMMENT '预期年化收益',
    benchmark      VARCHAR(255)  COMMENT '业绩比较基准',
    status         VARCHAR(8)    COMMENT '上市状态',
    invest_type    VARCHAR(128)  COMMENT '投资类型',
    type           VARCHAR(32)   COMMENT '概况',
    trustee        VARCHAR(64),
    purc_startdate DATE          COMMENT '申购起始日',
    redm_startdate DATE          COMMENT '赎回起始日',
    market         VARCHAR(8)    COMMENT '交易场所 E/hk',
    updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code),
    KEY idx_fund_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='场内基金名录';

-- 交易日历：DataHub.trading_days/open_days 用
CREATE TABLE IF NOT EXISTS trade_trading_calendar (
    exchange       VARCHAR(8)  NOT NULL COMMENT '交易所 SSE/SZSE',
    cal_date       DATE        NOT NULL COMMENT '日历日期',
    is_open        TINYINT     COMMENT '是否开市 1/0',
    pretrade_date  DATE        COMMENT '上一交易日',
    updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (exchange, cal_date),
    KEY idx_trade_cal_date (cal_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='交易日历';

-- 复权因子：DataHub 前复权 _build_bars 用
CREATE TABLE IF NOT EXISTS trade_stock_adj_factor (
    ts_code     VARCHAR(16)   NOT NULL,
    trade_date  DATE          NOT NULL,
    adj_factor  DECIMAL(20,6) COMMENT '复权因子',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date),
    KEY idx_adj_factor_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='复权因子';

-- 涨跌停价：回测 _can_buy/_can_sell 质抑用
CREATE TABLE IF NOT EXISTS trade_stock_stk_limit (
    ts_code      VARCHAR(16)  NOT NULL,
    trade_date   DATE         NOT NULL,
    up_limit     DECIMAL(12,4) COMMENT '涨停价',
    down_limit   DECIMAL(12,4) COMMENT '跌停价',
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date),
    KEY idx_stk_limit_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='涨跌停价';

-- 指数成分权重：DataHub.constituents 历史成分用
CREATE TABLE IF NOT EXISTS trade_index_weight (
    index_code  VARCHAR(16)   NOT NULL COMMENT '指数代码',
    con_code    VARCHAR(16)   NOT NULL COMMENT '成分股代码',
    trade_date  DATE          NOT NULL COMMENT '统计期末',
    weight      DECIMAL(12,4) COMMENT '权重(%)',
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (index_code, con_code, trade_date),
    KEY idx_index_weight_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='指数成分权重';

-- 利润表关键项：杜邦分解与收入结构分析的分子来源
CREATE TABLE IF NOT EXISTS trade_stock_income (
    ts_code         VARCHAR(16) NOT NULL,
    ann_date        DATE        NOT NULL COMMENT '公告日期',
    end_date        DATE        NOT NULL COMMENT '报告期',
    total_revenue   DOUBLE COMMENT '营业总收入(元)',
    revenue         DOUBLE COMMENT '营业收入(元)',
    operate_profit  DOUBLE COMMENT '营业利润(元)',
    total_profit    DOUBLE COMMENT '利润总额(元)',
    n_income        DOUBLE COMMENT '净利润(元)',
    n_income_attr_p DOUBLE COMMENT '归母净利润(元)',
    basic_eps       DOUBLE COMMENT '基本每股收益',
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, end_date),
    KEY idx_income_end (end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='利润表关键项';

-- 资产负债表关键项：杜邦分解的分母与偿债能力口径
CREATE TABLE IF NOT EXISTS trade_stock_balancesheet (
    ts_code                   VARCHAR(16) NOT NULL,
    ann_date                  DATE        NOT NULL COMMENT '公告日期',
    end_date                  DATE        NOT NULL COMMENT '报告期',
    total_assets              DOUBLE COMMENT '资产总计(元)',
    total_liab                DOUBLE COMMENT '负债合计(元)',
    total_hldr_eqy_exc_min_int DOUBLE COMMENT '股东权益合计(元)',
    total_cur_assets          DOUBLE COMMENT '流动资产合计(元)',
    total_cur_liab            DOUBLE COMMENT '流动负债合计(元)',
    money_cap                 DOUBLE COMMENT '货币资金(元)',
    accounts_receiv           DOUBLE COMMENT '应收账款(元)',
    inventories               DOUBLE COMMENT '存货(元)',
    goodwill                  DOUBLE COMMENT '商誉(元)',
    st_borr                   DOUBLE COMMENT '短期借款(元)',
    lt_borr                   DOUBLE COMMENT '长期借款(元)',
    updated_at                DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, end_date),
    KEY idx_balance_end (end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='资产负债表关键项';

-- 分红方案：股息率与分红连续性用
CREATE TABLE IF NOT EXISTS trade_stock_dividend (
    ts_code      VARCHAR(16) NOT NULL,
    ann_date     DATE        NOT NULL COMMENT '公告日期',
    end_date     DATE        NOT NULL COMMENT '分红年度/报告期',
    div_proc     VARCHAR(32) NOT NULL DEFAULT '' COMMENT '进度：预案/实施等',
    stk_div      DOUBLE COMMENT '每股送转(股)',
    cash_div     DOUBLE COMMENT '每股分红(税前,元)',
    cash_div_tax DOUBLE COMMENT '每股分红(税后,元)',
    record_date  DATE        COMMENT '股权登记日',
    ex_date      DATE        COMMENT '除权除息日',
    pay_date     DATE        COMMENT '派息日',
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, ann_date, end_date, div_proc),
    KEY idx_div_ex (ex_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='分红方案';
