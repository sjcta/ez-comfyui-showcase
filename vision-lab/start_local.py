#!/usr/bin/env python3
from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
from threading import Thread
import time


ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
API_PORT = 19100
WEB_PORT = 19101


def load_env_files() -> None:
    for env_file in (ROOT / ".env", ROOT / ".env.local"):
        if not env_file.exists():
            continue
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def add_source_paths() -> None:
    paths = [
        ROOT / "services" / "api" / "src",
        ROOT / "packages" / "vision-core" / "src",
    ]
    for path in paths:
        value = str(path)
        if value not in sys.path:
            sys.path.insert(0, value)


class QuietStaticHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


def serve_forever(server: ThreadingHTTPServer) -> None:
    server.serve_forever(poll_interval=0.2)


def main() -> None:
    load_env_files()
    add_source_paths()

    from vision_lab_api.main import VisionLabHandler  # noqa: WPS433

    web_root = ROOT / "apps" / "web"
    static_handler = partial(QuietStaticHandler, directory=str(web_root))

    api_server = ThreadingHTTPServer((HOST, API_PORT), VisionLabHandler)
    web_server = ThreadingHTTPServer((HOST, WEB_PORT), static_handler)

    api_thread = Thread(target=serve_forever, args=(api_server,), daemon=True)
    web_thread = Thread(target=serve_forever, args=(web_server,), daemon=True)
    api_thread.start()
    web_thread.start()

    print("Vision Lab local deployment is running.")
    print(f"Web: http://{HOST}:{WEB_PORT}")
    print(f"API: http://{HOST}:{API_PORT}")
    print("Press Ctrl+C to stop.")

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopping Vision Lab...")
        web_server.shutdown()
        api_server.shutdown()
        web_server.server_close()
        api_server.server_close()
        print("Stopped.")


if __name__ == "__main__":
    main()
