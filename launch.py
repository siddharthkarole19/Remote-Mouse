"""Smart App Control-friendly 1-click launcher for Remote Mouse.

Double-click this file (or run `python launch.py`) to auto-setup dependencies
in a local `.venv` on first run and launch the Remote Mouse desktop UI.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
VENV_PYTHON = VENV_DIR / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
REQ_FILE = ROOT / "requirements.txt"


def _deps_installed(python_exe: str) -> bool:
    code = "import fastapi, uvicorn, websockets, tkinter"
    res = subprocess.run([python_exe, "-c", code], capture_output=True)
    return res.returncode == 0


def ensure_environment() -> str:
    """Return path to a Python interpreter that has all required dependencies."""
    os.chdir(ROOT)

    if VENV_PYTHON.is_file() and _deps_installed(str(VENV_PYTHON)):
        return str(VENV_PYTHON)

    if _deps_installed(sys.executable):
        return sys.executable

    print("[Remote Mouse] First-time setup: creating .venv and installing dependencies...")
    if not VENV_PYTHON.is_file():
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])

    subprocess.check_call([str(VENV_PYTHON), "-m", "pip", "install", "--upgrade", "pip"])
    subprocess.check_call([str(VENV_PYTHON), "-m", "pip", "install", "-r", str(REQ_FILE)])
    return str(VENV_PYTHON)


def main() -> int:
    try:
        py = ensure_environment()
        cmd = [py, "-m", "server.main", *sys.argv[1:]]
        return subprocess.call(cmd, cwd=str(ROOT))
    except Exception as exc:
        print(f"[Remote Mouse] Launch failed: {exc}")
        input("Press Enter to exit...")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
