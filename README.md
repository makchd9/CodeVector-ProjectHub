# Products API — browse, filter, paginate (200k rows)

A small backend that browses ~200,000 products **newest first**, filters by
category, and paginates **fast and consistently** — pages stay correct even
when products are being added or updated mid-browse.

- **Stack:** Python · FastAPI · Postgres (`asyncpg`)
- **Live URL:** https://products-api-4bh9.onrender.com
- **API:** `GET /products?category=&limit=&cursor=` · `GET /categories` · `GET /health`

---

## Quick start (local)

```bash
pip install -r requirements.txt
export DATABASE_URL="postgresql://user:pass@host:5432/dbname"

psql "$DATABASE_URL" -f schema.sql      # create table + indexes
python -m scripts.seed 200000 --truncate # bulk-load 200k rows (~1s via COPY)

uvicorn app.main:app --reload            # open http://localhost:8000
```

`GET /` serves the bonus browse UI; the API endpoints live alongside it.

---

## The short note

### What I chose and why

**Keyset (cursor) pagination, not `OFFSET`.** This is the core decision and it
solves both requirements at once:

- **Fast at any depth.** `OFFSET 100000 LIMIT 20` makes Postgres read and
  discard 100,000 rows before returning 20 — cost grows the deeper you page.
  Keyset instead seeks straight to the cursor position via an index, so
  **every page costs the same**. Measured deep-page latency on 200k rows was
  **~0.3 ms** (see `scripts/verify.py`).

- **Correct while data changes.** `OFFSET` counts rows from the top, so if 50
  products are inserted while someone browses, every later row shifts down and
  page 2 repeats rows from page 1 (and skips others). Keyset anchors to a
  *value* — "rows older than `(created_at, id)`" — which doesn't move when newer
  rows are inserted above it. **No duplicates, no misses.**

**Sort key is `(created_at DESC, id DESC)`.** The task notes many rows share
column values, so `created_at` alone isn't a unique order. Adding `id` as a
tie-breaker makes the ordering *total*, which keyset pagination requires — without
it, rows sharing a timestamp could be skipped or repeated at page boundaries.

**Cursor = the encoded sort key**, base64url'd so it's opaque to clients. The
keyset predicate uses Postgres row-value comparison `(created_at, id) < ($1, $2)`,
which reads exactly like "sorts after the cursor".

**Indexes matched to the queries:** `(created_at DESC, id DESC)` for the feed and
`(category, created_at DESC, id DESC)` for the filtered feed. `EXPLAIN` confirms
both run as **Index Only Scans** with no sort step and no sequential scan.

**Postgres** because the ordered-range access this design needs is exactly what a
B-tree index gives, and Neon/Supabase offer it free. **COPY for seeding** (not
row-by-row `INSERT`) loads 200k rows in ~1 second instead of minutes.

### What I'd improve with more time

- **Keyset only pages forward.** I'd add a `prev` cursor (reverse the comparison
  and the `ORDER BY`) for bidirectional paging, and optionally a cached
  approximate total for a page count.
- **Ordering choice for "updated".** I order by `created_at` so updates don't
  move a row's position — which keeps pagination stable. If the product needs an
  "recently updated first" feed, I'd order by `updated_at` and accept that an
  update *re-sorts* a row; I'd document that a row updated mid-browse can then
  legitimately appear again, and discuss snapshot/`updated_at`-watermark options.
- **Validation & limits:** stricter category validation, request rate limiting,
  and `ETag`/`Cache-Control` on pages.
- **Tests in CI:** wire `scripts/verify.py` into a GitHub Action against a
  throwaway Postgres service.

### How I used AI

I used AI to scaffold the FastAPI app, the COPY-based seed script, and the UI,
and to sanity-check the keyset predicate. Two things it got wrong that I caught:

1. **Seed timeline bug.** The first seed version computed the per-row time step
   from the *batch* size instead of the *total* count, so timestamps overran into
   the future (rows dated 2027) and batches overlapped. I found it by printing
   `min/max(created_at)` after seeding and fixed it to use a single global step.
2. **Pagination on a non-unique key.** An early sketch ordered by `created_at`
   alone; I added the `id` tie-breaker after reasoning that shared timestamps
   (which the task explicitly allows) would otherwise cause skipped/repeated rows.

I verified the result rather than trusting it — `scripts/verify.py` walks the
whole feed and asserts every id appears exactly once, then repeats the walk while
inserting 50 rows mid-browse and asserts **zero duplicates and zero missed
pre-existing rows**.

---

## Project layout

```
app/
  main.py      FastAPI app: /products, /categories, /health, serves UI
  db.py        asyncpg connection pool
  cursor.py    opaque cursor encode/decode (the sort key)
  config.py    env-driven settings
scripts/
  seed.py      bulk-generate 200k products via COPY
  verify.py    correctness + speed checks (run against a seeded DB)
static/
  index.html   bonus browse UI (category filter + infinite scroll)
schema.sql     table + indexes
render.yaml    Render deploy blueprint
```

## Deploy (Render + Neon/Supabase, free)

1. Create a free Postgres on **Neon** or **Supabase**, copy its connection string.
2. Push this repo to GitHub. On **Render** → *New + → Blueprint* → select the repo
   (uses `render.yaml`). Set `DATABASE_URL` to your connection string.
3. One-time: run `psql "$DATABASE_URL" -f schema.sql` then
   `python -m scripts.seed 200000` (locally pointed at the remote DB, or via a
   Render shell).
4. Visit the service URL — `/` is the UI, `/health` is the check.

## Verifying correctness yourself

```bash
# against a seeded DATABASE_URL
python scripts/verify.py
```

Expected output ends with `ALL CHECKS PASSED` and reports duplicates=0 / missed=0
for both the stable walk and the concurrent-insert walk.
