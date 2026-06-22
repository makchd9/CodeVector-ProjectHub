"""Opaque cursor encoding for keyset pagination.

A cursor points at the *last row of the page just returned*. The next page is
"all rows that sort strictly after this one", i.e. older than (created_at, id).

We encode the two sort-key columns (created_at, id) and nothing else, then
base64url it so it's opaque to the client. Clients should treat it as a token,
not parse it. Encoding the real sort keys (rather than an offset) is what makes
pagination stable while rows are being inserted: the cursor describes a position
in the data, not a count of rows skipped.
"""

import base64
import json
from datetime import datetime


def encode(created_at: datetime, id_: int) -> str:
    payload = {"t": created_at.isoformat(), "i": id_}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode(token: str) -> tuple[datetime, int]:
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        payload = json.loads(raw)
        return datetime.fromisoformat(payload["t"]), int(payload["i"])
    except Exception as exc:  # malformed / tampered token
        raise ValueError("invalid cursor") from exc
