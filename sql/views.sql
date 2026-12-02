-- Analytical views. Recreated on every run.

DROP VIEW IF EXISTS v_flags;
DROP VIEW IF EXISTS v_valuation;
DROP VIEW IF EXISTS v_ratios;
DROP VIEW IF EXISTS v_wide;

-- 1. Pivot the long table into one row per company-year.
CREATE VIEW v_wide AS
SELECT
    f.ticker,
    f.fiscal_year,
    MAX(CASE WHEN item = 'revenue'             THEN value END) AS revenue,
    MAX(CASE WHEN item = 'ebitda'              THEN value END) AS ebitda,
    MAX(CASE WHEN item = 'ebit'                THEN value END) AS ebit,
    MAX(CASE WHEN item = 'interest_expense'    THEN value END) AS interest_expense,
    MAX(CASE WHEN item = 'interest_income'     THEN value END) AS interest_income,
    MAX(CASE WHEN item = 'pbt'                 THEN value END) AS pbt,
    MAX(CASE WHEN item = 'tax'                 THEN value END) AS tax,
    MAX(CASE WHEN item = 'pat'                 THEN value END) AS pat,
    MAX(CASE WHEN item = 'equity'              THEN value END) AS equity,
    MAX(CASE WHEN item = 'total_debt'          THEN value END) AS total_debt,
    MAX(CASE WHEN item = 'cash_and_st_inv'     THEN value END) AS cash_and_st_inv,
    MAX(CASE WHEN item = 'receivables'         THEN value END) AS receivables,
    MAX(CASE WHEN item = 'total_assets'        THEN value END) AS total_assets,
    MAX(CASE WHEN item = 'shares'              THEN value END) AS shares,
    MAX(CASE WHEN item = 'cfo'                 THEN value END) AS cfo,
    MAX(CASE WHEN item = 'capex'               THEN value END) AS capex
FROM financials f
GROUP BY f.ticker, f.fiscal_year;

-- 2. Ratios. Return ratios use the average of opening and closing capital
--    when the prior year is available, otherwise closing capital.
CREATE VIEW v_ratios AS
WITH w AS (
    SELECT *,
        LAG(revenue)     OVER p AS prev_revenue,
        LAG(pat)         OVER p AS prev_pat,
        LAG(equity)      OVER p AS prev_equity,
        LAG(total_debt)  OVER p AS prev_debt,
        LAG(receivables, 2) OVER p AS receivables_2y_ago,
        LAG(revenue, 2)     OVER p AS revenue_2y_ago,
        LAG(receivables) OVER p AS prev_receivables,
        SUM(cfo)  OVER (p ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS cfo_3y,
        SUM(pat)  OVER (p ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS pat_3y,
        SUM(cfo - ABS(capex)) OVER (p ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS fcf_3y,
        COUNT(*)  OVER (p ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS years_in_window
    FROM v_wide
    WINDOW p AS (PARTITION BY ticker ORDER BY fiscal_year)
)
SELECT
    ticker,
    fiscal_year,
    revenue,
    pat,
    revenue / prev_revenue - 1                                     AS revenue_growth,
    CASE WHEN prev_pat > 0 AND pat > 0 THEN pat / prev_pat - 1 END AS pat_growth,
    ebitda / revenue                                               AS ebitda_margin,
    pat / revenue                                                  AS pat_margin,
    pat / ((equity + COALESCE(prev_equity, equity)) / 2.0)         AS roe,
    ebit / ((equity + total_debt
             + COALESCE(prev_equity, equity) + COALESCE(prev_debt, total_debt)) / 2.0) AS roce,
    total_debt / equity                                            AS debt_to_equity,
    total_debt - cash_and_st_inv                                   AS net_debt,
    CASE WHEN interest_expense > 0 THEN ebit / interest_expense END AS interest_coverage,
    ebit,
    CASE WHEN pat > 0 THEN cfo / pat END                           AS cfo_to_pat,
    cfo - ABS(capex)                                               AS fcf,
    ABS(capex) / revenue                                           AS capex_to_revenue,
    receivables / revenue * 365                                    AS receivable_days,
    receivables_2y_ago / revenue_2y_ago * 365                      AS receivable_days_2y_ago,
    receivables / prev_receivables - 1                             AS receivables_growth,
    CASE WHEN pbt > 0 THEN interest_income / pbt END               AS interest_income_share_of_pbt,
    CASE WHEN pbt > 0 THEN tax / pbt END                           AS effective_tax_rate,
    CASE WHEN years_in_window = 3 AND pat_3y > 0 THEN cfo_3y / pat_3y END AS cfo_to_pat_3y,
    CASE WHEN years_in_window = 3 THEN fcf_3y END                  AS fcf_3y,
    CASE WHEN years_in_window = 3 THEN pat_3y END                  AS pat_3y
FROM w;

-- 3. Valuation on the latest fiscal year and the stored price.
CREATE VIEW v_valuation AS
WITH latest AS (
    SELECT ticker, MAX(fiscal_year) AS fiscal_year FROM v_wide GROUP BY ticker
)
SELECT
    w.ticker,
    w.fiscal_year,
    p.price_date,
    p.close                                                   AS price,
    p.close * w.shares                                        AS market_cap,
    CASE WHEN w.pat > 0 THEN p.close * w.shares / w.pat END   AS pe,
    p.close * w.shares / w.equity                             AS pb,
    CASE WHEN w.ebitda > 0 THEN
        (p.close * w.shares + w.total_debt - w.cash_and_st_inv) / w.ebitda END AS ev_ebitda,
    (w.cfo - ABS(w.capex)) / (p.close * w.shares)             AS fcf_yield
FROM v_wide w
JOIN latest l USING (ticker, fiscal_year)
JOIN prices p USING (ticker);

-- 4. Forensic red flags on the latest fiscal year. Each row is one test;
--    flagged = 1 when the threshold is breached, NULL when data is missing.
CREATE VIEW v_flags AS
WITH r AS (
    SELECT * FROM v_ratios
    WHERE (ticker, fiscal_year) IN (SELECT ticker, MAX(fiscal_year) FROM v_ratios GROUP BY ticker)
)
SELECT ticker, fiscal_year, 'Cash conversion: 3-yr CFO / PAT below 0.8' AS test,
       cfo_to_pat_3y AS value, 0.8 AS threshold,
       CASE WHEN cfo_to_pat_3y IS NULL THEN NULL ELSE cfo_to_pat_3y < 0.8 END AS flagged FROM r
UNION ALL
SELECT ticker, fiscal_year, '3-yr free cash flow negative while 3-yr PAT positive',
       fcf_3y, 0,
       CASE WHEN fcf_3y IS NULL THEN NULL ELSE fcf_3y < 0 AND pat_3y > 0 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Receivables grew 10+ pts faster than revenue (YoY)',
       receivables_growth - revenue_growth, 0.10,
       CASE WHEN receivables_growth IS NULL THEN NULL
            ELSE receivables_growth - revenue_growth > 0.10 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Receivable days up 15+ days vs two years earlier',
       receivable_days - receivable_days_2y_ago, 15,
       CASE WHEN receivable_days_2y_ago IS NULL THEN NULL
            ELSE receivable_days - receivable_days_2y_ago > 15 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Treasury income above 20% of PBT',
       interest_income_share_of_pbt, 0.20,
       CASE WHEN interest_income_share_of_pbt IS NULL THEN NULL
            ELSE interest_income_share_of_pbt > 0.20 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Debt-to-equity above 1.0',
       debt_to_equity, 1.0,
       CASE WHEN debt_to_equity IS NULL THEN NULL ELSE debt_to_equity > 1.0 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Operating loss or interest coverage below 3x',
       interest_coverage, 3.0,
       CASE WHEN ebit < 0 THEN 1
            WHEN interest_coverage IS NULL THEN 0 ELSE interest_coverage < 3.0 END FROM r
UNION ALL
SELECT ticker, fiscal_year, 'Effective tax rate below 15%',
       effective_tax_rate, 0.15,
       CASE WHEN effective_tax_rate IS NULL THEN NULL ELSE effective_tax_rate < 0.15 END FROM r;
