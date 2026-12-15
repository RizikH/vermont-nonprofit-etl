USE BastionAnalytics;
GO

DROP TABLE IF EXISTS fact_filing;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_organization;
GO

CREATE TABLE dim_organization (
    org_key INT NOT NULL PRIMARY KEY,
    ein CHAR(9) NOT NULL UNIQUE,
    name NVARCHAR(255) NOT NULL,
    city NVARCHAR(100) NULL,
    ntee_category VARCHAR(7) NULL,
    ntee_category_name NVARCHAR(100) NULL
);
GO

CREATE TABLE dim_date (
    date_key INT NOT NULL PRIMARY KEY,
    calendar_date DATE NOT NULL UNIQUE,
    calendar_year INT NOT NULL,
    calendar_month INT NOT NULL,
    fiscal_year INT NOT NULL,
    fiscal_quarter INT NOT NULL,
    fiscal_period INT NOT NULL,
    fiscal_period_name VARCHAR(10) NOT NULL
);
GO

CREATE TABLE fact_filing (
    filing_key INT NOT NULL PRIMARY KEY NONCLUSTERED,
    org_key INT NOT NULL,
    date_key INT NOT NULL,
    form_name VARCHAR(20) NOT NULL,
    tax_prd CHAR(6) NOT NULL,
    revenue BIGINT NOT NULL,
    expenses BIGINT NOT NULL,
    surplus BIGINT NOT NULL,
    assets BIGINT NOT NULL,
    liabilities BIGINT NOT NULL,
    net_assets BIGINT NOT NULL,
    CONSTRAINT fk_fact_org FOREIGN KEY (org_key) REFERENCES dim_organization (org_key),
    CONSTRAINT fk_fact_date FOREIGN KEY (date_key) REFERENCES dim_date (date_key),
    CONSTRAINT uq_fact_filing UNIQUE (org_key, tax_prd, form_name)
);
GO

CREATE CLUSTERED COLUMNSTORE INDEX cci_fact_filing ON fact_filing;
GO

CREATE OR ALTER VIEW vw_largest_by_latest_year AS
WITH latest AS (
    SELECT org_key, MAX(date_key) AS date_key
    FROM fact_filing
    GROUP BY org_key
)
SELECT
    o.name,
    o.city,
    o.ntee_category_name,
    d.fiscal_year,
    f.revenue,
    f.assets
FROM fact_filing AS f
JOIN latest ON latest.org_key = f.org_key AND latest.date_key = f.date_key
JOIN dim_organization AS o ON o.org_key = f.org_key
JOIN dim_date AS d ON d.date_key = f.date_key;
GO

CREATE OR ALTER VIEW vw_consecutive_deficit_years AS
SELECT
    o.name,
    o.city,
    o.ntee_category_name,
    d_prev.fiscal_year AS first_year,
    d_this.fiscal_year AS second_year,
    f_prev.surplus AS first_surplus,
    f_this.surplus AS second_surplus
FROM fact_filing AS f_this
JOIN dim_date AS d_this ON d_this.date_key = f_this.date_key
JOIN fact_filing AS f_prev ON f_prev.org_key = f_this.org_key
JOIN dim_date AS d_prev ON d_prev.date_key = f_prev.date_key
    AND d_prev.fiscal_year = d_this.fiscal_year - 1
JOIN dim_organization AS o ON o.org_key = f_this.org_key
WHERE f_this.surplus < 0
  AND f_prev.surplus < 0;
GO

CREATE OR ALTER VIEW vw_months_of_reserves AS
WITH latest AS (
    SELECT org_key, MAX(date_key) AS date_key
    FROM fact_filing
    GROUP BY org_key
)
SELECT
    o.name,
    o.city,
    o.ntee_category_name,
    d.fiscal_year,
    f.net_assets,
    f.expenses,
    ROUND(f.net_assets * 12.0 / f.expenses, 1) AS months_of_reserves
FROM fact_filing AS f
JOIN latest ON latest.org_key = f.org_key AND latest.date_key = f.date_key
JOIN dim_organization AS o ON o.org_key = f.org_key
JOIN dim_date AS d ON d.date_key = f.date_key
WHERE f.expenses > 0;
GO

CREATE OR ALTER VIEW vw_filing_fiscal_year AS
SELECT
    o.ein,
    o.name,
    f.tax_prd,
    f.form_name,
    d.calendar_date,
    d.calendar_month,
    d.fiscal_year,
    d.fiscal_period_name
FROM fact_filing AS f
JOIN dim_organization AS o ON o.org_key = f.org_key
JOIN dim_date AS d ON d.date_key = f.date_key;
GO
