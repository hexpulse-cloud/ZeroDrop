<p align="center">
  <img src="banner.png" alt="ZeroDrop API Gateway Banner" width="100%" />
</p>

<h1 align="center">ZeroDrop — Self-Healing Multi-Provider AI API Gateway</h1>

<p align="center">
  <strong>Zero 429 drops. Proactive key rotation. Local semantic caching. Live encrypted Key Vault.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v1.5.3-22d3ee?style=flat-square" alt="Version v1.5.3" />
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/FastAPI-Async-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker Ready" />
  <img src="https://img.shields.io/badge/License-MIT-f43f5e?style=flat-square" alt="MIT License" />
</p>

---

**ZeroDrop** is an open-source, self-healing LLM API gateway and local semantic cache built with **FastAPI**, **SQLite**, and **WebSockets**. It sits between your applications and upstream AI providers (**Google Gemini** + **Groq Cloud**), eliminating `429 Too Many Requests` failures and upstream `5xx` outages through dispatch-time key rotation, automatic cross-provider failover, and sub-5ms semantic cache hits.

---

## Live Telemetry Dashboard

Real-time WebSocket monitoring (`/ws/telemetry`) with live traffic charts, sliding-window RPM gauges, an encrypted **Key Vault** modal, and a streaming routing log.

![ZeroDrop Telemetry Overview](dashboard.png)

| Key Vault & Live Pool Management | Live Routing Logs & Semantic Cache |
| :---: | :---: |
| ![ZeroDrop Key Vault](vault.png) | ![ZeroDrop Live Routing Logs](logs.png) |

---

## Key Features

- **Proactive Dispatch-Time Key Rotation:** Reserves rate-limit slots on dispatch and preemptively rotates keys before reaching upstream RPM limits (configurable `SAFETY_BUFFER` and 60s sliding-window cooldowns).
- **Multi-Provider Failover (Gemini → Groq):** Automatically retries `429` bursts across healthy keys and fails over to Groq Cloud (`llama-3.3-70b-versatile` or custom model) on upstream `5xx` or network errors.
- **Local Semantic Cache:** Matches semantically similar prompts locally using cosine similarity (`CACHE_THRESHOLD=0.72`), serving repeated or paraphrased queries in **1–5ms** with zero upstream token cost.
- **Dashboard Key Vault (v1.5.3):** Add, inspect (masked), and delete Gemini or Groq keys directly from the browser via the **+ Add API Key** modal—Fernet-encrypted at rest and activated immediately without restarting the server.
- **OpenAI-Compatible API:** Drop-in `/v1/chat/completions` endpoint alongside `/v1/ask`, secured with constant-time `X-Proxy-Key` or `Authorization: Bearer` validation.
- **Real-Time WebSocket Telemetry:** Live event broadcasting for `200_OK`, `CACHE_HIT`, `FAILOVER_GROQ`, `RATE_LIMIT_SWAP`, `UPSTREAM_5XX_FAILOVER`, `KEY_ADDED`, and `KEY_REMOVED`.

---

## Architecture

```mermaid
flowchart LR
    Client["Client App / OpenAI SDK"] -->|X-Proxy-Key / Bearer| Gateway["ZeroDrop Gateway (FastAPI)"]
    Gateway --> Cache{"Semantic Cache<br/>(Cosine >= 0.72)"}
    Cache -->|Hit 1-5ms| Client
    Cache -->|Miss| Rotator["ProactiveRotator<br/>(Safety Buffer + Cooldowns)"]
    Rotator -->|Primary Pool| Gemini["Google Gemini API"]
    Rotator -->|429 / 5xx Failover| Groq["Groq Cloud API"]
    Gateway <--> Vault[("SQLite + Fernet Vault<br/>(zerodrop.db)")]
    Gateway -->|WebSocket /ws/telemetry| Dashboard["Live Telemetry & Key Vault UI"]
```

---

## Quickstart

### 1. Clone & Configure Environment

```bash
git clone [https://github.com/hexpulse-cloud/ZeroDrop.git](https://github.com/hexpulse-cloud/ZeroDrop.git)
cd ZeroDrop
cp .env.example .env
```

Edit `.env` with your proxy key, Fernet encryption key, and initial upstream API keys:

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
python -m uvicorn app.main:app --reload
```

### 3. Run with Docker Compose

```bash
docker compose up --build -d
```

Open the live dashboard at **`http://127.0.0.1:8000`** or explore interactive API docs at **`http://127.0.0.1:8000/docs`**.

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PROXY_MASTER_KEY` | `zerodrop-secret-123` | Master auth key for `X-Proxy-Key` / `Authorization: Bearer` |
| `GEMINI_API_KEYS` | *(empty)* | Comma-separated initial Google Gemini API keys |
| `GROQ_API_KEYS` | *(empty)* | Comma-separated initial Groq failover API keys |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Upstream Gemini model ID |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Upstream Groq fallback model ID |
| `RPM_LIMIT` | `5` | Per-key requests-per-minute limit for Gemini keys |
| `GROQ_RPM_LIMIT` | `30` | Per-key requests-per-minute limit for Groq keys |
| `SAFETY_BUFFER` | `1` | Preemptive swap headroom subtracted from `RPM_LIMIT` |
| `CACHE_THRESHOLD` | `0.72` | Cosine similarity threshold for semantic cache hits |

> Additional Gemini and Groq keys can be added or removed at runtime from the **Key Vault** tab or via `/api/keys`.

---

## API Reference

### Endpoints

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | No | Live Telemetry Dashboard & Key Vault UI |
| `GET` | `/health` | No | Service health, active keys, and cache status |
| `GET` | `/status` | No | Active models and live key pool state |
| `GET` | `/api/telemetry` | No | JSON telemetry snapshot (KPIs, keys, logs) |
| `WS` | `/ws/telemetry` | No | Real-time telemetry WebSocket stream |
| `POST` | `/api/keys` | Local | Encrypt and add a Gemini or Groq key live |
| `DELETE` | `/api/keys/{key_id}` | Local | Remove an API key from the vault live |
| `POST` | `/v1/ask` | Yes | Direct prompt completion with failover & cache |
| `POST` | `/v1/chat/completions` | Yes | OpenAI-compatible Chat Completions endpoint |

### OpenAI SDK Example (Python)

```python
from openai import OpenAI

client = OpenAI(
    base_url="[http://127.0.0.1:8000/v1](http://127.0.0.1:8000/v1)",
    api_key="zerodrop-secret-123",
)

response = client.chat.completions.create(
    model="zerodrop-auto",
    messages=[{"role": "user", "content": "Explain circuit breakers in one sentence."}],
)

print(response.choices[0].message.content)
```

### Direct `/v1/ask` Example (cURL)

```bash
curl -X POST [http://127.0.0.1:8000/v1/ask](http://127.0.0.1:8000/v1/ask) \
  -H "Content-Type: application/json" \
  -H "X-Proxy-Key: zerodrop-secret-123" \
  -d '{"prompt": "Reply with OK in 2 words."}'
```

### Manage Keys via API

```bash
# Add a key dynamically to the encrypted vault
curl -X POST [http://127.0.0.1:8000/api/keys](http://127.0.0.1:8000/api/keys) \
  -H "Content-Type: application/json" \
  -d '{"provider": "gemini", "label": "Gemini-Key-New", "api_key": "YOUR_API_KEY", "rpm_limit": 5}'

# Remove a key by ID
curl -X DELETE [http://127.0.0.1:8000/api/keys/1](http://127.0.0.1:8000/api/keys/1)
```

---

## Benchmarks & Stress Testing

Run the bundled concurrency and semantic cache benchmark:

```bash
python demo_stress.py
```

**Verified Stress Test Results (`Run ID 9447` — `stress_test_report.txt`):**

| Phase | Workload | Success Rate | 429 / Dropped | Key Behavior |
| :--- | :--- | :---: | :---: | :--- |
| **Phase 1 — Burst Traffic** | Concurrent prompt wave across 3 Gemini keys | **100%** | **0** | Dispatch-time slot reservation spread load cleanly with zero rate-limit failures |
| **Phase 2 — Paraphrased Burst** | Semantically equivalent follow-up queries | **100%** | **0** | Served directly from `Semantic-Cache` at **~1ms** average latency |
| **Overall** | **15 / 15 requests** | **100%** | **0** | Zero downtime across concurrent load and cache retrieval |

---

## Project Structure

```text
ZeroDrop/
├── app/
│   ├── main.py             # FastAPI gateway, /v1/* & /api/keys routes, WebSocket telemetry
│   ├── rotator.py          # ProactiveRotator sliding-window load balancer & cooldowns
│   ├── database.py         # SQLite schema, encrypted key vault CRUD, request logging
│   ├── security.py         # Fernet encryption/decryption and SHA-256 key hashing
│   ├── cache.py            # Local embedding semantic cache
│   └── static/
│       ├── index.html      # Live Telemetry Dashboard & Key Vault UI
│       └── hexpulse-logo.jpg
├── tests/                  # Automated test suite
├── demo_stress.py          # Concurrent burst & semantic cache benchmark script
├── stress_test_report.txt  # Saved benchmark output
├── Dockerfile              # Container build definition
├── docker-compose.yml      # Single-command container deployment
├── .env.example            # Environment configuration template
└── requirements.txt        # Python dependencies
```

---

## License

Released under the [MIT License](LICENSE). Built by **HexPulse Cloud**.