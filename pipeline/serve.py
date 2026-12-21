"""Serve the built dashboard: python -m pipeline.serve [--port 3000]"""

import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from .config import ROOT


class QuietHandler(SimpleHTTPRequestHandler):
    # Per-request stderr logging blocks forever when the parent shell doesn't drain stderr.
    def log_message(self, format, *args):  # noqa: A002
        pass


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind the same port and silently steal connections.
    allow_reuse_address = False


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=3000)
    args = ap.parse_args()
    out = ROOT / "web" / "out"
    if not (out / "index.html").exists():
        raise SystemExit(f"{out} has no build yet; run .\\run.ps1 first")
    handler = functools.partial(QuietHandler, directory=str(out))
    try:
        httpd = Server(("127.0.0.1", args.port), handler)
    except OSError:
        raise SystemExit(f"Port {args.port} is already in use; stop the other server or pass -Port <n>")
    with httpd:
        print(f"Dashboard: http://localhost:{args.port}  (Ctrl+C to stop)", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
