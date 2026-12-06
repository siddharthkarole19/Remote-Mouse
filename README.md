# Remote Mouse (Phone-to-Windows Trackpad)

Turn your mobile phone (Android or iPhone) into a wireless remote mouse, scroll wheel, and quick keyboard for your Windows laptop over Wi-Fi or your phone's mobile hotspot.

## Features
- **Works across all Windows apps**: Uses native Win32 `SendInput` API with per-monitor DPI awareness.
- **Full Mouse Controls**:
  - Smooth cursor movement with sub-pixel accumulation & pointer acceleration
  - Left click, Double click, Right click, Middle click
  - Back (`X1`) & Forward (`X2`) browser/Explorer side buttons
  - Click-and-Drag (hold Left button + move on pad, double-tap-and-drag, or toggle **Drag Lock**)
  - 2-finger Vertical & Horizontal scroll + dedicated 1-handed right-edge Scroll Strip
  - 2-finger Pinch-to-Zoom (`Ctrl + Wheel`)
- **Two Ways to Use the Mobile UI**:
  1. **Zero-Transfer Instant Web App**: Start the laptop server and scan the QR code (or open `http://<laptop-ip>:8765`) in your phone's browser. Tap **Add to Home Screen** on your phone to use it like an app.
  2. **Transferable Standalone File**: Copy [`mobile/remote-mouse.html`](mobile/remote-mouse.html) directly to your phone, open it in Chrome/Safari, and enter your laptop's IP, port, and PIN.
- **Extra Convenience**:
  - Live typing & Windows shortcuts drawer (`Esc`, `Tab`, `Enter`, `Win`, `Alt+Tab`, `Copy`, `Paste`, `Volume`, `Play/Pause`, Arrow keys)
  - Optional 4-digit PIN authentication & single-phone connection lock
  - Server ON / OFF toggle in the desktop window
  - Selectable opening animations in Settings (`Pulse Orb`, `Cursor Glide`, `Cyber Scan`, `Minimal Fade`, `Off`)

## Quick Start (1-Click Launch)
1. Download or clone this repository on a Windows laptop (requires **Python 3.10+**).
2. Double-click [`Start Remote Mouse.bat`](Start%20Remote%20Mouse.bat).
   - On first run, it automatically sets up a local `.venv` and installs `requirements.txt` if needed, then opens the Remote Mouse window.
3. Ensure your laptop and phone are on the **same Wi-Fi** (or connect your laptop to your **phone's hotspot**).
4. If Windows Firewall blocks the connection, click **Allow Firewall Port** inside the app.
5. Scan the QR code with your phone camera!

### Controlling Admin / Elevated Windows (Task Manager, Admin Terminals, etc.)
Windows blocks standard programs from injecting mouse clicks into Administrator windows (UIPI security). To control elevated apps too, double-click [`Start Remote Mouse (Admin).bat`](Start%20Remote%20Mouse%20(Admin).bat).
