-- ==========================================================================
-- DATA INSIGHT AI — PostgreSQL schema
-- Run:  psql "$DATABASE_URL" -f database/01_schema_postgres.sql
-- ==========================================================================

DROP TABLE IF EXISTS query_logs CASCADE;
DROP TABLE IF EXISTS reports CASCADE;
DROP TABLE IF EXISTS sales CASCADE;
DROP TABLE IF EXISTS customers CASCADE;
DROP TABLE IF EXISTS products CASCADE;
DROP TABLE IF EXISTS regions CASCADE;

-- ---------------------------------------------------------------- regions
CREATE TABLE regions (
    id       INTEGER PRIMARY KEY,
    name_en  VARCHAR(80) NOT NULL,
    name_ar  VARCHAR(80) NOT NULL,
    code     VARCHAR(8)  NOT NULL
);

-- --------------------------------------------------------------- products
CREATE TABLE products (
    id         INTEGER PRIMARY KEY,
    name_en    VARCHAR(120) NOT NULL,
    name_ar    VARCHAR(120) NOT NULL,
    category   VARCHAR(40)  NOT NULL,
    unit_price NUMERIC(12, 2) NOT NULL
);

-- -------------------------------------------------------------- customers
CREATE TABLE customers (
    id        INTEGER PRIMARY KEY,
    full_name VARCHAR(160) NOT NULL,
    email     VARCHAR(160),
    city      VARCHAR(80),
    segment   VARCHAR(40)
);

-- ------------------------------------------------------------------- sales
CREATE TABLE sales (
    id           INTEGER PRIMARY KEY,
    product_id   INTEGER NOT NULL REFERENCES products (id),
    customer_id  INTEGER NOT NULL REFERENCES customers (id),
    region_id    INTEGER NOT NULL REFERENCES regions (id),
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    unit_price   NUMERIC(12, 2) NOT NULL,
    total_amount NUMERIC(12, 2) NOT NULL,
    sale_date    DATE NOT NULL,
    order_status VARCHAR(20) NOT NULL DEFAULT 'completed'
        CHECK (order_status IN ('completed', 'pending', 'cancelled'))
);

CREATE INDEX idx_sales_date     ON sales (sale_date);
CREATE INDEX idx_sales_product  ON sales (product_id);
CREATE INDEX idx_sales_region   ON sales (region_id);
CREATE INDEX idx_sales_status   ON sales (order_status);

-- ----------------------------------------------------------------- reports
CREATE TABLE reports (
    id          SERIAL PRIMARY KEY,
    question    TEXT NOT NULL,
    language    VARCHAR(5) NOT NULL DEFAULT 'ar',
    intent      VARCHAR(60),
    status      VARCHAR(20) NOT NULL DEFAULT 'completed',
    payload     TEXT NOT NULL,            -- full structured JSON answer
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- -------------------------------------------------------------- query_logs
CREATE TABLE query_logs (
    id             SERIAL PRIMARY KEY,
    question       TEXT,
    generated_sql  TEXT,
    row_count      INTEGER,
    duration_ms    INTEGER,
    status         VARCHAR(20) NOT NULL,
    error_message  TEXT,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ------------------------------------------------------------------- views
CREATE VIEW v_monthly_sales AS
SELECT DATE_TRUNC('month', sale_date)::date AS month_start,
       SUM(total_amount)                    AS revenue,
       COUNT(*)                             AS orders,
       ROUND(AVG(total_amount), 2)          AS avg_order_value
FROM sales
WHERE order_status = 'completed'
GROUP BY 1
ORDER BY 1;

CREATE VIEW v_product_sales AS
SELECT p.id,
       p.name_en,
       p.name_ar,
       p.category,
       SUM(s.total_amount) AS revenue,
       SUM(s.quantity)     AS units,
       COUNT(*)            AS orders
FROM sales s
JOIN products p ON p.id = s.product_id
WHERE s.order_status = 'completed'
GROUP BY p.id, p.name_en, p.name_ar, p.category;

CREATE VIEW v_region_sales AS
SELECT r.id,
       r.name_en,
       r.name_ar,
       SUM(s.total_amount) AS revenue,
       COUNT(*)            AS orders
FROM sales s
JOIN regions r ON r.id = s.region_id
WHERE s.order_status = 'completed'
GROUP BY r.id, r.name_en, r.name_ar;

-- ------------------------------------------------- read-only analyst user
-- The n8n / backend credentials MUST use a read-only role.
-- (Uncomment and run once with a superuser, then put the password in .env)
--
-- CREATE ROLE analyst_ro LOGIN PASSWORD 'CHANGE_ME_READ_ONLY';
-- GRANT CONNECT ON DATABASE data_insight TO analyst_ro;
-- GRANT USAGE ON SCHEMA public TO analyst_ro;
-- GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst_ro;
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst_ro;
-- -- the only write the analyst needs: persist reports + logs through the app role
-- REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM analyst_ro;
