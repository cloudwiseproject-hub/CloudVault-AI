"""Optional download-only listener. Never start unless explicitly configured."""

from urllib.parse import urlsplit
import os, re, threading
from werkzeug.wrappers import Response
from waitress import serve


def public_url():
    origin = os.getenv("SHARE_ORIGIN", "").rstrip("/")
    if not origin:
        return ""
    parts = urlsplit(origin)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise RuntimeError("SHARE_ORIGIN must be an HTTPS origin without a path.")
    return origin


def only_downloads(app):
    def gateway(env, start):
        if env.get("REQUEST_METHOD") not in ("GET", "POST", "HEAD") or not re.fullmatch(
            r"/download/[A-Za-z0-9_-]{43}", env.get("PATH_INFO", "")
        ):
            return Response("Not found", status=404)(env, start)
        env["vault.gateway"] = True
        env.pop("HTTP_COOKIE", None)

        def filtered(status, headers, exc_info=None):
            return start(
                status,
                [(k, v) for k, v in headers if k.lower() != "set-cookie"],
                exc_info,
            )

        return app(env, filtered)

    return gateway


def start(app):
    if public_url():
        threading.Thread(
            target=serve,
            args=(only_downloads(app),),
            kwargs=dict(
                host="127.0.0.1", port=5052, threads=4, max_request_body_size=4096
            ),
            daemon=True,
        ).start()
