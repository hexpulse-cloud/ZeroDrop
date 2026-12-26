import os
import time
from pathlib import Path
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.cache import SemanticCache
from app.database import init_db, sync_keys_from_env, log_request, get_connection
from app.rotator import ProactiveRotator

load_dotenv()

PROXY_MASTER_KEY = os.getenv("PROXY_MASTER_KEY", "zerodrop-secret-123")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
RPM_LIMIT = int(os.getenv("RPM_LIMIT", "5"))
GROQ_RPM_LIMIT = int(os.getenv("GROQ_RPM_LIMIT", "30"))
SAFETY_BUFFER = int(os.getenv("SAFETY_BUFFER", "1"))
CACHE_THRESHOLD = float(os.getenv("CACHE_THRESHOLD", "0.72"))

GEMINI_KEYS = [k.strip() for k in os.getenv("GEMINI_API_KEYS", "").split(",") if k.strip()]
GROQ_KEYS = [k.strip() for k in os.getenv("GROQ_API_KEYS", "").split(",") if k.strip()]

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="ZeroDrop API Gateway", version="1.2.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

rotator = ProactiveRotator(safety_buffer=SAFETY_BUFFER)
semantic_cache: SemanticCache | None = None


@app.on_event("startup")
def startup_event():
    global semantic_cache
    init_db()
    sync_keys_from_env(GEMINI_KEYS, provider="gemini", rpm_limit=RPM_LIMIT)
    sync_keys_from_env(GROQ_KEYS, provider="groq", rpm_limit=GROQ_RPM_LIMIT)
    semantic_cache = SemanticCache(threshold=CACHE_THRESHOLD)


class AskRequest(BaseModel):
    prompt: str


@app.get("/", response_class=HTMLResponse)
def dashboard():
    html_path = STATIC_DIR / "index.html"
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return "<h2>ZeroDrop API Gateway is online. Visit <a href='/docs'>/docs</a>.</h2>"


@app.get("/api/telemetry")
def telemetry():
    keys = rotator.get_pool_status()
    active_keys = sum(1 for k in keys if k["status"] == "ACTIVE")

    with get_connection() as conn:
        total_requests = conn.execute("SELECT COUNT(*) FROM request_logs").fetchone()[0]
        errors_429 = conn.execute("SELECT COUNT(*) FROM request_logs WHERE status_code = 429").fetchone()[0]
        avg_lat = conn.execute("SELECT AVG(latency_ms) FROM request_logs").fetchone()[0] or 0
        recent_logs = [
            dict(row)
            for row in conn.execute(
                "SELECT timestamp, key_label, status_code, latency_ms, event_type "
                "FROM request_logs ORDER BY id DESC LIMIT 25"
            ).fetchall()
        ]

    return {
        "model": f"{GEMINI_MODEL} / {GROQ_MODEL}",
        "keys": keys,
        "stats": {
            "total_requests": total_requests,
            "errors_429": errors_429,
            "active_keys": active_keys,
            "avg_latency_ms": int(avg_lat),
        },
        "logs": recent_logs,
    }


@app.get("/status")
def status():
    return {"models": {"gemini": GEMINI_MODEL, "groq": GROQ_MODEL}, "keys": rotator.get_pool_status()}


@app.post("/v1/ask")
async def ask_ai(payload: AskRequest, x_proxy_key: str = Header(None)):
    if x_proxy_key != PROXY_MASTER_KEY:
        raise HTTPException(status_code=401, detail="Invalid X-Proxy-Key")

    if semantic_cache is not None:
        cache_start = time.perf_counter()
        hit = semantic_cache.lookup(payload.prompt)
        if hit:
            latency_ms = int((time.perf_counter() - cache_start) * 1000)
            log_request("Semantic-Cache", 200, latency_ms, "CACHE_HIT")
            return {
                "provider": "CACHE",
                "routed_key": "Semantic-Cache",
                "similarity": hit["similarity"],
                "latency_ms": latency_ms,
                "response": hit["response"],
            }

    max_attempts = max(1, len(GEMINI_KEYS) + len(GROQ_KEYS))

    async with httpx.AsyncClient(timeout=30.0) as client:
        for _ in range(max_attempts):
            key_info = rotator.get_active_key()
            if not key_info:
                raise HTTPException(
                    status_code=503,
                    detail="All Gemini and Groq keys are currently cooling down. Retry shortly.",
                )

            provider = key_info["provider"]
            start = time.perf_counter()

            if provider == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": key_info["api_key"], "Content-Type": "application/json"},
                    json={"contents": [{"parts": [{"text": payload.prompt}]}]},
                )
            else:
                url = "https://api.groq.com/openai/v1/chat/completions"
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {key_info['api_key']}", "Content-Type": "application/json"},
                    json={
                        "model": GROQ_MODEL,
                        "messages": [{"role": "user", "content": payload.prompt}],
                    },
                )

            latency_ms = int((time.perf_counter() - start) * 1000)

            if response.status_code == 200:
                rotator.record_usage(key_info["id"])
                event = "200_OK" if provider == "gemini" else "FAILOVER_GROQ"
                log_request(key_info["label"], 200, latency_ms, event)
                data = response.json()
                text = (
                    data["candidates"][0]["content"]["parts"][0]["text"]
                    if provider == "gemini"
                    else data["choices"][0]["message"]["content"]
                )
                if semantic_cache is not None:
                    semantic_cache.store(payload.prompt, text)
                return {
                    "provider": provider.upper(),
                    "routed_key": key_info["label"],
                    "latency_ms": latency_ms,
                    "response": text,
                }

            if response.status_code == 429:
                rotator.mark_rate_limited(key_info["id"])
                log_request(key_info["label"], 429, latency_ms, "RATE_LIMIT_SWAP")
                continue

            log_request(key_info["label"], response.status_code, latency_ms, "UPSTREAM_ERROR")
            raise HTTPException(status_code=response.status_code, detail=response.text)

    raise HTTPException(status_code=503, detail="All keys exhausted on this request.")