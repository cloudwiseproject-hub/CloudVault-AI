import os, threading, sys, subprocess, json, sqlite3, logging
from pathlib import Path
import storage as st
from models import classify

signal = threading.Event()


def seal(text, aad):
    nonce = os.urandom(12)
    return nonce + st.cipher.encrypt(nonce, text.encode(), aad.encode())


def unseal(blob, aad):
    return st.cipher.decrypt(blob[:12], blob[12:], aad.encode()).decode()


def excerpt(row):
    ext = row["name"].lower().split(".")[-1]
    hs = json.loads(row["parts"])
    if ext in ("docx", "xlsx", "pdf") and row["size"] <= 16 * 1024**2:
        raw = b"".join(st.read(h) for h in hs)
        return (
            subprocess.run(
                [sys.executable, str(Path(__file__).with_name("extract.py")), ext],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=12,
                check=True,
            )
            .stdout.decode()
            .strip()
        )
    if ext in "txt md csv py json js log".split():
        return st.read(hs[0])[:24000].decode(errors="replace").strip()
    return ""


def worker():
    con = sqlite3.connect(st.root / "metadata.db", timeout=15)
    con.row_factory = sqlite3.Row
    while True:
        try:
            row = con.execute(
                "select * from files where state='pending' and deleted=0 order by id desc limit 1"
            ).fetchone()
            if not row:
                signal.wait(15)
                signal.clear()
                continue
            try:
                body = excerpt(row)
                state = "indexed" if body else "name only"
            except Exception:
                body = ""
                state = "unreadable"
            with con:
                con.execute(
                    "update files set body=?,category=?,state=? where id=?",
                    (
                        seal(body, str(row["id"])),
                        classify(row["name"], body),
                        state,
                        row["id"],
                    ),
                )
        except Exception:
            logging.exception("Index worker retry")
            signal.wait(4)
            signal.clear()


def migrate(con):
    with con:
        for table, col, kind in [
            ("files", "state", "text default 'pending'"),
            ("files", "star", "integer default 0"),
            ("files", "opened", "integer default 0"),
            ("links", "password", "text"),
            ("links", "external", "integer default 0"),
            ("users", "otp", "blob"),
            ("users", "epoch", "integer default 0"),
            ("users", "lastcode", "integer default 0"),
        ]:
            if col not in [
                r[1] for r in con.execute("pragma table_info(" + table + ")")
            ]:
                con.execute(f"alter table {table} add column {col} {kind}")
        con.execute("create table if not exists activity(owner,at,event)")
        con.execute("create index if not exists jobs on files(state,deleted,id)")
        con.execute("update files set body='' where state='pending'")
        con.execute(
            "delete from links where file in (select id from files where deleted=1)"
        )
    threading.Thread(target=worker, daemon=True).start()
