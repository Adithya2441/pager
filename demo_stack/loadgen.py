"""Steady synthetic customer traffic against the frontend. Rate is adjustable (chaos uses it for S08)."""

from __future__ import annotations

import asyncio
import os
import time

import httpx
from fastapi import FastAPI

TARGET = os.environ.get("TARGET_URL", "http://frontend:8000/checkout")
BASE_RPS = float(os.environ.get("BASE_RPS", "4"))


class Rate:
    rps = BASE_RPS
    sent = 0
    ok = 0
    inflight: set[asyncio.Task] = set()  # keep references so in-flight requests are not GC'd


app = FastAPI()


async def _one(client: httpx.AsyncClient) -> None:
    try:
        r = await client.post(TARGET)
        Rate.ok += r.status_code < 400
    except httpx.HTTPError:
        pass


async def _loop() -> None:
    # No keep-alive: every request resolves DNS again, so scaled replicas share the traffic.
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=500)
    async with httpx.AsyncClient(timeout=10, limits=limits) as client:
        while True:
            t0 = time.perf_counter()
            if Rate.rps > 0:
                Rate.sent += 1
                task = asyncio.create_task(_one(client))
                Rate.inflight.add(task)
                task.add_done_callback(Rate.inflight.discard)
            await asyncio.sleep(max(0.0, 1 / max(Rate.rps, 0.1) - (time.perf_counter() - t0)))


@app.on_event("startup")
async def _start() -> None:
    asyncio.create_task(_loop())


@app.get("/rate")
async def get_rate():
    return {"rps": Rate.rps, "sent": Rate.sent, "ok": Rate.ok}


@app.post("/rate")
async def set_rate(body: dict):
    Rate.rps = max(0.0, min(float(body["rps"]), 200.0))
    return {"rps": Rate.rps}
