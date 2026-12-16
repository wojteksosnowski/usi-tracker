"""HereMapsService against a local HTTP server that speaks HERE-shaped JSON and records requests."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from usi_geo import HereMapsService


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests = []  # (path, {param: [values]})
        self.responder = lambda path, query: (200, {"items": []})

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        self.server.requests.append((parts.path, query))
        status, body = self.server.responder(parts.path, query)
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


@pytest.fixture
def here():
    server = _Server()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, HereMapsService("secret-key", base_url=server.url)
    server.shutdown()
    server.server_close()


def test_geocode_sends_encoded_address_and_key(here):
    server, svc = here
    address = "ul. Złota 59/ap. 3, 00-120 Warszawa & okolice"
    server.responder = lambda p, q: (200, {"items": [{"position": {"lat": 52.2, "lng": 21.0}}]})
    svc.geocode_address(address)
    path, query = server.requests[0]
    assert path == "/v1/geocode"
    assert query["q"] == [address]  # decoded by the server: special chars survived encoding
    assert query["apiKey"] == ["secret-key"]


def test_geocode_returns_first_item_position(here):
    server, svc = here
    server.responder = lambda p, q: (200, {"items": [
        {"position": {"lat": 51.1, "lng": 17.03}}, {"position": {"lat": 1.0, "lng": 2.0}}]})
    assert svc.geocode_address("Wroclaw") == (51.1, 17.03)


@pytest.mark.parametrize("body", [{"items": []}, {}, {"items": [{}]}, {"items": [{"position": {}}]}])
def test_geocode_without_usable_position(here, body):
    server, svc = here
    server.responder = lambda p, q: (200, body)
    assert svc.geocode_address("x") == (None, None)


@pytest.mark.parametrize("status", [400, 401, 429, 500, 503])
def test_geocode_http_errors_give_none(here, status):
    server, svc = here
    server.responder = lambda p, q: (status, {"error": "nope"})
    assert svc.geocode_address("x") == (None, None)


def test_geocode_invalid_json_gives_none(here):
    server, svc = here
    server.responder = lambda p, q: (200, b"<html>not json</html>")
    assert svc.geocode_address("x") == (None, None)


def test_geocode_empty_input_makes_no_request(here):
    server, svc = here
    assert svc.geocode_address("") == (None, None)
    assert HereMapsService("", base_url=server.url).geocode_address("Warszawa") == (None, None)
    assert server.requests == []


def test_geocode_timeout_gives_none(here):
    server, _ = here
    svc = HereMapsService("key", base_url=f"http://127.0.0.1:{server.server_port}", timeout=0.3)
    server.responder = lambda p, q: (time.sleep(1.0), (200, {"items": []}))[1]
    started = time.monotonic()
    assert svc.geocode_address("slow") == (None, None)
    assert time.monotonic() - started < 0.9              # gave up after the configured timeout, not the server delay


def test_default_timeout_is_unchanged():
    assert HereMapsService("key").timeout == 10


def test_fetch_places_queries_every_category_with_params(here):
    server, svc = here
    svc.fetch_places(52.25, 21.5)
    assert len(server.requests) == len(HereMapsService.HERE_CATEGORIES)
    sent = {q["categories"][0] for _, q in server.requests}
    assert sent == {"100-1000", "200-2000", "300-3000", "400-4000", "600-6000", "700-7000", "800-8000"}
    for path, q in server.requests:
        assert path == "/v1/browse"
        assert q["at"] == ["52.25,21.5"]
        assert q["radius"] == ["2000"] and q["limit"] == ["5"]
        assert q["apiKey"] == ["secret-key"]


def _item(pid, title, dist, cat=None, lat=52.0, lng=21.0):
    item = {"id": pid, "title": title, "distance": dist, "address": {"label": f"{title} addr"},
            "position": {"lat": lat, "lng": lng}}
    if cat:
        item["categories"] = [{"name": cat}]
    return item


def test_fetch_places_sorts_dedups_and_labels(here):
    server, svc = here

    def responder(path, q):
        cat = q["categories"][0]
        if cat == "100-1000":
            return 200, {"items": [_item("a", "Far", 900, "Restauracja"), _item("shared", "Shared", 300)]}
        if cat == "400-4000":
            return 200, {"items": [_item("b", "Near", 50, "Przystanek"), _item("shared", "Shared", 300)]}
        return 200, {"items": []}

    server.responder = responder
    places = svc.fetch_places(52.0, 21.0)
    assert [p["id"] for p in places] == ["b", "shared", "a"]  # ascending distance, shared kept once
    by_id = {p["id"]: p for p in places}
    assert by_id["b"]["category"] == "transport" and by_id["b"]["category_label"] == "Przystanek"
    assert by_id["a"]["category"] == "food" and by_id["a"]["name"] == "Far"
    assert by_id["a"]["address"] == "Far addr" and (by_id["a"]["lat"], by_id["a"]["lon"]) == (52.0, 21.0)
    assert by_id["shared"]["category_label"] in ("food", "transport")  # no categories: falls back to key


def test_fetch_places_survives_failing_categories_and_sparse_items(here):
    server, svc = here

    def responder(path, q):
        cat = q["categories"][0]
        if cat == "100-1000":
            return 500, {"error": "boom"}
        if cat == "200-2000":
            return 200, b"garbage"
        if cat == "300-3000":
            return 200, {"items": [{"id": "min", "distance": 10}]}  # no title/address/position
        return 200, {"items": []}

    server.responder = responder
    places = svc.fetch_places(52.0, 21.0)
    assert places == [{"id": "min", "category": "outdoor", "category_label": "outdoor", "name": "",
                       "address": "", "distance": 10, "lat": None, "lon": None}]


def test_fetch_places_without_key_makes_no_request(here):
    server, _ = here
    assert HereMapsService("", base_url=server.url).fetch_places(52.0, 21.0) == []
    assert server.requests == []


def test_build_url_contains_requested_options():
    url = HereMapsService("k1").build_here_url(52.2, 21.0, zoom=15, width=800, height=400, pois=True)
    assert url.startswith("https://image.maps.hereapi.com/mia/v3/base/mc/overlay:zoom=15/800x400/png?")
    query = parse_qs(urlsplit(url).query)
    assert query["apiKey"] == ["k1"]
    assert query["overlay"] == ["point:52.2,21.0|size=large;icon=bubble"]
    assert query["style"] == ["explore.satellite.day"]
    assert query["features"] == ["pois:enabled"]
    assert query["lang"] == ["pl"]


def test_build_url_dark_and_explicit_style():
    svc = HereMapsService("k")
    assert parse_qs(urlsplit(svc.build_here_url(1, 2, dark=True)).query)["style"] == ["explore.satellite.night"]
    assert parse_qs(urlsplit(svc.build_here_url(1, 2, dark=True, style="x.y")).query)["style"] == ["x.y"]


@pytest.mark.live
def test_live_geocode_warsaw_address():
    key = os.environ.get("HERE_API_KEY")
    if not key:
        pytest.skip("HERE_API_KEY not set")
    lat, lon = HereMapsService(key).geocode_address("Plac Defilad 1, 00-901 Warszawa, Polska")
    assert lat is not None and lon is not None
    assert 52.0 < lat < 52.4 and 20.8 < lon < 21.3  # Warsaw bounding box
