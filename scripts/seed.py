"""Seed the products table with ~200,000 rows, fast.

Why this is fast
----------------
The slow way is an INSERT per row (200k round-trips). We instead:

  * generate all rows in memory first (cheap), then
  * stream them to Postgres with COPY via asyncpg's `copy_records_to_table`.

COPY is Postgres's bulk-load path -- one streamed operation instead of 200k
statements -- so the whole load is a few seconds rather than minutes.

We let the DB assign `id` (GENERATED ALWAYS AS IDENTITY) and only COPY the
other columns, so ids stay unique and monotonic without us tracking them.

Run:  python -m scripts.seed            # 200k rows (default)
      python -m scripts.seed 50000      # custom count
      python -m scripts.seed 200000 --truncate   # wipe first
"""

import asyncio
import random
import sys
from datetime import datetime, timedelta, timezone

import asyncpg

# Import the app's DB URL so seed and server always agree on the target.
sys.path.insert(0, ".")
from app import config  # noqa: E402

TOTAL = 200_000
BATCH = 50_000  # rows per COPY call -- keeps peak memory modest

CATEGORIES = [
    "Electronics", "Books", "Home & Kitchen", "Toys", "Sports",
    "Clothing", "Beauty", "Automotive", "Garden", "Office",
    "Grocery", "Health", "Pet Supplies", "Music", "Tools",
]
ADJECTIVES = [
    "Premium", "Eco", "Compact", "Deluxe", "Smart", "Classic", "Pro",
    "Ultra", "Mini", "Rugged", "Wireless", "Portable", "Handcrafted",
]
NOUNS = [
    "Widget", "Blender", "Headphones", "Notebook", "Bottle", "Charger",
    "Backpack", "Lamp", "Speaker", "Mug", "Keyboard", "Jacket", "Drone",
]


def make_rows(n: int, start_dt: datetime, step: timedelta, rng: random.Random):
    """Yield n (name, category, price, created_at, updated_at) tuples.

    created_at advances by `step` per row (a global step computed from the
    total count, so timestamps stay within the intended window across batches)
    and increases monotonically, producing a realistic "newest first" feed.
    updated_at starts equal to created_at; ~10% of rows get a later updated_at
    to exercise the updated case.
    """
    for k in range(n):
        created = start_dt + step * k + timedelta(
            seconds=rng.randint(0, 30)
        )
        updated = created
        if rng.random() < 0.1:  # 10% have been "updated" after creation
            updated = created + timedelta(hours=rng.randint(1, 240))
        name = f"{rng.choice(ADJECTIVES)} {rng.choice(NOUNS)} {rng.randint(100, 999)}"
        category = rng.choice(CATEGORIES)
        price = round(rng.uniform(1.0, 999.99), 2)
        yield (name, category, price, created, updated)


async def main():
    total = TOTAL
    truncate = "--truncate" in sys.argv
    positional = [a for a in sys.argv[1:] if not a.startswith("-")]
    if positional:
        total = int(positional[0])

    conn = await asyncpg.connect(config.DATABASE_URL)
    try:
        if truncate:
            await conn.execute("TRUNCATE products RESTART IDENTITY")
            print("Truncated products.")

        # Anchor the oldest created_at one year before "now"; spread all rows
        # evenly across that year with one global per-row step.
        start_dt = datetime.now(timezone.utc) - timedelta(days=365)
        step = timedelta(days=365) / max(total, 1)
        rng = random.Random(42)  # deterministic so reruns are reproducible

        t0 = datetime.now()
        loaded = 0
        remaining = total
        offset = 0
        while remaining > 0:
            n = min(BATCH, remaining)
            # Each batch continues the timeline where the previous one ended.
            batch_start = start_dt + step * offset
            records = list(make_rows(n, batch_start, step, rng))
            await conn.copy_records_to_table(
                "products",
                records=records,
                columns=["name", "category", "price", "created_at", "updated_at"],
            )
            loaded += n
            remaining -= n
            offset += n
            print(f"  loaded {loaded:,}/{total:,}")

        secs = (datetime.now() - t0).total_seconds()
        count = await conn.fetchval("SELECT count(*) FROM products")
        print(f"Done. {loaded:,} rows in {secs:.1f}s. Table now has {count:,}.")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
