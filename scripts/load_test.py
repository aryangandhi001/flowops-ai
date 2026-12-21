"""Load test for a running FlowOps (Phase 11, gaps P12/P14): how much it serves, and how it
behaves past that.

Signed-in users hit the dashboard's read mix as fast as they can for ``--duration`` seconds, with
``--concurrency`` requests in flight. It reports requests per second, latency percentiles and the
status mix, and **fails** (exit 1) on anything a person would experience as broken:

- any 5xx other than 503 (a 500 is a bug, a 502 means the edge lost the API);
- a 429 or 503 without ``Retry-After`` (the dashboard needs it to say "retrying in N s");
- a request with no answer within ``--timeout`` (a hang).

By default it behaves like the dashboard and waits ``Retry-After`` before that user's next
request. ``--no-backoff`` floods instead, to check that overload is refused cleanly.

    export FLOWOPS_LOAD_PASSWORD=...           # the users' password (never on the command line)
    python scripts/load_test.py --base https://flowops.example.com \\
        --emails load1@example.com,load2@example.com --concurrency 40 --duration 30

Creates nothing: reads only. Point it at a staging copy or run it in a quiet hour.
"""

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass, field

import httpx

READS = ["/api/v1/me", "/api/v1/workflow-runs?limit=25", "/api/v1/approvals?status=pending",
         "/api/v1/escalations?status=open&limit=25", "/api/v1/support/tickets?limit=25",
         "/api/v1/finance/invoices?limit=25", "/api/v1/catalog/products?limit=50",
         "/api/v1/companies?limit=50", "/api/v1/orders?limit=25", "/api/v1/sales/quotes?limit=25"]


@dataclass
class Stats:
    latencies_ok: list[float] = field(default_factory=list)
    statuses: Counter[str] = field(default_factory=Counter)
    missing_retry_after: int = 0
    timeouts: int = 0
    errors: Counter[str] = field(default_factory=Counter)


async def sign_in(client: httpx.AsyncClient, email: str, password: str) -> str:
    for _ in range(10):
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        if r.status_code == 429:                        # 10 sign-ins per minute per IP
            await asyncio.sleep(int(r.headers.get("Retry-After", "5")))
            continue
        r.raise_for_status()
        return str(r.json()["access_token"])
    raise SystemExit(f"could not sign in {email}")


async def worker(client: httpx.AsyncClient, tokens: list[str], deadline: float, stats: Stats,
                 backoff: bool, rng: random.Random) -> None:
    while time.monotonic() < deadline:
        token = rng.choice(tokens)
        path = rng.choice(READS)
        start = time.monotonic()
        try:
            r = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        except httpx.TimeoutException:
            stats.timeouts += 1
            stats.statuses["timeout"] += 1
            continue
        except httpx.HTTPError as exc:
            stats.errors[type(exc).__name__] += 1
            stats.statuses["error"] += 1
            continue
        elapsed = time.monotonic() - start
        stats.statuses[str(r.status_code)] += 1
        if r.status_code == 200:
            stats.latencies_ok.append(elapsed)
        elif r.status_code in (429, 503):
            retry = r.headers.get("Retry-After")
            if retry is None:
                stats.missing_retry_after += 1
            elif backoff:
                await asyncio.sleep(min(float(retry), max(0.0, deadline - time.monotonic())))


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))] * 1000


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True)
    ap.add_argument("--emails", required=True, help="comma-separated users to sign in as")
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--timeout", type=float, default=15)
    ap.add_argument("--no-backoff", action="store_true", help="ignore Retry-After (flood)")
    ap.add_argument("--insecure", action="store_true", help="accept a self-signed certificate")
    ap.add_argument("--json", help="also write the summary here")
    args = ap.parse_args()
    password = os.environ.get("FLOWOPS_LOAD_PASSWORD")
    if not password:
        raise SystemExit("set FLOWOPS_LOAD_PASSWORD")

    limits = httpx.Limits(max_connections=args.concurrency + 5,
                          max_keepalive_connections=args.concurrency + 5)
    async with httpx.AsyncClient(base_url=args.base, timeout=args.timeout, limits=limits,
                                 verify=not args.insecure) as client:
        tokens = [await sign_in(client, e.strip(), password) for e in args.emails.split(",")]
        stats = Stats()
        rng = random.Random(7)  # nosec B311 # a repeatable load pattern
        started = time.monotonic()
        deadline = started + args.duration
        await asyncio.gather(*(worker(client, tokens, deadline, stats, not args.no_backoff,
                                      random.Random(rng.random()))  # nosec B311 # same
                               for _ in range(args.concurrency)))
        wall = time.monotonic() - started

    total = sum(stats.statuses.values())
    bad_5xx = sum(n for s, n in stats.statuses.items() if s.startswith("5") and s != "503")
    summary = {
        "base": args.base, "users": len(tokens), "concurrency": args.concurrency,
        "duration_s": round(wall, 1), "backoff": not args.no_backoff,
        "requests": total, "ok": len(stats.latencies_ok),
        "ok_per_second": round(len(stats.latencies_ok) / wall, 1),
        "latency_ms": {"p50": pct(stats.latencies_ok, 50), "p95": pct(stats.latencies_ok, 95),
                       "p99": pct(stats.latencies_ok, 99),
                       "mean": statistics.fmean(stats.latencies_ok) * 1000
                       if stats.latencies_ok else None},
        "statuses": dict(sorted(stats.statuses.items())),
        "missing_retry_after": stats.missing_retry_after, "timeouts": stats.timeouts,
        "client_errors": dict(stats.errors),
    }
    for key in ("p50", "p95", "p99", "mean"):
        value = summary["latency_ms"][key]          # type: ignore[index]
        summary["latency_ms"][key] = round(value, 1) if value is not None else None  # type: ignore[index]
    text = json.dumps(summary, indent=2)
    print(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    problems = []
    if bad_5xx:
        problems.append(f"{bad_5xx} responses were 5xx other than 503")
    if stats.missing_retry_after:
        problems.append(f"{stats.missing_retry_after} 429/503 responses had no Retry-After")
    if stats.timeouts:
        problems.append(f"{stats.timeouts} requests got no answer within {args.timeout} s")
    if stats.errors:
        problems.append(f"connection errors: {dict(stats.errors)}")
    for p in problems:
        print(f"FAIL: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
