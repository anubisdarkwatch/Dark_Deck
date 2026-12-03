import argparse
import io
import json
import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path

from PIL import Image

from collectors import DataHub
from renderer import ALL_PAGES, DarkDeckRenderer
from screen_driver import TuringRevAScreen
from studio_server import StudioServer

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
EXAMPLE_CONFIG_PATH = APP_DIR / "config.example.json"
ASSETS_DIR = APP_DIR / "assets"
LOG_PATH = APP_DIR / "darkwatch_hud.log"

if sys.stdout is None or sys.stderr is None:
    _log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file


def load_config() -> dict:
    if not CONFIG_PATH.exists() and EXAMPLE_CONFIG_PATH.exists():
        shutil.copyfile(EXAMPLE_CONFIG_PATH, CONFIG_PATH)
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "port": "AUTO",
        "fallback_port": "",
        "brightness": 80,
        "rotation": 270,
        "cycle_seconds": 12,
        "fps": 2,
        "auto_cycle": True,
        "studio_port": 4800,
        "pages": ["home", "signal", "radar", "bench", "system"],
    }


def save_config_file(cfg: dict):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


class DarkwatchHUDApp:
    def __init__(self, config: dict, headless_tray: bool = False, enable_studio: bool = True):
        self.config = config
        self.headless_tray = headless_tray
        self.enable_studio = enable_studio
        self.hub = DataHub(config)
        self.renderer = DarkDeckRenderer(config)
        self.screen = TuringRevAScreen(
            port=config.get("port", "AUTO"),
            fallback_port=config.get("fallback_port", ""),
            rotation=int(config.get("rotation", 270)),
        )
        self.screen.set_brightness(int(config.get("brightness", 80)))

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_png: bytes = b""

        self.pages = config.get("pages") or ["home", "signal", "radar", "bench", "system"]
        self.page_idx = 0
        self.page_started = time.monotonic()
        self.paused = not bool(config.get("auto_cycle", True))
        self.sleeping = False
        self.cycle_seconds = max(3.0, float(config.get("cycle_seconds", 12)))
        self.fps = max(1.0, min(5.0, float(config.get("fps", 2))))
        self.studio_port = int(config.get("studio_port", 4800))
        self.tray_icon = None
        self.studio = StudioServer(self, port=self.studio_port)

    def get_runtime_status(self) -> dict:
        with self._lock:
            pidx = self.page_idx % max(1, len(self.pages))
            pid = self.pages[pidx] if self.pages else "home"
            return {
                "connected": self.screen.is_connected,
                "active_port": self.screen.active_port or "",
                "page_idx": pidx,
                "page_id": pid,
                "paused": self.paused,
                "sleeping": self.sleeping,
                "brightness": self.screen._brightness,
                "studio_url": f"http://127.0.0.1:{self.studio_port}",
            }

    def get_latest_frame_png(self) -> bytes:
        with self._frame_lock:
            if self._latest_png:
                return self._latest_png
        # Render on demand if loop hasn't produced first frame yet
        im = self.renderer.render(self.hub.state, self.pages[0], 0, len(self.pages), 0.5, self.paused, 0)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    def apply_config(self, new_cfg: dict):
        save_config_file(new_cfg)
        with self._lock:
            self.config = new_cfg
            self.pages = new_cfg.get("pages") or ["home"]
            self.page_idx = self.page_idx % len(self.pages)
            self.cycle_seconds = max(3.0, float(new_cfg.get("cycle_seconds", 12)))
            self.fps = max(1.0, min(5.0, float(new_cfg.get("fps", 2))))
            self.paused = not bool(new_cfg.get("auto_cycle", True))
        self.screen.configure(
            port=new_cfg.get("port", "AUTO"),
            fallback_port=new_cfg.get("fallback_port", ""),
            rotation=int(new_cfg.get("rotation", 270)),
        )
        self.screen.set_brightness(int(new_cfg.get("brightness", 80)))
        self.renderer.reload_config(new_cfg)
        self.hub.update_config(new_cfg)

    def jump_to_page_id(self, page_id: str):
        with self._lock:
            if page_id in self.pages:
                self.page_idx = self.pages.index(page_id)
                self.page_started = time.monotonic()
        if self.sleeping:
            self.set_sleeping(False)

    def set_page_idx(self, idx: int):
        with self._lock:
            self.page_idx = idx % max(1, len(self.pages))
            self.page_started = time.monotonic()
        if self.sleeping:
            self.set_sleeping(False)

    def next_page(self):
        with self._lock:
            self.page_idx = (self.page_idx + 1) % max(1, len(self.pages))
            self.page_started = time.monotonic()

    def toggle_pause(self):
        with self._lock:
            self.paused = not self.paused
            self.page_started = time.monotonic()

    def set_brightness(self, pct: int):
        self.screen.set_brightness(pct)
        self.config["brightness"] = max(5, min(100, int(pct)))

    def set_sleeping(self, sleep_flag: bool):
        with self._lock:
            self.sleeping = sleep_flag
        if sleep_flag:
            self.screen.sleep()
        else:
            self.screen.wake()

    def open_studio(self):
        webbrowser.open(f"http://127.0.0.1:{self.studio_port}")

    def stop(self):
        self._stop.set()
        self.hub.stop()
        self.studio.stop()
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass

    def _render_loop(self):
        tick = 0
        if self.screen.connect():
            print(f"[DARKWATCH HUD] Connected to {self.screen.active_port}")
        else:
            print("[DARKWATCH HUD] No 3.5\" screen detected yet — Web Studio preview active")

        while not self._stop.is_set():
            t0 = time.monotonic()
            with self._lock:
                frame_dt = 1.0 / self.fps
                pages = list(self.pages) or ["home"]
                if not self.paused and not self.sleeping:
                    elapsed = t0 - self.page_started
                    if elapsed >= self.cycle_seconds:
                        self.page_idx = (self.page_idx + 1) % len(pages)
                        self.page_started = t0
                        elapsed = 0.0
                    progress = elapsed / self.cycle_seconds
                else:
                    progress = 1.0
                pidx = self.page_idx % len(pages)
                pid = pages[pidx]
                paused = self.paused
                sleeping = self.sleeping

            frame = self.renderer.render(self.hub.state, pid, pidx, len(pages), progress, paused, tick)
            buf = io.BytesIO()
            frame.save(buf, format="PNG")
            with self._frame_lock:
                self._latest_png = buf.getvalue()

            if not sleeping:
                self.screen.display_image(frame)

            tick += 1
            wait_s = max(0.05, frame_dt - (time.monotonic() - t0))
            self._stop.wait(wait_s)

        self.screen.close()

    def _run_tray(self):
        import pystray

        icon_path = ASSETS_DIR / "anubis-icon.png"
        if icon_path.exists():
            icon_img = Image.open(icon_path).convert("RGBA")
            icon_img.thumbnail((64, 64), Image.Resampling.LANCZOS)
        else:
            icon_img = Image.new("RGBA", (64, 64), (212, 28, 36, 255))

        def make_page_action(pid):
            return lambda icon, item: self.jump_to_page_id(pid)

        def make_bright_action(b):
            return lambda icon, item: self.set_brightness(b)

        page_items = [
            pystray.MenuItem(
                f"{meta[0]} — {meta[1]}",
                make_page_action(pid),
                checked=lambda item, p=pid: self.get_runtime_status()["page_id"] == p,
                radio=True,
            )
            for pid, meta in ALL_PAGES.items()
        ]

        bright_items = [pystray.MenuItem(f"{b}%", make_bright_action(b)) for b in (25, 50, 80, 100)]

        menu = pystray.Menu(
            pystray.MenuItem("Open HUD Studio (Web UI)", lambda icon, item: self.open_studio(), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Pages", pystray.Menu(*page_items)),
            pystray.MenuItem("Next Page", lambda icon, item: self.next_page()),
            pystray.MenuItem("Pause Auto-Cycle", lambda icon, item: self.toggle_pause(), checked=lambda item: self.paused),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Brightness", pystray.Menu(*bright_items)),
            pystray.MenuItem("Sleep Screen", lambda icon, item: self.set_sleeping(not self.sleeping), checked=lambda item: self.sleeping),
            pystray.MenuItem("Refresh Social & Sites", lambda icon, item: (self.hub.trigger_social_refresh(), self.hub.trigger_sites_refresh())),
            pystray.MenuItem("Open config.json", lambda icon, item: os.startfile(str(CONFIG_PATH))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda icon, item: self.stop()),
        )

        self.tray_icon = pystray.Icon("darkwatch_hud", icon_img, "Darkwatch HUD // Studio", menu)
        self.tray_icon.run()

    def run(self, open_browser: bool = False):
        self.hub.start()
        if self.enable_studio:
            if self.studio.start():
                print(f"[DARKWATCH HUD] Web HUD Studio running at http://127.0.0.1:{self.studio_port}")
                if open_browser:
                    self.open_studio()

        worker = threading.Thread(target=self._render_loop, daemon=True, name="render-loop")
        worker.start()

        if self.headless_tray:
            try:
                while not self._stop.is_set():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                self.stop()
        else:
            try:
                self._run_tray()
            except KeyboardInterrupt:
                self.stop()
            finally:
                self.stop()

        worker.join(timeout=2.0)


def run_preview(config: dict, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    hub = DataHub(config)
    hub.start()
    time.sleep(5.0)

    renderer = DarkDeckRenderer(config)
    page_ids = list(ALL_PAGES.keys())
    for i, pid in enumerate(page_ids):
        im = renderer.render(hub.state, pid, i, len(page_ids), progress=0.48, paused=False, tick=12 + i * 3)
        p = out_dir / f"page_{i + 1}_{pid}.png"
        im.save(p)
        print(f"Saved {p}")
    hub.stop()


def main():
    parser = argparse.ArgumentParser(description="Darkwatch HUD — Customizable 3.5\" IPS Smart Screen Studio")
    parser.add_argument("--studio", action="store_true", help="Open Web HUD Studio in browser on startup")
    parser.add_argument("--no-tray", action="store_true", help="Run without system tray icon (headless/Linux)")
    parser.add_argument("--no-studio", action="store_true", help="Disable built-in local Web HUD Studio")
    parser.add_argument("--preview", type=str, default="", help="Render all 6 pages as PNGs into folder and exit")
    args = parser.parse_args()

    cfg = load_config()
    if args.preview:
        run_preview(cfg, Path(args.preview))
        return

    app = DarkwatchHUDApp(cfg, headless_tray=args.no_tray, enable_studio=not args.no_studio)
    app.run(open_browser=args.studio)


if __name__ == "__main__":
    main()
