"""Integration tests for FastAPI HTTP and WebSocket endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.app import ServerState, create_app
from server.win_input import INPUT, WinMouseController


def make_test_client(pin: str | None = "1234"):
    events: list[INPUT] = []
    ctrl = WinMouseController(
        sensitivity=1.0,
        acceleration=0.0,
        send_fn=lambda inputs: (events.extend(inputs), len(inputs))[1],
    )
    state = ServerState(controller=ctrl, pin=pin)
    app = create_app(state)
    return TestClient(app), events, state


def test_http_serves_mobile_ui_and_health():
    client, _, _ = make_test_client(pin="9999")

    res = client.get("/")
    assert res.status_code == 200
    assert "Remote Mouse" in res.text
    assert "trackpad" in res.text

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "pin_required": True,
        "clients": 0,
        "sensitivity": 1.0,
    }


def test_websocket_pin_auth_and_mouse_actions():
    client, events, state = make_test_client(pin="4321")

    # Wrong PIN via JSON auth frame
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "auth", "pin": "0000"})
        msg = ws.receive_json()
        assert msg["t"] == "auth_error"

    # Valid PIN via query parameter
    with client.websocket_connect("/ws?pin=4321") as ws:
        ok = ws.receive_json()
        assert ok["t"] == "auth_ok"
        assert len(state.connected_clients) == 1

        ws.send_json({"t": "m", "dx": 10, "dy": -5})
        ws.send_json({"t": "c", "b": "left", "n": 1})
        ws.send_json({"t": "s", "dx": 0, "dy": 5})
        ws.send_json({"t": "d", "b": "left"})
        ws.send_json({"t": "ping", "ts": 12345})

        pong = ws.receive_json()
        assert pong == {"t": "pong", "ts": 12345, "uipi_blocked": False}

    # On disconnect, held buttons must be released automatically
    assert len(state.connected_clients) == 0
    assert len(state.controller._pressed_buttons) == 0
    # Move(1) + Click(2) + Scroll(1) + Down(1) + AutoReleaseUp(1) = 6 inputs
    assert len(events) == 6


def test_websocket_without_pin_allows_direct_connect():
    client, _, _ = make_test_client(pin=None)
    with client.websocket_connect("/ws") as ws:
        ok = ws.receive_json()
        assert ok["t"] == "auth_ok"
        ws.send_json({"t": "sc", "keys": ["alt", "tab"]})
        ws.send_json({"t": "ping", "ts": 1})
        assert ws.receive_json()["t"] == "pong"
