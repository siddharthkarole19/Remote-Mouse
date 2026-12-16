# Remote Mouse — Phone-to-Windows Trackpad

**Version:** `v1.1.2`

> Turn any Android phone or iPhone into a wireless trackpad, scroll wheel, and quick keyboard for your Windows laptop over Wi-Fi or a mobile hotspot — with **1-click setup**.

---

## Setup & How to Use

### Step 1: Set Up on Your Windows Laptop
1. **Install Python 3.10+** (if you don't already have it) from [python.org/downloads](https://www.python.org/downloads/).  
   > **Important:** Check **"Add Python to PATH"** during installation.
2. **Download this project:**
   - Click **Code -> Download ZIP** on GitHub and extract it, **or** clone it:
     ```bash
     git clone https://github.com/siddharthkarole19/Remote-Mouse.git
     ```
3. **Launch with 1 click:**  
   - **Recommended (works with Windows 11 Smart App Control):**  
     Double-click **[`launch.py`](launch.py)** — or open a terminal in this folder and run:
     ```bash
     python launch.py
     ```
   - **Alternative (.bat launcher):**  
     Double-click **[`Start Remote Mouse.bat`](Start%20Remote%20Mouse.bat)** *(if Smart App Control is off)*.
   - On the **first run**, it automatically creates a `.venv` environment and installs all required packages (`fastapi`, `uvicorn`, `websockets`).
   - On every run after that, it opens the Remote Mouse desktop window immediately.
4. **Allow Firewall access (if prompted):**  
   If Windows Firewall asks, click **Allow access** — or click the **Allow Firewall Port** button inside the Remote Mouse window.

---

### Step 2: Connect Your Mobile Phone
You can connect over **Wi-Fi / Hotspot** OR a **USB Cable** (for ~1–3ms ultra-low latency):

- **USB Cable (Lowest Latency):**
  - **USB Tethering (Android & iPhone, no extra tools):** Plug in your USB cable, enable **USB Tethering** on your phone, click **↻** next to `Laptop IP` in the laptop app to pick the USB IP, and scan the QR code.
  - **Android ADB USB Tunnel:** With USB Debugging enabled and `adb` installed, click **🔌 USB Mode** in the laptop app to forward `127.0.0.1:8765` directly over USB.

- **Method A — Instant QR Scan (Recommended, no file transfer needed):**
  1. Point your phone's camera at the **QR code** shown in the laptop window and open the link.
  2. It connects automatically with the PIN included.
  3. *(Optional)* In Chrome/Safari on your phone, tap **Add to Home Screen** to install it like a native app.

- **Method B — Transferable Standalone Mobile File:**
  1. Copy [`mobile/remote-mouse.html`](mobile/remote-mouse.html) to your phone (USB, WhatsApp, AirDrop, Google Drive, etc.).
  2. Open it in Chrome or Safari on your phone.
  3. Enter the **Laptop IP & Port** (e.g. `192.168.1.15:8765`) and **4-digit PIN** shown in the laptop window, then tap **Connect**.

---

### Step 3: Controls & Gestures

| Action | How to Do It on Your Phone |
| :--- | :--- |
| **Move Cursor** | Slide 1 finger across the trackpad |
| **Left Click / Double Click** | Tap 1 finger (or double-tap) on trackpad, or press **Left** |
| **Right Click** | Tap with 2 fingers on trackpad, or press **Right** |
| **Middle Click** | Tap with 3 fingers on trackpad, or press **Mid** |
| **Click & Drag** | Hold **Left** button + move finger on trackpad, double-tap-and-drag, or toggle **🔒 Drag Lock** |
| **Scroll (Vertical / Horizontal)** | Slide 2 fingers on trackpad, or drag along the right-edge scroll strip |
| **Zoom** | Pinch with 2 fingers on trackpad |
| **Back / Forward** | Press **◀ Back** or **Forward ▶** |
| **Type & Windows Shortcuts** | Tap **⌨ Keys** for live typing, `Esc`, `Tab`, `Enter`, `Win`, `Alt+Tab`, `Copy/Paste`, Volume & Media |
| **Customize Feel & Splash** | Tap **⚙** for Sensitivity, Scroll Speed, Natural Scroll, Haptics, and Opening Animation |

---

## Controlling Admin / Elevated Windows
Windows blocks standard apps from clicking inside Administrator windows (such as Task Manager, UAC prompts, or Admin terminals).  
To control elevated apps too:
- Open PowerShell/CMD **as Administrator** in this folder and run `python launch.py`, **or**
- Double-click **[`Start Remote Mouse (Admin).bat`](Start%20Remote%20Mouse%20(Admin).bat)**.

---

## Features & Project Highlights
- **Native Windows Input:** Powered by Win32 `SendInput` with per-monitor DPI awareness, hardware scancodes, and sub-pixel cursor smoothing.
- **Desktop Control Panel:** Material-dark UI with ON/OFF server toggle, 1-click **Switch to USB / Wireless** (USB Tethering & ADB), live IP & port selector, optional 4-digit PIN, single-phone connection lock (`1 / 1`), scannable QR code, and activity log.
- **Zero-Dependency Mobile UI:** Self-contained single-file web app ([`mobile/remote-mouse.html`](mobile/remote-mouse.html)) with toggleable **Finger Glow Trail**, **Pulse Orb** splash, and a customizable landscape **FPS Game Controller** HUD.
