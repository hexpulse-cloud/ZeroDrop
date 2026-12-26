# ZeroDrop

**A self-healing, multi-provider API gateway with predictive key rotation, semantic response caching, and a real-time telemetry dashboard.**

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Async%20Proxy-009688?logo=fastapi&logoColor=white)
![Status](https://img.shields.io/badge/Status-Production%20Ready-brightgreen)
![License](https://img.shields.io/badge/License-MIT-green)

---
## Screenshots

### 1. Project Overview & Showcase
![ZeroDrop Showcase Banner](banner.png)

**ZeroDrop** is a self-healing, multi-provider API gateway built to eliminate `429 Too Many Requests` downtime for AI and LLM applications. It combines proactive key rotation, semantic response caching, multi-provider failover, and Fernet encryption inside a lightweight asynchronous FastAPI proxy.

---

### 2. Live Telemetry Dashboard
![Live Telemetry Dashboard](dashboard.png)

The real-time WebSocket-powered telemetry dashboard monitors gateway health at a glance. It tracks **Total Requests**, **429 Errors (0)**, **Cache Hit Rate**, and **Average Latency**, alongside a live RPM & Proactive Swap graph and status cards for every active, cooling-down, and standby API key.

---

### 3. Semantic Cache & Live Routing Logs
![Semantic Cache & Event Stream](logs.png)

Powered by local `all-MiniLM-L6-v2` embeddings with a `0.90` cosine similarity threshold, the semantic cache answers repeated or rephrased prompts in milliseconds with **zero API quota used**. The live event stream logs every cache hit, proactive key swap, upstream `200 OK` response, and automatic failover in real time.

---

### 4. Encrypted Key Vault & Rate Limits
![Encrypted Key Vault](vault.png)

All stored API keys are encrypted at rest using **Fernet AES-128** and masked in the UI and logs. From the Key Vault, you can manage multi-provider keys (Gemini, Groq, OpenRouter), monitor per-key RPM usage and cooldown timers, and configure the **Proactive Safety Buffer** threshold and automatic failover chain.

## Overview

Modern web and AI applications depend on external APIs (such as Google Gemini, Groq, and OpenRouter) that enforce strict **RPM (Requests Per Minute)**, **TPM (Tokens Per Minute)**, and **RPD (Requests Per Day)** limits. When an application relies on a single static API key, hitting a limit triggers HTTP `429 Too Many Requests` errors and immediate downtime.

**ZeroDrop** sits between your application and external APIs as a local reverse proxy (`Client App → ZeroDrop → External APIs`). Instead of waiting for requests to fail, it tracks usage proactively, swaps keys *before* limits are reached, caches semantically similar prompts locally, and automatically fails over to backup providers—delivering **zero failed requests**.

---

## Key Features

- **Proactive (Predictive) Rotation:** Combines a local sliding-window rate counter with real-time `X-RateLimit-Remaining` header inspection to park keys in cooldown *before* a `429` error occurs.
- **Semantic Response Caching:** Uses local vector embeddings (`sentence-transformers`) and cosine similarity (`> 0.90`) to answer rephrased or repeated queries in milliseconds with **zero API quota consumed**.
- **Multi-Provider Failover:** Automatically translates and routes traffic to secondary backup providers (e.g., Gemini → Groq → OpenRouter) if all primary keys are cooling down.
- **Real-Time Visual Dashboard:** Live WebSocket-powered telemetry UI showing key health (`Active`, `Cooldown`, `Dead`), ticking cooldown timers, cache hit rates, and routing logs.
- **Built-In Security:** Encrypts stored API keys at rest (Fernet AES), masks secrets in logs, and enforces master `X-Proxy-Key` authentication.

---

## System Architecture

```mermaid
flowchart TD
    A([Client App Sends Request]) --> B{Valid X-Proxy-Key?}
    B -- No --> C([Return 401 Unauthorized])
    B -- Yes --> D[Generate Prompt Embedding]

    D --> E{Semantic Cache Hit?<br/>Similarity > 0.90}
    E -- Yes --> F[Update Dashboard: Cache Hit +1]
    F --> G([Return Cached Response<br/>0 API Quota Used])

    E -- No --> H[Check Active Key Pool<br/>SQLite / Redis]
    H --> I{Active Key Below<br/>Safety Threshold?}

    I -- Yes --> J[Forward to Primary API]
    I -- No --> K{Backup Provider Available?}
    K -- Yes --> L[Route to Backup Provider]
    K -- No --> M([Return 503 Service Busy])

    J --> N{Response Status}
    L --> N

    N -- 200 OK --> O{Headers Warn<br/>Remaining <= Buffer?}
    O -- Yes --> P[Proactively Park Key & Swap Pointer]
    O -- No --> Q[Keep Key Active]

    P --> R[Save to Semantic Cache]
    Q --> R
    R --> S[Broadcast Live Telemetry via WebSocket]
    S --> T([Return Response to Client])

    N -- 429 Rate Limit --> U[Mark Key on Cooldown<br/>Fallback Safety Net]
    U --> V[Broadcast Swap Event]
    V --> H
```

---

## Tech Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Backend & Proxy** | Python, FastAPI, `httpx` | High-speed asynchronous reverse proxy |
| **State & Storage** | SQLite / Redis | Persistent key pool, usage metrics, cooldowns |
| **Semantic Cache** | `sentence-transformers`, `numpy` | Local embeddings (`all-MiniLM-L6-v2`) & cosine similarity |
| **Live Dashboard** | FastAPI WebSockets, HTML/CSS/JS | Real-time key status cards, timers & logs |
| **Security** | `cryptography` (Fernet), `.env` | Key encryption at rest & master header auth |

---

## Planned Project Structure

```text
ZeroDrop/
├── app/
│   ├── main.py              # FastAPI server & proxy endpoints
│   ├── rotator.py           # Predictive rotation & 429 failover engine
│   ├── cache.py             # Semantic response caching module
│   ├── database.py          # SQLite schema & encrypted key storage
│   └── websocket.py         # Real-time telemetry broadcaster
├── static/
│   └── index.html           # Live monitoring dashboard
├── tests/
│   └── stress_test.py  # Automated traffic & failover test script
├── .env.example             # Environment variable template
├── requirements.txt
└── README.md
```

---

## Development Roadmap

- [x] **Phase 0:** Architecture design, flowchart, and repository setup
- [x] **Phase 1:** Core FastAPI reverse proxy, SQLite key store, and `429` failover
- [x] **Phase 2:** Proactive sliding-window rotation, header inspection, and Fernet encryption
- [x] **Phase 3:** WebSocket real-time telemetry dashboard
- [x] **Phase 4:** Semantic response caching with local embeddings
- [x] **Phase 5:** Multi-provider failover (Gemini → Groq), stress-test suite, and Docker packaging

---

## Author

**Hari Kumaran T N**  
B.Sc. Artificial Intelligence & Machine Learning  
[GitHub](https://github.com/harikumarannagaraj128-lab) · [LinkedIn](https://www.linkedin.com/in/hari1227)

## License

This project is licensed under the MIT License.
