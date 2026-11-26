BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL,
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001

CREATE TABLE securities (
    symbol VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    isin VARCHAR NOT NULL,
    sector VARCHAR NOT NULL,
    industry VARCHAR NOT NULL,
    series VARCHAR NOT NULL,
    market VARCHAR NOT NULL,
    is_active BOOLEAN NOT NULL,
    PRIMARY KEY (symbol)
);

CREATE TABLE index_prices_daily (
    index_code VARCHAR NOT NULL,
    trade_date VARCHAR NOT NULL,
    close FLOAT NOT NULL,
    PRIMARY KEY (index_code, trade_date)
);

CREATE TABLE metrics_snapshot (
    symbol VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    sector VARCHAR NOT NULL,
    industry VARCHAR NOT NULL,
    market VARCHAR NOT NULL,
    index_codes VARCHAR[] NOT NULL,
    market_cap_bucket VARCHAR NOT NULL,
    price_as_of VARCHAR NOT NULL,
    fundamentals_as_of VARCHAR,
    ttm_as_of VARCHAR,
    fy_label VARCHAR,
    is_stale BOOLEAN NOT NULL,
    source VARCHAR NOT NULL,
    ttm_source VARCHAR NOT NULL,
    revenue_ttm FLOAT,
    revenue_fy FLOAT,
    revenue_growth_yoy FLOAT,
    revenue_cagr_3y FLOAT,
    revenue_growth_streak FLOAT,
    net_income_growth_yoy FLOAT,
    net_income_growth_streak FLOAT,
    eps_growth_yoy FLOAT,
    net_income_ttm FLOAT,
    net_income_positive_years FLOAT,
    eps_ttm FLOAT,
    operating_margin FLOAT,
    net_margin FLOAT,
    ebitda_margin FLOAT,
    roe FLOAT,
    roa FLOAT,
    roce FLOAT,
    debt_to_equity FLOAT,
    net_debt_to_ebitda FLOAT,
    interest_coverage FLOAT,
    current_ratio FLOAT,
    net_cash FLOAT,
    fcf_fy FLOAT,
    fcf_margin FLOAT,
    cfo_to_net_income FLOAT,
    dividend_yield FLOAT,
    payout_ratio FLOAT,
    market_cap FLOAT,
    pe_ttm FLOAT,
    pb FLOAT,
    ps_ttm FLOAT,
    ev_ebitda FLOAT,
    earnings_yield FLOAT,
    pe_rel_sector FLOAT,
    close FLOAT,
    return_1m FLOAT,
    return_3m FLOAT,
    return_6m FLOAT,
    return_1y FLOAT,
    sma_50 FLOAT,
    sma_200 FLOAT,
    price_vs_sma200 FLOAT,
    rsi_14 FLOAT,
    macd_hist FLOAT,
    atr_14_pct FLOAT,
    volatility_1y FLOAT,
    beta_1y FLOAT,
    pct_below_52w_high FLOAT,
    pct_above_52w_low FLOAT,
    days_since_52w_high FLOAT,
    days_since_golden_cross FLOAT,
    volume_ratio_20d FLOAT,
    avg_traded_value_20d FLOAT,
    PRIMARY KEY (symbol)
);

CREATE TABLE etl_runs (
    id VARCHAR NOT NULL,
    job VARCHAR NOT NULL,
    started_at VARCHAR NOT NULL,
    finished_at VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    rows_written INTEGER NOT NULL,
    data_as_of VARCHAR,
    coverage JSON NOT NULL,
    errors JSON NOT NULL,
    source VARCHAR NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE users (
    id VARCHAR NOT NULL,
    email VARCHAR NOT NULL,
    password_hash VARCHAR NOT NULL,
    is_admin BOOLEAN NOT NULL,
    is_demo BOOLEAN NOT NULL,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (email)
);

CREATE TABLE llm_calls (
    id VARCHAR NOT NULL,
    message_hash VARCHAR NOT NULL,
    model VARCHAR NOT NULL,
    prompt_version VARCHAR NOT NULL,
    input_tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL,
    outcome VARCHAR NOT NULL,
    errors JSON NOT NULL,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE index_membership (
    symbol VARCHAR NOT NULL,
    index_code VARCHAR NOT NULL,
    as_of VARCHAR NOT NULL,
    PRIMARY KEY (symbol, index_code),
    FOREIGN KEY(symbol) REFERENCES securities (symbol) ON DELETE CASCADE
);

CREATE TABLE prices_daily (
    symbol VARCHAR NOT NULL,
    trade_date VARCHAR NOT NULL,
    open FLOAT NOT NULL,
    high FLOAT NOT NULL,
    low FLOAT NOT NULL,
    close FLOAT NOT NULL,
    volume FLOAT NOT NULL,
    source VARCHAR NOT NULL,
    PRIMARY KEY (symbol, trade_date),
    FOREIGN KEY(symbol) REFERENCES securities (symbol) ON DELETE CASCADE
);

CREATE TABLE financials_annual (
    symbol VARCHAR NOT NULL,
    period_end VARCHAR NOT NULL,
    fiscal_year INTEGER NOT NULL,
    revenue FLOAT,
    operating_income FLOAT,
    ebit FLOAT,
    ebitda FLOAT,
    interest_expense FLOAT,
    net_income FLOAT,
    eps_diluted FLOAT,
    total_assets FLOAT,
    current_assets FLOAT,
    current_liabilities FLOAT,
    total_debt FLOAT,
    cash FLOAT,
    total_equity FLOAT,
    cfo FLOAT,
    capex FLOAT,
    shares_out FLOAT,
    source VARCHAR NOT NULL,
    PRIMARY KEY (symbol, period_end),
    FOREIGN KEY(symbol) REFERENCES securities (symbol) ON DELETE CASCADE
);

CREATE TABLE financials_quarterly (
    symbol VARCHAR NOT NULL,
    period_end VARCHAR NOT NULL,
    fiscal_year INTEGER NOT NULL,
    revenue FLOAT,
    operating_income FLOAT,
    ebit FLOAT,
    ebitda FLOAT,
    interest_expense FLOAT,
    net_income FLOAT,
    eps_diluted FLOAT,
    total_assets FLOAT,
    current_assets FLOAT,
    current_liabilities FLOAT,
    total_debt FLOAT,
    cash FLOAT,
    total_equity FLOAT,
    cfo FLOAT,
    capex FLOAT,
    shares_out FLOAT,
    source VARCHAR NOT NULL,
    PRIMARY KEY (symbol, period_end),
    FOREIGN KEY(symbol) REFERENCES securities (symbol) ON DELETE CASCADE
);

CREATE TABLE dividends (
    symbol VARCHAR NOT NULL,
    ex_date VARCHAR NOT NULL,
    amount FLOAT NOT NULL,
    PRIMARY KEY (symbol, ex_date),
    FOREIGN KEY(symbol) REFERENCES securities (symbol) ON DELETE CASCADE
);

CREATE TABLE dq_issues (
    id VARCHAR NOT NULL,
    run_id VARCHAR NOT NULL,
    symbol VARCHAR NOT NULL,
    metric_id VARCHAR NOT NULL,
    issue_code VARCHAR NOT NULL,
    value FLOAT,
    PRIMARY KEY (id),
    FOREIGN KEY(run_id) REFERENCES etl_runs (id) ON DELETE CASCADE
);

CREATE TABLE sessions (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    csrf VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL,
    last_seen VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE personal_tokens (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    scope VARCHAR NOT NULL,
    digest VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
    UNIQUE (digest)
);

CREATE TABLE conversations (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    screen JSON NOT NULL,
    history JSON NOT NULL,
    messages JSON NOT NULL,
    revision INTEGER NOT NULL,
    created_at VARCHAR NOT NULL,
    updated_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE saved_screens (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    description VARCHAR NOT NULL,
    screen JSON NOT NULL,
    dsl_version VARCHAR NOT NULL,
    catalog_version VARCHAR NOT NULL,
    source_text TEXT NOT NULL,
    created_at VARCHAR NOT NULL,
    updated_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (user_id, name),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE idempotency_keys (
    user_id VARCHAR NOT NULL,
    operation VARCHAR NOT NULL,
    key VARCHAR NOT NULL,
    digest VARCHAR NOT NULL,
    response JSON NOT NULL,
    PRIMARY KEY (user_id, operation, key),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE audit_log (
    id VARCHAR NOT NULL,
    user_id VARCHAR,
    action VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE screen_runs (
    id VARCHAR NOT NULL,
    saved_screen_id VARCHAR NOT NULL,
    data_as_of VARCHAR NOT NULL,
    symbols JSON NOT NULL,
    result_hash VARCHAR NOT NULL,
    total INTEGER NOT NULL,
    ran_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (saved_screen_id, data_as_of),
    FOREIGN KEY(saved_screen_id) REFERENCES saved_screens (id) ON DELETE CASCADE
);

CREATE TABLE alerts (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    saved_screen_id VARCHAR,
    symbol VARCHAR,
    condition JSON,
    channels JSON NOT NULL,
    cooldown_days INTEGER NOT NULL,
    is_active BOOLEAN NOT NULL,
    last_state BOOLEAN,
    last_fired_at VARCHAR,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY(saved_screen_id) REFERENCES saved_screens (id) ON DELETE CASCADE
);

CREATE TABLE alert_events (
    id VARCHAR NOT NULL,
    alert_id VARCHAR NOT NULL,
    data_as_of VARCHAR NOT NULL,
    payload JSON NOT NULL,
    status VARCHAR NOT NULL,
    delivered_at VARCHAR,
    PRIMARY KEY (id),
    UNIQUE (alert_id, data_as_of),
    FOREIGN KEY(alert_id) REFERENCES alerts (id) ON DELETE CASCADE
);

CREATE TABLE alert_delivery_leases (
    event_id VARCHAR NOT NULL,
    token VARCHAR NOT NULL,
    expires_at VARCHAR NOT NULL,
    PRIMARY KEY (event_id),
    FOREIGN KEY(event_id) REFERENCES alert_events (id) ON DELETE CASCADE
);

CREATE TABLE notifications (
    id VARCHAR NOT NULL,
    user_id VARCHAR NOT NULL,
    alert_event_id VARCHAR,
    title VARCHAR NOT NULL,
    body TEXT NOT NULL,
    read_at VARCHAR,
    created_at VARCHAR NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (alert_event_id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY(alert_event_id) REFERENCES alert_events (id) ON DELETE CASCADE
);

REVOKE ALL ON SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO screener_app, screener_ro, screener_etl;

GRANT SELECT ON metrics_snapshot,financials_annual TO screener_ro;

GRANT SELECT ON securities,index_membership,prices_daily,index_prices_daily,financials_annual,financials_quarterly,dividends,metrics_snapshot,etl_runs,dq_issues TO screener_app;

GRANT SELECT,INSERT,UPDATE,DELETE ON users,sessions,personal_tokens,conversations,saved_screens,screen_runs,alerts,alert_events,alert_delivery_leases,notifications,idempotency_keys,llm_calls,audit_log TO screener_app;

GRANT SELECT,INSERT,UPDATE,DELETE ON securities,index_membership,prices_daily,index_prices_daily,financials_annual,financials_quarterly,dividends,metrics_snapshot,etl_runs,dq_issues TO screener_etl;

INSERT INTO alembic_version (version_num) VALUES ('0001') RETURNING alembic_version.version_num;

COMMIT;
