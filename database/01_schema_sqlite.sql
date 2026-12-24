-- ==========================================================================
-- DATA INSIGHT AI — SQLite schema (identical logical model to the PostgreSQL
-- schema; used for offline demos, automated tests and GitHub-style previews)
-- Run:  python3 scripts/init_db.py --sqlite
-- ==========================================================================

DROP VIEW  IF EXISTS v_region_sales;
DROP VIEW  IF EXISTS v_product_sales;
DROP VIEW  IF EXISTS v_monthly_sales;
DROP TABLE IF EXISTS query_logs;
DROP TABLE IF EXISTS reports;
DROP TABLE IF EXISTS sales;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS products;
DROP TABLE IF EXISTS regions;

CREATE TABLE regions (
    id       INTEGER PRIMARY KEY,
    name_en  TEXT NOT NULL,
    name_ar  TEXT NOT NULL,
    code     TEXT NOT NULL
);

CREATE TABLE products (
    id         INTEGER PRIMARY KEY,
    name_en    TEXT NOT NULL,
    name_ar    TEXT NOT NULL,
    category   TEXT NOT NULL,
    unit_price NUMERIC NOT NULL
);

CREATE TABLE customers (
    id        INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email     TEXT,
    city      TEXT,
    segment   TEXT
);

CREATE TABLE sales (
    id           INTEGER PRIMARY KEY,
    product_id   INTEGER NOT NULL REFERENCES products (id),
    customer_id  INTEGER NOT NULL REFERENCES customers (id),
    region_id    INTEGER NOT NULL REFERENCES regions (id),
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    unit_price   NUMERIC NOT NULL,
    total_amount NUMERIC NOT NULL,
    sale_date    TEXT NOT NULL,
    order_status TEXT NOT NULL DEFAULT 'completed'
        CHECK (order_status IN ('completed', 'pending', 'cancelled'))
);

CREATE INDEX idx_sales_date    ON sales (sale_date);
CREATE INDEX idx_sales_product ON sales (product_id);
CREATE INDEX idx_sales_region  ON sales (region_id);
CREATE INDEX idx_sales_status  ON sales (order_status);

CREATE TABLE reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    question   TEXT NOT NULL,
    language   TEXT NOT NULL DEFAULT 'ar',
    intent     TEXT,
    status     TEXT NOT NULL DEFAULT 'completed',
    payload    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE query_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    question      TEXT,
    generated_sql TEXT,
    row_count     INTEGER,
    duration_ms   INTEGER,
    status        TEXT NOT NULL,
    error_message TEXT,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE VIEW v_monthly_sales AS
SELECT strftime('%Y-%m-01', sale_date)        AS month_start,
       SUM(total_amount)                      AS revenue,
       COUNT(*)                               AS orders,
       ROUND(AVG(total_amount), 2)            AS avg_order_value
FROM sales
WHERE order_status = 'completed'
GROUP BY 1
ORDER BY 1;

CREATE VIEW v_product_sales AS
SELECT p.id, p.name_en, p.name_ar, p.category,
       SUM(s.total_amount) AS revenue,
       SUM(s.quantity)     AS units,
       COUNT(*)            AS orders
FROM sales s
JOIN products p ON p.id = s.product_id
WHERE s.order_status = 'completed'
GROUP BY p.id, p.name_en, p.name_ar, p.category;

CREATE VIEW v_region_sales AS
SELECT r.id, r.name_en, r.name_ar,
       SUM(s.total_amount) AS revenue,
       COUNT(*)            AS orders
FROM sales s
JOIN regions r ON r.id = s.region_id
WHERE s.order_status = 'completed'
GROUP BY r.id, r.name_en, r.name_ar;
