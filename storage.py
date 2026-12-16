"""Three local object stores with rendezvous placement and read repair."""

import hashlib, os, secrets
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

root = Path(os.getenv("VAULT", "vault"))
root.mkdir(mode=0o700, exist_ok=True)
key = root / "secret"
if not key.exists():
    with key.open("xb") as f:
        f.write(os.urandom(32))
secret = key.read_bytes()
cipher = AESGCM(secret)
nodes = [root / n for n in ("north", "east", "west")]
for n in nodes:
    n.mkdir(exist_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def locations(h):
    return [
        n / h for n in sorted(nodes, key=lambda n: digest((h + n.name).encode()))[:2]
    ]


def write(path, data):
    nonce = os.urandom(12)
    tmp = path.with_suffix("." + secrets.token_hex(12))
    tmp.write_bytes(nonce + cipher.encrypt(nonce, data, path.name.encode()))
    tmp.replace(path)


def put(data):
    h = digest(data)
    for path in locations(h):
        if not path.exists():
            write(path, data)
    return h


def read(h):
    from cryptography.exceptions import InvalidTag

    bad = []
    for path in locations(h):
        try:
            blob = path.read_bytes()
            data = cipher.decrypt(blob[:12], blob[12:], h.encode())
            if digest(data) != h:
                raise ValueError()
        except (OSError, InvalidTag, ValueError):
            bad.append(path)
            continue
        for p in bad:
            try:
                write(p, data)
            except OSError:
                pass
        return data
    raise IOError("Both replicas unavailable")
