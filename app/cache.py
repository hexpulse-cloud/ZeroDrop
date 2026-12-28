import hashlib
import os
import re
import time
from typing import Optional
import numpy as np
from app.database import get_connection

DEFAULT_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "86400"))  # 24 hours
DEFAULT_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "2000"))


class SemanticCache:
    def __init__(
        self,
        dim: int = 512,
        threshold: float = 0.90,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ):
        self.dim = dim
        self.threshold = threshold
        self.ttl_seconds = max(0, ttl_seconds)
        self.max_entries = max(1, max_entries)

    def _embed(self, text: str) -> np.ndarray:
        clean = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
        words = clean.split()
        tokens = list(words)
        # Add word bigrams and character 3-grams for phrasing tolerance
        tokens.extend(f"{words[i]}_{words[i+1]}" for i in range(len(words) - 1))
        padded = f" {clean} "
        tokens.extend(padded[i : i + 3] for i in range(max(0, len(padded) - 2)))

        vec = np.zeros(self.dim, dtype=np.float32)
        for token in tokens:
            idx = int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim
            vec[idx] += 1.0

        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def _prune_expired(self, conn, now: float) -> None:
        if self.ttl_seconds > 0:
            cutoff = now - self.ttl_seconds
            conn.execute(
                "DELETE FROM semantic_cache WHERE created_at < ?",
                (cutoff,),
            )

    def lookup(self, prompt: str) -> Optional[dict]:
        now = time.time()
        query_vec = self._embed(prompt)
        query_norm = float(np.linalg.norm(query_vec))
        if query_norm == 0.0:
            return None

        cutoff = now - self.ttl_seconds if self.ttl_seconds > 0 else 0.0

        with get_connection() as conn:
            if self.ttl_seconds > 0:
                rows = conn.execute(
                    "SELECT prompt, response, embedding FROM semantic_cache WHERE created_at >= ?",
                    (cutoff,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT prompt, response, embedding FROM semantic_cache"
                ).fetchall()

        best_score = 0.0
        best_response = None

        for row in rows:
            cached_vec = np.frombuffer(row["embedding"], dtype=np.float32)
            if cached_vec.shape[0] != self.dim:
                continue
            cached_norm = float(np.linalg.norm(cached_vec))
            if cached_norm == 0.0:
                continue
            score = float(np.dot(query_vec, cached_vec)) / (query_norm * cached_norm)
            if score > best_score:
                best_score = score
                best_response = row["response"]

        if best_response is not None and best_score >= self.threshold:
            return {"response": best_response, "similarity": round(best_score, 4)}
        return None

    def store(self, prompt: str, response: str) -> None:
        now = time.time()
        vec = self._embed(prompt)
        with get_connection() as conn:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO semantic_cache (prompt, response, embedding, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (prompt, response, vec.tobytes(), now),
            )
            # Evict oldest entries if above max_entries
            conn.execute(
                """
                DELETE FROM semantic_cache
                WHERE id NOT IN (
                    SELECT id FROM semantic_cache
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                )
                """,
                (self.max_entries,),
            )