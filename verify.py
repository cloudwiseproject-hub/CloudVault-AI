"""Run against a disposable local instance only."""

import os

if not os.getenv("VAULT") or not os.getenv("VAULT").endswith("test-data"):
    raise SystemExit("Use a disposable VAULT ending in test-data")
import requests, uuid, time, statistics, concurrent.futures, threading
import storage as st

base = "http://127.0.0.1:" + os.getenv("PORT", "5050")


def client():
    s = requests.Session()
    s.headers["X-Vault"] = "1"
    s.post(
        base + "/api/auth",
        json=dict(user=uuid.uuid4().hex, password=uuid.uuid4().hex, register=True),
    ).raise_for_status()
    return s


a, b = client(), client()
payload = uuid.uuid4().bytes * 65536
tail = b"project team roadmap"
job = str(uuid.uuid4())
url = base + "/api/parts/" + job


def chunk(s, url, i, data):
    r = s.post(
        url + "?seq=" + str(i),
        data=data,
        headers={"Content-Type": "application/octet-stream"},
    )
    r.raise_for_status()
    assert r.json()["hash"] == st.digest(data)
    return st.digest(data)


def finish(s, job, hashes):
    r = s.post(base + "/api/finish/" + job, json=dict(name="demo.txt", hashes=hashes))
    r.raise_for_status()
    return r.json()["id"]


h = chunk(a, url, 0, payload)
assert a.get(url).json()["parts"] == {"0": h}
assert b.get(url).json()["parts"] == {}
hs = [h, chunk(a, url, 1, tail)]
fid = finish(a, job, hs)
assert finish(a, job, hs) == fid
file = base + "/api/file/" + str(fid)
assert b.get(file).status_code == 404
assert requests.get(file).status_code == 401
assert requests.post(base + "/api/logout", cookies=a.cookies).status_code == 403
p = st.locations(h)[0]
assert p.exists() and payload not in p.read_bytes()
p.write_bytes(b"damaged")
assert a.get(file).content == payload + tail and p.stat().st_size > len(payload)
link = base + a.post(base + "/api/" + str(fid) + "/share").json()["url"]
assert requests.get(link).content == payload + tail
a.post(base + "/api/" + str(fid) + "/revoke").raise_for_status()
assert requests.get(link).status_code == 404
print(
    "PASS resume protocol, isolation, CSRF header, idempotency, replica repair, sharing and revocation"
)
clients = [a, b] + [client() for _ in range(6)]
gate = threading.Barrier(24)


def run(i):
    s = requests.Session()
    s.cookies.update(clients[i % 8].cookies)
    s.headers["X-Vault"] = "1"
    job = str(uuid.uuid4())
    data = bytes([i]) * 65536
    gate.wait(timeout=15)
    start = time.perf_counter()
    h = chunk(s, base + "/api/parts/" + job, 0, data)
    fid = finish(s, job, [h])
    assert s.get(base + "/api/file/" + str(fid)).content == data
    return time.perf_counter() - start


with concurrent.futures.ThreadPoolExecutor(24) as pool:
    times = list(pool.map(run, range(24)))
for i, s in enumerate(clients):
    assert s.get(base + "/api/files").json()["files"][0]["versions"] == 3 + (i == 0)
print(
    "PASS 24 concurrent 64 KiB upload/commit/download cycles across 8 accounts, 0 failed, median %.0f ms, max %.0f ms"
    % (statistics.median(times) * 1000, max(times) * 1000)
)
