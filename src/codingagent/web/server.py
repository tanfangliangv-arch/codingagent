"""Zero-dependency HTTP + SSE Web Studio server powered by Python stdlib ThreadingHTTPServer."""

from __future__ import annotations

import json
import mimetypes
import queue
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from codingagent.config import AgentConfig
from codingagent.tools.safety import SecurityViolationError
from codingagent.web.session_manager import WebSessionManager

STATIC_DIR = Path(__file__).resolve().parent / "static"


class CodingAgentWebServer(ThreadingHTTPServer):
    """ThreadingHTTPServer bound to a WebSessionManager instance."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        manager: WebSessionManager,
    ) -> None:
        self.manager = manager
        super().__init__(server_address, CodingAgentRequestHandler)


class CodingAgentRequestHandler(BaseHTTPRequestHandler):
    """Serves static Web Studio UI and JSON / SSE backend endpoints."""

    server: CodingAgentWebServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep terminal clean unless debugging
        return

    def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        if not raw.strip():
            return {}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        content_type, _ = mimetypes.guess_type(str(target))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript",
            "application/json",
        ):
            content_type += "; charset=utf-8"

        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------
    # GET routes
    # ------------------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            if path == "/api/state":
                self._send_json(self.server.manager.get_state())
                return

            if path == "/api/sessions":
                self._send_json({"sessions": self.server.manager.list_sessions()})
                return

            if path == "/api/files":
                rel_dir = (qs.get("path") or ["."])[0]
                self._send_json(
                    {
                        "path": rel_dir,
                        "items": self.server.manager.list_workspace_files(rel_dir),
                    }
                )
                return

            if path == "/api/file":
                rel_path = (qs.get("path") or [""])[0]
                if not rel_path:
                    self._send_json({"error": "Missing `path` query parameter"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(self.server.manager.read_workspace_file(rel_path))
                return

            if path == "/api/map":
                sub_path = (qs.get("path") or ["."])[0]
                self._send_json({"map": self.server.manager.get_repo_map(sub_path)})
                return

            if path == "/api/diff":
                self._send_json(self.server.manager.get_diff_summary())
                return

            if path in ("/", "/index.html"):
                self._serve_static("index.html")
                return

            if path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return

            self.send_error(HTTPStatus.NOT_FOUND)
        except SecurityViolationError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    # ------------------------------------------------------------------
    # POST routes
    # ------------------------------------------------------------------

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()

            if path == "/api/config":
                state = self.server.manager.update_config(body)
                self._send_json(state)
                return

            if path == "/api/sessions/new":
                state = self.server.manager.switch_session(None)
                self._send_json(state)
                return

            if path == "/api/sessions/switch":
                sid = str(body.get("session_id") or "").strip()
                if not sid:
                    self._send_json({"error": "Missing session_id"}, HTTPStatus.BAD_REQUEST)
                    return
                state = self.server.manager.switch_session(sid)
                self._send_json(state)
                return

            if path == "/api/undo":
                self._send_json(self.server.manager.undo_last_edit())
                return

            if path == "/api/approval":
                aid = str(body.get("approval_id") or "").strip()
                approved = bool(body.get("approved", False))
                ok = self.server.manager.approval_gate.resolve(aid, approved)
                self._send_json({"ok": ok, "approval_id": aid, "approved": approved})
                return

            if path == "/api/chat/stream":
                prompt = str(body.get("prompt") or "").strip()
                workflow = str(body.get("workflow") or "").strip().lower()
                if not prompt and not workflow:
                    self._send_json({"error": "请输入问题或选择快捷任务。"}, HTTPStatus.BAD_REQUEST)
                    return
                self._handle_chat_sse(prompt=prompt, workflow=workflow)
                return

            self.send_error(HTTPStatus.NOT_FOUND)
        except json.JSONDecodeError:
            self._send_json({"error": "Invalid JSON body"}, HTTPStatus.BAD_REQUEST)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _handle_chat_sse(self, prompt: str, workflow: str) -> None:
        ev_queue = self.server.manager.start_turn_stream(prompt=prompt, workflow=workflow)

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        while True:
            try:
                item = ev_queue.get(timeout=15.0)
            except queue.Empty:
                # Keep-alive SSE comment
                try:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                except OSError:
                    break
                continue

            if item is None:
                break

            event_name = item["event"]
            data_json = json.dumps(item["data"], ensure_ascii=False)
            frame = f"event: {event_name}\ndata: {data_json}\n\n".encode("utf-8")
            try:
                self.wfile.write(frame)
                self.wfile.flush()
            except OSError:
                break


def create_web_server(
    config: AgentConfig, host: str = "127.0.0.1", port: int = 8765
) -> CodingAgentWebServer:
    """Instantiate a CodingAgentWebServer ready to serve requests."""
    manager = WebSessionManager(config)
    return CodingAgentWebServer((host, port), manager)


def run_web_server(
    config: AgentConfig,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> int:
    """Start CodingAgent Web Studio and block until Ctrl+C."""
    server = create_web_server(config, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"

    print(f"\n✨ CodingAgent Web Studio 已启动: {url}")
    print(f"   Workspace : {config.workspace}")
    print(f"   Provider  : {server.manager.config.provider} ({server.manager.config.model})")
    if server.manager.fallback_notice:
        print(f"   提示      : {server.manager.fallback_notice}")
    print("   按 Ctrl+C 停止服务。\n")

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭 CodingAgent Web Studio...")
    finally:
        server.server_close()
        server.manager.close()
    return 0
