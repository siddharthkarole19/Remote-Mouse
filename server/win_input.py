"""Windows native mouse and keyboard input controller using Win32 SendInput."""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time
from ctypes import wintypes
from typing import Callable, Iterable, Optional

IS_WINDOWS = sys.platform == "win32"

# Input types
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

# Mouse event flags
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000

XBUTTON1 = 0x0001
XBUTTON2 = 0x0002
WHEEL_DELTA = 120

# Keyboard event flags
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

# DPI awareness
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

ULONG_PTR = ctypes.c_size_t

VK_CODES: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "escape": 0x1B,
    "esc": 0x1B,
    "space": 0x20,
    "page_up": 0x21,
    "page_down": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "apps": 0x5D,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
    "vol_mute": 0xAD,
    "vol_down": 0xAE,
    "vol_up": 0xAF,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_stop": 0xB2,
    "media_play_pause": 0xB3,
    **{chr(c).lower(): c for c in range(0x41, 0x5B)},
    **{str(d): 0x30 + d for d in range(10)},
}

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24,
    0x25, 0x26, 0x27, 0x28,
    0x2D, 0x2E, 0x5B, 0x5D,
    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
}

BUTTON_FLAGS: dict[str, tuple[int, int, int]] = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
    "x1": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON1),
    "x2": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, XBUTTON2),
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_input",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_input", _INPUT_UNION),
    ]


def _get_scan_code(vk: int) -> int:
    """Return Windows hardware scancode for a virtual key."""
    if not IS_WINDOWS or vk <= 0:
        return 0
    try:
        return int(ctypes.windll.user32.MapVirtualKeyW(vk, 0))
    except OSError:
        return 0


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so Windows coordinates stay accurate."""
    if not IS_WINDOWS:
        return
    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        elif hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware()
    except OSError:
        pass


def _default_send_inputs(inputs: list[INPUT]) -> int:
    """Send an array of Win32 INPUT structs via user32.SendInput."""
    if not IS_WINDOWS or not inputs:
        return len(inputs)
    arr = (INPUT * len(inputs))(*inputs)
    return int(ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))


class WinMouseController:
    """Controls Windows cursor, mouse buttons, scroll wheels, and keyboard input."""

    def __init__(
        self,
        sensitivity: float = 1.6,
        acceleration: float = 0.35,
        send_fn: Optional[Callable[[list[INPUT]], int]] = None,
    ) -> None:
        self.sensitivity = max(0.1, float(sensitivity))
        self.acceleration = max(0.0, float(acceleration))
        self._send_fn = send_fn or _default_send_inputs
        self._rem_x = 0.0
        self._rem_y = 0.0
        self._rem_wheel_v = 0.0
        self._rem_wheel_h = 0.0
        self._pressed_buttons: set[str] = set()
        self._pressed_keys: set[str] = set()
        self._repeat_threads: dict[str, threading.Event] = {}
        self.last_uipi_blocked = False

    def _dispatch(self, inputs: list[INPUT]) -> int:
        if not inputs:
            return 0
        sent = self._send_fn(inputs)
        self.last_uipi_blocked = sent == 0
        return sent

    @staticmethod
    def _make_mouse_input(
        dx: int = 0,
        dy: int = 0,
        mouse_data: int = 0,
        flags: int = 0,
    ) -> INPUT:
        return INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=dx,
                dy=dy,
                mouseData=mouse_data & 0xFFFFFFFF,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0,
            ),
        )

    @staticmethod
    def _make_key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
        return INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0,
            ),
        )

    def move_relative(self, dx: float, dy: float) -> tuple[int, int]:
        """Move cursor relative to current position with pointer acceleration & sub-pixel accumulation."""
        speed = math.hypot(dx, dy)
        gain = self.sensitivity * (1.0 + self.acceleration * min(speed / 12.0, 2.5))
        scaled_x = dx * gain + self._rem_x
        scaled_y = dy * gain + self._rem_y

        ix = int(math.trunc(scaled_x))
        iy = int(math.trunc(scaled_y))
        self._rem_x = scaled_x - ix
        self._rem_y = scaled_y - iy

        if ix == 0 and iy == 0:
            return (0, 0)

        self._dispatch([self._make_mouse_input(dx=ix, dy=iy, flags=MOUSEEVENTF_MOVE)])
        return (ix, iy)

    def button_down(self, button: str) -> None:
        """Press and hold a mouse button ('left', 'right', 'middle', 'x1', 'x2')."""
        spec = BUTTON_FLAGS.get(button)
        if not spec:
            return
        down_flag, _, mouse_data = spec
        self._pressed_buttons.add(button)
        self._dispatch([self._make_mouse_input(mouse_data=mouse_data, flags=down_flag)])

    def button_up(self, button: str) -> None:
        """Release a mouse button."""
        spec = BUTTON_FLAGS.get(button)
        if not spec:
            return
        _, up_flag, mouse_data = spec
        self._pressed_buttons.discard(button)
        self._dispatch([self._make_mouse_input(mouse_data=mouse_data, flags=up_flag)])

    def click(self, button: str = "left", count: int = 1) -> None:
        """Click a mouse button `count` times."""
        spec = BUTTON_FLAGS.get(button)
        if not spec:
            return
        down_flag, up_flag, mouse_data = spec
        inputs: list[INPUT] = []
        for _ in range(max(1, min(count, 4))):
            inputs.append(self._make_mouse_input(mouse_data=mouse_data, flags=down_flag))
            inputs.append(self._make_mouse_input(mouse_data=mouse_data, flags=up_flag))
        self._dispatch(inputs)

    def scroll(self, dx: float = 0.0, dy: float = 0.0) -> tuple[int, int]:
        """Scroll vertically (dy) and horizontally (dx). Positive dy scrolls up; positive dx scrolls right."""
        # Convert normalized trackpad scroll units to Windows WHEEL_DELTA units
        scaled_v = dy * 4.0 + self._rem_wheel_v
        scaled_h = dx * 4.0 + self._rem_wheel_h

        iv = int(math.trunc(scaled_v))
        ih = int(math.trunc(scaled_h))
        self._rem_wheel_v = scaled_v - iv
        self._rem_wheel_h = scaled_h - ih

        inputs: list[INPUT] = []
        if iv != 0:
            inputs.append(self._make_mouse_input(mouse_data=iv, flags=MOUSEEVENTF_WHEEL))
        if ih != 0:
            inputs.append(self._make_mouse_input(mouse_data=ih, flags=MOUSEEVENTF_HWHEEL))

        if inputs:
            self._dispatch(inputs)
        return (ih, iv)

    def zoom(self, delta: float) -> None:
        """Zoom active window by sending Ctrl + mouse wheel."""
        wheel_amt = int(math.trunc(delta * 4.0))
        if wheel_amt == 0:
            return
        ctrl_vk = VK_CODES["ctrl"]
        self._dispatch([
            self._make_key_input(vk=ctrl_vk, flags=0),
            self._make_mouse_input(mouse_data=wheel_amt, flags=MOUSEEVENTF_WHEEL),
            self._make_key_input(vk=ctrl_vk, flags=KEYEVENTF_KEYUP),
        ])

    def release_all_buttons(self) -> None:
        """Release any held mouse buttons and keys (safe cleanup on client disconnect)."""
        for btn in list(self._pressed_buttons):
            self.button_up(btn)
        for key in list(self._pressed_keys):
            self.key_up(key)

    def key_down(self, key: str, repeat: bool = False) -> bool:
        """Press and hold a named key, optionally sending continuous repeat pulses."""
        k = key.lower()
        vk = VK_CODES.get(k)
        if vk is None:
            return False
        if k in self._pressed_keys:
            return True
        self._pressed_keys.add(k)
        scan = _get_scan_code(vk)
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._dispatch([self._make_key_input(vk=vk, scan=scan, flags=ext)])

        if repeat:
            stop_ev = threading.Event()
            self._repeat_threads[k] = stop_ev

            def _repeat_loop() -> None:
                if stop_ev.wait(0.16):
                    return
                while not stop_ev.is_set() and k in self._pressed_keys:
                    self._dispatch([self._make_key_input(vk=vk, scan=scan, flags=ext)])
                    if stop_ev.wait(0.045):
                        break

            threading.Thread(target=_repeat_loop, daemon=True).start()
        return True

    def key_up(self, key: str) -> bool:
        """Release a held named key."""
        k = key.lower()
        vk = VK_CODES.get(k)
        if vk is None:
            return False
        stop_ev = self._repeat_threads.pop(k, None)
        if stop_ev is not None:
            stop_ev.set()
        self._pressed_keys.discard(k)
        scan = _get_scan_code(vk)
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._dispatch([self._make_key_input(vk=vk, scan=scan, flags=ext | KEYEVENTF_KEYUP)])
        return True

    def key_tap(self, key: str) -> bool:
        """Tap a named key (e.g., 'enter', 'escape', 'backspace', 'vol_up')."""
        vk = VK_CODES.get(key.lower())
        if vk is None:
            return False
        scan = _get_scan_code(vk)
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._dispatch([
            self._make_key_input(vk=vk, scan=scan, flags=ext),
            self._make_key_input(vk=vk, scan=scan, flags=ext | KEYEVENTF_KEYUP),
        ])
        return True

    def send_shortcut(self, keys: Iterable[str]) -> bool:
        """Press a key chord simultaneously, e.g. ['alt', 'tab'] or ['ctrl', 'c']."""
        vks = [VK_CODES[k.lower()] for k in keys if k.lower() in VK_CODES]
        if not vks:
            return False
        inputs: list[INPUT] = []
        for vk in vks:
            scan = _get_scan_code(vk)
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            inputs.append(self._make_key_input(vk=vk, scan=scan, flags=ext))
        for vk in reversed(vks):
            scan = _get_scan_code(vk)
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            inputs.append(self._make_key_input(vk=vk, scan=scan, flags=ext | KEYEVENTF_KEYUP))
        self._dispatch(inputs)
        return True

    def type_text(self, text: str) -> None:
        """Type arbitrary Unicode text into the currently focused Windows window."""
        if not text:
            return
        inputs: list[INPUT] = []
        for ch in text:
            if ch == "\n":
                vk = VK_CODES["enter"]
                inputs.append(self._make_key_input(vk=vk, flags=0))
                inputs.append(self._make_key_input(vk=vk, flags=KEYEVENTF_KEYUP))
                continue
            if ch == "\t":
                vk = VK_CODES["tab"]
                inputs.append(self._make_key_input(vk=vk, flags=0))
                inputs.append(self._make_key_input(vk=vk, flags=KEYEVENTF_KEYUP))
                continue
            utf16 = ch.encode("utf-16-le")
            for i in range(0, len(utf16), 2):
                code_unit = int.from_bytes(utf16[i : i + 2], "little")
                inputs.append(self._make_key_input(vk=0, scan=code_unit, flags=KEYEVENTF_UNICODE))
                inputs.append(
                    self._make_key_input(
                        vk=0, scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
                    )
                )
        # Dispatch in modest chunks so Windows SendInput buffer handles long strings cleanly
        chunk_size = 64
        for idx in range(0, len(inputs), chunk_size):
            self._dispatch(inputs[idx : idx + chunk_size])
            if idx + chunk_size < len(inputs):
                time.sleep(0.002)
