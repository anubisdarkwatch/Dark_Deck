<p align="center">
  <img src="assets/anubis-icon.png" alt="Darkwatch HUD" width="92" />
</p>

<h1 align="center">Dark_Deck (Darkwatch HUD)</h1>

<p align="center">
  <strong>Open-source, customizable 3.5" IPS USB-C Smart Screen HUD &amp; Live Web Studio</strong><br />
  Turn inexpensive 3.5-inch <code>Turing Smart Screen</code> / <code>TURZX</code> USB-C displays (Rev A, 320×480) into a branded multi-page desk or lab command deck — with zero sketchy vendor binaries.
</p>

<p align="center">
  <img src="docs/preview-grid.png" alt="Darkwatch HUD 6-Page Preview" width="100%" />
</p>

---

## Live Themes & Built-In Web HUD Studio

No hand-editing YAML or code required. Right-click the system tray icon (or run with `--studio`) to open the built-in local **Web HUD Studio** at `http://127.0.0.1:4800`:

- **Live 1:1 480×320 Screen Mirror** — see every edit immediately in your browser and on the physical display.
- **6 One-Click Theme Presets + Custom Color Pickers** — *Anubis Crimson*, *Cyber Cyan*, *Matrix Ops*, *Amber Terminal*, *Synthwave Violet*, and *Stealth Mono*, plus custom hex colors, CRT scanline toggle, and watermark opacity slider.
- **Custom Branding & Artwork Uploads** — set your own header title, tagline, upload a PNG header logo, background watermark, or custom operator card graphic.
- **Page Manager** — enable, disable, or reorder all 6 pages, set auto-cycle speed, brightness, and rotation (`0° / 90° / 180° / 270°`).
- **Shareable Theme Packs** — export and import `.json` HUD configs with one click.

<p align="center">
  <img src="docs/themes.png" alt="Darkwatch HUD Theme Presets" width="100%" />
</p>

---

## Included HUD Pages

| Page | Description |
| :--- | :--- |
| **`01 HOME`** | Live digital clock & date, BLE Sentinel threat banner, combined GitHub stars & live social follower reach, site fleet summary, CPU/RAM, and live Windows **Now Playing** audio strip. |
| **`02 SIGNAL`** | Live follower/subscriber counts for **GitHub**, **YouTube**, **Mixcloud**, and **TikTok** (plus optional manual counts for Instagram/X) and your top GitHub repositories by stars (with **Exclude Forks** option). |
| **`03 RADAR`** | Passive Bluetooth LE radar plotting nearby BLE devices by RSSI and flagging **Apple FindMy / AirTag**, **Tile**, **Samsung SmartTag**, and **Chipolo** trackers. |
| **`04 BENCH`** | Live USB / COM lab bench auto-detector (`DARKWATCH HUD`, `ESP32-S3/C6`, `Flipper Zero`, `Qualcomm/Orbic`, `CP210x`, `CH340`, `RP2040`) plus live HTTP uptime & latency (`ms`) for up to 6 websites. |
| **`05 SYSTEM`** | Live CPU, RAM, NVIDIA GPU load & temperature (or Disk usage), dual rolling CPU/Network sparklines, and a full **Now Playing** audio deck. |
| **`06 CUSTOM`** | Build your own operator briefing card with custom headline, status badge, 4 bullet lines, and an uploaded avatar/graphic directly in the Web HUD Studio. |

---

## Supported Hardware

- **3.5-inch IPS Type-C Secondary Screen (Revision A)** — 320×480 RGB565 little-endian over USB CDC serial (`VID:PID 1A86:5722`, serial `USB35INCHIPSV2`), widely sold as *Turing Smart Screen*, *TURZX*, or generic 3.5" AIDA64 USB-C hardware monitors.
- **Auto-detect & auto-reconnect:** Plug it into any USB port; Darkwatch HUD finds the COM port automatically and recovers if unplugged/replugged.
- **No screen plugged in yet?** Darkwatch HUD still launches in **Preview Mode** so you can design and test your HUD inside the Web Studio right away.

---

## Quick Start

### 1. Clone & Install Dependencies (Python 3.10+)
```bash
git clone https://github.com/anubisdarkwatch/Dark_Deck.git
cd Dark_Deck
pip install -r requirements.txt
```

### 2. Launch with the Web HUD Studio
```bash
python darkwatch_hud.py --studio
```
*(Or on Windows, double-click **`start_hud.bat`** to open the Studio, or **`launch_silent.vbs`** to run quietly in the system tray.)*

### 3. Auto-Start on Windows Boot (Optional)
- Run **`install_startup.bat`** to add Darkwatch HUD to your Windows Startup folder (silent tray launch, no console window).
- Run **`uninstall_startup.bat`** anytime to remove it.

### 4. Build a Standalone Windows `.exe` (Optional)
Run **`build_exe.bat`** to package Darkwatch HUD into a single `dist\DarkwatchHUD.exe` via PyInstaller for sharing on GitHub Releases.

---

## CLI Flags

```text
python darkwatch_hud.py [--studio] [--no-tray] [--no-studio] [--preview OUT_DIR]
```

- `--studio` — Automatically opens `http://127.0.0.1:4800` in your browser on launch.
- `--no-tray` — Headless mode (great for Linux / Raspberry Pi Zero 2 W).
- `--no-studio` — Disables the local Web HUD Studio HTTP server.
- `--preview OUT_DIR` — Renders all 6 pages as PNG screenshots into `OUT_DIR` and exits.

---

## License

MIT License — created by **[Anubis Darkwatch](https://anubisdarkwatch.com/)**.
