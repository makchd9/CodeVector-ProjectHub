import os

# DATABASE_URL is the only required setting. On Neon/Supabase/Render this is
# provided as an env var; locally we fall back to a sensible default.
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/products",
)

# Max rows a single page may return. Caps client-supplied `limit` so nobody can
# ask for the whole table in one request.
MAX_PAGE_SIZE = int(os.environ.get("MAX_PAGE_SIZE", "100"))
DEFAULT_PAGE_SIZE = int(os.environ.get("DEFAULT_PAGE_SIZE", "20"))

# asyncpg pool sizing.
DB_POOL_MIN = int(os.environ.get("DB_POOL_MIN", "1"))
DB_POOL_MAX = int(os.environ.get("DB_POOL_MAX", "10"))
