<p align="center">
  <img src="banner.png" alt="ZeroDrop API Gateway Banner" width="100%" />
</p>

<h1 align="center">ZeroDrop — Self-Healing Multi-Provider AI API Gateway</h1>

<p align="center">
  <strong>Zero 429 drops. Atomic key rotation. Dual-backend semantic caching. Hardened encrypted Key Vault.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v1.7.0-22d3ee?style=flat-square" alt="Version v1.7.0" />
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/FastAPI-Async-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/SQLite-WAL%20Atomic-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite WAL" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Ready" />
  <img src="https://img.shields.io/badge/License-MIT-f43f5e?style=flat-square" alt="MIT License" />
</p>

---

**ZeroDrop** is an open-source, self-healing LLM API gateway and local semantic cache built with **FastAPI**, **SQLite (WAL mode)**, and **WebSockets**. It sits between your applications and upstream AI providers (**Google Gemini** + **Groq Cloud**), eliminating `429 Too Many Requests` failures and upstream `5xx` outages through atomic dispatch-time key rotation, automatic cross-provider failover, and sub-5ms local cache hits.

---

## Live Telemetry Dashboard

Real-time WebSocket monitoring (`/ws/telemetry`) with live traffic charts, sliding-window RPM gauges, a session-locked **Key Vault** modal with a **🔒 Lock** control, and a streaming routing log.

![ZeroDrop Telemetry Overview](dashboard.png)

| Key Vault & Live Pool Management | Live Routing Logs & Semantic Cache |
| :---: | :---: |
| ![ZeroDrop Key Vault](vault.png) | ![ZeroDrop Live Routing Logs](logs.png) |

---

## Key Features

- **Atomic Proactive Key Rotation (`v1.7.0`):** Selects the least-used eligible key and reserves its sliding-window slot inside a single SQLite `BEGIN IMMEDIATE` transaction (`acquire_key()`), eliminating race conditions under concurrent bursts and multi-worker setups.
- **Multi-Provider Failover (Gemini → Groq):** Automatically retries `429` bursts across healthy keys and fails over to Groq Cloud (`llama-3.3-70b-versatile` or custom model) on upstream `5xx` or network errors with exponential backoff.
- **Dual-Backend Semantic Cache (`v1.7.0`):**
  - Uses **`all-MiniLM-L6-v2`** (`sentence-transformers`) when installed (`CACHE_BACKEND=auto` or `embeddings`).
  - Automatically falls back to a zero-GPU, vectorized NumPy **lexical n-gram cosine similarity** engine (`CACHE_BACKEND=lexical`).
  - Includes an exact-match fast path, a short-prompt collision safeguard (`< 12` chars require exact match), TTL expiration (`CACHE_TTL_SECONDS`), bounded eviction (`CACHE_MAX_ENTRIES`), and per-request bypass (`bypass_cache: true` or `Cache-Control: no-cache`).
- **Hardened Auth & Encrypted Key Vault:** Enforces a non-default `PROXY_MASTER_KEY` at startup (refusing to boot if missing or left at `zerodrop-secret-123`), validates all API and WebSocket routes with constant-time `hmac.compare_digest`, encrypts stored keys at rest with **Fernet**, and gates the browser UI behind a `sessionStorage` unlock modal and **🔒 Lock** button.
- **OpenAI-Compatible API (`/v1/chat/completions`):** Preserves structured `messages` (maps `system` → `systemInstruction` and `assistant` → `model` for Gemini; passes roles directly to Groq), forwards `temperature`, reports real upstream token counts (`usageMetadata` / `usage`), and explicitly returns `501 Not Implemented` for `stream=true`.
- **SQLite WAL & Async Offloading:** Runs SQLite in Write-Ahead Logging (`WAL`) mode with `busy_timeout` and offloads blocking database/cache operations via `asyncio.to_thread()` to keep the FastAPI event loop responsive.
- **Real-Time WebSocket Telemetry:** Live event broadcasting for `200_OK`, `CACHE_HIT`, `FAILOVER_GROQ`, `RATE_LIMIT_SWAP`, `UPSTREAM_5XX_FAILOVER`, `KEY_ADDED`, and `KEY_REMOVED`.

---

## Architecture

```mermaid
flowchart LR
    Client["Client App / OpenAI SDK"] -->|X-Proxy-Key / Bearer| Auth["Auth Gate<br/>(Constant-Time Master Key)"]
    Auth --> Gateway["ZeroDrop Gateway (FastAPI)"]
    Gateway --> Cache{"Dual-Backend Cache<br/>(MiniLM / Lexical >= 0.90 + TTL)"}
    Cache -->|Hit 1-5ms| Client
    Cache -->|Miss / Bypass| Rotator["ProactiveRotator<br/>(Atomic BEGIN IMMEDIATE)"]
    Rotator -->|Primary Pool| Gemini["Google Gemini API"]
    Rotator -->|429 / 5xx Failover| Groq["Groq Cloud API"]
    Gateway <--> Vault[("SQLite WAL + Fernet Vault<br/>(zerodrop.db)")]
    Gateway -->|Authenticated WS /ws/telemetry| Dashboard["Live Telemetry & Key Vault UI"]
```

---

## Quickstart

### 1. Clone & Configure Environment

```bash
git clone [https://github.com/hexpulse-cloud/ZeroDrop.git](https://github.com/hexpulse-cloud/ZeroDrop.git)
cd ZeroDrop
cp .env.example .env
```

Edit `.env` with a strong unique `PROXY_MASTER_KEY`, a generated `FERNET_MASTER_KEY`, and your initial upstream API keys:

```bash
# Generate a Fernet encryption key
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 2. Run Locally (Python / Uvicorn)

```bash
python -m venv venv
# Windows (PowerShell)
.\venv\Scripts\Activate.ps1
# Linux / macOS
source venv/bin/activate

pip install -r requirements.txt
# Optional: enable transformer embeddings (all-MiniLM-L6-v2) instead of lexical fallback
# pip install sentence-transformers

python -m uvicorn app.main:app --reload
```

### 3. Run with Docker Compose

```bash
docker compose up --build -d
```

Open the live dashboard at **`http://127.0.0.1:8000`** (unlock with your `PROXY_MASTER_KEY`) or explore interactive API docs at **`http://127.0.0.1:8000/docs`**.

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PROXY_MASTER_KEY` | *(required)* | Master auth secret for `X-Proxy-Key` / `Authorization: Bearer`. Startup fails if unset or `zerodrop-secret-123`. |
| `FERNET_MASTER_KEY` | *(required)* | Base64 Fernet key used to encrypt/decrypt upstream API keys in SQLite |
| `GEMINI_API_KEYS` | *(empty)* | Comma-separated initial Google Gemini API keys |
| `GROQ_API_KEYS` | *(empty)* | Comma-separated initial Groq failover API keys |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Upstream Gemini model ID |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Upstream Groq fallback model ID |
| `RPM_LIMIT` | `5` | Per-key requests-per-minute limit for Gemini keys |
| `GROQ_RPM_LIMIT` | `30` | Per-key requests-per-minute limit for Groq keys |
| `SAFETY_BUFFER` | `1` | Preemptive swap headroom subtracted from `RPM_LIMIT` |
| `CACHE_BACKEND` | `auto` | Cache vectorizer: `auto` (MiniLM if installed, else lexical), `embeddings`, or `lexical` |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | SentenceTransformer model ID when `embeddings` backend is active |
| `CACHE_THRESHOLD` | `0.90` | Cosine similarity threshold for semantic cache hits |
| `CACHE_TTL_SECONDS` | `86400` | Cache entry expiration window in seconds (24 hours) |
| `CACHE_MAX_ENTRIES` | `2000` | Maximum cached prompt-response pairs retained before LRU/oldest eviction |

> Additional Gemini and Groq keys can be added or removed at runtime from the **Key Vault** tab or via `/api/keys`.

---

## Security Model

- **Zero Default Credentials:** ZeroDrop refuses to start if `PROXY_MASTER_KEY` is missing or left as the sample value `zerodrop-secret-123`.
- **Constant-Time Verification:** All protected REST endpoints and WebSocket connections compare tokens using `hmac.compare_digest` to prevent timing attacks.
- **At-Rest Key Encryption:** Upstream Gemini and Groq keys are encrypted with Fernet before hitting `zerodrop.db` and are always returned masked in telemetry responses.
- **Session-Scoped Dashboard:** The UI stores your unlock key only in browser `sessionStorage` and provides a one-click **🔒 Lock** button to clear the session immediately.

---

## API Reference

### Endpoints

| Method | Endpoint | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/` | Dashboard Modal | Live Telemetry Dashboard & Key Vault UI |
| `GET` | `/health` | Public | Liveness check (`status`, `version`, `cache_ready`) |
| `GET` | `/status` | Required | Active models and live key pool state |
| `GET` | `/api/telemetry` | Required | JSON telemetry snapshot (KPIs, keys, recent logs) |
| `WS` | `/ws/telemetry` | Required | Real-time 1s telemetry WebSocket stream |
| `POST` | `/api/keys` | Required | Encrypt and add a Gemini or Groq key live |
| `DELETE` | `/api/keys/{key_id}` | Required | Remove an API key from the vault live |
| `POST` | `/v1/ask` | Required | Direct prompt completion with failover & cache |
| `POST` | `/v1/chat/completions` | Required | OpenAI-compatible Chat Completions endpoint |

### OpenAI SDK Example (Python)

```python
from openai import OpenAI

client = OpenAI(
    base_url="[http://127.0.0.1:8000/v1](http://127.0.0.1:8000/v1)",
    api_key="your-strong-unique-secret",
)

response = client.chat.completions.create(
    model="zerodrop-auto",
    temperature=0.7,
    messages=[
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Explain circuit breakers in one sentence."},
    ],
)

print(response.choices[0].message.content)
print("Usage:", response.usage)
```

### Direct `/v1/ask` Example (cURL)

```bash
curl -X POST [http://127.0.0.1:8000/v1/ask](http://127.0.0.1:8000/v1/ask) \
  -H "Content-Type: application/json" \
  -H "X-Proxy-Key: your-strong-unique-secret" \
  -d '{"prompt": "Reply with OK in 2 words.", "bypass_cache": false}'
```

### Manage Keys via API

```bash
# Add a key dynamically to the encrypted vault
curl -X POST [http://127.0.0.1:8000/api/keys](http://127.0.0.1:8000/api/keys) \
  -H "Content-Type: application/json" \
  -H "X-Proxy-Key: your-strong-unique-secret" \
  -d '{"provider": "gemini", "label": "Gemini-Key-New", "api_key": "YOUR_API_KEY", "rpm_limit": 5}'

# Remove a key by ID
curl -X DELETE [http://127.0.0.1:8000/api/keys/1](http://127.0.0.1:8000/api/keys/1) \
  -H "X-Proxy-Key: your-strong-unique-secret"
```

---

## Testing & Benchmarks

### Automated Concurrency Test (`v1.7.0`)

Verify atomic key slot reservation under 20 simultaneous threads:

```bash
python -m pytest tests/test_rotator_concurrency.py -v
```

### Stress Test Benchmark

Run the bundled concurrency and semantic cache benchmark:

```bash
python demo_stress.py
```

**Verified Stress Test Results (`Run ID 9447` — `stress_test_report.txt`):**

| Phase | Workload | Success Rate | 429 / Dropped | Key Behavior |
| :--- | :--- | :---: | :---: | :--- |
| **Phase 1 — Burst Traffic** | Concurrent prompt wave across 3 Gemini keys | **100%** | **0** | Atomic slot reservation spread load cleanly with zero rate-limit failures |
| **Phase 2 — Paraphrased Burst** | Semantically equivalent follow-up queries | **100%** | **0** | Served directly from `Semantic-Cache` at **~1ms** average latency |
| **Overall** | **15 / 15 requests** | **100%** | **0** | Zero downtime across concurrent load and cache retrieval |

---

## Project Structure

```text
ZeroDrop/
├── app/
│   ├── main.py                       # FastAPI gateway, /v1/* & /api/keys routes, WebSocket telemetry
│   ├── rotator.py                    # ProactiveRotator atomic key reservation & cooldowns
│   ├── database.py                   # SQLite WAL schema, encrypted key vault CRUD, request logging
│   ├── security.py                   # Fernet encryption/decryption and SHA-256 key hashing
│   ├── cache.py                      # Dual-backend semantic cache (MiniLM + lexical fallback + TTL)
│   └── static/
│       ├── index.html                # Live Telemetry Dashboard, Lock Modal & Key Vault UI
│       └── hexpulse-logo.jpg
├── tests/
│   ├── test_rotator_concurrency.py   # 20-thread atomic key reservation test
│   └── stress_test.py                # Load testing utilities
├── demo_stress.py                    # Concurrent burst & semantic cache benchmark script
├── stress_test_report.txt            # Saved benchmark output
├── Dockerfile                        # Container build definition
├── docker-compose.yml                # Single-command container deployment
├── .env.example                      # Environment configuration template
└── requirements.txt                  # Python dependencies
```

---

## Roadmap (`v2.0`)

- Per-client API keys with expiration, revocation, and role-based permissions
- First-frame WebSocket authentication (removing query-parameter tokens)
- Server-Sent Events (`stream=true`) support for `/v1/chat/completions`
- Optional PostgreSQL + Redis backend for multi-node deployments

---

## License

Released under the [MIT License](LICENSE). Built by **HexPulse Cloud**.