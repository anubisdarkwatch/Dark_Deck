import math
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

from collectors import DashboardState, format_compact

APP_DIR = Path(__file__).resolve().parent

W, H = 480, 320

THEME_PRESETS: Dict[str, dict] = {
    "anubis_crimson": {
        "label": "Anubis Crimson",
        "bg": "#070709",
        "card": "#100f16",
        "accent": "#ff2630",
        "secondary": "#e2aa24",
        "info": "#00d4ff",
        "ok": "#1db954",
    },
    "cyber_cyan": {
        "label": "Cyber Cyan",
        "bg": "#060a12",
        "card": "#0e1524",
        "accent": "#00e5ff",
        "secondary": "#ff2e97",
        "info": "#7c4dff",
        "ok": "#00e676",
    },
    "matrix_ops": {
        "label": "Matrix Ops",
        "bg": "#040a06",
        "card": "#0a160f",
        "accent": "#00ff66",
        "secondary": "#a8ff00",
        "info": "#00d4aa",
        "ok": "#00ff66",
    },
    "amber_deck": {
        "label": "Amber Terminal",
        "bg": "#0b0804",
        "card": "#18120a",
        "accent": "#ffb000",
        "secondary": "#ff5e1a",
        "info": "#ffd54f",
        "ok": "#76ff03",
    },
    "synthwave": {
        "label": "Synthwave Violet",
        "bg": "#0b0614",
        "card": "#170e26",
        "accent": "#ff3ea5",
        "secondary": "#2de2e6",
        "info": "#b388ff",
        "ok": "#00e676",
    },
    "stealth_mono": {
        "label": "Stealth Mono",
        "bg": "#08080a",
        "card": "#141418",
        "accent": "#e4e4ec",
        "secondary": "#9a9aac",
        "info": "#64b5f6",
        "ok": "#69f0ae",
    },
}

ALL_PAGES = {
    "home": ("HOME", "Command Home"),
    "signal": ("SIGNAL", "Followers & Repos"),
    "radar": ("RADAR", "Passive BLE Sentinel"),
    "bench": ("BENCH", "USB Lab & Fleet"),
    "system": ("SYSTEM", "PC Telemetry & Media"),
    "custom": ("CUSTOM", "Custom Operator Card"),
}


def hex_to_rgb(h: str, fallback: Tuple[int, int, int]) -> Tuple[int, int, int]:
    try:
        s = (h or "").strip().lstrip("#")
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        pass
    return fallback


def scale_rgb(c: Tuple[int, int, int], factor: float) -> Tuple[int, int, int]:
    return tuple(max(0, min(255, int(v * factor))) for v in c)


def blend_rgb(a: Tuple[int, int, int], b: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return tuple(max(0, min(255, int(a[i] * (1 - t) + b[i] * t))) for i in range(3))


class FontCache:
    def __init__(self):
        self._cache = {}

    def get(self, kind: str, size: int) -> ImageFont.FreeTypeFont:
        key = (kind, size)
        if key in self._cache:
            return self._cache[key]

        paths = {
            "display": [
                "C:/Windows/Fonts/bahnschrift.ttf",
                "C:/Windows/Fonts/segoeuib.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ],
            "mono_bold": [
                "C:/Windows/Fonts/consolab.ttf",
                "C:/Windows/Fonts/segoeuib.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
            ],
            "mono": [
                "C:/Windows/Fonts/consola.ttf",
                "C:/Windows/Fonts/segoeui.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            ],
            "ui_bold": [
                "C:/Windows/Fonts/segoeuib.ttf",
                "C:/Windows/Fonts/arialbd.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ],
            "ui": [
                "C:/Windows/Fonts/segoeui.ttf",
                "C:/Windows/Fonts/arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ],
        }.get(kind, ["C:/Windows/Fonts/segoeui.ttf"])

        font = ImageFont.load_default()
        for p in paths:
            try:
                font = ImageFont.truetype(p, size)
                break
            except OSError:
                continue
        self._cache[key] = font
        return font


def trunc(text: str, max_chars: int) -> str:
    if not text:
        return ""
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


def fmt_rate(kbps: float) -> str:
    if kbps >= 1024.0:
        return f"{kbps / 1024.0:.1f} MB/s"
    return f"{kbps:.0f} KB/s"


class DarkDeckRenderer:
    def __init__(self, config: dict):
        self.fonts = FontCache()
        self.config = config
        self._logo_small = None
        self._custom_img = None
        self._base_bg = None
        self.palette = {}
        self.reload_config(config)

    def _resolve_asset(self, rel_or_abs: str) -> Path:
        if not rel_or_abs:
            return Path("")
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (APP_DIR / p)

    def reload_config(self, config: dict):
        self.config = config
        t = config.get("theme", {})
        bg = hex_to_rgb(t.get("bg", "#070709"), (7, 7, 9))
        card = hex_to_rgb(t.get("card", "#100f16"), (16, 15, 22))
        accent = hex_to_rgb(t.get("accent", "#ff2630"), (255, 38, 48))
        secondary = hex_to_rgb(t.get("secondary", "#e2aa24"), (226, 170, 36))
        info = hex_to_rgb(t.get("info", "#00d4ff"), (0, 212, 255))
        ok = hex_to_rgb(t.get("ok", "#1db954"), (29, 185, 84))

        self.palette = {
            "bg": bg,
            "card": card,
            "card_alt": blend_rgb(card, (255, 255, 255), 0.04),
            "border": blend_rgb(card, (255, 255, 255), 0.14),
            "border_accent": blend_rgb(card, accent, 0.45),
            "accent": accent,
            "accent_deep": blend_rgb(bg, accent, 0.24),
            "secondary": secondary,
            "info": info,
            "ok": ok,
            "ok_dim": blend_rgb(bg, ok, 0.22),
            "purple": (180, 85, 255),
            "white": (240, 239, 244),
            "muted": (140, 138, 152),
            "dim": (88, 86, 100),
        }

        brand = config.get("brand", {})
        self._logo_small = self._load_logo(brand.get("logo_path", "assets/anubis-icon.png"))
        self._custom_img = self._load_custom_banner(config.get("custom_page", {}).get("image_path", ""))
        self._base_bg = self._build_base_canvas()

    def _load_logo(self, path_str: str) -> Image.Image:
        p = self._resolve_asset(path_str)
        if path_str and p.exists() and p.is_file():
            try:
                im = Image.open(p).convert("RGBA")
                im.thumbnail((28, 30), Image.Resampling.LANCZOS)
                return im
            except Exception:
                pass
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))

    def _load_custom_banner(self, path_str: str):
        p = self._resolve_asset(path_str)
        if path_str and p.exists() and p.is_file():
            try:
                im = Image.open(p).convert("RGBA")
                im.thumbnail((132, 132), Image.Resampling.LANCZOS)
                return im
            except Exception:
                pass
        return None

    def _build_base_canvas(self) -> Image.Image:
        pal = self.palette
        t = self.config.get("theme", {})
        brand = self.config.get("brand", {})
        base = Image.new("RGBA", (W, H), (*pal["bg"], 255))

        # Ambient radial glow using theme accent
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        ac = pal["accent"]
        for r in range(180, 10, -10):
            alpha = int(12 * (1 - r / 180))
            odraw.ellipse([320 - r, 160 - r, 320 + r, 160 + r], fill=(*ac, alpha))
        base = Image.alpha_composite(base, overlay)

        # Optional background watermark
        wm_opacity = float(t.get("watermark_opacity", 0.08))
        wm_str = brand.get("watermark_path", "assets/anubis-watermark-red.png")
        wm_path = self._resolve_asset(wm_str)
        if wm_opacity > 0.005 and wm_str and wm_path.exists() and wm_path.is_file():
            try:
                wm = Image.open(wm_path).convert("RGBA")
                wm.thumbnail((210, 260), Image.Resampling.LANCZOS)
                r_ch, g_ch, b_ch, a_ch = wm.split()
                a_ch = a_ch.point(lambda p: int(p * min(0.35, wm_opacity)))
                wm = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
                wx = W - wm.width - 14
                wy = (H - wm.height) // 2 + 8
                base.alpha_composite(wm, (wx, wy))
            except Exception:
                pass

        # Optional CRT scanlines
        if t.get("scanlines", True):
            scan = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            sdraw = ImageDraw.Draw(scan)
            for y in range(0, H, 3):
                sdraw.line([(0, y), (W, y)], fill=(0, 0, 0, 28))
            base = Image.alpha_composite(base, scan)

        return base.convert("RGB")

    def _draw_star(self, draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill_col: Tuple[int, int, int]):
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = r if i % 2 == 0 else r * 0.45
            pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        draw.polygon(pts, fill=fill_col)

    def _draw_bar(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        w: int,
        h: int,
        pct: float,
        fill_col: Tuple[int, int, int],
    ):
        bg_col = blend_rgb(self.palette["bg"], (255, 255, 255), 0.08)
        draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg_col)
        fw = int(w * max(0.0, min(100.0, pct)) / 100.0)
        if fw >= 3:
            draw.rounded_rectangle([x, y, x + fw, y + h], radius=h // 2, fill=fill_col)

    def _draw_sparkline(
        self,
        draw: ImageDraw.ImageDraw,
        x: int,
        y: int,
        w: int,
        h: int,
        values: List[float],
        color: Tuple[int, int, int],
        max_val: float = 100.0,
    ):
        pal = self.palette
        draw.rounded_rectangle([x, y, x + w, y + h], radius=6, fill=pal["bg"], outline=pal["border"], width=1)
        draw.line([(x + 2, y + h // 2), (x + w - 2, y + h // 2)], fill=pal["card_alt"], width=1)
        if not values or len(values) < 2:
            return
        mv = max(max_val, max(values) * 1.15, 1.0)
        pts = []
        n = len(values)
        for i, v in enumerate(values):
            px = x + 4 + int((w - 8) * i / (n - 1))
            py = y + h - 4 - int((h - 8) * min(v, mv) / mv)
            pts.append((px, py))
        draw.line(pts, fill=color, width=2)
        lx, ly = pts[-1]
        draw.ellipse([lx - 3, ly - 3, lx + 3, ly + 3], fill=pal["white"], outline=color)

    def _draw_chrome(
        self,
        img: Image.Image,
        draw: ImageDraw.ImageDraw,
        page_id: str,
        page_idx: int,
        total_pages: int,
        progress: float,
        paused: bool,
        footer_left: str,
    ):
        pal = self.palette
        brand = self.config.get("brand", {})
        hdr_bg = blend_rgb(pal["bg"], (255, 255, 255), 0.025)

        draw.rectangle([0, 0, W, 3], fill=pal["accent"])
        draw.rectangle([0, 3, W, 37], fill=hdr_bg)
        draw.line([(0, 37), (W, 37)], fill=pal["border_accent"], width=1)

        tx = 12
        if self._logo_small and self._logo_small.width > 2:
            img.paste(self._logo_small, (10, 5), self._logo_small)
            tx = 42

        f_brand = self.fonts.get("display", 17)
        left_txt = (brand.get("title_left") or "DARKWATCH")[:12]
        right_txt = (brand.get("title_right") or "DARK_DECK")[:14]
        draw.text((tx, 10), left_txt, fill=pal["white"], font=f_brand)
        lw = int(draw.textlength(left_txt, font=f_brand))
        draw.text((tx + lw + 5, 10), "//", fill=pal["accent"], font=f_brand)
        sw = int(draw.textlength("//", font=f_brand))
        draw.text((tx + lw + sw + 9, 10), right_txt, fill=pal["secondary"], font=f_brand)

        short_label = ALL_PAGES.get(page_id, ("HUD", ""))[0]
        tag_short = f"{page_idx + 1:02d} {short_label}"
        f_pill = self.fonts.get("mono_bold", 12)
        draw.rounded_rectangle([306, 9, 396, 30], radius=6, fill=pal["accent_deep"], outline=pal["accent"], width=1)
        draw.text((315, 13), tag_short, fill=pal["white"], font=f_pill)

        now_str = datetime.now().strftime("%H:%M")
        draw.text((408, 10), now_str, fill=pal["white"], font=self.fonts.get("mono_bold", 17))

        # Footer
        draw.line([(0, 294), (W, 294)], fill=pal["border"], width=1)
        draw.rectangle([0, 295, W, H], fill=hdr_bg)
        f_foot = self.fonts.get("mono", 12)
        left_col = pal["secondary"] if paused else pal["muted"]
        prefix = "[PAUSED] " if paused else ""
        draw.text((12, 301), trunc(prefix + footer_left, 42), fill=left_col, font=f_foot)

        n = max(1, total_pages)
        bar_w = 20 if n <= 6 else 14
        gap = 5
        start_x = W - 12 - (n * bar_w + (n - 1) * gap)
        for i in range(n):
            bx = start_x + i * (bar_w + gap)
            by = 304
            if i == page_idx:
                draw.rounded_rectangle([bx, by, bx + bar_w, by + 6], radius=3, fill=pal["accent_deep"], outline=pal["accent"], width=1)
                fill_w = max(4, int(bar_w * min(1.0, max(0.0, progress))))
                draw.rounded_rectangle([bx, by, bx + fill_w, by + 6], radius=3, fill=pal["accent"])
            else:
                draw.rounded_rectangle([bx, by, bx + bar_w, by + 6], radius=3, fill=pal["border"])

    # ── PAGE: HOME ─────────────────────────────────────────────────────────────
    def _page_home(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        now = datetime.now()

        draw.rounded_rectangle([12, 46, 248, 212], radius=12, fill=pal["card"], outline=pal["border_accent"], width=1)
        draw.text((24, 54), "COMMAND // LOCAL TIME", fill=pal["accent"], font=self.fonts.get("mono_bold", 11))

        hhmm = now.strftime("%H:%M")
        sec = now.strftime(":%S")
        f_clock = self.fonts.get("display", 56)
        draw.text((22, 72), hhmm, fill=pal["white"], font=f_clock)
        hhmm_w = int(draw.textlength(hhmm, font=f_clock))
        draw.text((22 + hhmm_w + 6, 94), sec, fill=pal["accent"], font=self.fonts.get("mono_bold", 26))

        date_str = now.strftime("%a, %b %d %Y").upper()
        draw.text((24, 138), date_str, fill=pal["secondary"], font=self.fonts.get("mono_bold", 15))

        trackers = sum(1 for d in s.ble_devices.values() if d.kind == "tracker")
        ble_cnt = len(s.ble_devices)
        if trackers > 0:
            pill_bg, pill_bd, pill_fg = pal["accent_deep"], pal["accent"], pal["accent"]
            pill_txt = f"SENTINEL: {trackers} TRACKER{'S' if trackers > 1 else ''}"
        elif s.ble_status == "SCANNING":
            pill_bg, pill_bd, pill_fg = pal["ok_dim"], pal["ok"], (140, 255, 180)
            pill_txt = f"SENTINEL: CLEAR ({ble_cnt} BLE)"
        else:
            pill_bg, pill_bd, pill_fg = pal["card_alt"], pal["secondary"], pal["secondary"]
            pill_txt = "SENTINEL: STANDBY"

        draw.rounded_rectangle([22, 170, 236, 200], radius=8, fill=pill_bg, outline=pill_bd, width=1)
        draw.ellipse([32, 180, 42, 190], fill=pill_fg)
        draw.text((48, 178), trunc(pill_txt, 24), fill=pal["white"], font=self.fonts.get("mono_bold", 12))

        reach_vals = [
            v for v in [s.gh_followers, s.yt_subs, s.mc_followers, s.tt_followers, s.ig_followers, s.x_followers]
            if isinstance(v, int)
        ]
        total_reach = sum(reach_vals) if reach_vals else None
        sites_ok = sum(1 for st in s.sites if st.ok is True)
        sites_total = len(s.sites)

        tiles = [
            ("GH STARS", format_compact(s.gh_stars), f"{s.gh_repos or '--'} repos", pal["secondary"]),
            ("FOLLOWERS", format_compact(total_reach), "live reach", pal["accent"]),
            ("FLEET", f"{sites_ok}/{sites_total}", "sites online", pal["ok"] if sites_ok == sites_total and sites_total else pal["secondary"]),
            ("CPU / RAM", f"{int(s.cpu_pct)}%", f"RAM {int(s.ram_pct)}%", pal["info"]),
        ]
        coords = [(258, 46), (367, 46), (258, 132), (367, 132)]
        for (title, val, sub, accent), (tx, ty) in zip(tiles, coords):
            draw.rounded_rectangle([tx, ty, tx + 101, ty + 80], radius=10, fill=pal["card"], outline=pal["border"], width=1)
            draw.rectangle([tx + 10, ty + 1, tx + 42, ty + 4], fill=accent)
            draw.text((tx + 10, ty + 10), title, fill=pal["muted"], font=self.fonts.get("mono_bold", 11))
            draw.text((tx + 10, ty + 28), trunc(val, 7), fill=pal["white"], font=self.fonts.get("display", 26))
            draw.text((tx + 10, ty + 60), trunc(sub, 14), fill=accent, font=self.fonts.get("mono", 11))

        draw.rounded_rectangle([12, 222, 468, 284], radius=10, fill=pal["card_alt"], outline=pal["border"], width=1)
        if s.media_title:
            bar_col = pal["ok"] if s.media_playing else pal["secondary"]
            draw.rectangle([12, 232, 16, 274], fill=bar_col)
            label = "NOW PLAYING" if s.media_playing else "MEDIA PAUSED"
            draw.text((26, 230), label, fill=bar_col, font=self.fonts.get("mono_bold", 11))
            draw.text((26, 246), trunc(s.media_title, 36), fill=pal["white"], font=self.fonts.get("ui_bold", 16))
            if s.media_artist:
                draw.text((26, 266), trunc(s.media_artist, 42), fill=pal["muted"], font=self.fonts.get("mono", 12))
            for i in range(6):
                ex = 408 + i * 9
                bh = (8 + int(22 * abs(math.sin(tick * 0.8 + i * 1.1)))) if s.media_playing else 6
                draw.rounded_rectangle([ex, 272 - bh, ex + 5, 272], radius=2, fill=bar_col)
        else:
            tagline = self.config.get("brand", {}).get("tagline", "LIVE HARDWARE BENCH")
            draw.rectangle([12, 232, 16, 274], fill=pal["accent"])
            draw.text((26, 230), trunc(tagline, 46), fill=pal["accent"], font=self.fonts.get("mono_bold", 11))
            ports_str = "  •  ".join(f"{d.port}:{d.tag}" for d in s.bench_devices[:4]) or "No serial devices"
            draw.text((26, 248), trunc(ports_str, 46), fill=pal["white"], font=self.fonts.get("mono_bold", 14))
            draw.text(
                (26, 267),
                f"NET ↓ {fmt_rate(s.net_down_kbps)}  ↑ {fmt_rate(s.net_up_kbps)}   |   BLE SEEN: {s.ble_total_seen}",
                fill=pal["muted"],
                font=self.fonts.get("mono", 11),
            )

    # ── PAGE: SIGNAL ───────────────────────────────────────────────────────────
    def _page_signal(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        gh_user = self.config.get("social", {}).get("github_user", "")
        cards = [
            ("GITHUB", format_compact(s.gh_followers), f"{format_compact(s.gh_stars)} stars", pal["secondary"]),
            ("YOUTUBE", s.yt_subs_text or format_compact(s.yt_subs), "subscribers", pal["accent"]),
            ("MIXCLOUD", format_compact(s.mc_followers), f"{s.mc_cloudcasts or '--'} mixes", pal["info"]),
        ]
        if s.tt_followers is not None:
            cards.append(("TIKTOK", format_compact(s.tt_followers), "followers", pal["purple"]))
        elif s.ig_followers is not None:
            cards.append(("INSTAGRAM", format_compact(s.ig_followers), "followers", pal["purple"]))
        elif s.x_followers is not None:
            cards.append(("X / TWITTER", format_compact(s.x_followers), "followers", pal["white"]))
        else:
            cards.append(("REPOS", format_compact(s.gh_repos), f"{format_compact(s.gh_forks)} forks", pal["ok"]))

        cw = 108
        gap = 8
        for i, (plat, val, sub, accent) in enumerate(cards):
            cx = 12 + i * (cw + gap)
            cy = 46
            draw.rounded_rectangle([cx, cy, cx + cw, cy + 92], radius=10, fill=pal["card"], outline=pal["border"], width=1)
            draw.rectangle([cx + 12, cy + 1, cx + cw - 12, cy + 4], fill=accent)
            draw.text((cx + 10, cy + 12), plat, fill=accent, font=self.fonts.get("mono_bold", 11))
            draw.text((cx + 10, cy + 32), trunc(val, 7), fill=pal["white"], font=self.fonts.get("display", 28))
            draw.text((cx + 10, cy + 70), trunc(sub, 15), fill=pal["muted"], font=self.fonts.get("mono", 10))

        draw.rounded_rectangle([12, 146, 468, 286], radius=10, fill=pal["card"], outline=pal["border_accent"], width=1)
        hdr = f"GITHUB // TOP REPOSITORIES (@{gh_user})" if gh_user else "GITHUB // TOP REPOSITORIES"
        draw.text((24, 154), trunc(hdr, 52), fill=pal["secondary"], font=self.fonts.get("mono_bold", 12))

        repos = s.gh_top_repos[:4]
        if not repos:
            draw.text((24, 200), "Set GitHub username in HUD Studio...", fill=pal["muted"], font=self.fonts.get("mono", 13))
        else:
            max_stars = max(1, max(r[1] for r in repos))
            for idx, (rname, stars, lang) in enumerate(repos):
                ry = 178 + idx * 26
                draw.text((24, ry), f"{idx + 1}. {trunc(rname, 19)}", fill=pal["white"], font=self.fonts.get("mono_bold", 13))
                draw.rounded_rectangle([226, ry - 1, 298, ry + 16], radius=4, fill=pal["card_alt"])
                draw.text((232, ry + 1), trunc(lang, 9), fill=pal["info"], font=self.fonts.get("mono", 11))
                pct = (stars / max_stars) * 100.0 if stars > 0 else 4.0
                self._draw_bar(draw, 308, ry + 4, 96, 8, pct, pal["secondary"])
                self._draw_star(draw, 418, ry + 7, 5.5, pal["secondary"])
                draw.text((428, ry), f"{stars}", fill=pal["secondary"], font=self.fonts.get("mono_bold", 12))

    # ── PAGE: RADAR ────────────────────────────────────────────────────────────
    def _page_radar(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        cx, cy, max_r = 114, 166, 98
        draw.rounded_rectangle([12, 46, 218, 286], radius=10, fill=pal["bg"], outline=pal["border_accent"], width=1)
        draw.text((22, 52), "PASSIVE BLE RADAR", fill=pal["accent"], font=self.fonts.get("mono_bold", 11))

        ring_col = blend_rgb(pal["bg"], pal["accent"], 0.28)
        axis_col = blend_rgb(pal["bg"], pal["accent"], 0.18)
        for frac in (1.0, 0.66, 0.33):
            r = int(max_r * frac)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ring_col, width=1)
        draw.line([(cx - max_r, cy), (cx + max_r, cy)], fill=axis_col, width=1)
        draw.line([(cx, cy - max_r), (cx, cy + max_r)], fill=axis_col, width=1)

        sweep_angle = (tick * 0.35) % (2 * math.pi)
        for trail in range(5):
            ang = sweep_angle - trail * 0.08
            ex = cx + int(math.cos(ang) * max_r)
            ey = cy + int(math.sin(ang) * max_r)
            col = blend_rgb(pal["bg"], pal["accent"], max(0.18, 0.9 - trail * 0.18))
            draw.line([(cx, cy), (ex, ey)], fill=col, width=2 if trail == 0 else 1)

        devs = list(s.ble_devices.values())
        for d in devs:
            norm = max(0.12, min(0.95, (-d.rssi - 35) / 62.0))
            rr = int(norm * max_r)
            bx = cx + int(math.cos(d.angle) * rr)
            by = cy + int(math.sin(d.angle) * rr)
            if d.kind == "tracker":
                draw.polygon([(bx, by - 5), (bx + 5, by), (bx, by + 5), (bx - 5, by)], fill=pal["accent"], outline=pal["white"])
            elif d.kind == "audio":
                draw.ellipse([bx - 3, by - 3, bx + 3, by + 3], fill=pal["info"])
            elif d.kind == "apple":
                draw.ellipse([bx - 3, by - 3, bx + 3, by + 3], fill=pal["secondary"])
            else:
                draw.ellipse([bx - 2, by - 2, bx + 2, by + 2], fill=(160, 220, 255))

        draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=pal["white"])
        draw.text((22, 269), f"ACTIVE: {len(devs)}  SEEN: {s.ble_total_seen}", fill=pal["muted"], font=self.fonts.get("mono", 10))

        draw.rounded_rectangle([226, 46, 468, 286], radius=10, fill=pal["card"], outline=pal["border"], width=1)
        trackers = [d for d in devs if d.kind == "tracker"]
        if trackers:
            draw.rounded_rectangle([236, 54, 458, 82], radius=6, fill=pal["accent_deep"], outline=pal["accent"], width=1)
            draw.text((246, 61), f"ALERT: {len(trackers)} TRACKER TAG(S)", fill=pal["white"], font=self.fonts.get("mono_bold", 12))
        elif s.ble_status == "SCANNING":
            draw.rounded_rectangle([236, 54, 458, 82], radius=6, fill=pal["ok_dim"], outline=pal["ok"], width=1)
            draw.text((246, 61), "TRACKER WATCH: ALL CLEAR", fill=(160, 255, 195), font=self.fonts.get("mono_bold", 12))
        else:
            draw.rounded_rectangle([236, 54, 458, 82], radius=6, fill=pal["card_alt"], outline=pal["secondary"], width=1)
            draw.text((246, 61), f"BLE ADAPTER: {s.ble_status}", fill=pal["secondary"], font=self.fonts.get("mono_bold", 12))

        sorted_devs = sorted(devs, key=lambda d: (0 if d.kind == "tracker" else 1, -d.rssi))[:5]
        if not sorted_devs:
            draw.text((240, 140), "Listening on 2.4 GHz...", fill=pal["muted"], font=self.fonts.get("mono", 13))
        else:
            for idx, d in enumerate(sorted_devs):
                ry = 94 + idx * 37
                col = pal["accent"] if d.kind == "tracker" else (pal["info"] if d.kind == "audio" else (pal["secondary"] if d.kind == "apple" else pal["white"]))
                draw.text((238, ry), trunc(d.name, 19), fill=col, font=self.fonts.get("mono_bold", 12))
                draw.text((402, ry), f"{d.rssi}dB", fill=pal["white"], font=self.fonts.get("mono_bold", 12))
                strength = max(5.0, min(100.0, (d.rssi + 100) * 1.6))
                self._draw_bar(draw, 238, ry + 18, 218, 6, strength, col)

    # ── PAGE: BENCH ────────────────────────────────────────────────────────────
    def _page_bench(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        draw.rounded_rectangle([12, 46, 468, 162], radius=10, fill=pal["card"], outline=pal["border_accent"], width=1)
        draw.text((24, 54), f"USB / COM LAB BENCH  ({len(s.bench_devices)} ACTIVE)", fill=pal["secondary"], font=self.fonts.get("mono_bold", 12))

        tag_colors = {
            "HUD": pal["accent"],
            "ESP": pal["info"],
            "FLIP": pal["secondary"],
            "ORBIC": pal["purple"],
            "UART": pal["ok"],
            "USB": pal["muted"],
        }
        devs = s.bench_devices[:3]
        if not devs:
            draw.text((24, 96), "No active serial hardware detected", fill=pal["muted"], font=self.fonts.get("mono", 13))
        else:
            for idx, d in enumerate(devs):
                ry = 76 + idx * 27
                tc = tag_colors.get(d.tag, pal["muted"])
                draw.rounded_rectangle([24, ry, 74, ry + 20], radius=5, fill=pal["card_alt"], outline=tc, width=1)
                draw.text((31, ry + 3), d.tag[:5], fill=tc, font=self.fonts.get("mono_bold", 11))
                draw.text((84, ry + 2), f"{d.port:<6}", fill=pal["white"], font=self.fonts.get("mono_bold", 13))
                draw.text((146, ry + 2), trunc(d.label, 20), fill=pal["white"], font=self.fonts.get("ui_bold", 13))
                draw.text((320, ry + 3), trunc(d.detail, 18), fill=pal["muted"], font=self.fonts.get("mono", 11))

        draw.rounded_rectangle([12, 170, 468, 286], radius=10, fill=pal["card"], outline=pal["border"], width=1)
        sites_ok = sum(1 for st in s.sites if st.ok is True)
        draw.text(
            (24, 178),
            f"SITE FLEET UPTIME  ({sites_ok}/{len(s.sites)} ONLINE)",
            fill=pal["info"],
            font=self.fonts.get("mono_bold", 12),
        )

        for idx, st in enumerate(s.sites[:6]):
            col_i = idx % 2
            row_i = idx // 2
            sx = 22 + col_i * 224
            sy = 202 + row_i * 27
            dot_col = pal["ok"] if st.ok is True else (pal["accent"] if st.ok is False else pal["secondary"])
            draw.ellipse([sx, sy + 4, sx + 8, sy + 12], fill=dot_col)
            draw.text((sx + 14, sy + 1), trunc(st.name, 22), fill=pal["white"], font=self.fonts.get("mono", 11))
            if st.ms is not None and st.ok is True:
                ms_txt = f"{st.ms}ms"
                ms_col = pal["ok"] if st.ms < 600 else pal["secondary"]
            elif st.ok is False:
                ms_txt = "DOWN"
                ms_col = pal["accent"]
            else:
                ms_txt = "..."
                ms_col = pal["muted"]
            draw.text((sx + 168, sy + 1), ms_txt, fill=ms_col, font=self.fonts.get("mono_bold", 11))

    # ── PAGE: SYSTEM ───────────────────────────────────────────────────────────
    def _page_system(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        gpu_card_title = "GPU" if s.gpu_pct is not None else "DISK C:"
        gpu_card_val = f"{s.gpu_pct}%" if s.gpu_pct is not None else f"{int(s.disk_pct)}%"
        gpu_card_sub = f"{s.gpu_temp}°C" if s.gpu_pct is not None else "System"
        gpu_card_pct = float(s.gpu_pct) if s.gpu_pct is not None else s.disk_pct

        cards = [
            ("CPU LOAD", f"{s.cpu_pct:.0f}%", "All cores", s.cpu_pct, pal["accent"]),
            ("MEMORY", f"{s.ram_pct:.0f}%", f"{s.ram_used_gb:.0f}/{s.ram_total_gb:.0f}GB", s.ram_pct, pal["secondary"]),
            (gpu_card_title, gpu_card_val, gpu_card_sub, gpu_card_pct, pal["info"]),
        ]
        cw = 146
        for i, (title, val, sub, pct, col) in enumerate(cards):
            cx = 12 + i * (cw + 9)
            draw.rounded_rectangle([cx, 46, cx + cw, 126], radius=10, fill=pal["card"], outline=pal["border"], width=1)
            draw.text((cx + 10, 54), title, fill=col, font=self.fonts.get("mono_bold", 11))
            draw.text((cx + 10, 70), val, fill=pal["white"], font=self.fonts.get("display", 26))
            draw.text((cx + 72, 80), trunc(sub, 11), fill=pal["muted"], font=self.fonts.get("mono", 10))
            self._draw_bar(draw, cx + 10, 110, cw - 20, 7, pct, col)

        draw.text((16, 134), "CPU HISTORY", fill=pal["accent"], font=self.fonts.get("mono_bold", 11))
        self._draw_sparkline(draw, 12, 148, 222, 68, list(s.cpu_hist), pal["accent"], max_val=100.0)

        net_lbl = f"NET ↓{fmt_rate(s.net_down_kbps)} ↑{fmt_rate(s.net_up_kbps)}"
        draw.text((248, 134), trunc(net_lbl, 30), fill=pal["info"], font=self.fonts.get("mono_bold", 11))
        self._draw_sparkline(draw, 246, 148, 222, 68, list(s.net_hist), pal["info"], max_val=256.0)

        draw.rounded_rectangle([12, 224, 468, 286], radius=10, fill=pal["card_alt"], outline=pal["border_accent"], width=1)
        if s.media_title:
            col = pal["ok"] if s.media_playing else pal["secondary"]
            draw.rounded_rectangle([22, 236, 56, 272], radius=8, fill=pal["ok_dim"] if s.media_playing else pal["card"], outline=col)
            if s.media_playing:
                draw.polygon([(34, 245), (34, 263), (48, 254)], fill=col)
            else:
                draw.rectangle([33, 246, 37, 262], fill=col)
                draw.rectangle([41, 246, 45, 262], fill=col)
            draw.text((68, 234), trunc(s.media_title, 34), fill=pal["white"], font=self.fonts.get("ui_bold", 16))
            draw.text((68, 256), trunc(s.media_artist or "System Media", 40), fill=pal["muted"], font=self.fonts.get("mono", 12))
        else:
            draw.text((24, 236), "AUDIO DECK // IDLE", fill=pal["muted"], font=self.fonts.get("mono_bold", 12))
            draw.text((24, 256), "Play Spotify, YouTube, or Mixcloud to display live track", fill=pal["dim"], font=self.fonts.get("mono", 11))

    # ── PAGE: CUSTOM OPERATOR CARD ─────────────────────────────────────────────
    def _page_custom(self, img: Image.Image, draw: ImageDraw.ImageDraw, s: DashboardState, tick: int):
        pal = self.palette
        cp = self.config.get("custom_page", {})
        draw.rounded_rectangle([12, 46, 468, 286], radius=12, fill=pal["card"], outline=pal["border_accent"], width=1)
        draw.rectangle([12, 60, 16, 272], fill=pal["accent"])

        # Top title + badge
        draw.text((28, 56), trunc(cp.get("title", "OPERATOR // BRIEFING"), 36), fill=pal["accent"], font=self.fonts.get("mono_bold", 12))
        badge = trunc(cp.get("badge_text", "LIVE"), 12)
        if badge:
            bw = max(58, int(draw.textlength(badge, font=self.fonts.get("mono_bold", 11))) + 20)
            draw.rounded_rectangle([456 - bw, 54, 456, 76], radius=6, fill=pal["accent_deep"], outline=pal["accent"], width=1)
            draw.text((456 - bw + 10, 58), badge, fill=pal["white"], font=self.fonts.get("mono_bold", 11))

        has_img = self._custom_img is not None
        text_limit = 22 if has_img else 32
        sub_limit = 30 if has_img else 46
        note_limit = 34 if has_img else 52

        draw.text((28, 84), trunc(cp.get("headline", "DARKWATCH HUD"), text_limit), fill=pal["white"], font=self.fonts.get("display", 28))
        draw.text((28, 122), trunc(cp.get("subtitle", ""), sub_limit), fill=pal["secondary"], font=self.fonts.get("mono_bold", 13))
        draw.line([(28, 148), (305 if has_img else 450, 148)], fill=pal["border"], width=1)

        notes = cp.get("notes", []) or []
        for idx, line in enumerate(notes[:4]):
            ny = 162 + idx * 28
            draw.ellipse([30, ny + 5, 36, ny + 11], fill=pal["info"])
            draw.text((44, ny), trunc(str(line), note_limit), fill=pal["white"], font=self.fonts.get("mono", 12))

        if has_img:
            ix = 452 - self._custom_img.width
            iy = 104 + (166 - self._custom_img.height) // 2
            img.paste(self._custom_img, (ix, iy), self._custom_img)

    # ── PUBLIC RENDER ENTRYPOINT ───────────────────────────────────────────────
    def render(
        self,
        state: DashboardState,
        page_id: str,
        page_idx: int,
        total_pages: int,
        progress: float,
        paused: bool,
        tick: int,
    ) -> Image.Image:
        img = self._base_bg.copy()
        draw = ImageDraw.Draw(img)

        with state.lock:
            if page_id == "home":
                self._page_home(img, draw, state, tick)
                footer = f"{len(state.bench_devices)} USB  •  {len(state.ble_devices)} BLE  •  STUDIO :4800"
            elif page_id == "signal":
                self._page_signal(img, draw, state, tick)
                footer = f"GITHUB: {format_compact(state.gh_followers)}  •  STARS: {format_compact(state.gh_stars)}"
            elif page_id == "radar":
                self._page_radar(img, draw, state, tick)
                footer = f"BLE SENTINEL: {state.ble_status}  •  {len(state.ble_devices)} ACTIVE"
            elif page_id == "bench":
                self._page_bench(img, draw, state, tick)
                footer = "AUTO-DETECTS ESP32 / FLIPPER / ORBIC / HUD"
            elif page_id == "system":
                self._page_system(img, draw, state, tick)
                footer = f"DISK: {state.disk_pct:.0f}%  •  RAM {state.ram_used_gb:.1f}/{state.ram_total_gb:.0f}GB"
            else:
                self._page_custom(img, draw, state, tick)
                footer = "CUSTOM PAGE  •  EDIT IN DARKWATCH HUD STUDIO"

        self._draw_chrome(img, draw, page_id, page_idx, total_pages, progress, paused, footer)
        return img
