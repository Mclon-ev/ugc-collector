"""轻量级本地 HTTP 取数桥（仅监听 127.0.0.1，供 Chrome 扩展拉取任务并回传结果）。"""
from __future__ import annotations

import json
import queue
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

DEFAULT_BRIDGE_PORT = 47851


def _platform_of(kind: str, params: dict[str, Any] | None = None) -> str:
    if kind == "cleanup_tabs" and params:
        plat = str(params.get("platform") or "")
        if plat in ("taobao", "xhs", "douyin"):
            return plat
    if kind.startswith("taobao_"):
        return "taobao"
    if kind.startswith("xhs_"):
        return "xhs"
    if kind.startswith("dy_"):
        return "douyin"
    return "other"


class BridgeTimeoutError(TimeoutError):
    """等待 Chrome 扩展连接或回传结果超时。"""


class BridgeServer:
    def __init__(self, port: int = DEFAULT_BRIDGE_PORT) -> None:
        self.port = port
        self._queues: dict[str, queue.Queue[dict[str, Any]]] = {
            "taobao": queue.Queue(),
            "xhs": queue.Queue(),
            "douyin": queue.Queue(),
            "other": queue.Queue(),
        }
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self.last_extension_seen: float = 0.0
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _allow_origin(self) -> bool:
                origin = self.headers.get("Origin", "")
                return origin.startswith("chrome-extension://") or origin == ""

            def _send_json(self, code: int, payload: Any) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._send_json(200, {"ok": True, "app": "ugc-collector"})
                    return
                if not self._allow_origin():
                    self._send_json(403, {"error": "forbidden origin"})
                    return
                if self.path.startswith("/next"):
                    import time
                    server.last_extension_seen = time.time()
                    qs = parse_qs(urlparse(self.path).query)
                    platform = (qs.get("platform") or [""])[0]
                    task = server._pop_task(platform)
                    if task is not None:
                        self._send_json(200, task)
                    else:
                        self.send_response(204)
                        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
                        self.end_headers()
                    return
                self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:
                if not self._allow_origin():
                    self._send_json(403, {"error": "forbidden origin"})
                    return
                if self.path == "/result":
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    raw = self.rfile.read(length) if length > 0 else b"{}"
                    data = json.loads(raw.decode("utf-8"))
                    task_id = str(data.get("id") or "")
                    with server._lock:
                        entry = server._pending.get(task_id)
                        if entry:
                            ev, holder = entry
                            holder.update(data)
                            ev.set()
                    self._send_json(200, {"ok": True})
                    return
                self._send_json(404, {"error": "not found"})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    def _pop_task(self, platform: str = "") -> dict[str, Any] | None:
        if platform:
            q = self._queues.get(platform)
            if not q:
                return None
            try:
                return q.get_nowait()
            except queue.Empty:
                return None
        for q in self._queues.values():
            try:
                return q.get_nowait()
            except queue.Empty:
                continue
        return None

    def request(self, kind: str, params: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        task_id = uuid.uuid4().hex[:12]
        ev = threading.Event()
        holder: dict[str, Any] = {}
        with self._lock:
            self._pending[task_id] = (ev, holder)
        self._queues[_platform_of(kind, params)].put({"id": task_id, "kind": kind, "params": params})
        try:
            if not ev.wait(timeout):
                raise BridgeTimeoutError(
                    "等待 Chrome 扩展取数桥响应超时。请确认已在 Chrome 加载 extension/ 目录，且 Chrome 处于打开状态。"
                )
            return holder
        finally:
            with self._lock:
                self._pending.pop(task_id, None)


_BRIDGE_LOCK = threading.Lock()
_SHARED_BRIDGES: dict[int, tuple[BridgeServer, int]] = {}


def acquire_bridge(port: int = DEFAULT_BRIDGE_PORT) -> BridgeServer:
    """获取指定端口的共享取数桥（引用计数），支持多平台并发共用同一端口。"""
    with _BRIDGE_LOCK:
        entry = _SHARED_BRIDGES.get(port)
        if entry is None:
            srv = BridgeServer(port=port)
            srv.start()
            _SHARED_BRIDGES[port] = (srv, 1)
            return srv
        srv, refcount = entry
        _SHARED_BRIDGES[port] = (srv, refcount + 1)
        return srv


def release_bridge(port: int = DEFAULT_BRIDGE_PORT) -> None:
    """释放共享取数桥引用，归零时停止服务。"""
    with _BRIDGE_LOCK:
        entry = _SHARED_BRIDGES.get(port)
        if entry is None:
            return
        srv, refcount = entry
        if refcount <= 1:
            _SHARED_BRIDGES.pop(port, None)
            srv.stop()
        else:
            _SHARED_BRIDGES[port] = (srv, refcount - 1)
