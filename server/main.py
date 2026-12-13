"""Desktop GUI and CLI entry point for Remote Mouse."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import os
import random
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable, Optional

import uvicorn

from .app import PROJECT_ROOT, ServerState, create_app, get_labeled_ips, get_local_ips
from .qr_gen import generate_qr_matrix
from .win_input import IS_WINDOWS, WinMouseController, enable_dpi_awareness


def is_admin() -> bool:
    """Return True if running with Windows Administrator privileges."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


class UvicornThread:
    """Manages an embedded Uvicorn ASGI server in a background thread."""

    def __init__(self, state: ServerState, host: str = "0.0.0.0", port: int = 8765) -> None:
        self.state = state
        self.host = host
        self.port = port
        self._server: Optional[uvicorn.Server] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        app = create_app(self.state)
        config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_level="warning",
            ws_ping_interval=20.0,
            ws_ping_timeout=20.0,
        )
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                assert self._server is not None
                loop.run_until_complete(self._server.serve())
            except OSError as exc:
                self.state.log(f"Server error on port {self.port}: {exc}")
            finally:
                loop.close()

        self._thread = threading.Thread(target=_run, daemon=True, name="RemoteMouseServer")
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._server = None
        self._thread = None


def _draw_rounded_rect(
    canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs
) -> int:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=18, **kwargs)


class CurvyButton(tk.Canvas):
    """Modern rounded-corner button rendered on a Canvas."""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Callable[[], None],
        bg: str = "#252A32",
        fg: str = "#DEE2EE",
        hover_bg: str = "#30353D",
        border: str = "#3C4A46",
        parent_bg: str = "#1B2028",
        font: tuple[str, int, str] = ("Segoe UI", 9, "bold"),
        height: int = 34,
        radius: int = 10,
        width: int = 120,
    ) -> None:
        super().__init__(
            master, width=width, height=height, bg=parent_bg, highlightthickness=0, cursor="hand2"
        )
        self._text = text
        self._command = command
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg
        self._border = border
        self._font = font
        self._radius = radius
        self._hovered = False

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._redraw()

    def _on_click(self, _e: tk.Event) -> None:
        if self._command:
            self._command()

    def set_style(
        self,
        text: Optional[str] = None,
        bg: Optional[str] = None,
        fg: Optional[str] = None,
        hover_bg: Optional[str] = None,
        border: Optional[str] = None,
    ) -> None:
        if text is not None:
            self._text = text
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if border is not None:
            self._border = border
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 20)
        h = max(self.winfo_height(), 20)
        fill = self._hover_bg if self._hovered else self._bg
        _draw_rounded_rect(
            self, 1, 1, w - 2, h - 2, self._radius, fill=fill, outline=self._border, width=1
        )
        self.create_text(w / 2, h / 2, text=self._text, fill=self._fg, font=self._font)


class CurvySlider(tk.Canvas):
    """Sleek pill-track sensitivity slider with filled progress bar and glowing thumb."""

    def __init__(
        self,
        master: tk.Misc,
        min_val: float,
        max_val: float,
        initial: float,
        command: Callable[[float], None],
        parent_bg: str = "#1B2028",
        track_bg: str = "#090E16",
        fill_bg: str = "#57F1DB",
        thumb_ring: str = "#DEE2EE",
    ) -> None:
        super().__init__(master, height=26, bg=parent_bg, highlightthickness=0, cursor="hand2")
        self._min = min_val
        self._max = max_val
        self._val = initial
        self._command = command
        self._track_bg = track_bg
        self._fill_bg = fill_bg
        self._thumb_ring = thumb_ring

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)

    def _on_drag(self, event: tk.Event) -> None:
        w = max(self.winfo_width(), 40)
        pad = 12
        ratio = max(0.0, min(1.0, (event.x - pad) / max(1, w - 2 * pad)))
        raw = self._min + ratio * (self._max - self._min)
        self._val = round(raw, 1)
        self._redraw()
        self._command(self._val)

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 40)
        h = max(self.winfo_height(), 24)
        pad = 12
        cy = h / 2
        track_h = 6
        ratio = (self._val - self._min) / max(0.001, self._max - self._min)
        tx = pad + ratio * (w - 2 * pad)

        _draw_rounded_rect(
            self, pad, cy - track_h / 2, w - pad, cy + track_h / 2, 3, fill=self._track_bg, outline="#3C4A46"
        )
        if tx > pad + 2:
            _draw_rounded_rect(
                self, pad, cy - track_h / 2, tx, cy + track_h / 2, 3, fill=self._fill_bg, outline=""
            )
        r = 8
        self.create_oval(tx - r, cy - r, tx + r, cy + r, fill=self._fill_bg, outline=self._thumb_ring, width=2)


class RemoteMouseGUI:
    """Tkinter control panel for Remote Mouse."""

    def __init__(self, root: tk.Tk, port: int = 8765, initial_pin: Optional[str] = None) -> None:
        self.root = root
        self.root.title("Remote Mouse — Laptop Server")
        self.root.geometry("530x800")
        self.root.minsize(490, 730)
        self.root.configure(bg="#0F141B")

        # Fast non-blocking initial IP list; label adapters asynchronously
        fast_ips = get_local_ips()
        self.labeled_ips = [("Network", ip) for ip in fast_ips]
        self.ips = fast_ips
        self.ip_var = tk.StringVar(value=self._format_ip_choice(self.labeled_ips[0]))
        self.port_var = tk.IntVar(value=port)
        self.require_pin_var = tk.BooleanVar(value=True)
        self.pin_var = tk.StringVar(value=initial_pin or f"{random.randint(1000, 9999)}")
        self.sens_var = tk.DoubleVar(value=1.6)
        self.status_var = tk.StringVar(value="Starting server...")
        self.clients_var = tk.StringVar(value="0 / 1 phone connected")
        self.url_var = tk.StringVar(value="")

        self.controller = WinMouseController(sensitivity=self.sens_var.get())
        self.state = ServerState(
            controller=self.controller,
            pin=self.pin_var.get(),
            on_clients_change=self._on_clients_change,
            on_event_log=self._on_log,
        )
        self.server_runner: Optional[UvicornThread] = None

        self._build_ui()
        self.root.update_idletasks()
        req_w = max(530, self.root.winfo_reqwidth())
        req_h = min(self.root.winfo_screenheight() - 70, max(820, self.root.winfo_reqheight() + 12))
        self.root.geometry(f"{req_w}x{req_h}")
        self.root.minsize(490, min(req_h, 760))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_server()
        threading.Thread(target=self._async_label_ips, daemon=True).start()

    def _build_ui(self) -> None:
        bg = "#0F141B"
        card = "#1B2028"
        lowest = "#090E16"
        btn_bg = "#252A32"
        fg = "#DEE2EE"
        muted = "#BACAC5"
        primary = "#57F1DB"
        on_primary = "#003731"
        border_clr = "#3C4A46"
        success_bg = "#005321"
        success_fg = "#6BFF8F"
        err_bg = "#93000A"
        err_fg = "#FFDAD6"

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground=lowest,
            background=btn_bg,
            foreground=fg,
            arrowcolor=primary,
            bordercolor=border_clr,
            lightcolor=border_clr,
            darkcolor=border_clr,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", lowest), ("disabled", card)],
            foreground=[("readonly", fg)],
            selectbackground=[("readonly", lowest)],
            selectforeground=[("readonly", fg)],
        )
        self.root.option_add("*TCombobox*Listbox.background", lowest)
        self.root.option_add("*TCombobox*Listbox.foreground", fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", primary)
        self.root.option_add("*TCombobox*Listbox.selectForeground", on_primary)

        outer = tk.Frame(self.root, bg=bg, padx=18, pady=12)
        outer.pack(fill=tk.BOTH, expand=True)

        # Top Application Header
        hdr = tk.Frame(outer, bg=bg)
        hdr.pack(fill=tk.X)

        hdr_left = tk.Frame(hdr, bg=bg)
        hdr_left.pack(side=tk.LEFT)
        icon_box = tk.Frame(
            hdr_left, bg=card, width=38, height=38, highlightbackground=border_clr, highlightthickness=1
        )
        icon_box.pack_propagate(False)
        icon_box.pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(icon_box, text="🖱", font=("Segoe UI", 14), bg=card, fg=primary).pack(expand=True)

        title_col = tk.Frame(hdr_left, bg=bg)
        title_col.pack(side=tk.LEFT)
        tk.Label(
            title_col, text="Remote Mouse", font=("Segoe UI", 16, "bold"), bg=bg, fg=fg
        ).pack(anchor="w")
        tk.Label(
            title_col, text="Laptop Server", font=("Segoe UI", 9), bg=bg, fg=muted
        ).pack(anchor="w")

        admin_txt = "Admin Mode" if is_admin() else "Standard Mode"
        mode_badge = tk.Frame(
            hdr, bg=btn_bg, padx=10, pady=4, highlightbackground=border_clr, highlightthickness=1
        )
        mode_badge.pack(side=tk.RIGHT, pady=4)
        tk.Label(
            mode_badge,
            text=f"●  {admin_txt}",
            font=("Segoe UI", 9, "bold"),
            bg=btn_bg,
            fg=primary if not is_admin() else success_fg,
        ).pack()

        # QR Pairing Hero Card
        conn_card = tk.Frame(
            outer, bg=card, padx=14, pady=10, highlightbackground=border_clr, highlightthickness=1
        )
        conn_card.pack(fill=tk.X, pady=(8, 8))

        tk.Label(
            conn_card,
            text="Scan QR code on your phone",
            font=("Segoe UI", 12, "bold"),
            bg=card,
            fg=fg,
        ).pack()
        tk.Label(
            conn_card,
            text="Connect over the same Wi-Fi network, mobile hotspot, or USB",
            font=("Segoe UI", 9),
            bg=card,
            fg=muted,
            wraplength=440,
            justify=tk.CENTER,
        ).pack(pady=(2, 6))

        qr_frame = tk.Frame(
            conn_card, bg=fg, padx=3, pady=3, highlightbackground=border_clr, highlightthickness=1
        )
        qr_frame.pack()
        self.qr_canvas = tk.Canvas(
            qr_frame, width=164, height=164, bg=fg, highlightthickness=0
        )
        self.qr_canvas.pack()

        # Recessed URL Readout
        url_box = tk.Frame(
            conn_card, bg=lowest, padx=10, pady=6, highlightbackground=border_clr, highlightthickness=1
        )
        url_box.pack(fill=tk.X, pady=(8, 8))
        tk.Label(url_box, text="🔗", font=("Segoe UI", 9), bg=lowest, fg="#859490").pack(side=tk.LEFT, padx=(0, 6))
        tk.Label(
            url_box,
            textvariable=self.url_var,
            font=("Consolas", 9, "bold"),
            bg=lowest,
            fg=primary,
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Pairing Actions (2-col curvy buttons)
        btn_row = tk.Frame(conn_card, bg=card)
        btn_row.pack(fill=tk.X)
        btn_row.columnconfigure(0, weight=1, uniform="pair")
        btn_row.columnconfigure(1, weight=1, uniform="pair")
        CurvyButton(
            btn_row,
            text="Copy URL",
            command=self._copy_url,
            bg=primary,
            fg=on_primary,
            hover_bg="#2DD4BF",
            border=primary,
            parent_bg=card,
            font=("Segoe UI", 10, "bold"),
            height=36,
            radius=11,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        CurvyButton(
            btn_row,
            text="Mobile File Folder",
            command=self._open_mobile_folder,
            bg=btn_bg,
            fg=fg,
            hover_bg="#30353D",
            border=border_clr,
            parent_bg=card,
            font=("Segoe UI", 10, "bold"),
            height=36,
            radius=11,
        ).grid(row=0, column=1, sticky="ew", padx=(5, 0))

        # Network, Security & Sensitivity Card
        cfg_card = tk.Frame(
            outer, bg=card, padx=14, pady=10, highlightbackground=border_clr, highlightthickness=1
        )
        cfg_card.pack(fill=tk.X, pady=(0, 8))

        row1 = tk.Frame(cfg_card, bg=card)
        row1.pack(fill=tk.X, pady=(0, 8))
        tk.Label(row1, text="Laptop IP", width=9, anchor="w", bg=card, fg=muted, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.ip_combo = ttk.Combobox(
            row1,
            textvariable=self.ip_var,
            values=[self._format_ip_choice(item) for item in self.labeled_ips],
            state="readonly",
            width=25,
        )
        self.ip_combo.pack(side=tk.LEFT, padx=(0, 6))
        self.ip_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_ip_selected())
        CurvyButton(
            row1,
            text="↻",
            command=self._refresh_ips,
            bg=btn_bg,
            fg=primary,
            hover_bg="#30353D",
            border=border_clr,
            parent_bg=card,
            font=("Segoe UI", 10, "bold"),
            width=34,
            height=28,
            radius=9,
        ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(row1, text="Port", bg=card, fg=muted, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        port_entry = tk.Entry(
            row1,
            textvariable=self.port_var,
            width=6,
            bg=lowest,
            fg=fg,
            insertbackground=fg,
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            font=("Consolas", 10, "bold"),
            justify=tk.CENTER,
        )
        port_entry.pack(side=tk.LEFT, padx=(6, 0), ipady=3)

        tk.Frame(cfg_card, bg=border_clr, height=1).pack(fill=tk.X, pady=4)

        row2 = tk.Frame(cfg_card, bg=card)
        row2.pack(fill=tk.X, pady=6)
        tk.Checkbutton(
            row2,
            text="Require PIN",
            variable=self.require_pin_var,
            command=self._on_pin_toggle,
            bg=card,
            fg=fg,
            selectcolor=lowest,
            activebackground=card,
            activeforeground=fg,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT)

        pin_right = tk.Frame(row2, bg=card)
        pin_right.pack(side=tk.RIGHT)
        tk.Label(
            pin_right,
            textvariable=self.pin_var,
            font=("Consolas", 12, "bold"),
            bg=lowest,
            fg="#4AE176",
            padx=12,
            pady=3,
            highlightbackground=border_clr,
            highlightthickness=1,
        ).pack(side=tk.LEFT, padx=(0, 8))
        CurvyButton(
            pin_right,
            text="New PIN",
            command=self._regen_pin,
            bg=btn_bg,
            fg=fg,
            hover_bg="#30353D",
            border=border_clr,
            parent_bg=card,
            font=("Segoe UI", 9, "bold"),
            width=86,
            height=30,
            radius=10,
        ).pack(side=tk.LEFT)

        tk.Frame(cfg_card, bg=border_clr, height=1).pack(fill=tk.X, pady=4)

        row3 = tk.Frame(cfg_card, bg=card)
        row3.pack(fill=tk.X, pady=(4, 0))
        sens_hdr = tk.Frame(row3, bg=card)
        sens_hdr.pack(fill=tk.X)
        tk.Label(sens_hdr, text="Sensitivity", bg=card, fg=fg, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.lbl_sens_val = tk.Label(
            sens_hdr, text=f"{self.sens_var.get():.1f}", bg=card, fg=primary, font=("Consolas", 10, "bold")
        )
        self.lbl_sens_val.pack(side=tk.RIGHT)
        CurvySlider(
            row3,
            min_val=0.4,
            max_val=4.5,
            initial=self.sens_var.get(),
            command=self._on_sens_change,
            parent_bg=card,
            track_bg=lowest,
            fill_bg=primary,
            thumb_ring=fg,
        ).pack(fill=tk.X, pady=(4, 0))

        # 3-Column Server & System Actions Dock
        ctrl_row = tk.Frame(outer, bg=bg)
        ctrl_row.pack(fill=tk.X, pady=(0, 10))
        ctrl_row.columnconfigure(0, weight=1, uniform="act")
        ctrl_row.columnconfigure(1, weight=1, uniform="act")
        ctrl_row.columnconfigure(2, weight=1, uniform="act")

        self.btn_toggle = CurvyButton(
            ctrl_row,
            text="Turn Server OFF",
            command=self._toggle_server,
            bg=err_bg,
            fg=err_fg,
            hover_bg="#B31B24",
            border=err_bg,
            parent_bg=bg,
            font=("Segoe UI", 9, "bold"),
            height=36,
            radius=11,
        )
        self.btn_toggle.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        CurvyButton(
            ctrl_row,
            text="Allow Firewall Port",
            command=self._allow_firewall,
            bg=btn_bg,
            fg=fg,
            hover_bg="#30353D",
            border=border_clr,
            parent_bg=bg,
            font=("Segoe UI", 9, "bold"),
            height=36,
            radius=11,
        ).grid(row=0, column=1, sticky="ew", padx=4)

        self.btn_conn_mode = CurvyButton(
            ctrl_row,
            text="🔌 Switch to USB",
            command=self._toggle_usb_wireless,
            bg=btn_bg,
            fg="#FFD29F",
            hover_bg="#30353D",
            border=border_clr,
            parent_bg=bg,
            font=("Segoe UI", 9, "bold"),
            height=36,
            radius=11,
        )
        self.btn_conn_mode.grid(row=0, column=2, sticky="ew", padx=(4, 0))

        # Bottom-right watermark (pack before expanding log_box so it is always visible)
        wm_row = tk.Frame(outer, bg=bg)
        wm_row.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        wm_path = Path(__file__).resolve().parent / "sk_watermark.png"
        if wm_path.is_file():
            try:
                self._wm_img = tk.PhotoImage(file=str(wm_path))
                tk.Label(wm_row, image=self._wm_img, bg=bg, bd=0).pack(side=tk.RIGHT)
            except tk.TclError:
                pass

        # Status & Console Log Footer
        status_row = tk.Frame(outer, bg=bg)
        status_row.pack(fill=tk.X)
        self.status_badge = tk.Frame(status_row, bg=success_bg, padx=10, pady=3)
        self.status_badge.pack(side=tk.LEFT)
        self.lbl_status = tk.Label(
            self.status_badge, textvariable=self.status_var, bg=success_bg, fg=success_fg, font=("Segoe UI", 9, "bold")
        )
        self.lbl_status.pack()
        tk.Label(status_row, textvariable=self.clients_var, bg=bg, fg=muted, font=("Segoe UI", 9)).pack(side=tk.RIGHT)

        self.log_box = tk.Text(
            outer,
            height=2,
            bg=lowest,
            fg=muted,
            font=("Consolas", 9),
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            padx=8,
            pady=5,
            state=tk.DISABLED,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True, pady=(5, 0))

    @staticmethod
    def _format_ip_choice(item: tuple[str, str]) -> str:
        lbl, ip = item
        return f"{lbl} ({ip})"

    def _selected_ip(self) -> str:
        val = self.ip_var.get().strip()
        if "(" in val and val.endswith(")"):
            return val.rsplit("(", 1)[1][:-1].strip()
        return val

    def _current_url(self) -> str:
        ip = self._selected_ip()
        port = int(self.port_var.get())
        base = f"http://{ip}:{port}/"
        if self.require_pin_var.get() and self.pin_var.get():
            return f"{base}?pin={self.pin_var.get()}"
        return base

    def _refresh_qr(self) -> None:
        url = self._current_url()
        self.url_var.set(url)
        self.qr_canvas.delete("all")
        try:
            matrix = generate_qr_matrix(url)
        except ValueError:
            return
        n = len(matrix)
        quiet = 2
        total = n + quiet * 2
        canvas_size = 164
        cell = canvas_size / total
        for r, row in enumerate(matrix):
            for c, val in enumerate(row):
                if val:
                    x0 = round((c + quiet) * cell)
                    y0 = round((r + quiet) * cell)
                    x1 = round((c + quiet + 1) * cell)
                    y1 = round((r + quiet + 1) * cell)
                    self.qr_canvas.create_rectangle(
                        x0, y0, x1, y1, fill="#090E16", outline=""
                    )

    def _async_label_ips(self) -> None:
        labeled = get_labeled_ips()
        def _apply() -> None:
            if not self.root.winfo_exists():
                return
            cur_ip = self._selected_ip()
            self.labeled_ips = labeled
            self.ips = [ip for _, ip in labeled]
            choices = [self._format_ip_choice(item) for item in labeled]
            self.ip_combo["values"] = choices
            matched = next((c for c, (_, ip) in zip(choices, labeled) if ip == cur_ip), None)
            self.ip_var.set(matched or choices[0])
            self._sync_conn_mode_btn()
        self.root.after(0, _apply)

    def _start_server(self) -> None:
        try:
            port = int(self.port_var.get())
        except (ValueError, tk.TclError):
            port = 8765
            self.port_var.set(port)

        self.state.pin = self.pin_var.get() if self.require_pin_var.get() else None
        self.server_runner = UvicornThread(self.state, host="0.0.0.0", port=port)
        self.server_runner.start()
        self.status_var.set(f"●  Server ON — Listening on port {port}")
        self.status_badge.configure(bg="#005321")
        self.lbl_status.configure(bg="#005321", fg="#6BFF8F")
        self.btn_toggle.set_style(
            text="Turn Server OFF", bg="#93000A", fg="#FFDAD6", hover_bg="#B31B24", border="#93000A"
        )
        self._refresh_qr()
        self._on_log(f"Server started at http://{self._selected_ip()}:{port}/")

    def _stop_server(self) -> None:
        if self.server_runner:
            self.server_runner.stop()
        self.state.connected_clients.clear()
        self.controller.release_all_buttons()
        self.clients_var.set("0 / 1 phone connected")
        self.status_var.set("●  Server OFF")
        self.status_badge.configure(bg="#93000A")
        self.lbl_status.configure(bg="#93000A", fg="#FFDAD6")
        self.btn_toggle.set_style(
            text="Turn Server ON", bg="#57F1DB", fg="#003731", hover_bg="#2DD4BF", border="#57F1DB"
        )
        self._on_log("Server turned OFF")

    def _toggle_server(self) -> None:
        if self.server_runner and self.server_runner.running:
            self._stop_server()
        else:
            self._start_server()

    def _on_pin_toggle(self) -> None:
        self.state.pin = self.pin_var.get() if self.require_pin_var.get() else None
        self._refresh_qr()

    def _regen_pin(self) -> None:
        self.pin_var.set(f"{random.randint(1000, 9999)}")
        if self.require_pin_var.get():
            self.state.pin = self.pin_var.get()
        self._refresh_qr()

    def _on_sens_change(self, val: float | str) -> None:
        v = float(val)
        self.sens_var.set(v)
        self.controller.sensitivity = v
        if hasattr(self, "lbl_sens_val"):
            self.lbl_sens_val.configure(text=f"{v:.1f}")

    def _copy_url(self) -> None:
        url = self._current_url()
        self.root.clipboard_clear()
        self.root.clipboard_append(url)
        self._on_log(f"Copied URL: {url}")

    def _open_mobile_folder(self) -> None:
        mobile_dir = PROJECT_ROOT / "mobile"
        if IS_WINDOWS and mobile_dir.exists():
            os.startfile(str(mobile_dir))  # type: ignore[attr-defined]
        else:
            messagebox.showinfo("Mobile UI File", str(mobile_dir / "remote-mouse.html"))

    def _is_usb_selected(self) -> bool:
        val = self.ip_var.get()
        return val.startswith("USB ")

    def _sync_conn_mode_btn(self) -> None:
        if not hasattr(self, "btn_conn_mode"):
            return
        if self._is_usb_selected():
            self.btn_conn_mode.set_style(
                text="📶 Switch to Wireless", fg="#57F1DB", border="#3C4A46"
            )
        else:
            self.btn_conn_mode.set_style(
                text="🔌 Switch to USB", fg="#FFD29F", border="#3C4A46"
            )

    def _on_ip_selected(self) -> None:
        self._refresh_qr()
        self._sync_conn_mode_btn()

    def _refresh_ips(self) -> None:
        cur_ip = self._selected_ip()
        self.labeled_ips = get_labeled_ips()
        self.ips = [ip for _, ip in self.labeled_ips]
        choices = [self._format_ip_choice(item) for item in self.labeled_ips]
        self.ip_combo["values"] = choices
        matched = next((c for c, (_, ip) in zip(choices, self.labeled_ips) if ip == cur_ip), None)
        self.ip_var.set(matched or choices[0])
        self._refresh_qr()
        self._sync_conn_mode_btn()
        self._on_log(f"Refreshed IPs: {', '.join(choices)}")

    def _toggle_usb_wireless(self) -> None:
        if self._is_usb_selected():
            # Switch back to Wireless / LAN
            self._refresh_ips()
            choices = [self._format_ip_choice(item) for item in self.labeled_ips]
            for priority in ("Wi-Fi", "Hotspot", "LAN", "Network"):
                for choice, (lbl, ip) in zip(choices, self.labeled_ips):
                    if lbl == priority:
                        self.ip_var.set(choice)
                        self._refresh_qr()
                        self._sync_conn_mode_btn()
                        self._on_log(f"Switched to {lbl}: {ip}")
                        return
            self.ip_var.set(choices[0])
            self._refresh_qr()
            self._sync_conn_mode_btn()
            return

        # Switch to USB (USB Tethering first, then ADB reverse fallback)
        self._refresh_ips()
        choices = [self._format_ip_choice(item) for item in self.labeled_ips]
        for priority in ("USB Tether", "USB / Alt LAN"):
            for choice, (lbl, ip) in zip(choices, self.labeled_ips):
                if lbl == priority:
                    self.ip_var.set(choice)
                    self._refresh_qr()
                    self._sync_conn_mode_btn()
                    self._on_log(f"Switched to {lbl}: {ip}")
                    return

        port = int(self.port_var.get())
        adb_exe = shutil.which("adb")
        if adb_exe:
            try:
                res = subprocess.run(
                    [adb_exe, "reverse", f"tcp:{port}", f"tcp:{port}"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if res.returncode == 0:
                    if "127.0.0.1" not in self.ips:
                        self.labeled_ips = [("USB ADB", "127.0.0.1"), *self.labeled_ips]
                        self.ips = [ip for _, ip in self.labeled_ips]
                        self.ip_combo["values"] = [self._format_ip_choice(item) for item in self.labeled_ips]
                    self.ip_var.set("USB ADB (127.0.0.1)")
                    self._refresh_qr()
                    self._sync_conn_mode_btn()
                    self._on_log(f"USB ADB tunnel active on 127.0.0.1:{port}")
                    return
            except Exception as exc:
                self._on_log(f"ADB error: {exc}")

        messagebox.showinfo(
            "USB Connection Not Found",
            "Connect your phone with a USB cable and turn ON 'USB Tethering' in your phone's settings "
            "(or enable USB Debugging with ADB), then click 'Switch to USB' again.",
        )

    def _allow_firewall(self) -> None:
        if not IS_WINDOWS:
            return
        port = int(self.port_var.get())
        cmd = (
            f'netsh advfirewall firewall add rule name="Remote Mouse Server" '
            f'dir=in action=allow protocol=TCP localport={port}'
        )
        if is_admin():
            res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
            if res.returncode == 0:
                messagebox.showinfo("Firewall", f"Allowed inbound TCP port {port} in Windows Firewall.")
            else:
                messagebox.showerror("Firewall Error", res.stderr or res.stdout)
        else:
            ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", f"/c {cmd}", None, 1)
            self._on_log(f"Requested Windows Firewall rule for TCP port {port}")

    def _on_clients_change(self, clients: list[str]) -> None:
        def _update() -> None:
            count = len(clients)
            if count > 0:
                self.clients_var.set(f"1 / 1 phone connected ({clients[0]})")
            else:
                self.clients_var.set("0 / 1 phone connected")
        self.root.after(0, _update)

    def _on_log(self, msg: str) -> None:
        def _append() -> None:
            self.log_box.configure(state=tk.NORMAL)
            self.log_box.insert(tk.END, msg + "\n")
            self.log_box.see(tk.END)
            self.log_box.configure(state=tk.DISABLED)
        self.root.after(0, _append)

    def _on_close(self) -> None:
        if self.server_runner:
            self.server_runner.stop()
        self.root.destroy()


def run_headless(port: int, pin: Optional[str]) -> None:
    """Run Remote Mouse server in terminal mode without GUI."""
    ips = get_local_ips()
    state = ServerState(
        controller=WinMouseController(),
        pin=pin,
        on_event_log=lambda m: print(f"[RemoteMouse] {m}", flush=True),
    )
    print(f"Remote Mouse running on http://{ips[0]}:{port}/")
    if pin:
        print(f"PIN: {pin}")
    else:
        print("PIN: disabled")
    uvicorn.run(create_app(state), host="0.0.0.0", port=port, log_level="warning")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Remote Mouse Windows Server")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    parser.add_argument("--pin", type=str, default=None, help="4-digit PIN (default: random in GUI)")
    parser.add_argument("--no-pin", action="store_true", help="Disable PIN authentication")
    parser.add_argument("--headless", action="store_true", help="Run without GUI window")
    args = parser.parse_args(argv)

    enable_dpi_awareness()

    if args.headless:
        pin = None if args.no_pin else (args.pin or f"{random.randint(1000, 9999)}")
        run_headless(port=args.port, pin=pin)
        return 0

    root = tk.Tk()
    gui = RemoteMouseGUI(root, port=args.port, initial_pin=args.pin)
    if args.no_pin:
        gui.require_pin_var.set(False)
        gui._on_pin_toggle()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
