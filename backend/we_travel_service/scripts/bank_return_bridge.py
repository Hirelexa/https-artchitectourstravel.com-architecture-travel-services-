"""DEV ONLY — lets Global Payments' "Return to merchant" button reach a
http://localhost site.

GP Open Banking only accepts https return URLs, but the local site runs on
http://localhost:8081. This tiny server redirects

    GET /r/<base64url(target)>[?X-GP-Signature=…]  →  302 <target>

where target must be http://localhost:<port>/… or http://127.0.0.1:<port>/…
(so it can't be abused as an open redirect). GET /health → 200 "ok".

Usage (from the repo root) — one command does everything:

    .venv/Scripts/python.exe backend/we_travel_service/scripts/bank_return_bridge.py --tunnel

That starts the bridge on :8099, opens a Cloudflare quick tunnel to it, waits
until the public https URL answers, and writes it to <repo>/.bank_return_bridge_url.
The backend reads that file on every bank payment and health-checks it, so a
new tunnel URL needs no .env edit and no backend restart. Stop with Ctrl+C
(the file is removed; the backend then falls back to the new-tab flow).

Without --tunnel only the local bridge runs (bring your own tunnel and set
BANK_PAY_DEV_RETURN_BRIDGE_URL). Only this redirector is exposed — not the API.
Not needed in production, where the site itself is https.
"""
import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
URL_FILE = os.path.join(REPO_ROOT, ".bank_return_bridge_url")
CLOUDFLARED_CANDIDATES = [
    shutil.which("cloudflared") or "",
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — http.server API
        path = urlparse(self.path).path  # GP's appended ?X-GP-Signature=… is dropped
        if path == "/health":
            self._reply(200, b"ok")
            return
        target = None
        if path.startswith("/r/"):
            token = path[3:]
            try:
                target = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
            except Exception:  # noqa: BLE001
                target = None
        p = urlparse(target or "")
        if p.scheme != "http" or p.hostname not in ALLOWED_HOSTS:
            self._reply(400, b"Invalid return target")
            return
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _reply(self, code: int, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("[bank-return-bridge] " + (fmt % args) + "\n")


def _public_url_alive(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=5) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def run_tunnel(port: int) -> None:
    exe = next((c for c in CLOUDFLARED_CANDIDATES if c and os.path.exists(c)), None)
    if not exe:
        sys.exit("cloudflared not found — install it: winget install Cloudflare.cloudflared")
    proc = subprocess.Popen(
        [exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )
    url = None
    try:
        for line in proc.stdout:  # cloudflared prints the URL in a banner on startup
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m:
                url = m.group(0)
                break
        if not url:
            sys.exit("cloudflared exited without giving a tunnel URL")
        # A fresh hostname takes a few seconds to resolve — only publish it once
        # it really answers, so the backend never hands GP a dead return URL.
        print(f"[bank-return-bridge] tunnel {url} — waiting for it to come online…", flush=True)
        for _ in range(60):
            if _public_url_alive(url):
                break
            time.sleep(2)
        else:
            sys.exit("tunnel never became reachable")
        with open(URL_FILE, "w", encoding="utf-8") as fh:
            fh.write(url)
        print(f"[bank-return-bridge] READY {url}  (written to {URL_FILE})", flush=True)
        print("[bank-return-bridge] keep this running while testing; Ctrl+C to stop", flush=True)
        # Keep draining cloudflared's output so its pipe never fills up.
        for _ in proc.stdout:
            pass
    finally:
        try:
            os.remove(URL_FILE)
        except OSError:
            pass
        proc.terminate()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--tunnel"]
    port = int(args[0]) if args else 8099
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"[bank-return-bridge] listening on http://127.0.0.1:{port}", flush=True)
    if "--tunnel" in sys.argv:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run_tunnel(port)
        except KeyboardInterrupt:
            pass
    else:
        server.serve_forever()
