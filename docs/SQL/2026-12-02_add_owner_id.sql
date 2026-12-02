-- 2026-12-02：新增 users 會員名冊；orders、cups 加上 owner_id（是誰開的單、誰點的杯）
-- 本機、Neon 都能直接執行；每一句都有 IF NOT EXISTS，重複執行也不會出錯

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    google_sub VARCHAR(255) NOT NULL UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE orders ADD COLUMN IF NOT EXISTS owner_id INTEGER REFERENCES users(id);
CREATE INDEX IF NOT EXISTS ix_orders_owner_id ON orders (owner_id);

ALTER TABLE cups ADD COLUMN IF NOT EXISTS owner_id INTEGER REFERENCES users(id);
CREATE INDEX IF NOT EXISTS ix_cups_owner_id ON cups (owner_id);