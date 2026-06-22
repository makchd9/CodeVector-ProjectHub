"""Correctness + speed checks against the real seeded DB."""
import asyncio, time
from app import db, cursor

PAGE = 50

async def page(category, tok):
    params, where = [], []
    if category:
        params.append(category); where.append(f"category=${len(params)}")
    if tok:
        t, i = cursor.decode(tok)
        params += [t, i]
        where.append(f"(created_at,id) < (${len(params)-1},${len(params)})")
    wsql = ("WHERE "+" AND ".join(where)) if where else ""
    params.append(PAGE+1)
    sql = f"""SELECT id,created_at FROM products {wsql}
              ORDER BY created_at DESC, id DESC LIMIT ${len(params)}"""
    rows = await db.pool().fetch(sql, *params)
    has_more = len(rows) > PAGE
    rows = rows[:PAGE]
    nxt = cursor.encode(rows[-1]["created_at"], rows[-1]["id"]) if has_more and rows else None
    return rows, nxt, has_more

async def walk(category=None, insert_between=False):
    seen, tok, pages = [], None, 0
    while True:
        rows, tok, has_more = await page(category, tok)
        seen += [r["id"] for r in rows]
        pages += 1
        if insert_between and pages == 2:
            # Simulate 50 NEW products arriving mid-browse (newest timestamps).
            await db.pool().executemany(
                "INSERT INTO products(name,category,price) VALUES($1,$2,$3)",
                [(f"NEW {k}", category or "Electronics", 9.99) for k in range(50)],
            )
        if not has_more or pages > 5000:
            break
    return seen

async def main():
    await db.connect()
    p = db.pool()

    total = await p.fetchval("SELECT count(*) FROM products")
    print(f"rows: {total:,}")

    # 1) EXPLAIN: confirm the feed uses the index (no seq scan / no sort).
    plan = await p.fetch("EXPLAIN SELECT id FROM products ORDER BY created_at DESC, id DESC LIMIT 50")
    print("plan(feed):", plan[0]["QUERY PLAN"])
    plan2 = await p.fetch("EXPLAIN SELECT id FROM products WHERE category='Books' ORDER BY created_at DESC, id DESC LIMIT 50")
    print("plan(cat) :", plan2[0]["QUERY PLAN"])

    # 2) Deep-page speed: page far into the feed and time it.
    tok = None
    for _ in range(200):  # jump ~10,000 rows in
        _, tok, _ = await page(None, tok)
    t0 = time.perf_counter()
    await page(None, tok)
    print(f"deep page (~10k in) latency: {(time.perf_counter()-t0)*1000:.2f} ms")

    # 3) Stable full walk, no concurrent writes: every id exactly once, sorted.
    seen = await walk()
    dupes = len(seen) - len(set(seen))
    print(f"full walk: {len(seen):,} ids, duplicates={dupes}")
    assert dupes == 0, "duplicates in stable walk!"
    assert len(seen) == total, "missed rows in stable walk!"

    # 4) The headline requirement: insert 50 rows mid-browse. We must not see a
    #    duplicate and must not miss any of the rows that existed when we began.
    before_ids = set(r["id"] for r in await p.fetch("SELECT id FROM products"))
    seen2 = await walk(category="Electronics", insert_between=True)
    dupes2 = len(seen2) - len(set(seen2))
    print(f"walk w/ concurrent inserts: {len(seen2):,} seen, duplicates={dupes2}")
    assert dupes2 == 0, "DUPLICATE seen during concurrent inserts!"
    # Every Electronics row that existed before we started must appear.
    elec_before = set(r["id"] for r in await p.fetch(
        "SELECT id FROM products WHERE category='Electronics' AND id = ANY($1::bigint[])",
        list(before_ids)))
    missed = elec_before - set(seen2)
    print(f"pre-existing Electronics rows missed: {len(missed)}")
    assert not missed, "MISSED a pre-existing row during concurrent inserts!"

    print("\nALL CHECKS PASSED")
    await db.disconnect()

asyncio.run(main())
