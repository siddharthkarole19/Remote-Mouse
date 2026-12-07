"""Desktop GUI and CLI entry point for Remote Mouse."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import os
import random
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

import uvicorn

from .app import PROJECT_ROOT, ServerState, create_app, get_local_ips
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


class RemoteMouseGUI:
    """Tkinter control panel for Remote Mouse."""

    def __init__(self, root: tk.Tk, port: int = 8765, initial_pin: Optional[str] = None) -> None:
        self.root = root
        self.root.title("Remote Mouse — Laptop Server")
        self.root.geometry("520x780")
        self.root.minsize(480, 700)
        self.root.configure(bg="#030711")

        self.ips = get_local_ips()
        self.ip_var = tk.StringVar(value=self.ips[0])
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
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_server()

    def _build_ui(self) -> None:
        bg = "#030711"
        card = "#070e1d"
        btn_bg = "#0c182e"
        fg = "#eaf2ff"
        muted = "#7c93b8"
        accent = "#38bdf8"
        border_clr = "#1e3a5f"

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground="#0c182e",
            background="#0c182e",
            foreground=fg,
            arrowcolor=accent,
            bordercolor=border_clr,
            lightcolor=border_clr,
            darkcolor=border_clr,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", "#0c182e"), ("disabled", "#070e1d")],
            foreground=[("readonly", fg)],
            selectbackground=[("readonly", "#0c182e")],
            selectforeground=[("readonly", fg)],
        )
        self.root.option_add("*TCombobox*Listbox.background", "#0c182e")
        self.root.option_add("*TCombobox*Listbox.foreground", fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#0ea5e9")
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        outer = tk.Frame(self.root, bg=bg, padx=18, pady=14)
        outer.pack(fill=tk.BOTH, expand=True)

        # Header
        hdr = tk.Frame(outer, bg=bg)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr, text="Remote Mouse", font=("Segoe UI", 18, "bold"), bg=bg, fg=accent
        ).pack(side=tk.LEFT)
        admin_txt = "Admin Mode" if is_admin() else "Standard Mode"
        admin_clr = "#22c55e" if is_admin() else muted
        tk.Label(
            hdr, text=admin_txt, font=("Segoe UI", 9, "bold"), bg=bg, fg=admin_clr
        ).pack(side=tk.RIGHT, pady=5)

        # Connection Card + QR Code
        conn_card = tk.Frame(outer, bg=card, padx=14, pady=12, highlightbackground=border_clr, highlightthickness=1)
        conn_card.pack(fill=tk.X, pady=(10, 8))

        tk.Label(
            conn_card,
            text="Scan QR code on your phone (same Wi-Fi or Hotspot)",
            font=("Segoe UI", 10, "bold"),
            bg=card,
            fg=fg,
            wraplength=440,
            justify=tk.CENTER,
        ).pack(fill=tk.X)

        self.qr_canvas = tk.Canvas(
            conn_card, width=188, height=188, bg="#ffffff", highlightthickness=2, highlightbackground=accent
        )
        self.qr_canvas.pack(pady=8)

        tk.Label(
            conn_card,
            textvariable=self.url_var,
            font=("Consolas", 10, "bold"),
            bg=card,
            fg="#7dd3fc",
        ).pack()

        btn_row = tk.Frame(conn_card, bg=card)
        btn_row.pack(fill=tk.X, pady=(8, 0))
        tk.Button(
            btn_row,
            text="Copy URL",
            command=self._copy_url,
            bg=btn_bg,
            fg=accent,
            activebackground="#122647",
            activeforeground="#ffffff",
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            padx=10,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        tk.Button(
            btn_row,
            text="Mobile File Folder",
            command=self._open_mobile_folder,
            bg=btn_bg,
            fg=accent,
            activebackground="#122647",
            activeforeground="#ffffff",
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            padx=10,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))

        # Network & PIN Settings
        cfg_card = tk.Frame(outer, bg=card, padx=14, pady=10, highlightbackground=border_clr, highlightthickness=1)
        cfg_card.pack(fill=tk.X, pady=4)

        row1 = tk.Frame(cfg_card, bg=card)
        row1.pack(fill=tk.X, pady=3)
        tk.Label(row1, text="Laptop IP:", width=10, anchor="w", bg=card, fg=muted, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        ip_combo = ttk.Combobox(row1, textvariable=self.ip_var, values=self.ips, state="readonly", width=18)
        ip_combo.pack(side=tk.LEFT, padx=(0, 10))
        ip_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_qr())
        tk.Label(row1, text="Port:", bg=card, fg=muted, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        port_entry = tk.Entry(
            row1,
            textvariable=self.port_var,
            width=7,
            bg=btn_bg,
            fg=fg,
            insertbackground=fg,
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            font=("Consolas", 10),
        )
        port_entry.pack(side=tk.LEFT, padx=(6, 0), ipady=2)

        row2 = tk.Frame(cfg_card, bg=card)
        row2.pack(fill=tk.X, pady=5)
        tk.Checkbutton(
            row2,
            text="Require PIN:",
            variable=self.require_pin_var,
            command=self._on_pin_toggle,
            bg=card,
            fg=fg,
            selectcolor=btn_bg,
            activebackground=card,
            activeforeground=fg,
        ).pack(side=tk.LEFT)
        tk.Label(
            row2,
            textvariable=self.pin_var,
            font=("Consolas", 13, "bold"),
            bg=btn_bg,
            fg="#22c55e",
            padx=12,
            pady=2,
            highlightbackground=border_clr,
            highlightthickness=1,
        ).pack(side=tk.LEFT, padx=8)
        tk.Button(
            row2,
            text="New PIN",
            command=self._regen_pin,
            bg=btn_bg,
            fg=accent,
            activebackground="#122647",
            activeforeground="#ffffff",
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).pack(side=tk.LEFT)

        row3 = tk.Frame(cfg_card, bg=card)
        row3.pack(fill=tk.X, pady=(4, 0))
        tk.Label(row3, text="Sensitivity:", width=10, anchor="w", bg=card, fg=muted, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        tk.Scale(
            row3,
            from_=0.4,
            to=4.5,
            resolution=0.1,
            orient=tk.HORIZONTAL,
            variable=self.sens_var,
            command=self._on_sens_change,
            bg=card,
            fg=fg,
            troughcolor=btn_bg,
            activebackground=accent,
            highlightthickness=0,
            bd=0,
            sliderrelief=tk.FLAT,
            showvalue=True,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Action Controls
        ctrl_row = tk.Frame(outer, bg=bg)
        ctrl_row.pack(fill=tk.X, pady=8)
        self.btn_toggle = tk.Button(
            ctrl_row,
            text="Turn Server OFF",
            command=self._toggle_server,
            bg="#b91c1c",
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            pady=8,
            cursor="hand2",
        )
        self.btn_toggle.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        tk.Button(
            ctrl_row,
            text="Allow Firewall Port",
            command=self._allow_firewall,
            bg=btn_bg,
            fg=accent,
            activebackground="#122647",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            pady=8,
            padx=12,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(4, 0))

        # Status + Log
        status_row = tk.Frame(outer, bg=bg)
        status_row.pack(fill=tk.X)
        self.lbl_status = tk.Label(
            status_row, textvariable=self.status_var, bg=bg, fg="#22c55e", font=("Segoe UI", 9, "bold")
        )
        self.lbl_status.pack(side=tk.LEFT)
        tk.Label(status_row, textvariable=self.clients_var, bg=bg, fg=muted, font=("Segoe UI", 9)).pack(side=tk.RIGHT)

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

        self.log_box = tk.Text(
            outer,
            height=4,
            bg="#02050c",
            fg=muted,
            font=("Consolas", 9),
            highlightbackground=border_clr,
            highlightthickness=1,
            relief=tk.FLAT,
            state=tk.DISABLED,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True, pady=(6, 0))

    def _current_url(self) -> str:
        ip = self.ip_var.get().strip()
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
        quiet = 4
        total = n + quiet * 2
        canvas_size = 188
        cell = max(3, canvas_size // total)
        offset = (canvas_size - cell * total) // 2
        for r, row in enumerate(matrix):
            for c, val in enumerate(row):
                if val:
                    x0 = offset + (c + quiet) * cell
                    y0 = offset + (r + quiet) * cell
                    self.qr_canvas.create_rectangle(
                        x0, y0, x0 + cell, y0 + cell, fill="#000000", outline=""
                    )

    def _start_server(self) -> None:
        try:
            port = int(self.port_var.get())
        except (ValueError, tk.TclError):
            port = 8765
            self.port_var.set(port)

        self.state.pin = self.pin_var.get() if self.require_pin_var.get() else None
        self.server_runner = UvicornThread(self.state, host="0.0.0.0", port=port)
        self.server_runner.start()
        self.status_var.set(f"Server ON — Listening on port {port}")
        self.lbl_status.configure(fg="#22c55e")
        self.btn_toggle.configure(text="Turn Server OFF", bg="#b91c1c", fg="#ffffff")
        self._refresh_qr()
        self._on_log(f"Server started at http://{self.ip_var.get()}:{port}/")

    def _stop_server(self) -> None:
        if self.server_runner:
            self.server_runner.stop()
        self.state.connected_clients.clear()
        self.controller.release_all_buttons()
        self.clients_var.set("0 / 1 phone connected")
        self.status_var.set("Server OFF")
        self.lbl_status.configure(fg="#ef4444")
        self.btn_toggle.configure(text="Turn Server ON", bg="#0ea5e9", fg="#ffffff")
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

    def _on_sens_change(self, val: str) -> None:
        self.controller.sensitivity = float(val)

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
