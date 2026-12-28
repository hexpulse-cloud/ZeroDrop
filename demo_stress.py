import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

URL = os.getenv("ZERODROP_URL", "http://127.0.0.1:8000/v1/chat/completions")
API_KEY = os.getenv("ZERODROP_API_KEY", "zerodrop-secret-123")
RUN_ID = int(time.time()) % 10000

BURST_PROMPTS = [
    f"[Run {RUN_ID}] Describe how a jet engine produces thrust.",
    f"[Run {RUN_ID}] Summarize the causes of the French Revolution.",
    f"[Run {RUN_ID}] Explain how lithium-ion batteries store energy.",
    f"[Run {RUN_ID}] Define supply and demand in economics.",
    f"[Run {RUN_ID}] How do fiber optic cables transmit data?",
    f"[Run {RUN_ID}] Explain the difference between RAM and SSD.",
    f"[Run {RUN_ID}] What makes diamonds harder than graphite?",
    f"[Run {RUN_ID}] Describe how GPS satellites calculate location.",
    f"[Run {RUN_ID}] Explain how a microwave oven heats food.",
    f"[Run {RUN_ID}] What is the role of the central bank?",
]

CACHE_PROMPTS = [
    f"[Run {RUN_ID}] How do fiber optic cables transmit data?",
    f"[Run {RUN_ID}] How do fiber optic cables transmit data?",
    f"[Run {RUN_ID}] Explain how fiber optic cables transmit data.",
    f"[Run {RUN_ID}] Describe how a jet engine produces thrust.",
    f"[Run {RUN_ID}] Describe how a jet engine produces thrust.",
]


def send_request(idx: int, prompt: str) -> dict:
    payload = json.dumps({
        "model": "zerodrop-auto",
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")

    req = urllib.request.Request(
        URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
        },
        method="POST",
    )

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            zd = data.get("zerodrop", {})
            return {
                "ok": True,
                "idx": idx,
                "provider": zd.get("provider", "UNKNOWN"),
                "key": zd.get("routed_key", "N/A"),
                "ms": zd.get("latency_ms", int((time.perf_counter() - t0) * 1000)),
            }
    except urllib.error.HTTPError as e:
        return {
            "ok": False,
            "idx": idx,
            "error": f"HTTP {e.code}: {e.reason}",
            "ms": int((time.perf_counter() - t0) * 1000),
        }
    except Exception as e:
        return {
            "ok": False,
            "idx": idx,
            "error": str(e),
            "ms": int((time.perf_counter() - t0) * 1000),
        }


def run_phase(title: str, prompts: list[str], workers: int) -> list[dict]:
    print(f"\n=== {title} ({len(prompts)} requests, {workers} concurrent) ===")
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(send_request, i + 1, p) for i, p in enumerate(prompts)]
        for f in as_completed(futures):
            r = f.result()
            results.append(r)
            if r["ok"]:
                print(
                    f"  [#{r['idx']:02d}] OK  | {r['provider']:<7} | "
                    f"{r['key']:<15} | {r['ms']:>4} ms"
                )
            else:
                print(f"  [#{r['idx']:02d}] ERR | {r['error']}")
    return results


def main() -> None:
    start = time.perf_counter()
    print(f"ZeroDrop Demo Stress Test - Run ID: {RUN_ID}")

    r1 = run_phase(
        "PHASE 1: CONCURRENT BURST (Key Rotation & Failover)",
        BURST_PROMPTS,
        workers=5,
    )
    r2 = run_phase(
        "PHASE 2: SEMANTIC CACHE (Sub-10ms Cache Hits)",
        CACHE_PROMPTS,
        workers=5,
    )

    all_res = r1 + r2
    ok = [r for r in all_res if r["ok"]]
    dropped = len(all_res) - len(ok)

    gemini_hits = sum(1 for r in ok if r["provider"] == "GEMINI")
    groq_hits = sum(1 for r in ok if r["provider"] == "GROQ")
    cache_res = [r for r in ok if r["provider"] == "CACHE"]
    api_res = [r for r in ok if r["provider"] != "CACHE"]

    avg_all = int(sum(r["ms"] for r in ok) / len(ok)) if ok else 0
    avg_api = int(sum(r["ms"] for r in api_res) / len(api_res)) if api_res else 0
    avg_cache = int(sum(r["ms"] for r in cache_res) / len(cache_res)) if cache_res else 0

    print("\n================ ZERODROP STRESS TEST SUMMARY ================")
    print(f"  Run ID            : {RUN_ID}")
    print(f"  Total Sent        : {len(all_res)}")
    print(f"  Succeeded         : {len(ok)} / {len(all_res)}")
    print(f"  Dropped           : {dropped}")
    print(f"  Live API Calls    : {len(api_res)} (GEMINI: {gemini_hits}, GROQ: {groq_hits})")
    print(f"  Cache Hits        : {len(cache_res)}")
    print(f"  Avg API Latency   : {avg_api} ms")
    print(f"  Avg Cache Latency : {avg_cache} ms")
    print(f"  Overall Avg       : {avg_all} ms")
    print(f"  Total Time        : {time.perf_counter() - start:.2f}s")
    print("==============================================================")


if __name__ == "__main__":
    main()