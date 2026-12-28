import hashlib
import logging
import os
import re
import time
from typing import Optional

import numpy as np

from app.database import get_connection

logger = logging.getLogger("zerodrop.cache")

DEFAULT_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "86400"))  # 24 hours
DEFAULT_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "2000"))
DEFAULT_CACHE_BACKEND = os.getenv("CACHE_BACKEND", "auto").strip().lower()
DEFAULT_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
MIN_FUZZY_PROMPT_LEN = 12


class SemanticCache:
    def __init__(
        self,
        threshold: float = 0.90,
        dim: int = 512,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        backend: str = DEFAULT_CACHE_BACKEND,
    ):
        self.threshold = threshold
        self.ttl_seconds = max(0, ttl_seconds)
        self.max_entries = max(1, max_entries)
        self.model = None
        self.backend = "lexical"
        self.dim = dim

        if backend in {"auto", "embeddings"}:
            try:
                from sentence_transformers import SentenceTransformer

                self.model = SentenceTransformer(DEFAULT_EMBEDDING_MODEL)
                self.dim = int(self.model.get_sentence_embedding_dimension())
                self.backend = "embeddings"
                logger.info(
                    "SemanticCache initialized with SentenceTransformer (%s, dim=%d)",
                    DEFAULT_EMBEDDING_MODEL,
                    self.dim,
                )
            except Exception as exc:
                if backend == "embeddings":
                    raise RuntimeError(
                        f"CACHE_BACKEND=embeddings requested, but failed to load '{DEFAULT_EMBEDDING_MODEL}': {exc}"
                    ) from exc
                logger.info(
                    "sentence-transformers unavailable (%s); falling back to lexical n-gram cache (dim=%d).",
                    exc,
                    self.dim,
                )

    def _embed(self, text: str) -> np.ndarray:
        if self.model is not None:
            vec = self.model.encode(text, normalize_embeddings=True)
            return np.asarray(vec, dtype=np.float32)

        clean = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
        words = clean.split()
        tokens = list(words)
        tokens.extend(f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1))
        padded = f" {clean} "
        tokens.extend(padded[i : i + 3] for i in range(max(0, len(padded) - 2)))

        vec = np.zeros(self.dim, dtype=np.float32)
        for token in tokens:
            idx = int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim
            vec[idx] += 1.0

        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0.0 else vec

    def _prune_expired(self, conn, now: float) -> None:
        if self.ttl_seconds > 0:
            cutoff = now - self.ttl_seconds
            conn.execute(
                "DELETE FROM semantic_cache WHERE created_at < ?",
                (cutoff,),
            )

    def lookup(self, prompt: str) -> Optional[dict]:
        normalized = prompt.strip()
        if not normalized:
            return None

        now = time.time()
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

        if not rows:
            return None

        # 1. Exact-match fast path
        lower_prompt = normalized.lower()
        for row in rows:
            if row["prompt"].strip().lower() == lower_prompt:
                return {"response": row["response"], "similarity": 1.0}

        # 2. Avoid fuzzy collisions on very short prompts
        if len(normalized) < MIN_FUZZY_PROMPT_LEN:
            return None

        # 3. Vectorized cosine similarity scan
        query_vec = self._embed(normalized)
        query_norm = float(np.linalg.norm(query_vec))
        if query_norm == 0.0:
            return None
        query_unit = query_vec / query_norm

        vectors: list[np.ndarray] = []
        responses: list[str] = []
        for row in rows:
            cached_vec = np.frombuffer(row["embedding"], dtype=np.float32)
            if cached_vec.shape[0] != self.dim:
                continue
            cached_norm = float(np.linalg.norm(cached_vec))
            if cached_norm == 0.0:
                continue
            vectors.append(cached_vec / cached_norm)
            responses.append(row["response"])

        if not vectors:
            return None

        matrix = np.vstack(vectors)
        scores = matrix @ query_unit
        best_idx = int(np.argmax(scores))
        best_score = float(scores[best_idx])

        if best_score >= self.threshold:
            return {"response": responses[best_idx], "similarity": round(best_score, 4)}
        return None

    def store(self, prompt: str, response: str) -> None:
        now = time.time()
        vec = self._embed(prompt.strip())
        with get_connection() as conn:
            self._prune_expired(conn, now)
            conn.execute(
                """
                INSERT INTO semantic_cache (prompt, response, embedding, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (prompt, response, vec.tobytes(), now),
            )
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