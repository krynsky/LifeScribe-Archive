"""Cross-platform launcher for LifeScribe Archive."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# Ensure backend/src is importable when running `python run.py` directly.
BACKEND_SRC = Path(__file__).resolve().parent / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

import uvicorn  # noqa: E402


def _open_browser_when_ready(host: str, port: int) -> None:
    url = f"http://{host}:{port}"
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"{url}/api/system/status", timeout=1) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            time.sleep(0.2)


def _is_lifescribe_running(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/system/status", timeout=1) as resp:
            payload = json.load(resp)
        return payload.get("app") == "LifeScribe Archive"
    except (OSError, ValueError):
        return False


def _find_bindable_port(host: str, preferred_port: int, max_attempts: int = 50) -> int:
    """Find a port that Windows/OS allows binding to (avoids Hyper-V excluded port ranges)."""
    for offset in range(max_attempts):
        candidate = preferred_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return preferred_port


def main() -> None:
    parser = argparse.ArgumentParser(description="LifeScribe Archive — Local personal archive server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8749, help="Bind port (default: 8749)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--data-dir", type=str, default=None, help="Override data_dir (sets LIFESCRIBE_DATA_DIR)")
    parser.add_argument("--mcp", action="store_true", help="Run local read-only MCP server (Phase 3)")
    args = parser.parse_args()

    if args.data_dir:
        os.environ["LIFESCRIBE_DATA_DIR"] = args.data_dir

    if args.mcp:
        from lifescribe.mcp_server import run_mcp_stdio

        run_mcp_stdio(data_dir=args.data_dir)
        raise SystemExit(0)

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        lan_tok = os.getenv("LIFESCRIBE_LAN_TOKEN", "").strip()
        if len(lan_tok) < 12:
            print(
                "Refusing to bind non-loopback host without LIFESCRIBE_LAN_TOKEN (minimum 12 characters). "
                "Set LIFESCRIBE_LAN_TOKEN before exposing LifeScribe Archive on your LAN."
            )
            raise SystemExit(2)

    if _is_lifescribe_running(args.host, args.port):
        url = f"http://{args.host}:{args.port}"
        print("LifeScribe Archive is already running at " + url)
        if not args.no_browser:
            webbrowser.open(url)
        raise SystemExit(0)

    port = _find_bindable_port(args.host, args.port)
    if port != args.port:
        print(f"Port {args.port} is unavailable on this machine; using port {port} instead.")

    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(args.host, port), daemon=True).start()

    uvicorn.run(
        "lifescribe.api.app:create_app",
        factory=True,
        host=args.host,
        port=port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
