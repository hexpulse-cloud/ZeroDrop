import sqlite3
import time
from pathlib import Path
from app.security import encrypt_key, hash_key

DB_PATH = Path("zerodrop.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'gemini',
                key_hash TEXT NOT NULL UNIQUE,
                api_key TEXT NOT NULL,
                rpm_limit INTEGER DEFAULT 5,
                requests_in_window INTEGER DEFAULT 0,
                window_start REAL DEFAULT 0,
                cooldown_until REAL DEFAULT 0,
                total_requests INTEGER DEFAULT 0,
                last_used REAL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS request_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                key_label TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                latency_ms INTEGER NOT NULL,
                event_type TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS semantic_cache (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prompt TEXT NOT NULL,
                response TEXT NOT NULL,
                embedding BLOB NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )


def sync_keys_from_env(keys: list[str], provider: str, rpm_limit: int) -> None:
    prefix = "Gemini-Key" if provider == "gemini" else "Groq-Backup"
    with get_connection() as conn:
        for idx, raw_key in enumerate(keys, start=1):
            clean_key = raw_key.strip()
            if not clean_key:
                continue
            label = f"{prefix}-{idx}"
            conn.execute(
                """
                INSERT OR IGNORE INTO api_keys (label, provider, key_hash, api_key, rpm_limit)
                VALUES (?, ?, ?, ?, ?)
                """,
                (label, provider, hash_key(clean_key), encrypt_key(clean_key), rpm_limit),
            )


def log_request(key_label: str, status_code: int, latency_ms: int, event_type: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO request_logs (timestamp, key_label, status_code, latency_ms, event_type)
            VALUES (?, ?, ?, ?, ?)
            """,
            (time.time(), key_label, status_code, latency_ms, event_type),
        )