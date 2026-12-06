"""FastAPI + WebSocket server for Remote Mouse."""

from __future__ import annotations

import hmac
import json
import socket
from pathlib import Path
from typing import Callable, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .win_input import WinMouseController

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MOBILE_HTML_PATH = PROJECT_ROOT / "mobile" / "remote-mouse.html"


def get_local_ips() -> list[str]:
    """Return non-loopback IPv4 addresses available on this machine."""
    ips: list[str] = []
    # Primary outbound interface IP
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass

    # All interface IPs resolved for hostname
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("127.") and addr not in ips:
                ips.append(addr)
    except OSError:
        pass

    return ips or ["127.0.0.1"]


class ServerState:
    """Mutable runtime state shared between GUI/CLI and FastAPI endpoints."""

    def __init__(
        self,
        controller: Optional[WinMouseController] = None,
        pin: Optional[str] = None,
        on_clients_change: Optional[Callable[[list[str]], None]] = None,
        on_event_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.controller = controller or WinMouseController()
        self.pin = pin
        self.on_clients_change = on_clients_change
        self.on_event_log = on_event_log
        self.connected_clients: dict[int, str] = {}

    def verify_pin(self, candidate: Optional[str]) -> bool:
        if not self.pin:
            return True
        if not candidate:
            return False
        return hmac.compare_digest(str(candidate).strip(), str(self.pin).strip())

    def register_client(self, ws_id: int, label: str) -> None:
        self.connected_clients[ws_id] = label
        if self.on_clients_change:
            self.on_clients_change(list(self.connected_clients.values()))

    def unregister_client(self, ws_id: int) -> None:
        self.connected_clients.pop(ws_id, None)
        if not self.connected_clients:
            self.controller.release_all_buttons()
        if self.on_clients_change:
            self.on_clients_change(list(self.connected_clients.values()))

    def log(self, msg: str) -> None:
        if self.on_event_log:
            self.on_event_log(msg)


def _handle_input_message(ctrl: WinMouseController, msg: dict) -> Optional[dict]:
    t = msg.get("t")
    if t == "m":
        ctrl.move_relative(float(msg.get("dx", 0.0)), float(msg.get("dy", 0.0)))
    elif t == "c":
        ctrl.click(str(msg.get("b", "left")), int(msg.get("n", 1)))
    elif t == "d":
        ctrl.button_down(str(msg.get("b", "left")))
    elif t == "u":
        ctrl.button_up(str(msg.get("b", "left")))
    elif t == "s":
        ctrl.scroll(float(msg.get("dx", 0.0)), float(msg.get("dy", 0.0)))
    elif t == "z":
        ctrl.zoom(float(msg.get("d", 0.0)))
    elif t == "k":
        ctrl.key_tap(str(msg.get("k", "")))
    elif t == "sc":
        keys = msg.get("keys")
        if isinstance(keys, list):
            ctrl.send_shortcut([str(k) for k in keys])
    elif t == "txt":
        ctrl.type_text(str(msg.get("v", "")))
    elif t == "sens":
        val = msg.get("v")
        if val is not None:
            ctrl.sensitivity = max(0.2, min(6.0, float(val)))
    elif t == "ping":
        return {
            "t": "pong",
            "ts": msg.get("ts"),
            "uipi_blocked": ctrl.last_uipi_blocked,
        }
    return None


def create_app(state: Optional[ServerState] = None) -> FastAPI:
    """Create and configure the FastAPI Remote Mouse application."""
    app_state = state or ServerState()
    app = FastAPI(title="Remote Mouse Server")
    app.state.remote_mouse = app_state

    # Allow standalone mobile HTML file (file:// / null origin) to probe /health
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @app.get("/")
    async def serve_mobile_ui():
        if MOBILE_HTML_PATH.is_file():
            return FileResponse(
                MOBILE_HTML_PATH,
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        return HTMLResponse("<h1>Mobile UI not found</h1>", status_code=404)

    @app.get("/health")
    async def health():
        return JSONResponse({
            "status": "ok",
            "pin_required": bool(app_state.pin),
            "clients": len(app_state.connected_clients),
            "sensitivity": app_state.controller.sensitivity,
        })

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        await websocket.accept()
        ws_id = id(websocket)
        client_host = websocket.client.host if websocket.client else "unknown"
        query_pin = websocket.query_params.get("pin")
        authed = app_state.verify_pin(query_pin)

        try:
            if len(app_state.connected_clients) >= 1:
                await websocket.send_json({
                    "t": "auth_error",
                    "message": "Another phone is already connected. Disconnect it first.",
                })
                await websocket.close(code=4002)
                app_state.log(f"Rejected {client_host} (only 1 phone allowed at a time)")
                return

            if not authed:
                raw_auth = await websocket.receive_text()
                auth_msg = json.loads(raw_auth)
                if auth_msg.get("t") == "auth" and app_state.verify_pin(auth_msg.get("pin")):
                    authed = True
                else:
                    await websocket.send_json({"t": "auth_error", "message": "Invalid PIN"})
                    await websocket.close(code=4001)
                    app_state.log(f"Rejected connection from {client_host} (bad PIN)")
                    return

            if len(app_state.connected_clients) >= 1:
                await websocket.send_json({
                    "t": "auth_error",
                    "message": "Another phone is already connected. Disconnect it first.",
                })
                await websocket.close(code=4002)
                app_state.log(f"Rejected {client_host} (only 1 phone allowed at a time)")
                return

            app_state.register_client(ws_id, client_host)
            app_state.log(f"Phone connected: {client_host}")
            await websocket.send_json({
                "t": "auth_ok",
                "sensitivity": app_state.controller.sensitivity,
            })

            while True:
                raw = await websocket.receive_text()
                msg = json.loads(raw)
                reply = _handle_input_message(app_state.controller, msg)
                if reply is not None:
                    await websocket.send_json(reply)
        except WebSocketDisconnect:
            pass
        except json.JSONDecodeError:
            await websocket.close(code=1003)
        finally:
            if ws_id in app_state.connected_clients:
                app_state.unregister_client(ws_id)
                app_state.log(f"Phone disconnected: {client_host}")

    return app
