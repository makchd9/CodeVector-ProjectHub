-- Schema for the products browse / paginate backend.
--
-- Ordering contract: "newest first" == ORDER BY created_at DESC, id DESC.
-- id is always included as a tie-breaker so the sort is a *total* order even
-- when many rows share the same created_at (the task says shared values are
-- common). Without the tie-breaker, keyset pagination could skip or repeat
-- rows that share a timestamp.

CREATE TABLE IF NOT EXISTS products (
    id          BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT          NOT NULL,
    category    TEXT          NOT NULL,
    price       NUMERIC(10,2) NOT NULL,
    created_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- Index for the unfiltered feed: lets Postgres jump straight to a cursor
-- position and walk rows already in sort order. Matches the ORDER BY exactly.
CREATE INDEX IF NOT EXISTS idx_products_feed
    ON products (created_at DESC, id DESC);

-- Index for the category-filtered feed. category first (equality match), then
-- the sort columns, so a filtered page is also a single index range scan.
CREATE INDEX IF NOT EXISTS idx_products_category_feed
    ON products (category, created_at DESC, id DESC);
