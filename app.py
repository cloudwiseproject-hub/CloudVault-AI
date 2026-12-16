import gateway
import indexer as ix, pyotp
from models import passages
import json, time, threading, secrets, sqlite3, os
from flask import Flask, request, session, abort, g, Response
from werkzeug.security import generate_password_hash, check_password_hash
from urllib.parse import quote
import storage as st
from models import classify, rank

app = Flask(__name__)
MB = 1024**2
app.config.update(
    SECRET_KEY=bytes.fromhex(st.digest(st.secret + b"session")),
    MAX_CONTENT_LENGTH=MB + 4096,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_SECURE=os.getenv("HTTPS") == "1",
    PERMANENT_SESSION_LIFETIME=3600,
)


def db():
    if "db" not in g:
        g.db = sqlite3.connect(st.root / "metadata.db", timeout=15)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close(error):
    if "db" in g:
        g.db.close()


with app.app_context():
    db().executescript("""
    pragma journal_mode=WAL;
    create table if not exists users(name text primary key,password text);
    create table if not exists parts(owner,job,seq,h,size,primary key(owner,job,seq));
    create table if not exists files(id integer primary key,owner,name,job,size,parts,category,body,created,deleted default 0,unique(owner,job));
    create index if not exists versions on files(owner,name,id);
    create table if not exists links(token primary key,file,expires);
    """)

    ix.migrate(db())


def body(row):
    return ix.unseal(row["body"], str(row["id"])) if row["body"] else ""


def log(user, event):
    with db():
        db().execute(
            "insert into activity values(?,?,?)", (user, int(time.time()), event)
        )


lock = threading.Lock()
attempts = {}


from collections import deque

latency = deque(maxlen=1000)


@app.before_request
def begin():
    g.started = time.perf_counter()


@app.after_request
def observe(response):
    if hasattr(g, "started"):
        with lock:
            latency.append(
                (
                    round((time.perf_counter() - g.started) * 1000, 1),
                    response.status_code,
                )
            )
    return response


@app.get("/api/metrics")
def metrics():
    if not admin():
        abort(403)
    with lock:
        samples = list(latency)
    ms = sorted(t for t, status in samples)

    def count(q):
        return db().execute(q).fetchone()[0]

    return {
        "Accounts": count("select count(*) from users"),
        "Accounts signed in over 24h": count(
            "select count(distinct owner) from activity where at>unixepoch()-86400 and event in ('Signed in','Account created')"
        ),
        "Failed logins over 24h": count(
            "select count(*) from activity where at>unixepoch()-86400 and event like 'Incorrect%'"
        ),
        "Active file versions": count("select count(*) from files where deleted=0"),
        "Pending documents": count(
            "select count(*) from files where state='pending' and deleted=0"
        ),
        "Logical bytes including active versions": count(
            "select coalesce(sum(size),0) from files where deleted=0"
        ),
        "Stored chunk bytes before replication": count(
            "select coalesce(sum(size),0) from (select h,max(size) size from parts group by h)"
        ),
        "Recent HTTP requests": len(samples),
        "Server errors": sum(status >= 500 for t, status in samples),
        "p95 time to response headers (ms)": ms[int(0.95 * (len(ms) - 1))] if ms else 0,
    }


def admin():
    return (
        g.user
        and g.user == os.getenv("VAULT_ADMIN")
        and db().execute("select 1 from users where name=?", (g.user,)).fetchone()
        is not None
    )


@app.before_request
def guard():
    if (
        request.method == "POST"
        and not request.path.startswith("/download/")
        and request.headers.get("X-Vault") != "1"
    ):
        abort(403)
    if (
        request.path.startswith("/api/")
        and request.path != "/api/auth"
        and not session.get("user")
    ):
        abort(401)
    g.user = session.get("user")
    if g.user and request.path.startswith("/api/") and request.path != "/api/auth":
        row = db().execute("select epoch from users where name=?", (g.user,)).fetchone()
        if not row or session.get("epoch", 0) != row[0]:
            session.clear()
            abort(401)


@app.after_request
def headers(r):
    r.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        }
    )
    return r


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.post("/api/auth")
def auth():
    throttle("login")
    return sign_in()


def throttle(scope):
    with lock:
        key = (scope, request.remote_addr)
        now = time.time()
        attempts[key] = [t for t in attempts.get(key, []) if now - t < 60]
        if len(attempts[key]) >= 20:
            abort(429)
        attempts[key].append(now)


def sign_in():
    j = request.json
    u = j["user"].strip().lower()
    p = j["password"]
    if not 2 <= len(u) <= 64 or not 10 <= len(p) <= 256:
        abort(400)
    if j.get("register"):
        if u == os.getenv("VAULT_ADMIN"):
            abort(403)
        try:
            with db():
                db().execute(
                    "insert into users(name,password) values(?,?)",
                    (u, generate_password_hash(p)),
                )
        except sqlite3.IntegrityError:
            abort(409)
    else:
        row = (
            db()
            .execute("select password,otp,epoch from users where name=?", (u,))
            .fetchone()
        )
        if not row or not check_password_hash(row[0], p):
            if row:
                log(u, "Incorrect password")
            abort(401)
        if row["otp"]:
            if not j.get("otp"):
                return {"challenge": True}
            step = int(time.time()) // 30
            if not pyotp.TOTP(ix.unseal(row["otp"], u)).verify(j["otp"]):
                log(u, "Incorrect authenticator code")
                abort(401)
            with db():
                if (
                    not db()
                    .execute(
                        "update users set lastcode=? where name=? and lastcode<?",
                        (step, u, step),
                    )
                    .rowcount
                ):
                    abort(401)
    session.clear()
    session.permanent = True
    session["user"] = u
    session["epoch"] = 0 if j.get("register") else row["epoch"]
    log(u, "Account created" if j.get("register") else "Signed in")
    return {}


@app.post("/api/logout")
def logout():
    session.clear()
    return {}


@app.route("/api/parts/<uuid:job>", methods=["GET", "POST"])
def chunks(job):
    args = (g.user, str(job))
    if request.method == "GET":
        return {
            "parts": dict(
                db().execute("select seq,h from parts where owner=? and job=?", args)
            )
        }
    seq = int(request.args["seq"])
    data = request.data
    if not 0 <= seq < 512 or len(data) > MB:
        abort(413)
    h = st.put(data)
    with db():
        db().execute(
            "insert or ignore into parts values(?,?,?,?,?)", (*args, seq, h, len(data))
        )
        if (
            db()
            .execute(
                "select h from parts where owner=? and job=? and seq=?", (*args, seq)
            )
            .fetchone()[0]
            != h
        ):
            abort(409)
    return {"hash": h}


@app.post("/api/finish/<uuid:job>")
def finish(job):
    name = request.json["name"].strip()
    if not 0 < len(name) <= 200 or any(c in name for c in "/\\\r\n\0"):
        abort(400)
    args = (g.user, str(job))
    rows = (
        db()
        .execute("select * from parts where owner=? and job=? order by seq", args)
        .fetchall()
    )
    hs = [r["h"] for r in rows]
    if not hs or hs != request.json["hashes"] or rows[-1]["seq"] != len(rows) - 1:
        abort(409)
    size = sum(r["size"] for r in rows)
    body = ""
    category = classify(name, body)
    with db():
        db().execute(
            "insert or ignore into files(owner,name,job,size,parts,category,body,created) values(?,?,?,?,?,?,?,?)",
            (
                g.user,
                name,
                str(job),
                size,
                json.dumps(hs),
                category,
                body,
                int(time.time()),
            ),
        )
        row = (
            db()
            .execute("select id,name,parts from files where owner=? and job=?", args)
            .fetchone()
        )
        if row["name"] != name or row["parts"] != json.dumps(hs):
            abort(409)
    ix.signal.set()
    return {"id": row["id"]}


@app.get("/api/files")
def listing():
    items = [
        dict(r)
        for r in db().execute(
            """select id,name,size,category,created,star,opened,state,parts,deleted,count(*) over(partition by name) as versions,
    row_number() over(partition by name order by id desc) as pos,
    exists(select 1 from links where file=files.id and expires>unixepoch()) as shared
    from files where owner=? and deleted=? order by id desc""",
            (g.user, int(request.args.get("trash") == "1")),
        )
    ]
    if "history" in request.args:
        items = [i for i in items if i["name"] == request.args["history"]]
    else:
        items = [i for i in items if i["pos"] == 1]
    q = request.args.get("q", "").strip()[:150]
    seen = set()
    for i in items:
        key = i.pop("parts")
        i["duplicate"] = key in seen
        seen.add(key)
    if q and items:
        for i in items:
            i["body"] = body(
                db()
                .execute("select id,body from files where id=?", (i["id"],))
                .fetchone()
            )
        items = rank(q, items)
    for i in items:
        i.pop("body", None)
    return {
        "user": g.user,
        "files": items,
        "origin": gateway.public_url(),
        "admin": admin(),
    }


def owned(fid):
    return db().execute(
        "select * from files where owner=? and id=? and deleted=0", (g.user, fid)
    ).fetchone() or abort(404)


@app.post("/api/<int:fid>/<action>")
def change(fid, action):
    with db():
        db().execute("begin immediate")
        if action == "restore":
            obj = db().execute(
                "select name from files where owner=? and id=? and deleted=1",
                (g.user, fid),
            ).fetchone() or abort(404)
            db().execute(
                "update files set deleted=0 where owner=? and name=?", (g.user, obj[0])
            )
            ix.signal.set()
            return {}
        row = owned(fid)
        if action == "star":
            db().execute(
                "update files set star=? where owner=? and name=?",
                (1 - row["star"], g.user, row["name"]),
            )
            return {}
        if action == "share":
            data = request.get_json(silent=True) or {}
            ttl = data.get("ttl", 3600)
            password = data.get("password", "")
            if (
                ttl not in [900, 3600, 86400, 604800]
                or password
                and not 8 <= len(password) <= 128
            ):
                abort(400)
            token = secrets.token_urlsafe(32)
            db().execute(
                "insert into links values(?,?,?,?,?)",
                (
                    st.digest(token.encode()),
                    fid,
                    time.time() + ttl,
                    generate_password_hash(password) if password else None,
                    bool(gateway.public_url()),
                ),
            )
            return {"url": "/download/" + token}
        if action == "delete":
            db().execute(
                "delete from links where file in (select id from files where owner=? and name=?)",
                (g.user, row["name"]),
            )
            db().execute(
                "update files set deleted=1 where owner=? and name=?",
                (g.user, row["name"]),
            )
        elif action != "revoke":
            abort(400)
        db().execute("delete from links where file=?", (fid,))
    return {}


def download(row):
    return Response(
        (st.read(h) for h in json.loads(row["parts"])),
        mimetype="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["name"]),
            "Content-Length": str(row["size"]),
        },
    )


@app.get("/api/file/<int:fid>")
def file(fid):
    row = owned(fid)
    opened(fid)
    return download(row)


def opened(fid):
    with db():
        db().execute("update files set opened=? where id=?", (int(time.time()), fid))


@app.get("/api/preview/<int:fid>")
def preview(fid):
    row = owned(fid)
    opened(fid)
    text = body(row)
    return {"text": text, "lines": passages(text, request.args.get("q", "")[:250])}


@app.get("/api/account")
def account():
    return {
        "enabled": bool(
            db().execute("select otp from users where name=?", (g.user,)).fetchone()[0]
        ),
        "events": [
            list(r)
            for r in db().execute(
                "select at,event from activity where owner=? order by rowid desc limit 12",
                (g.user,),
            )
        ],
    }


@app.post("/api/account")
def settings():
    throttle("settings")
    data = request.json
    row = db().execute("select * from users where name=?", (g.user,)).fetchone()
    if not check_password_hash(row["password"], data.get("password", "")):
        abort(401)
    otp = row["otp"]
    if otp and not pyotp.TOTP(ix.unseal(otp, g.user)).verify(data.get("code", "")):
        abort(401)
    password = row["password"]
    if data.get("new"):
        if not 10 <= len(data["new"]) <= 256:
            abort(400)
        password = generate_password_hash(data["new"])
        event = "Password changed"
    elif otp:
        otp = None
        event = "Two-step login disabled"
    elif not data.get("secret"):
        return {"secret": pyotp.random_base32()}
    else:
        import re

        if not re.fullmatch("[A-Z2-7]{32}", data["secret"]) or not pyotp.TOTP(
            data["secret"]
        ).verify(data.get("code", "")):
            abort(400)
        otp = ix.seal(data["secret"], g.user)
        event = "Two-step login enabled"
    with db():
        if (
            not db()
            .execute(
                "update users set otp=?,password=?,epoch=epoch+1 where name=? and epoch=?",
                (otp, password, g.user, session["epoch"]),
            )
            .rowcount
        ):
            abort(409)
    session["epoch"] += 1
    log(g.user, event)
    return {}


@app.route("/download/<token>", methods=["GET", "POST"])
def shared(token):
    row = (
        db()
        .execute(
            "select files.*, links.password,links.external from files join links on file=id where token=? and expires>? and deleted=0",
            (st.digest(token.encode()), time.time()),
        )
        .fetchone()
    )
    if not row:
        abort(404)
    if request.environ.get("vault.gateway") and not row["external"]:
        abort(404)
    if row["password"]:
        if request.method == "GET":
            return '<title>CloudVault</title><form method="post"><label>Link password <input type="password" name="password" required></label><button>Download</button></form>'
        throttle("link")
        if not check_password_hash(row["password"], request.form.get("password", "")):
            abort(403)
    return download(row)


import assistant


@app.post("/api/ask")
def ask():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400)
    q = data.get("question")
    fid = data.get("id")
    if (
        not isinstance(q, str)
        or not 1 <= len(q.strip()) <= 500
        or (fid is not None and type(fid) != int)
    ):
        abort(400)
    if not assistant.slots.acquire(blocking=False):
        return {"error": "Both chat workers are busy. Try again shortly."}, 429
    try:
        rows = (
            db()
            .execute(
                """select id,name,body from files where owner=? and state='indexed'
          and id in (select max(id) from files where owner=? and deleted=0 group by name)
          and (? is null or id=?) order by id desc limit 41""",
                (g.user, g.user, fid, fid),
            )
            .fetchall()
        )
        if fid is not None and not rows:
            abort(404)
        docs = [dict(id=r["id"], name=r["name"], text=body(r)) for r in rows[:40]]
        result = assistant.answer(
            q.strip(), docs, data.get("semantic") is True, data.get("generate") is True
        )
        result["scope"] = len(docs)
        result["limited"] = (
            len(rows) > 40 or sum(1 for d in docs for p in assistant.split(d)) > 5000
        )
        return result
    finally:
        assistant.slots.release()


import gemini


@app.post("/api/gemini")
def cloud_answer():
    data = request.get_json()
    if not isinstance(data, dict) or data.get("confirm") is not True:
        abort(400)
    q = data.get("question")
    entries = data.get("sources")
    if (
        not isinstance(q, str)
        or not 1 <= len(q) <= 500
        or not isinstance(entries, list)
        or not 1 <= len(entries) <= 21
    ):
        abort(400)
    checked = {}
    quotes = {}
    for entry in entries:
        if not isinstance(entry, dict):
            abort(400)
        fid, line, num, quote_text = (
            entry.get(k) for k in ["id", "line", "number", "text"]
        )
        if (
            not all(type(x) == int and 1 <= x <= 2**53 - 1 for x in [fid, line, num])
            or num > 21
            or str(num) in quotes
        ):
            abort(400)
        if not isinstance(quote_text, str) or not 1 <= len(quote_text) <= 560:
            abort(400)
        if fid not in checked:
            row = owned(fid)
            latest = (
                db()
                .execute(
                    "select max(id) from files where owner=? and name=? and deleted=0",
                    (g.user, row["name"]),
                )
                .fetchone()[0]
            )
            if fid != latest or row["state"] != "indexed":
                abort(409)
            checked[fid] = {
                (p["line"], p["text"])
                for p in assistant.split(dict(id=fid, name=row["name"], text=body(row)))
            }
        if (line, quote_text) not in checked[fid]:
            abort(409)
        quotes[str(num)] = quote_text
    throttle("gemini")
    if not assistant.slots.acquire(blocking=False):
        abort(429)
    try:
        return gemini.generate(data.get("key"), data.get("model"), q, quotes)
    finally:
        assistant.slots.release()


if __name__ == "__main__":
    from waitress import serve

    gateway.start(app)
    print(
        "CloudVault 4 - Open http://127.0.0.1:"
        + os.getenv("PORT", "5050")
        + " (keep this window open)",
        flush=True,
    )
    serve(
        app,
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5050")),
        threads=12,
        connection_limit=150,
    )
