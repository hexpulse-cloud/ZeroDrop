import time
from typing import Optional
from app.database import get_connection
from app.security import decrypt_key


class ProactiveRotator:
    def __init__(self, safety_buffer: int = 1, cooldown_seconds: int = 60):
        self.safety_buffer = safety_buffer
        self.cooldown_seconds = cooldown_seconds

    def get_active_key(self) -> Optional[dict]:
        now = time.time()
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM api_keys
                ORDER BY CASE WHEN provider = 'gemini' THEN 0 ELSE 1 END, id ASC
                """
            ).fetchall()

            for row in rows:
                key_id = row["id"]
                window_start = row["window_start"]
                req_count = row["requests_in_window"]
                cooldown_until = row["cooldown_until"]
                safe_threshold = max(1, row["rpm_limit"] - self.safety_buffer)

                if now - window_start >= 60:
                    req_count = 0
                    window_start = now
                    conn.execute(
                        "UPDATE api_keys SET requests_in_window = 0, window_start = ? WHERE id = ?",
                        (window_start, key_id),
                    )

                if cooldown_until > now:
                    continue

                if req_count >= safe_threshold:
                    conn.execute(
                        "UPDATE api_keys SET cooldown_until = ? WHERE id = ?",
                        (now + self.cooldown_seconds, key_id),
                    )
                    continue

                key_data = dict(row)
                key_data["api_key"] = decrypt_key(row["api_key"])
                return key_data

        return None

    def record_usage(self, key_id: int) -> None:
        now = time.time()
        with get_connection() as conn:
            row = conn.execute(
                "SELECT requests_in_window, window_start, rpm_limit FROM api_keys WHERE id = ?",
                (key_id,),
            ).fetchone()
            if not row:
                return

            window_start = row["window_start"] if row["window_start"] > 0 else now
            base_count = 0 if (now - window_start >= 60) else row["requests_in_window"]
            new_count = base_count + 1
            safe_threshold = max(1, row["rpm_limit"] - self.safety_buffer)
            cooldown_until = now + self.cooldown_seconds if new_count >= safe_threshold else 0

            conn.execute(
                """
                UPDATE api_keys
                SET requests_in_window = ?,
                    window_start = ?,
                    cooldown_until = CASE WHEN ? > 0 THEN ? ELSE cooldown_until END,
                    total_requests = total_requests + 1,
                    last_used = ?
                WHERE id = ?
                """,
                (new_count, now if (now - window_start >= 60) else window_start, cooldown_until, cooldown_until, now, key_id),
            )

    def mark_rate_limited(self, key_id: int) -> None:
        now = time.time()
        with get_connection() as conn:
            conn.execute(
                "UPDATE api_keys SET cooldown_until = ? WHERE id = ?",
                (now + self.cooldown_seconds, key_id),
            )

    def get_pool_status(self) -> list[dict]:
        now = time.time()
        status_list = []
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM api_keys
                ORDER BY CASE WHEN provider = 'gemini' THEN 0 ELSE 1 END, id ASC
                """
            ).fetchall()
            for row in rows:
                safe_threshold = max(1, row["rpm_limit"] - self.safety_buffer)
                window_expired = (now - row["window_start"] >= 60) if row["window_start"] > 0 else True
                active_rpm = 0 if window_expired else row["requests_in_window"]

                remaining_cd = max(0, int(row["cooldown_until"] - now))
                if remaining_cd == 0 and active_rpm >= safe_threshold:
                    remaining_cd = self.cooldown_seconds

                plain_key = decrypt_key(row["api_key"])
                masked = f"{plain_key[:4]}••••{plain_key[-4:]}" if len(plain_key) > 8 else "••••"
                status_list.append(
                    {
                        "label": row["label"],
                        "provider": row["provider"].upper(),
                        "key_masked": masked,
                        "status": "COOLDOWN" if remaining_cd > 0 else "ACTIVE",
                        "cooldown_remaining_sec": remaining_cd,
                        "requests_in_window": active_rpm,
                        "rpm_limit": row["rpm_limit"],
                        "total_requests": row["total_requests"],
                    }
                )
        return status_list