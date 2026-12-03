import base64
import io
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from renderer import ALL_PAGES, THEME_PRESETS
from screen_driver import list_serial_ports

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
CUSTOM_ASSETS_DIR = APP_DIR / "assets" / "custom"


def make_handler(app):
    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Keep stdout quiet in normal use
            pass

        def _send_json(self, obj: dict, status: int = 200):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, content_type: str, status: int = 200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > 8 * 1024 * 1024:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                html_path = WEB_DIR / "studio.html"
                if html_path.exists():
                    self._send_bytes(html_path.read_bytes(), "text/html; charset=utf-8")
                else:
                    self._send_bytes(b"studio.html missing", "text/plain", 404)
                return

            if path == "/api/state":
                self._send_json(
                    {
                        "config": app.config,
                        "presets": THEME_PRESETS,
                        "all_pages": ALL_PAGES,
                        "ports": list_serial_ports(),
                        "status": app.get_runtime_status(),
                    }
                )
                return

            if path == "/api/preview.png":
                png = app.get_latest_frame_png()
                self._send_bytes(png, "image/png")
                return

            self._send_bytes(b"Not found", "text/plain", 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
                return

            if path == "/api/config":
                try:
                    app.apply_config(body)
                    self._send_json({"ok": True, "config": app.config, "status": app.get_runtime_status()})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 400)
                return

            if path == "/api/control":
                action = body.get("action", "")
                if action == "page":
                    pid = body.get("page_id")
                    if pid:
                        app.jump_to_page_id(pid)
                elif action == "next":
                    app.next_page()
                elif action == "pause":
                    app.toggle_pause()
                elif action == "brightness":
                    app.set_brightness(int(body.get("value", 80)))
                elif action == "sleep":
                    app.set_sleeping(bool(body.get("value", False)))
                elif action == "refresh_social":
                    app.hub.trigger_social_refresh()
                    app.hub.trigger_sites_refresh()
                self._send_json({"ok": True, "status": app.get_runtime_status()})
                return

            if path == "/api/upload":
                slot = body.get("slot", "")
                data_url = body.get("data_url", "")
                if slot not in ("logo", "watermark", "custom_image") or "," not in data_url:
                    self._send_json({"ok": False, "error": "Invalid upload payload"}, 400)
                    return
                try:
                    b64 = data_url.split(",", 1)[1]
                    raw = base64.b64decode(b64)
                    img = Image.open(io.BytesIO(raw)).convert("RGBA")
                    img.thumbnail((512, 512), Image.Resampling.LANCZOS)
                    CUSTOM_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
                    safe_slot = re.sub(r"[^a-z0-9_]", "", slot)
                    out_file = CUSTOM_ASSETS_DIR / f"{safe_slot}.png"
                    img.save(out_file, format="PNG")
                    rel = f"assets/custom/{safe_slot}.png"

                    cfg = json.loads(json.dumps(app.config))
                    if slot == "logo":
                        cfg.setdefault("brand", {})["logo_path"] = rel
                    elif slot == "watermark":
                        cfg.setdefault("brand", {})["watermark_path"] = rel
                    elif slot == "custom_image":
                        cfg.setdefault("custom_page", {})["image_path"] = rel
                    app.apply_config(cfg)
                    self._send_json({"ok": True, "path": rel, "config": app.config})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 400)
                return

            self._send_json({"ok": False, "error": "Unknown endpoint"}, 404)

    return StudioHandler


class StudioServer:
    def __init__(self, app, host: str = "127.0.0.1", port: int = 4800):
        self.app = app
        self.host = host
        self.port = port
        self._server = None
        self._thread = None

    def start(self):
        try:
            self._server = ThreadingHTTPServer((self.host, self.port), make_handler(self.app))
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="hud-studio")
            self._thread.start()
            return True
        except OSError:
            return False

    def stop(self):
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
