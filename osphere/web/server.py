"""A tiny, dependency-free HTTP server for the OSphere dashboard.

Deliberately boring: ``http.server`` from the standard library, one HTML file,
JSON endpoints and Server-Sent Events.  Nothing to install, nothing to build,
and it still works offline on the Ubuntu demo machine.

Endpoints
---------
    GET  /              the dashboard page
    GET  /api/state     snapshot: turns, status, parked confirmations
    GET  /api/events    Server-Sent Events stream (live transcript/intent/result)
    POST /api/text      {"text": "open firefox"}
    POST /api/confirm   {"token": "...", "approve": true|false}
    POST /api/voice     {"action": "start"|"stop"}

Safety
------
* binds to ``127.0.0.1`` by default and rejects requests whose ``Host`` header
  is not loopback (DNS-rebinding protection);
* mutating requests must be ``application/json`` and same-origin;
* bodies are capped, every response is ``no-store``, and no CORS headers are
  ever sent, so another site cannot read this API from the browser.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from osphere import __version__
from osphere.config import Config
from osphere.web.dashboard import DashboardController

logger = logging.getLogger("osphere.web")

DASHBOARD_HTML = Path(__file__).with_name("dashboard.html")
MAX_BODY = 64 * 1024
KEEPALIVE_SECONDS = 15.0
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
WILDCARD_HOSTS = {"0.0.0.0", "::", ""}

DASHBOARD_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "connect-src 'self'; "
    "img-src 'self' data:; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)


def _hostname(value: str) -> str | None:
    """Extract a lowercase hostname from a ``Host`` header or origin."""
    try:
        parsed = urlsplit("//" + value) if "//" not in value else urlsplit(value)
    except ValueError:
        return None
    return parsed.hostname.lower() if parsed.hostname else None


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        controller: DashboardController,
        allowed_hosts: set[str] | None,
    ) -> None:
        self.controller = controller
        self.allowed_hosts = allowed_hosts
        self.stop_event = threading.Event()
        super().__init__(address, DashboardHandler)


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = f"OSphere/{__version__}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # -- plumbing ----------------------------------------------------------
    @property
    def app(self) -> DashboardHTTPServer:
        return cast(DashboardHTTPServer, self.server)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.debug("%s - %s", self.address_string(), format % args)

    def _host_ok(self) -> bool:
        allowed = self.app.allowed_hosts
        if allowed is None:  # explicitly bound to a public interface
            return True
        return _hostname(self.headers.get("Host", "")) in allowed

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True  # curl / the page itself on same-origin fetches
        origin_host = _hostname(origin)
        request_host = _hostname(self.headers.get("Host", ""))
        if origin_host is None or request_host is None:
            return False
        return origin_host == request_host

    def _send(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *extra_headers: tuple[str, str],
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):  # pragma: no cover
                self.close_connection = True

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    # -- GET ---------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        try:
            if not self._host_ok():
                return self._error(HTTPStatus.FORBIDDEN, "This dashboard only answers on loopback.")
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                return self._serve_dashboard()
            if path == "/api/state":
                return self._send_json(HTTPStatus.OK, self.app.controller.snapshot())
            if path == "/api/events":
                return self._stream_events()
            if path in ("/favicon.ico", "/apple-touch-icon.png"):
                self.send_response(HTTPStatus.NO_CONTENT)
                self.end_headers()
                return None
            return self._error(HTTPStatus.NOT_FOUND, f"Unknown path: {path}")
        except (BrokenPipeError, ConnectionResetError):  # pragma: no cover
            self.close_connection = True
        except Exception:  # pragma: no cover - defensive
            logger.exception("dashboard GET failed")
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "The dashboard hit an internal error.")

    def _serve_dashboard(self) -> None:
        try:
            html = DASHBOARD_HTML.read_bytes()
        except OSError as exc:  # pragma: no cover - packaged badly
            return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"Dashboard file missing: {exc}")
        self._send(
            HTTPStatus.OK,
            html,
            "text/html; charset=utf-8",
            ("Content-Security-Policy", DASHBOARD_CSP),
        )

    # -- SSE ---------------------------------------------------------------
    def _stream_events(self) -> None:
        controller = self.app.controller
        channel = controller.hub.subscribe()
        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def write(event: dict[str, Any]) -> None:
            payload = json.dumps(event, ensure_ascii=False)
            self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
            self.wfile.flush()

        try:
            self.wfile.write(b"retry: 1000\n\n")
            write({"type": "hello", **controller.snapshot()})
            while not self.app.stop_event.is_set():
                try:
                    event = channel.get(timeout=KEEPALIVE_SECONDS)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    continue
                if event.get("type") == "bye":
                    break
                write(event)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            controller.hub.unsubscribe(channel)

    # -- POST --------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802 - http.server API
        try:
            if not self._host_ok():
                return self._error(HTTPStatus.FORBIDDEN, "This dashboard only answers on loopback.")
            if not self._origin_ok():
                return self._error(HTTPStatus.FORBIDDEN, "Cross-origin requests are not allowed.")
            if "application/json" not in (self.headers.get("Content-Type") or "").lower():
                return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send application/json.")

            payload = self._read_json()
            if payload is None:
                return None

            path = urlsplit(self.path).path
            controller = self.app.controller

            if path == "/api/text":
                text = payload.get("text")
                if not isinstance(text, str) or not text.strip():
                    return self._error(HTTPStatus.BAD_REQUEST, "'text' must be a non-empty string.")
                return self._send_json(HTTPStatus.OK, controller.submit_text(text))

            if path == "/api/confirm":
                token = payload.get("token")
                approve = payload.get("approve")
                if not isinstance(token, str) or not isinstance(approve, bool):
                    return self._error(
                        HTTPStatus.BAD_REQUEST, "'token' (string) and 'approve' (bool) are required."
                    )
                status, body = controller.resolve(token, approve)
                return self._send_json(status, body)

            if path == "/api/voice":
                action = payload.get("action")
                if action == "start":
                    return self._send_json(HTTPStatus.OK, controller.start_voice())
                if action == "stop":
                    return self._send_json(HTTPStatus.OK, controller.stop_voice())
                return self._error(
                    HTTPStatus.BAD_REQUEST, "'action' must be 'start' or 'stop'."
                )

            return self._error(HTTPStatus.NOT_FOUND, f"Unknown path: {path}")
        except (BrokenPipeError, ConnectionResetError):  # pragma: no cover
            self.close_connection = True
        except Exception:  # pragma: no cover - defensive
            logger.exception("dashboard POST failed")
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "The dashboard hit an internal error.")

    def _read_json(self) -> dict[str, Any] | None:
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length or 0)
        except ValueError:
            self._error(HTTPStatus.BAD_REQUEST, "Invalid Content-Length.")
            return None
        if length > MAX_BODY:
            self.close_connection = True
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body is too large.")
            return None
        if length <= 0:
            self._error(HTTPStatus.BAD_REQUEST, "The request body is empty.")
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._error(HTTPStatus.BAD_REQUEST, "The request body is not valid JSON.")
            return None
        if not isinstance(payload, dict):
            self._error(HTTPStatus.BAD_REQUEST, "The request body must be a JSON object.")
            return None
        return payload


def allowed_hosts_for(bind_host: str) -> set[str] | None:
    """Loopback-only by default; ``None`` means "anything" for a LAN bind."""
    host = (bind_host or "").strip().lower()
    if host in WILDCARD_HOSTS:
        return None
    return LOOPBACK_NAMES | {host}


class DashboardServer:
    """Owns the HTTP server thread, so the CLI and tests share one API."""

    def __init__(
        self,
        controller: DashboardController | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        config: Config | None = None,
    ) -> None:
        self.controller = controller or DashboardController(config=config or Config())
        self._server = DashboardHTTPServer(
            (host, port), self.controller, allowed_hosts_for(host)
        )
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    @property
    def url(self) -> str:
        host, port = self.address
        if host in WILDCARD_HOSTS:
            host = "127.0.0.1"
        if ":" in host:  # IPv6 literal
            host = f"[{host}]"
        return f"http://{host}:{port}/"

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> "DashboardServer":
        if self.is_running:
            return self
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="osphere-dashboard",
            daemon=True,
        )
        self._thread.start()
        return self

    def wait(self) -> None:
        while not self._server.stop_event.is_set():
            if self._thread is not None and not self._thread.is_alive():
                return
            self._server.stop_event.wait(0.25)

    def stop(self) -> None:
        self._server.stop_event.set()
        self.controller.hub.publish({"type": "bye"})
        self.controller.stop()
        if self.is_running:
            self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> "DashboardServer":
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()
