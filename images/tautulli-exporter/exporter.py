"""Prometheus exporter for Tautulli activity. Standard library only.

One call to Tautulli's `get_activity` per scrape, exposed as the same gauge
names the abandoned nwalke/tautulli_exporter used, so dashboards and rules
did not change when it was replaced.

Environment:
  TAUTULLI_URI      base URL, e.g. http://tautulli.monitoring.svc:8181
  TAUTULLI_API_KEY  API key (never logged)
  LISTEN_PORT       default 9487
  TAUTULLI_TIMEOUT  seconds, default 5
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# (metric name, help text, key in get_activity's data)
GAUGES = (
    ("tautulli_stream_count", "Number of total streams.", "stream_count"),
    (
        "tautulli_stream_count_transcode",
        "Number of streams that are transcoding.",
        "stream_count_transcode",
    ),
    (
        "tautulli_stream_direct_play",
        "Number of streams that are direct plays.",
        "stream_count_direct_play",
    ),
    (
        "tautulli_stream_direct_stream",
        "Number of streams that are direct streams.",
        "stream_count_direct_stream",
    ),
    ("tautulli_bandwidth_total", "Total bandwidth utilized.", "total_bandwidth"),
    ("tautulli_bandwidth_lan", "LAN bandwidth utilized.", "lan_bandwidth"),
    ("tautulli_bandwidth_wan", "WAN bandwidth utilized.", "wan_bandwidth"),
)

_scrapes = 0
_scrapes_lock = threading.Lock()


def fetch_activity(base_uri: str, api_key: str, timeout: float) -> dict:
    """Return get_activity's data dict. Raises on any failure."""
    query = urllib.parse.urlencode({"apikey": api_key, "cmd": "get_activity"})
    url = f"{base_uri.rstrip('/')}/api/v2?{query}"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        body = json.load(resp)
    response = body["response"]
    if response.get("result") != "success":
        raise RuntimeError(f"tautulli answered result={response.get('result')!r}")
    return response["data"]


def to_number(value: object) -> float:
    """Tautulli returns stream_count as a string and the rest as ints."""
    if value is None or value == "":
        return 0.0
    return float(value)


def fmt(value: float) -> str:
    """Integers print in full: `:g` would round 1234567 to 1.23457e+06."""
    return str(int(value)) if value == int(value) else repr(value)


def render(data: dict | None, scrapes: int) -> str:
    """Exposition text. `data` None means the last call to Tautulli failed."""
    lines: list[str] = []
    if data is not None:
        for name, help_text, key in GAUGES:
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name} {fmt(to_number(data.get(key)))}")
    lines.append(
        "# HELP tautulli_exporter_total_scrapes Current total Tautulli scrapes"
    )
    lines.append("# TYPE tautulli_exporter_total_scrapes counter")
    lines.append(f"tautulli_exporter_total_scrapes {scrapes}")
    lines.append("# HELP tautulli_up Was the last scrape of Tautulli successful")
    lines.append("# TYPE tautulli_up gauge")
    lines.append(f"tautulli_up {1 if data is not None else 0}")
    return "\n".join(lines) + "\n"


def collect(base_uri: str, api_key: str, timeout: float) -> str:
    global _scrapes
    with _scrapes_lock:
        _scrapes += 1
        count = _scrapes
    try:
        data = fetch_activity(base_uri, api_key, timeout)
    except Exception as exc:  # noqa: BLE001
        # The URL holds the API key, so log the error class and reason only.
        reason = getattr(exc, "reason", None) or type(exc).__name__
        print(f"tautulli scrape failed: {reason}", file=sys.stderr, flush=True)
        data = None
    return render(data, count)


def make_handler(base_uri: str, api_key: str, timeout: float):
    class Handler(BaseHTTPRequestHandler):
        server_version = "tautulli-exporter"
        sys_version = ""

        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/metrics":
                body = collect(base_uri, api_key, timeout).encode()
                self.send_response(200)
                self.send_header(
                    "Content-Type", "text/plain; version=0.0.4; charset=utf-8"
                )
            elif self.path == "/healthz":
                body = b"ok\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
            else:
                body = b"not found\n"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            # One line per scrape every 30 s is noise in Loki.
            return

    return Handler


def main() -> int:
    base_uri = os.environ.get("TAUTULLI_URI", "")
    api_key = os.environ.get("TAUTULLI_API_KEY", "")
    if not base_uri or not api_key:
        print("TAUTULLI_URI and TAUTULLI_API_KEY are required", file=sys.stderr)
        return 2
    port = int(os.environ.get("LISTEN_PORT", "9487"))
    timeout = float(os.environ.get("TAUTULLI_TIMEOUT", "5"))
    server = ThreadingHTTPServer(
        ("0.0.0.0", port),
        make_handler(base_uri, api_key, timeout),
    )
    print(f"listening on :{port}", file=sys.stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
