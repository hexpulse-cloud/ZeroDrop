import hashlib
import re
import time
from typing import Optional
import numpy as np
from app.database import get_connection


class SemanticCache:
    def __init__(self, dim: int = 512, threshold: float = 0.72):
        self.dim = dim
        self.threshold = threshold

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

    def lookup(self, prompt: str) -> Optional[dict]:
        query_vec = self._embed(prompt)
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT prompt, response, embedding FROM semantic_cache"
            ).fetchall()

        best_score = 0.0
        best_response = None

        for row in rows:
            cached_vec = np.frombuffer(row["embedding"], dtype=np.float32)
            if cached_vec.shape[0] != self.dim:
                continue
            score = float(np.dot(query_vec, cached_vec))
            if score > best_score:
                best_score = score
                best_response = row["response"]

        if best_response is not None and best_score >= self.threshold:
            return {"response": best_response, "similarity": round(best_score, 4)}
        return None

    def store(self, prompt: str, response: str) -> None:
        vec = self._embed(prompt)
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO semantic_cache (prompt, response, embedding, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (prompt, response, vec.tobytes(), time.time()),
            )