# ZeroDrop

> A self-healing, multi-provider AI API gateway with predictive key rotation, semantic response caching, and a real-time telemetry dashboard.

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)
![Status](https://img.shields.io/badge/Status-Production%20Ready-brightgreen)
![License](https://img.shields.io/badge/License-MIT-green)

---

## Screenshots

### 1. Project Overview & Showcase
![ZeroDrop Showcase Banner](banner.png)

**ZeroDrop** is a self-healing, multi-provider API gateway built to eliminate `429 Too Many Requests` and upstream `5xx` downtime for AI and LLM applications. It combines dispatch-time key rotation, semantic response caching, multi-provider failover (Gemini -> Groq), and Fernet encryption inside a lightweight asynchronous FastAPI proxy.

### 2. Live Telemetry Dashboard
![Live Telemetry Dashboard](dashboard.png)

The real-time WebSocket-powered telemetry dashboard monitors gateway health at a glance. It tracks **Total Requests**, **429 Errors (0)**, **Cache Hit Rate**, and **Average Latency**, alongside a live RPM & Proactive Swap graph and status cards for every active, cooling-down, and standby API key.

### 3. Semantic Cache & Live Routing Logs
![Semantic Cache & Live Routing Logs](logs.png)

Powered by local `all-MiniLM-L6-v2` embeddings with a configurable cosine similarity threshold (default `0.72`), the semantic cache answers recurring or paraphrased queries in milliseconds with zero API cost. The live routing event stream logs every cache hit, proactive key swap, upstream `200 OK` response, and automatic failover in real time.

### 4. Encrypted Key Vault & Rate Limits
![Encrypted Key Vault](vault.png)

All upstream API keys are encrypted at rest using **Fernet AES-128** and masked in the UI and logs. From the Key Vault view, you can manage multi-provider keys (Gemini, Groq), monitor per-key RPM usage and cooldown timers, and configure the **Proactive Safety Buffer** threshold and automatic failover chain.

---

## Overview

Modern web and AI applications depend on external APIs (such as Google Gemini and Groq) that enforce strict **Requests Per Minute (RPM)**, **Tokens Per Minute (TPM)**, and **Requests Per Day (RPD)** limits. When an application relies on a single static API key, hitting a limit triggers `HTTP 429 Too Many Requests` errors or transient `503` overload failures and immediate downtime.

**ZeroDrop** sits between your application and external APIs as a local OpenAI-compatible reverse proxy (`Client App -> ZeroDrop -> External API`). It manages a pool of API keys, tracks usage proactively on dispatch, swaps keys **before** limits are breached, caches semantically similar prompts locally, and automatically fails over to a backup provider, delivering **zero failed requests**.

---

## Key Features

* **Proactive (Predictive) Rotation:** Reserves RPM slots on dispatch with a configurable safety buffer so concurrent bursts distribute evenly across keys before `429` errors occur.
* **Multi-Provider Failover (429 & 5xx):** Automatically rotates on `429` rate limits and fails over directly from Gemini (`gemini-3.5-flash-lite`) to Groq (`openai/gpt-oss-120b`) on upstream `5xx` or network errors.
* **Semantic Response Caching:** Uses local vector embeddings (`sentence-transformers`) and cosine similarity (`CACHE_THRESHOLD=0.72` default) to serve repeated or rephrased queries in ~1 ms with zero API quota consumed.
* **OpenAI-Compatible Endpoint:** Drop-in `/v1/chat/completions` support alongside `/v1/ask` and `/health` for seamless integration with voice assistants (like JARVIS) and standard OpenAI SDKs.
* **Real-Time Visual Dashboard:** Live WebSocket-powered telemetry UI showing key health (`ACTIVE`, `COOLDOWN`, `STANDBY`), latency metrics, and request routing logs.
* **Built-in Security:** Encrypts stored API keys at rest (Fernet AES), masks secrets in logs, and enforces constant-time `X-Proxy-Key` / `Bearer` token authentication.

---

## System Architecture

```mermaid
flowchart TD
    A[Client App Sends Request] --> B{Valid X-Proxy-Key / Bearer?}
    B -- No --> C[Return 401 Unauthorized]
    B -- Yes --> D[Generate Prompt Embedding]

    D --> E{Semantic Cache Hit >= Threshold?}
    E -- Yes --> F[Return Instant Cache Hit <10ms]
    E -- No --> G[Select Active Key & Reserve RPM Slot]

    G --> H{Active Key Available?}
    H -- Yes --> I[Forward to Primary API - Gemini]
    H -- No --> J[Return 503 Service Busy]

    I --> K{Response Status}
    K -- 200 OK --> L[Save to Semantic Cache]
    K -- 429 Rate Limit --> M[Mark Key on Cooldown & Swap Key]
    K -- 5xx / Network Error --> N[Fail Over to Backup Provider - Groq]

    M --> G
    N --> O{Groq 200 OK?}
    O -- Yes --> L
    O -- No --> J

    L --> P[Broadcast Live Telemetry via WebSocket]
    P --> Q[Return Response to Client]
```

---

## Quickstart

### 1. Configure Environment
```bash
git clone [https://github.com/hexpulse-cloud/ZeroDrop.git](https://github.com/hexpulse-cloud/ZeroDrop.git)
cd ZeroDrop
cp .env.example .env
```
Edit `.env` and add your `GEMINI_API_KEYS`, `GROQ_API_KEYS`, and a generated `FERNET_MASTER_KEY`.

### 2. Run with Docker (Recommended)
```bash
docker compose up -d --build
```
Verify the gateway is healthy and open the live dashboard at **`http://127.0.0.1:8000`**:
```bash
curl [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
```

### 3. API Usage

**OpenAI-Compatible Chat Completions (`POST /v1/chat/completions`):**
```bash
curl -X POST [http://127.0.0.1:8000/v1/chat/completions](http://127.0.0.1:8000/v1/chat/completions) \
  -H "Authorization: Bearer zerodrop-secret-123" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "zerodrop-auto",
    "messages": [{"role": "user", "content": "Explain semantic caching in one sentence."}]
  }'
```

**Simple Prompt Endpoint (`POST /v1/ask`):**
```bash
curl -X POST [http://127.0.0.1:8000/v1/ask](http://127.0.0.1:8000/v1/ask) \
  -H "X-Proxy-Key: zerodrop-secret-123" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Explain semantic caching in one sentence."}'
```

### 4. Run the Stress & Cache Demo
```bash
python -u demo_stress.py
```

---

## Verified Benchmark (`v1.5.2` — Run ID: 9447)

| Metric | Result |
| :--- | :--- |
| **Total Requests Sent** | 15 (10 concurrent burst + 5 repeated semantic cache queries) |
| **Succeeded / Dropped** | **15 / 15 succeeded (0 dropped)** |
| **Key Distribution (Phase 1)** | `Gemini-Key-1` (4), `Gemini-Key-2` (4), `Gemini-Key-3` (2) |
| **Semantic Cache Hits (Phase 2)** | **5 / 5 hits — 1 ms avg latency** (1–2 ms range) |
| **Total Stress Test Duration** | 14.78 s |

---

## Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Backend Proxy** | Python, FastAPI, `httpx` | High-speed asynchronous reverse proxy with pooled HTTP connections |
| **State & Storage** | SQLite | Persistent key pool, usage metrics, cooldowns, and request logs |
| **Semantic Cache** | `sentence-transformers`, NumPy | Local embeddings (`all-MiniLM-L6-v2`) & cosine similarity |
| **Live Dashboard** | FastAPI WebSockets, HTML/CSS/JS | Real-time key status cards, timers, and routing logs |
| **Security** | `cryptography` (Fernet), `.env` | AES key encryption at rest & master proxy authentication |
| **Deployment** | Docker, Docker Compose | One-command containerized deployment |

---

## Project Structure

```text
ZeroDrop/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI server, lifespan, WebSocket telemetry & proxy endpoints
│   ├── rotator.py           # Predictive rotation & cooldown engine
│   ├── cache.py             # Local semantic response caching module
│   ├── database.py          # SQLite schema & encrypted key storage
│   ├── security.py          # Fernet AES encryption utilities
│   └── static/
│       ├── index.html       # Live telemetry dashboard UI
│       └── hexpulse-logo.jpg
├── tests/
│   └── stress_test.py       # Async failover & stress-test script
├── demo_stress.py           # 2-phase concurrent burst & semantic cache demo
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example             # Environment variable template
├── .dockerignore
├── .gitignore
├── LICENSE
└── README.md
```

---

## Development Roadmap

- [x] **Phase 1:** Architecture design, flowchart, and repository setup
- [x] **Phase 2:** Core FastAPI reverse proxy, SQLite key store, and `429` failover
- [x] **Phase 3:** Proactive sliding-window rotation, dispatch slot reservation, and Fernet encryption
- [x] **Phase 4:** WebSocket real-time telemetry dashboard
- [x] **Phase 5:** Semantic response caching with local embeddings
- [x] **Phase 6:** Multi-provider failover (Gemini & Groq `5xx`), OpenAI-compatible API, stress-test suite, and Docker packaging

---

## Author

**Hari Kumaran T N**
B.Sc. Artificial Intelligence & Machine Learning
[GitHub](https://github.com/harikumarannagaraj128-lab) | [LinkedIn](https://www.linkedin.com/in/hari1227)

## License

This project is licensed under the MIT License.