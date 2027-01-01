"""Tests for the exporter. Standard library only: `python -m unittest`."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import exporter

# The shape Tautulli v2 returns: stream_count is a string, the rest ints.
ACTIVITY = {
    "stream_count": "3",
    "stream_count_direct_play": 1,
    "stream_count_direct_stream": 1,
    "stream_count_transcode": 1,
    "total_bandwidth": 42000,
    "lan_bandwidth": 30000,
    "wan_bandwidth": 12000,
    "sessions": [],
}

# Every name the replaced exporter exposed. Dashboards and rules read these.
EXPECTED_NAMES = {
    "tautulli_stream_count",
    "tautulli_stream_count_transcode",
    "tautulli_stream_direct_play",
    "tautulli_stream_direct_stream",
    "tautulli_bandwidth_total",
    "tautulli_bandwidth_lan",
    "tautulli_bandwidth_wan",
    "tautulli_exporter_total_scrapes",
    "tautulli_up",
}


def parse(text: str) -> dict[str, float]:
    out = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            name, value = line.split(" ")
            out[name] = float(value)
    return out


class FakeTautulli:
    """A local HTTP server that answers /api/v2 the way Tautulli does."""

    def __init__(self, status=200, result="success", data=ACTIVITY):
        fake = self
        self.seen_paths: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.seen_paths.append(self.path)
                body = json.dumps(
                    {"response": {"result": result, "message": None, "data": data}}
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    @property
    def uri(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"


class RenderTest(unittest.TestCase):
    def test_names_match_the_replaced_exporter(self):
        self.assertEqual(set(parse(exporter.render(ACTIVITY, 1))), EXPECTED_NAMES)

    def test_values(self):
        m = parse(exporter.render(ACTIVITY, 7))
        self.assertEqual(m["tautulli_stream_count"], 3)
        self.assertEqual(m["tautulli_stream_count_transcode"], 1)
        self.assertEqual(m["tautulli_stream_direct_play"], 1)
        self.assertEqual(m["tautulli_stream_direct_stream"], 1)
        self.assertEqual(m["tautulli_bandwidth_total"], 42000)
        self.assertEqual(m["tautulli_bandwidth_lan"], 30000)
        self.assertEqual(m["tautulli_bandwidth_wan"], 12000)
        self.assertEqual(m["tautulli_exporter_total_scrapes"], 7)
        self.assertEqual(m["tautulli_up"], 1)

    def test_failure_reports_down_and_no_stale_gauges(self):
        m = parse(exporter.render(None, 2))
        self.assertEqual(m["tautulli_up"], 0)
        self.assertNotIn("tautulli_stream_count", m)

    def test_missing_and_empty_fields_read_zero(self):
        m = parse(exporter.render({"stream_count": ""}, 1))
        self.assertEqual(m["tautulli_stream_count"], 0)
        self.assertEqual(m["tautulli_bandwidth_wan"], 0)

    def test_large_values_are_not_rounded(self):
        m = exporter.render({"total_bandwidth": 1234567}, 1)
        self.assertIn("tautulli_bandwidth_total 1234567\n", m)

    def test_every_sample_has_help_and_type(self):
        text = exporter.render(ACTIVITY, 1)
        for name in EXPECTED_NAMES:
            self.assertIn(f"# HELP {name} ", text)
            self.assertIn(f"# TYPE {name} ", text)


class CollectTest(unittest.TestCase):
    def test_success_against_a_live_socket(self):
        with FakeTautulli() as fake:
            m = parse(exporter.collect(fake.uri, "k3y", 2))
            self.assertEqual(m["tautulli_up"], 1)
            self.assertEqual(m["tautulli_stream_count"], 3)
            self.assertIn("cmd=get_activity", fake.seen_paths[0])
            self.assertIn("apikey=k3y", fake.seen_paths[0])

    def test_trailing_slash_on_the_uri(self):
        with FakeTautulli() as fake:
            exporter.collect(fake.uri + "/", "k", 2)
            self.assertTrue(fake.seen_paths[0].startswith("/api/v2?"))

    def test_api_error_result_is_down(self):
        with FakeTautulli(result="error", data={}) as fake:
            self.assertEqual(
                parse(exporter.collect(fake.uri, "k", 2))["tautulli_up"], 0
            )

    def test_http_error_is_down(self):
        with FakeTautulli(status=500) as fake:
            self.assertEqual(
                parse(exporter.collect(fake.uri, "k", 2))["tautulli_up"], 0
            )

    def test_unreachable_is_down(self):
        m = parse(exporter.collect("http://127.0.0.1:1", "k", 1))
        self.assertEqual(m["tautulli_up"], 0)

    def test_scrape_counter_rises(self):
        with FakeTautulli() as fake:
            a = parse(exporter.collect(fake.uri, "k", 2))
            b = parse(exporter.collect(fake.uri, "k", 2))
            self.assertEqual(
                b["tautulli_exporter_total_scrapes"],
                a["tautulli_exporter_total_scrapes"] + 1,
            )


class HandlerTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTautulli().__enter__()
        handler = exporter.make_handler(self.fake.uri, "k", 2)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.fake.__exit__()

    def test_metrics_endpoint(self):
        with urllib.request.urlopen(self.base + "/metrics", timeout=3) as r:
            self.assertEqual(r.status, 200)
            self.assertTrue(r.headers["Content-Type"].startswith("text/plain"))
            self.assertEqual(parse(r.read().decode())["tautulli_up"], 1)

    def test_healthz_does_not_call_tautulli(self):
        with urllib.request.urlopen(self.base + "/healthz", timeout=3) as r:
            self.assertEqual(r.status, 200)
        self.assertEqual(self.fake.seen_paths, [])

    def test_unknown_path_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.base + "/", timeout=3)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
