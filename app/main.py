"""FastAPI backend: browse ~200k products, newest first, filter by category,
paginate fast and consistently.

Why keyset (cursor) pagination instead of OFFSET/LIMIT?
-------------------------------------------------------
OFFSET has two problems on this task:

  1. Speed. `OFFSET 100000 LIMIT 20` makes Postgres read and throw away 100,000
     rows before returning 20. Cost grows with how deep you page. Keyset uses
     an index seek to the cursor position, so every page costs the same.

  2. Consistency under writes. OFFSET counts rows from the top. If 50 new
     products are inserted while you browse, every later row shifts down by 50,
     so page 2 repeats rows from page 1 (and some rows are skipped). Keyset
     anchors to a value -- "rows older than (created_at, id)" -- which doesn't
     move when newer rows are inserted above it. So no duplicates, no misses.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import os

from . import config, cursor, db


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    yield
    await db.disconnect()


app = FastAPI(title="Products API", lifespan=lifespan)


@app.get("/health")
async def health():
    # Cheap liveness check that also confirms the DB is reachable.
    await db.pool().fetchval("SELECT 1")
    return {"status": "ok"}


@app.get("/categories")
async def categories():
    rows = await db.pool().fetch(
        "SELECT DISTINCT category FROM products ORDER BY category"
    )
    return {"categories": [r["category"] for r in rows]}


@app.get("/products")
async def list_products(
    category: str | None = Query(None, description="Exact category filter"),
    limit: int = Query(config.DEFAULT_PAGE_SIZE, ge=1),
    cursor_token: str | None = Query(
        None, alias="cursor", description="Opaque token from a previous page"
    ),
):
    """Return one page of products, newest first.

    Response shape:
        {
          "items": [...],
          "next_cursor": "<token>" | null,   # null => no more pages
          "has_more": bool
        }
    """
    limit = min(limit, config.MAX_PAGE_SIZE)

    # We ask for limit+1 rows. If we get the extra one, there's another page and
    # we drop it from the response. This avoids a second COUNT query.
    fetch_n = limit + 1

    params: list = []
    where = []

    if category is not None:
        params.append(category)
        where.append(f"category = ${len(params)}")

    if cursor_token is not None:
        try:
            c_created_at, c_id = cursor.decode(cursor_token)
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid cursor")
        # Row-value comparison expresses the keyset predicate cleanly:
        #   (created_at, id) < (c_created_at, c_id)
        # which is exactly "sorts after the cursor" given DESC, DESC ordering.
        params.append(c_created_at)
        params.append(c_id)
        where.append(
            f"(created_at, id) < (${len(params) - 1}, ${len(params)})"
        )

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    params.append(fetch_n)
    limit_pos = len(params)

    sql = f"""
        SELECT id, name, category, price, created_at, updated_at
        FROM products
        {where_sql}
        ORDER BY created_at DESC, id DESC
        LIMIT ${limit_pos}
    """

    rows = await db.pool().fetch(sql, *params)

    has_more = len(rows) > limit
    rows = rows[:limit]

    items = [
        {
            "id": r["id"],
            "name": r["name"],
            "category": r["category"],
            "price": float(r["price"]),
            "created_at": r["created_at"].isoformat(),
            "updated_at": r["updated_at"].isoformat(),
        }
        for r in rows
    ]

    next_cursor = None
    if has_more and rows:
        last = rows[-1]
        next_cursor = cursor.encode(last["created_at"], last["id"])

    return {"items": items, "next_cursor": next_cursor, "has_more": has_more}


# --- Bonus UI -------------------------------------------------------------
# Serve the static browse page. Mounted last so it doesn't shadow API routes.
_STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
if os.path.isdir(_STATIC_DIR):

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(_STATIC_DIR, "index.html"))

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
