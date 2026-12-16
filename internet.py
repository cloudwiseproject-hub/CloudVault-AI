"""Opt in to temporary internet links via a Cloudflare Quick Tunnel."""

import os, re, sys, subprocess, shutil, socket
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
if not (Path(os.getenv("VAULT","vault")) / "metadata.db").is_file():
    sys.exit("Upgrade or start locally first.")
os.environ.pop("SHARE_ORIGIN", None)
exe = shutil.which("cloudflared")
if not exe:
    sys.exit("Install cloudflared, then reopen PowerShell. See README.")
print(
    "This exposes the download-only service through Cloudflare. Cloudflare handles HTTPS and can see shared URLs and files. Use sample files only. Stop with Ctrl+C."
)
if input("Type SHARE to continue: ").strip() != "SHARE":
    sys.exit()
for port in [5050, 5052]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
proc = subprocess.Popen(
    [
        exe,
        "tunnel",
        "--protocol",
        "http2",
        "--url",
        "http://127.0.0.1:5052",
        "--no-autoupdate",
    ],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
    errors="replace",
)
try:
    import threading

    ready = threading.Event()

    def watch():
        for line in proc.stdout:
            match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if match and not ready.is_set():
                os.environ["SHARE_ORIGIN"] = match.group()
            if "Registered tunnel connection" in line and os.environ.get(
                "SHARE_ORIGIN"
            ):
                ready.set()
        if ready.is_set():
            os.environ.pop("SHARE_ORIGIN", None)
            print(
                "Tunnel stopped. Restart internet.py to generate new links.", flush=True
            )

    threading.Thread(target=watch, daemon=True).start()
    if not ready.wait(45) or proc.poll() is not None:
        sys.exit(
            "Tunnel could not start. Check internet access and cloudflared configuration."
        )
    import app, gateway
    from waitress import serve

    # External shares only survive the current tunnel session.
    def revoke():
        with app.app.app_context(), app.db():
            app.db().execute("delete from links where external=1")

    revoke()
    gateway.start(app.app)
    print(
        "Open http://127.0.0.1:5050 and refresh. Use Share > Create internet link. Use a password."
    )
    try:
        serve(app.app, host="127.0.0.1", port=5050, threads=12, connection_limit=150)
    finally:
        revoke()
finally:
    proc.terminate()
