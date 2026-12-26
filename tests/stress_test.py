import asyncio
import os
import statistics
import time
import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("ZERODROP_URL", "http://127.0.0.1:8000/v1/ask")
PROXY_KEY = os.getenv("PROXY_MASTER_KEY", "zerodrop-secret-123")

# Distinct prompts to bypass Semantic-Cache and force real key rotation / Groq failover
UNIQUE_PROMPTS = [
    "Why is the sky blue?",
    "List 3 moons of Jupiter.",
    "Who painted the Mona Lisa?",
    "How many bones are in a human hand?",
    "What is the boiling point of nitrogen?",
    "Name the capital city of Iceland.",
    "Which metal is liquid at room temperature?",
    "Translate good morning into Japanese.",
    "What year did Apollo 11 land?",
    "Give the chemical formula for table salt.",
    "What is the speed of light in vacuum?",
    "Name the largest desert on Earth.",
    "Who wrote the novel 1984?",
    "What is the powerhouse of the cell?",
    "How many planets are in the solar system?",
    "What language is spoken in Brazil?",
    "Define photosynthesis in 6 words.",
    "What is the tallest mountain in Africa?",
    "Name the hardest natural mineral.",
    "Who discovered penicillin?",
]

# Repeat prompts to verify Semantic-Cache hits
CACHE_PROMPTS = [
    "Why is the sky blue?",
    "Name the capital city of Iceland.",
    "What is the powerhouse of the cell?",
    "Who painted the Mona Lisa?",
    "What year did Apollo 11 land?",
]


async def send_request(client: httpx.AsyncClient, idx: int, prompt: str, sem: asyncio.Semaphore):
    headers = {"Content-Type": "application/json", "X-Proxy-Key": PROXY_KEY}
    async with sem:
        start = time.perf_counter()
        try:
            res = await client.post(BASE_URL, headers=headers, json={"prompt": prompt})
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            if res.status_code == 200:
                data = res.json()
                return {
                    "idx": idx,
                    "status": 200,
                    "provider": data.get("provider", "UNKNOWN"),
                    "key": data.get("routed_key", "UNKNOWN"),
                    "latency_ms": elapsed_ms,
                }
            return {"idx": idx, "status": res.status_code, "provider": "ERR", "key": "-", "latency_ms": elapsed_ms}
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return {"idx": idx, "status": 0, "provider": f"EXC:{type(exc).__name__}", "key": "-", "latency_ms": elapsed_ms}


async def run_stress_test(concurrency: int = 5):
    prompts = UNIQUE_PROMPTS + CACHE_PROMPTS
    sem = asyncio.Semaphore(concurrency)

    print(f"Starting ZeroDrop stress test: {len(prompts)} requests (concurrency={concurrency})...")
    t0 = time.perf_counter()

    async with httpx.AsyncClient(timeout=45.0) as client:
        tasks = [send_request(client, i + 1, p, sem) for i, p in enumerate(prompts)]
        results = await asyncio.gather(*tasks)

    total_sec = time.perf_counter() - t0
    latencies = [r["latency_ms"] for r in results if r["status"] == 200]
    ok_count = sum(1 for r in results if r["status"] == 200)
    err_429 = sum(1 for r in results if r["status"] == 429)
    err_503 = sum(1 for r in results if r["status"] == 503)
    gemini_hits = sum(1 for r in results if r["provider"] == "GEMINI")
    groq_hits = sum(1 for r in results if r["provider"] == "GROQ")
    cache_hits = sum(1 for r in results if r["provider"] == "CACHE")

    for r in sorted(results, key=lambda x: x["idx"]):
        print(f"[{r['idx']:02d}/{len(prompts)}] HTTP {r['status']} | {r['provider']:<6} | {r['key']:<16} | {r['latency_ms']}ms")

    avg_lat = int(statistics.mean(latencies)) if latencies else 0
    p95_lat = int(sorted(latencies)[int(len(latencies) * 0.95) - 1]) if latencies else 0

    print("\n================ ZERODROP STRESS TEST REPORT ================")
    print(f"Total Requests : {len(prompts)} ({total_sec:.2f}s)")
    print(f"Success (200)  : {ok_count}/{len(prompts)} ({(ok_count / len(prompts)) * 100:.1f}%)")
    print(f"429 Dropped    : {err_429}")
    print(f"503 Cooldown   : {err_503}")
    print(f"Routing Split  : Gemini={gemini_hits} | Groq={groq_hits} | Cache={cache_hits}")
    print(f"Latency        : Avg={avg_lat}ms | P95={p95_lat}ms")
    print("=============================================================")


if __name__ == "__main__":
    asyncio.run(run_stress_test(concurrency=5))