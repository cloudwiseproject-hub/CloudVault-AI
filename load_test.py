"""Local authenticated list workload, with a disposable test account."""

import asyncio, time, statistics, os, uuid, requests

if not os.getenv("VAULT", "").endswith("test-data"):
    raise SystemExit(
        "Set VAULT to a disposable directory ending in test-data on both sides."
    )
port = int(os.getenv("PORT", "5050"))
base = "http://127.0.0.1:" + os.getenv("PORT", "5050")
s = requests.Session()
s.headers["X-Vault"] = "1"
s.post(
    base + "/api/auth",
    json={"register": True, "user": uuid.uuid4().hex, "password": uuid.uuid4().hex},
).raise_for_status()
job = str(uuid.uuid4())
h = s.post(base + "/api/parts/" + job + "?seq=0", data=b"example").json()["hash"]
s.post(
    base + "/api/finish/" + job, json={"name": "note.txt", "hashes": [h]}
).raise_for_status()
cookie = s.cookies["session"]


async def run():
    start = time.monotonic()

    async def listing():
        t = time.monotonic()
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(
                f"GET /api/files HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nCookie: session={cookie}\r\n\r\n".encode()
            )
            await writer.drain()
            data = await reader.read()
            assert b"200 OK" in data[:30] and b"note.txt" in data
            return time.monotonic() - t
        finally:
            writer.close()

    results = await asyncio.gather(
        *(asyncio.wait_for(listing(), 45) for _ in range(1000)), return_exceptions=True
    )
    times = [r for r in results if isinstance(r, float)]
    print(
        f"1000 simultaneous local list tasks, one session, one file, {len(times)} succeeded, {1000-len(times)} failures in {time.monotonic()-start:.2f}s"
    )
    if len(times) > 1:
        print(
            "Successful request p95 %.0f ms"
            % (statistics.quantiles(times, n=100)[94] * 1000)
        )

    if len(times) != 1000:
        raise RuntimeError("Some list requests failed")


if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
asyncio.run(run())
