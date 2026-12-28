import math
import threading
import time

from app.database import get_connection
from app.security import decrypt_key


def _mask_key(raw_key: str) -> str:
    if not raw_key:
        return "••••"
    if len(raw_key) <= 8:
        return f"{raw_key[:2]}••••"
    return f"{raw_key[:4]}••••{raw_key[-4:]}"


class ProactiveRotator:
    def __init__(
        self,
        safety_buffer: int = 1,
        window_seconds: int = 60,
        cooldown_seconds: int = 60,
    ):
        self.safety_buffer = max(0, safety_buffer)
        self.window_seconds = window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()

    def _refresh_windows(self, conn, now: float) -> None:
        conn.execute(
            """
            UPDATE api_keys
            SET requests_in_window = 0, window_start = 0
            WHERE window_start > 0 AND (? - window_start) >= ?
            """,
            (now, self.window_seconds),
        )
        conn.execute(
            """
            UPDATE api_keys
            SET cooldown_until = 0
            WHERE cooldown_until > 0 AND cooldown_until <= ?
            """,
            (now,),
        )

    def acquire_key(
        self,
        preferred_provider: str | None = None,
        exclude_ids: set[int] | None = None,
    ) -> dict | None:
        """
        Atomically selects the best eligible API key and reserves a usage slot
        inside a single SQLite BEGIN IMMEDIATE transaction.
        """
        now = time.time()
        excluded = exclude_ids or set()

        with self._lock, get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._refresh_windows(conn, now)

            if preferred_provider:
                rows = conn.execute(
                    """
                    SELECT id, label, provider, api_key, rpm_limit, requests_in_window,
                           window_start, cooldown_until, last_used
                    FROM api_keys
                    WHERE provider = ? AND cooldown_until <= ?
                    ORDER BY requests_in_window ASC, last_used ASC, id ASC
                    """,
                    (preferred_provider, now),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, label, provider, api_key, rpm_limit, requests_in_window,
                           window_start, cooldown_until, last_used
                    FROM api_keys
                    WHERE cooldown_until <= ?
                    ORDER BY
                        CASE WHEN provider = 'gemini' THEN 0 ELSE 1 END,
                        requests_in_window ASC,
                        last_used ASC,
                        id ASC
                    """,
                    (now,),
                ).fetchall()

            for row in rows:
                if row["id"] in excluded:
                    continue

                safe_limit = max(1, row["rpm_limit"] - self.safety_buffer)
                if row["requests_in_window"] < safe_limit:
                    if (
                        row["window_start"] == 0
                        or (now - row["window_start"]) >= self.window_seconds
                    ):
                        new_window_start = now
                        new_count = 1
                    else:
                        new_window_start = row["window_start"]
                        new_count = row["requests_in_window"] + 1

                    cooldown_until = row["cooldown_until"]
                    if new_count >= safe_limit:
                        cooldown_until = max(
                            cooldown_until, new_window_start + self.window_seconds
                        )

                    conn.execute(
                        """
                        UPDATE api_keys
                        SET requests_in_window = ?,
                            window_start = ?,
                            cooldown_until = ?,
                            total_requests = total_requests + 1,
                            last_used = ?
                        WHERE id = ?
                        """,
                        (new_count, new_window_start, cooldown_until, now, row["id"]),
                    )

                    return {
                        "id": row["id"],
                        "label": row["label"],
                        "provider": row["provider"],
                        "api_key": decrypt_key(row["api_key"]),
                    }

        return None

    def get_active_key(self, preferred_provider: str | None = None) -> dict | None:
        """Deprecated: use acquire_key() for atomic selection + reservation."""
        return self.acquire_key(preferred_provider=preferred_provider)

    def record_usage(self, key_id: int) -> None:
        """
        Kept for backward compatibility. If using acquire_key(), do NOT call
        record_usage() again or requests will be double-counted.
        """
        now = time.time()
        with self._lock, get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT rpm_limit, requests_in_window, window_start, cooldown_until
                FROM api_keys
                WHERE id = ?
                """,
                (key_id,),
            ).fetchone()
            if not row:
                return

            if row["window_start"] == 0 or (now - row["window_start"]) >= self.window_seconds:
                new_window_start = now
                new_count = 1
            else:
                new_window_start = row["window_start"]
                new_count = row["requests_in_window"] + 1

            safe_limit = max(1, row["rpm_limit"] - self.safety_buffer)
            cooldown_until = row["cooldown_until"]
            if new_count >= safe_limit:
                cooldown_until = max(cooldown_until, new_window_start + self.window_seconds)

            conn.execute(
                """
                UPDATE api_keys
                SET requests_in_window = ?,
                    window_start = ?,
                    cooldown_until = ?,
                    total_requests = total_requests + 1,
                    last_used = ?
                WHERE id = ?
                """,
                (new_count, new_window_start, cooldown_until, now, key_id),
            )

    def mark_rate_limited(self, key_id: int) -> None:
        now = time.time()
        with self._lock, get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                UPDATE api_keys
                SET cooldown_until = ?, last_used = ?
                WHERE id = ?
                """,
                (now + self.cooldown_seconds, now, key_id),
            )

    def get_pool_status(self) -> list[dict]:
        now = time.time()
        with self._lock, get_connection() as conn:
            self._refresh_windows(conn, now)
            rows = conn.execute(
                """
                SELECT id, label, provider, api_key, rpm_limit, requests_in_window,
                       cooldown_until, total_requests
                FROM api_keys
                ORDER BY
                    CASE WHEN provider = 'gemini' THEN 0 ELSE 1 END,
                    id ASC
                """
            ).fetchall()

        pool = []
        for row in rows:
            try:
                raw_key = decrypt_key(row["api_key"])
            except Exception:
                raw_key = row["api_key"]

            remaining = max(0, math.ceil(row["cooldown_until"] - now)) if row["cooldown_until"] > now else 0
            status = "COOLDOWN" if remaining > 0 else "ACTIVE"

            pool.append(
                {
                    "id": row["id"],
                    "label": row["label"],
                    "provider": row["provider"],
                    "key_masked": _mask_key(raw_key),
                    "rpm_limit": row["rpm_limit"],
                    "requests_in_window": row["requests_in_window"],
                    "status": status,
                    "cooldown_remaining_sec": remaining,
                    "total_requests": row["total_requests"],
                }
            )
        return pool