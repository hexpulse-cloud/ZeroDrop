import asyncio
import hmac
import logging
import os
import random
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.cache import SemanticCache
from app.database import (
    init_db,
    sync_keys_from_env,
    log_request,
    get_connection,
    add_key,
    delete_key,
)
from app.rotator import ProactiveRotator

load_dotenv()

logger = logging.getLogger("zerodrop")

PROXY_MASTER_KEY = os.getenv("PROXY_MASTER_KEY", "").strip()
if not PROXY_MASTER_KEY:
    raise RuntimeError(
        "PROXY_MASTER_KEY is not set. Define a strong secret in .env before starting ZeroDrop."
    )
if PROXY_MASTER_KEY == "zerodrop-secret-123":
    raise RuntimeError(
        "PROXY_MASTER_KEY cannot use the insecure default 'zerodrop-secret-123'. "
        "Set a unique secret in .env before starting ZeroDrop."
    )

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
RPM_LIMIT = int(os.getenv("RPM_LIMIT", "5"))
GROQ_RPM_LIMIT = int(os.getenv("GROQ_RPM_LIMIT", "30"))
SAFETY_BUFFER = int(os.getenv("SAFETY_BUFFER", "1"))
CACHE_THRESHOLD = float(os.getenv("CACHE_THRESHOLD", "0.90"))

_ENV_GEMINI_KEYS = [k.strip() for k in os.getenv("GEMINI_API_KEYS", "").split(",") if k.strip()]
_ENV_GROQ_KEYS = [k.strip() for k in os.getenv("GROQ_API_KEYS", "").split(",") if k.strip()]

STATIC_DIR = Path(__file__).parent / "static"

rotator = ProactiveRotator(safety_buffer=SAFETY_BUFFER)
semantic_cache: SemanticCache | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global semantic_cache
    await asyncio.to_thread(init_db)
    await asyncio.to_thread(sync_keys_from_env, _ENV_GEMINI_KEYS, "gemini", RPM_LIMIT)
    await asyncio.to_thread(sync_keys_from_env, _ENV_GROQ_KEYS, "groq", GROQ_RPM_LIMIT)
    semantic_cache = await asyncio.to_thread(SemanticCache, CACHE_THRESHOLD)
    app.state.http_client = httpx.AsyncClient(timeout=30.0)
    try:
        yield
    finally:
        await app.state.http_client.aclose()


app = FastAPI(title="ZeroDrop API Gateway", version="1.7.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TelemetryManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, payload: dict):
        stale: list[WebSocket] = []
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)


ws_manager = TelemetryManager()


def _build_telemetry_payload_sync() -> dict:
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


async def build_telemetry_payload() -> dict:
    return await asyncio.to_thread(_build_telemetry_payload_sync)


def _safe_key_match(provided: str | None) -> bool:
    if not provided:
        return False
    return hmac.compare_digest(
        provided.encode("utf-8"),
        PROXY_MASTER_KEY.encode("utf-8"),
    )


def verify_proxy_auth(x_proxy_key: str | None, authorization: str | None) -> None:
    bearer_token = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer_token = authorization.split(" ", 1)[1].strip()

    if not (_safe_key_match(x_proxy_key) or _safe_key_match(bearer_token)):
        raise HTTPException(
            status_code=401,
            detail="Invalid API key. Provide X-Proxy-Key or Authorization: Bearer <key>.",
        )


def _build_gemini_payload(
    prompt: str,
    messages: list[dict] | None = None,
    temperature: float | None = None,
) -> dict:
    payload: dict = {}

    if messages:
        system_parts: list[str] = []
        contents: list[dict] = []
        for msg in messages:
            role = (msg.get("role") or "user").strip().lower()
            content = msg.get("content", "")
            if role == "system":
                system_parts.append(content)
            else:
                gemini_role = "model" if role == "assistant" else "user"
                contents.append({"role": gemini_role, "parts": [{"text": content}]})

        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        if not contents:
            contents = [{"role": "user", "parts": [{"text": prompt}]}]
        payload["contents"] = contents
    else:
        payload["contents"] = [{"role": "user", "parts": [{"text": prompt}]}]

    if temperature is not None:
        payload["generationConfig"] = {"temperature": temperature}

    return payload


def _extract_usage(provider: str, data: dict) -> dict:
    if provider == "gemini":
        meta = data.get("usageMetadata") or {}
        prompt_tokens = int(meta.get("promptTokenCount", 0))
        completion_tokens = int(meta.get("candidatesTokenCount", 0))
        total_tokens = int(meta.get("totalTokenCount", prompt_tokens + completion_tokens))
    else:
        meta = data.get("usage") or {}
        prompt_tokens = int(meta.get("prompt_tokens", 0))
        completion_tokens = int(meta.get("completion_tokens", 0))
        total_tokens = int(meta.get("total_tokens", prompt_tokens + completion_tokens))

    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


async def _send_with_failover(
    client: httpx.AsyncClient,
    prompt: str,
    max_attempts: int,
    allow_cache_store: bool = True,
    messages: list[dict] | None = None,
    temperature: float | None = None,
) -> dict:
    last_detail = "All keys exhausted on this request."
    retryable_statuses = {500, 502, 503, 504}
    retry_5xx_count = 0
    max_5xx_retries = 2
    force_groq_next = False
    tried_ids: set[int] = set()

    for attempt in range(max_attempts):
        if force_groq_next:
            key_info = await asyncio.to_thread(rotator.acquire_key, "groq", tried_ids)
            force_groq_next = False
            if not key_info:
                key_info = await asyncio.to_thread(rotator.acquire_key, None, tried_ids)
        else:
            key_info = await asyncio.to_thread(rotator.acquire_key, None, tried_ids)

        if not key_info:
            raise HTTPException(
                status_code=503,
                detail="All Gemini and Groq keys are currently cooling down. Retry shortly.",
            )

        tried_ids.add(key_info["id"])
        provider = key_info["provider"]
        start = time.perf_counter()

        try:
            if provider == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
                body = _build_gemini_payload(prompt, messages=messages, temperature=temperature)
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": key_info["api_key"], "Content-Type": "application/json"},
                    json=body,
                )
            else:
                url = "https://api.groq.com/openai/v1/chat/completions"
                groq_body: dict = {
                    "model": GROQ_MODEL,
                    "messages": messages if messages else [{"role": "user", "content": prompt}],
                }
                if temperature is not None:
                    groq_body["temperature"] = temperature
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {key_info['api_key']}", "Content-Type": "application/json"},
                    json=groq_body,
                )
        except httpx.RequestError as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            last_detail = f"{provider.upper()} network error: {exc}"
            retry_5xx_count += 1
            await asyncio.to_thread(log_request, key_info["label"], 502, latency_ms, "NETWORK_FAILOVER")
            await ws_manager.broadcast(await build_telemetry_payload())
            if retry_5xx_count <= max_5xx_retries and attempt + 1 < max_attempts:
                if provider == "gemini":
                    force_groq_next = True
                else:
                    delay = min(1.0 * (2 ** (retry_5xx_count - 1)) + random.uniform(0, 0.25), 4.0)
                    await asyncio.sleep(delay)
                continue
            raise HTTPException(status_code=502, detail=last_detail)

        latency_ms = int((time.perf_counter() - start) * 1000)

        if response.status_code == 200:
            event = "200_OK" if provider == "gemini" else "FAILOVER_GROQ"
            await asyncio.to_thread(log_request, key_info["label"], 200, latency_ms, event)
            await ws_manager.broadcast(await build_telemetry_payload())
            data = response.json()
            text = (
                data["candidates"][0]["content"]["parts"][0]["text"]
                if provider == "gemini"
                else data["choices"][0]["message"]["content"]
            )
            usage = _extract_usage(provider, data)
            if allow_cache_store and semantic_cache is not None:
                await asyncio.to_thread(semantic_cache.store, prompt, text)
            return {
                "provider": provider.upper(),
                "routed_key": key_info["label"],
                "latency_ms": latency_ms,
                "response": text,
                "usage": usage,
            }

        if response.status_code == 429:
            await asyncio.to_thread(rotator.mark_rate_limited, key_info["id"])
            last_detail = response.text
            await asyncio.to_thread(log_request, key_info["label"], 429, latency_ms, "RATE_LIMIT_SWAP")
            await ws_manager.broadcast(await build_telemetry_payload())
            continue

        if response.status_code in retryable_statuses:
            last_detail = response.text
            retry_5xx_count += 1
            await asyncio.to_thread(
                log_request, key_info["label"], response.status_code, latency_ms, "UPSTREAM_5XX_FAILOVER"
            )
            await ws_manager.broadcast(await build_telemetry_payload())
            if retry_5xx_count <= max_5xx_retries and attempt + 1 < max_attempts:
                if provider == "gemini":
                    force_groq_next = True
                else:
                    delay = min(1.0 * (2 ** (retry_5xx_count - 1)) + random.uniform(0, 0.25), 4.0)
                    await asyncio.sleep(delay)
                continue
            raise HTTPException(status_code=response.status_code, detail=response.text)

        await asyncio.to_thread(log_request, key_info["label"], response.status_code, latency_ms, "UPSTREAM_ERROR")
        await ws_manager.broadcast(await build_telemetry_payload())
        raise HTTPException(status_code=response.status_code, detail=response.text)

    raise HTTPException(status_code=503, detail=last_detail)


async def _execute_prompt(
    prompt: str,
    bypass_cache: bool = False,
    messages: list[dict] | None = None,
    temperature: float | None = None,
) -> dict:
    if not bypass_cache and semantic_cache is not None:
        cache_start = time.perf_counter()
        hit = await asyncio.to_thread(semantic_cache.lookup, prompt)
        if hit:
            latency_ms = int((time.perf_counter() - cache_start) * 1000)
            await asyncio.to_thread(log_request, "Semantic-Cache", 200, latency_ms, "CACHE_HIT")
            await ws_manager.broadcast(await build_telemetry_payload())
            return {
                "provider": "CACHE",
                "routed_key": "Semantic-Cache",
                "similarity": hit["similarity"],
                "latency_ms": latency_ms,
                "response": hit["response"],
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                },
            }

    pool = await asyncio.to_thread(rotator.get_pool_status)
    max_attempts = max(1, len(pool))
    shared_client: httpx.AsyncClient | None = getattr(app.state, "http_client", None)
    if shared_client is not None:
        return await _send_with_failover(
            shared_client,
            prompt,
            max_attempts,
            allow_cache_store=not bypass_cache,
            messages=messages,
            temperature=temperature,
        )

    async with httpx.AsyncClient(timeout=30.0) as fallback_client:
        return await _send_with_failover(
            fallback_client,
            prompt,
            max_attempts,
            allow_cache_store=not bypass_cache,
            messages=messages,
            temperature=temperature,
        )


def _should_bypass_cache(flag: bool | None, cache_control: str | None) -> bool:
    if flag:
        return True
    if cache_control and "no-cache" in cache_control.lower():
        return True
    return False


class AskRequest(BaseModel):
    prompt: str
    bypass_cache: bool | None = False


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = "zerodrop-auto"
    messages: list[ChatMessage]
    temperature: float | None = 0.7
    stream: bool | None = False
    bypass_cache: bool | None = False


class AddKeyRequest(BaseModel):
    provider: str
    api_key: str
    label: str | None = None
    rpm_limit: int | None = None


@app.get("/", response_class=HTMLResponse)
def dashboard():
    html_path = STATIC_DIR / "index.html"
    if html_path.exists():
        return html_path.read_text(encoding="utf-8")
    return "<h2>ZeroDrop API Gateway is online. Visit <a href='/docs'>/docs</a>.</h2>"


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": app.version,
        "cache_ready": semantic_cache is not None,
    }


@app.get("/api/telemetry")
async def telemetry(
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)
    return await build_telemetry_payload()


@app.post("/api/keys")
async def create_api_key(
    payload: AddKeyRequest,
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)

    provider = payload.provider.strip().lower()
    api_key = payload.api_key.strip()

    if provider not in {"gemini", "groq"}:
        raise HTTPException(status_code=400, detail="Provider must be 'gemini' or 'groq'.")
    if not api_key:
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    default_rpm = RPM_LIMIT if provider == "gemini" else GROQ_RPM_LIMIT
    rpm_limit = payload.rpm_limit if payload.rpm_limit and payload.rpm_limit > 0 else default_rpm
    label = payload.label.strip() if payload.label and payload.label.strip() else None

    try:
        created = await asyncio.to_thread(
            add_key,
            api_key,
            provider,
            rpm_limit,
            label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    await asyncio.to_thread(log_request, created["label"], 201, 0, "KEY_ADDED")
    await ws_manager.broadcast(await build_telemetry_payload())

    return {"status": "added", "key": created}


@app.delete("/api/keys/{key_id}")
async def remove_api_key(
    key_id: int,
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)

    removed = await asyncio.to_thread(delete_key, key_id)
    if not removed:
        raise HTTPException(status_code=404, detail="API key not found.")

    await asyncio.to_thread(log_request, removed["label"], 200, 0, "KEY_REMOVED")
    await ws_manager.broadcast(await build_telemetry_payload())

    return {"status": "deleted", "id": key_id, "label": removed["label"]}


@app.websocket("/ws/telemetry")
async def telemetry_websocket(
    websocket: WebSocket,
    token: str | None = Query(None),
):
    header_key = websocket.headers.get("x-proxy-key")
    auth_header = websocket.headers.get("authorization")
    bearer_token = None
    if auth_header and auth_header.lower().startswith("bearer "):
        bearer_token = auth_header.split(" ", 1)[1].strip()

    if not (_safe_key_match(token) or _safe_key_match(header_key) or _safe_key_match(bearer_token)):
        await websocket.accept()
        await websocket.close(code=1008, reason="Unauthorized")
        return

    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.send_json(await build_telemetry_payload())
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


@app.get("/status")
async def status(
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)
    keys = await asyncio.to_thread(rotator.get_pool_status)
    return {"models": {"gemini": GEMINI_MODEL, "groq": GROQ_MODEL}, "keys": keys}


@app.post("/v1/ask")
async def ask_ai(
    payload: AskRequest,
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
    cache_control: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)
    bypass = _should_bypass_cache(payload.bypass_cache, cache_control)
    return await _execute_prompt(payload.prompt, bypass_cache=bypass)


@app.post("/v1/chat/completions")
async def openai_chat_completions(
    payload: ChatCompletionRequest,
    x_proxy_key: str | None = Header(None),
    authorization: str | None = Header(None),
    cache_control: str | None = Header(None),
):
    verify_proxy_auth(x_proxy_key, authorization)

    if payload.stream:
        raise HTTPException(
            status_code=501,
            detail="Streaming (stream=true) is not yet supported in ZeroDrop v1.7.0.",
        )

    messages_list = [{"role": m.role, "content": m.content} for m in payload.messages]
    prompt_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in payload.messages)
    bypass = _should_bypass_cache(payload.bypass_cache, cache_control)

    result = await _execute_prompt(
        prompt_text,
        bypass_cache=bypass,
        messages=messages_list,
        temperature=payload.temperature,
    )
    reply_text = result["response"]

    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": payload.model or "zerodrop-auto",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": reply_text,
                },
                "finish_reason": "stop",
            }
        ],
        "usage": result["usage"],
        "zerodrop": {
            "provider": result["provider"],
            "routed_key": result["routed_key"],
            "latency_ms": result["latency_ms"],
        },
    }