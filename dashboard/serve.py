#!/usr/bin/env python3
"""Serve the dashboard directory on localhost.

    python3 dashboard/serve.py
    python3 dashboard/serve.py --port 8765
"""

import argparse
import os
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer

ROOT = Path(__file__).resolve().parent


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if args and str(args[1]).startswith("404"):
            super().log_message(fmt, *args)


class Server(TCPServer):
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser(description="Serve the ChessSI self-play dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    args = parser.parse_args()
    if not (ROOT / "data" / "index.json").is_file():
        raise SystemExit("dashboard/data/index.json is missing. Run: python3 dashboard/ingest.py")
    try:
        httpd = Server((args.host, args.port), Handler)
    except OSError as exc:
        raise SystemExit(f"could not listen on {args.host}:{args.port}: {exc}") from exc
    print(f"ChessSI dashboard at http://{args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
