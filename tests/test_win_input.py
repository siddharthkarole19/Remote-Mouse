"""Tests for WinMouseController and Win32 SendInput struct packing."""

from __future__ import annotations

import ctypes

from server.win_input import (
    INPUT,
    INPUT_KEYBOARD,
    INPUT_MOUSE,
    KEYEVENTF_KEYUP,
    KEYEVENTF_UNICODE,
    MOUSEEVENTF_HWHEEL,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    MOUSEEVENTF_MIDDLEDOWN,
    MOUSEEVENTF_MIDDLEUP,
    MOUSEEVENTF_MOVE,
    MOUSEEVENTF_RIGHTDOWN,
    MOUSEEVENTF_RIGHTUP,
    MOUSEEVENTF_WHEEL,
    MOUSEEVENTF_XDOWN,
    MOUSEEVENTF_XUP,
    VK_CODES,
    XBUTTON1,
    XBUTTON2,
    WinMouseController,
)


def make_recorder():
    recorded: list[INPUT] = []

    def send_fn(inputs: list[INPUT]) -> int:
        recorded.extend(inputs)
        return len(inputs)

    return recorded, send_fn


def test_input_struct_size_on_windows():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(INPUT) == expected


def test_move_relative_subpixel_accumulation():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(sensitivity=0.5, acceleration=0.0, send_fn=send_fn)

    # First small delta accumulates (0.5 * 1.0 = 0.5 -> 0 int)
    assert ctrl.move_relative(1.0, 0.0) == (0, 0)
    assert len(recorded) == 0

    # Second small delta crosses 1.0
    assert ctrl.move_relative(1.0, 0.0) == (1, 0)
    assert len(recorded) == 1
    assert recorded[0].type == INPUT_MOUSE
    assert recorded[0].mi.dx == 1
    assert recorded[0].mi.dwFlags == MOUSEEVENTF_MOVE


def test_clicks_and_side_buttons():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(send_fn=send_fn)

    ctrl.click("left", 2)
    ctrl.click("right", 1)
    ctrl.click("middle", 1)
    ctrl.click("x1", 1)
    ctrl.click("x2", 1)

    flags = [(inp.mi.dwFlags, inp.mi.mouseData) for inp in recorded]
    assert flags == [
        (MOUSEEVENTF_LEFTDOWN, 0),
        (MOUSEEVENTF_LEFTUP, 0),
        (MOUSEEVENTF_LEFTDOWN, 0),
        (MOUSEEVENTF_LEFTUP, 0),
        (MOUSEEVENTF_RIGHTDOWN, 0),
        (MOUSEEVENTF_RIGHTUP, 0),
        (MOUSEEVENTF_MIDDLEDOWN, 0),
        (MOUSEEVENTF_MIDDLEUP, 0),
        (MOUSEEVENTF_XDOWN, XBUTTON1),
        (MOUSEEVENTF_XUP, XBUTTON1),
        (MOUSEEVENTF_XDOWN, XBUTTON2),
        (MOUSEEVENTF_XUP, XBUTTON2),
    ]


def test_hold_and_release_all_buttons():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(send_fn=send_fn)

    ctrl.button_down("left")
    ctrl.button_down("right")
    ctrl.release_all_buttons()

    up_flags = {inp.mi.dwFlags for inp in recorded[2:]}
    assert up_flags == {MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP}


def test_scroll_and_zoom():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(send_fn=send_fn)

    ih, iv = ctrl.scroll(dx=5.0, dy=-10.0)
    assert ih == 20
    assert iv == -40
    assert recorded[0].mi.dwFlags == MOUSEEVENTF_WHEEL
    assert recorded[1].mi.dwFlags == MOUSEEVENTF_HWHEEL

    recorded.clear()
    ctrl.zoom(10.0)
    assert len(recorded) == 3
    assert recorded[0].type == INPUT_KEYBOARD
    assert recorded[0].ki.wVk == VK_CODES["ctrl"]
    assert recorded[1].mi.dwFlags == MOUSEEVENTF_WHEEL
    assert recorded[2].ki.dwFlags & KEYEVENTF_KEYUP


def test_keyboard_text_and_shortcut():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(send_fn=send_fn)

    assert ctrl.key_tap("enter") is True
    assert ctrl.key_tap("nonexistent_key") is False
    assert ctrl.send_shortcut(["alt", "tab"]) is True

    recorded.clear()
    ctrl.type_text("Hi\n")
    # 'H' (down+up), 'i' (down+up), '\n' (enter down+up) => 6 INPUT events
    assert len(recorded) == 6
    assert recorded[0].ki.dwFlags == KEYEVENTF_UNICODE
    assert recorded[0].ki.wScan == ord("H")


def test_uipi_blocked_flag():
    ctrl = WinMouseController(send_fn=lambda _inputs: 0)
    ctrl.click("left")
    assert ctrl.last_uipi_blocked is True


def test_key_down_up_and_release_all():
    recorded, send_fn = make_recorder()
    ctrl = WinMouseController(send_fn=send_fn)

    assert ctrl.key_down("w") is True
    assert ctrl.key_down("w") is True  # idempotent while held
    assert ctrl.key_down("d") is True
    assert len(recorded) == 2

    ctrl.release_all_buttons()
    assert len(ctrl._pressed_keys) == 0
    assert len(recorded) == 4
    assert all(inp.ki.dwFlags & KEYEVENTF_KEYUP for inp in recorded[2:])
