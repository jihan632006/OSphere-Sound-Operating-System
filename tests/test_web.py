"""End-to-end tests for the dashboard HTTP server (real sockets, loopback only)."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from typing import Any

import pytest

from osphere.config import Config
from osphere.web.server import DashboardServer, allowed_hosts_for


@pytest.fixture
def server(tmp_path: Path):
    config = Config(sandbox_dir=tmp_path, dry_run=True, stt_engine="text")
    dashboard = DashboardServer(config=config, host="127.0.0.1", port=0).start()
    try:
        yield dashboard
    finally:
        dashboard.stop()


def call(
    server: DashboardServer,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, str | None]:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=5)
    payload = None if body is None else json.dumps(body).encode("utf-8")
    sent = dict(headers or {})
    if payload is not None and "Content-Type" not in sent:
        sent["Content-Type"] = "application/json"
    connection.request(method, path, body=payload, headers=sent)
    response = connection.getresponse()
    data = response.read()
    content_type = response.getheader("Content-Type")
    status = response.status
    connection.close()
    return status, data, content_type


def get_json(server: DashboardServer, path: str) -> tuple[int, dict]:
    status, data, _ = call(server, "GET", path)
    return status, json.loads(data)


def test_dashboard_page_is_served(server: DashboardServer) -> None:
    status, body, content_type = call(server, "GET", "/")
    assert status == 200
    assert content_type is not None and content_type.startswith("text/html")
    assert b"OSphere" in body
    assert b"/api/events" in body  # the page really is wired to the live stream


def test_page_has_hardening_headers(server: DashboardServer) -> None:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=5)
    connection.request("GET", "/")
    response = connection.getresponse()
    response.read()
    csp = response.getheader("Content-Security-Policy") or ""
    assert "default-src 'none'" in csp
    assert response.getheader("X-Frame-Options") == "DENY"
    assert response.getheader("Cache-Control") == "no-store"
    connection.close()


def test_state_starts_empty(server: DashboardServer) -> None:
    status, snapshot = get_json(server, "/api/state")
    assert status == 200
    assert snapshot["turns"] == []
    assert snapshot["pending"] == []
    assert snapshot["status"] == "idle"
    assert snapshot["dry_run"] is True
    assert snapshot["version"]


def test_text_command_runs_through_the_api(server: DashboardServer) -> None:
    status, data, _ = call(server, "POST", "/api/text", {"text": "create a folder called Projects"})
    assert status == 200
    body = json.loads(data)
    assert body["status"] == "done"
    assert "mkdir" in body["record"]["turn"]["command"]["preview"]

    _, snapshot = get_json(server, "/api/state")
    assert len(snapshot["turns"]) == 1
    assert snapshot["turns"][0]["status"] == "ok"


def test_confirmation_round_trip(server: DashboardServer) -> None:
    status, data, _ = call(server, "POST", "/api/text", {"text": "delete Projects"})
    assert status == 200
    pending = json.loads(data)["pending"]
    assert pending["turn"]["command"]["risk"] == "DESTRUCTIVE"

    _, snapshot = get_json(server, "/api/state")
    assert len(snapshot["pending"]) == 1
    assert snapshot["turns"] == []

    status, data, _ = call(
        server, "POST", "/api/confirm", {"token": pending["token"], "approve": True}
    )
    assert status == 200
    assert json.loads(data)["status"] == "done"

    _, snapshot = get_json(server, "/api/state")
    assert snapshot["pending"] == []
    assert len(snapshot["turns"]) == 1


def test_bad_token_is_conflict(server: DashboardServer) -> None:
    status, data, _ = call(server, "POST", "/api/confirm", {"token": "nope", "approve": True})
    assert status == 409
    assert "error" in json.loads(data)


def test_bad_inputs_are_rejected(server: DashboardServer) -> None:
    assert call(server, "POST", "/api/text", {"text": "   "})[0] == 400
    assert call(server, "POST", "/api/text", {"text": 5})[0] == 400
    assert call(server, "POST", "/api/confirm", {"token": "x"})[0] == 400
    assert call(server, "POST", "/api/voice", {"action": "dance"})[0] == 400
    assert call(server, "GET", "/api/nope")[0] == 404

    status, data, _ = call(server, "POST", "/api/text", {"text": "help"}, {"Content-Type": "text/plain"})
    assert status == 415
    assert "application/json" in json.loads(data)["error"]


def test_invalid_json_is_rejected(server: DashboardServer) -> None:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=5)
    connection.request(
        "POST", "/api/text", body=b"{not json", headers={"Content-Type": "application/json"}
    )
    response = connection.getresponse()
    assert response.status == 400
    response.read()
    connection.close()


def test_foreign_origin_is_forbidden(server: DashboardServer) -> None:
    status, data, _ = call(
        server, "POST", "/api/text", {"text": "help"}, {"Origin": "http://evil.example"}
    )
    assert status == 403
    assert "Cross-origin" in json.loads(data)["error"]


def test_same_origin_post_is_allowed(server: DashboardServer) -> None:
    host, port = server.address
    status, data, _ = call(
        server,
        "POST",
        "/api/text",
        {"text": "help"},
        {"Origin": f"http://{host}:{port}"},
    )
    assert status == 200
    assert json.loads(data)["status"] == "done"


def test_foreign_host_header_is_forbidden(server: DashboardServer) -> None:
    status, data, _ = call(server, "GET", "/api/state", headers={"Host": "evil.example"})
    assert status == 403
    assert "loopback" in json.loads(data)["error"]


def test_voice_endpoint_requires_json(server: DashboardServer) -> None:
    status, data, _ = call(server, "POST", "/api/voice", {"action": "stop"})
    assert status == 200
    assert json.loads(data)["status"] == "idle"


def test_events_stream_opens_with_a_snapshot(server: DashboardServer) -> None:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=5)
    connection.request("GET", "/api/events")
    response = connection.getresponse()
    assert response.status == 200
    assert response.getheader("Content-Type", "").startswith("text/event-stream")

    assert response.fp.readline().startswith(b"retry:")
    assert response.fp.readline() == b"\n"
    line = response.fp.readline()
    while line and not line.startswith(b"data:"):
        line = response.fp.readline()
    hello = json.loads(line[len(b"data:") :])
    assert hello["type"] == "hello"
    assert hello["turns"] == []
    connection.close()


def test_oversized_body_is_rejected_without_reading_it(server: DashboardServer) -> None:
    import socket

    host, port = server.address
    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(
            b"POST /api/text HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\nContent-Length: 999999\r\n\r\n"
        )
        head = sock.recv(4096).decode("latin-1")
    assert " 413 " in head.splitlines()[0]


def test_favicon_is_empty(server: DashboardServer) -> None:
    assert call(server, "GET", "/favicon.ico")[0] == 204


def test_allowed_hosts_for_wildcard_bind_is_open() -> None:
    assert allowed_hosts_for("0.0.0.0") is None
    hosts = allowed_hosts_for("127.0.0.1")
    assert hosts is not None and {"localhost", "127.0.0.1", "::1"} <= hosts
