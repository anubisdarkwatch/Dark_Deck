import asyncio
import hashlib
import json
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psutil
import requests
import serial.tools.list_ports as list_ports

APP_DIR = Path(__file__).resolve().parent
CACHE_PATH = APP_DIR / "cache.json"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

BLE_MFR_NAMES = {
    0x004C: "Apple",
    0x0006: "Microsoft",
    0x0075: "Samsung",
    0x00E0: "Google",
    0x0087: "Garmin",
    0x0157: "Amazfit",
    0x0059: "Nordic",
    0x038F: "Xiaomi",
    0x0131: "Cypress",
    0x00D2: "Dialog",
    0x02E5: "Espressif",
    0x0499: "Ruuvi",
    0x000F: "Broadcom",
    0x004F: "Bose",
    0x012D: "Sony",
}

TRACKER_UUID_TAGS = {
    "feed": "Tile",
    "fd5a": "SmartTag",
    "fe65": "Chipolo",
    "fd6f": "Exposure/Tag",
    "feaa": "Eddystone/Tag",
    "fe2c": "FastPair/Tag",
    "fddf": "Tile",
    "fd44": "FindMy",
}


def format_compact(val) -> str:
    if val is None:
        return "--"
    if isinstance(val, str):
        return val
    try:
        n = int(val)
    except (ValueError, TypeError):
        return str(val)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.1f}K"
    if n >= 1_000:
        return f"{n:,}"
    return str(n)


def parse_count_str(text: str) -> Optional[int]:
    if not text:
        return None
    s = text.strip().upper().replace(",", "")
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([KMB])?", s)
    if not m:
        return None
    num = float(m.group(1))
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(m.group(2) or "", 1)
    return int(round(num * mult))


@dataclass
class BleDevice:
    address: str
    name: str
    vendor: str
    rssi: int
    kind: str  # "tracker", "apple", "audio", "ble"
    angle: float
    last_seen: float
    seen_count: int = 1


@dataclass
class SiteStatus:
    name: str
    url: str
    ok: Optional[bool] = None
    code: Optional[int] = None
    ms: Optional[int] = None


@dataclass
class BenchDevice:
    port: str
    label: str
    detail: str
    tag: str


@dataclass
class DashboardState:
    lock: threading.Lock = field(default_factory=threading.Lock)

    gh_followers: Optional[int] = None
    gh_repos: Optional[int] = None
    gh_stars: Optional[int] = None
    gh_forks: Optional[int] = None
    gh_top_repos: List[Tuple[str, int, str]] = field(default_factory=list)

    yt_subs: Optional[int] = None
    yt_subs_text: Optional[str] = None
    mc_followers: Optional[int] = None
    mc_cloudcasts: Optional[int] = None
    mc_listens: Optional[int] = None
    tt_followers: Optional[int] = None
    ig_followers: Optional[int] = None
    x_followers: Optional[int] = None
    social_updated: float = 0.0

    ble_status: str = "INIT"
    ble_devices: Dict[str, BleDevice] = field(default_factory=dict)
    ble_total_seen: int = 0

    bench_devices: List[BenchDevice] = field(default_factory=list)
    sites: List[SiteStatus] = field(default_factory=list)

    cpu_pct: float = 0.0
    ram_pct: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    disk_pct: float = 0.0
    net_down_kbps: float = 0.0
    net_up_kbps: float = 0.0
    gpu_name: Optional[str] = None
    gpu_pct: Optional[int] = None
    gpu_temp: Optional[int] = None
    cpu_hist: deque = field(default_factory=lambda: deque([0.0] * 36, maxlen=36))
    net_hist: deque = field(default_factory=lambda: deque([0.0] * 36, maxlen=36))

    media_title: str = ""
    media_artist: str = ""
    media_playing: bool = False


class DataHub:
    def __init__(self, config: dict):
        self.config = config
        self.state = DashboardState()
        self._stop = threading.Event()
        self._force_social = threading.Event()
        self._force_sites = threading.Event()
        self._has_nvidia: Optional[bool] = None
        self._sync_sites_list()
        self._load_cache()
        self._apply_manual_overrides()

    def _sync_sites_list(self):
        sites = [
            SiteStatus(name=s.get("name", s.get("url", "")), url=s.get("url", ""))
            for s in self.config.get("sites", [])
            if s.get("url")
        ]
        with self.state.lock:
            self.state.sites = sites

    def update_config(self, new_config: dict):
        old_social = self.config.get("social", {})
        old_sites = self.config.get("sites", [])
        self.config = new_config
        self._apply_manual_overrides()
        if new_config.get("sites", []) != old_sites:
            self._sync_sites_list()
            self._force_sites.set()
        if new_config.get("social", {}) != old_social:
            # Clear stale values when handles change so new handles reflect cleanly
            with self.state.lock:
                if new_config.get("social", {}).get("github_user") != old_social.get("github_user"):
                    self.state.gh_followers = None
                    self.state.gh_repos = None
                    self.state.gh_stars = None
                    self.state.gh_top_repos = []
                if new_config.get("social", {}).get("youtube_handle") != old_social.get("youtube_handle"):
                    self.state.yt_subs = None
                    self.state.yt_subs_text = None
                if new_config.get("social", {}).get("mixcloud_user") != old_social.get("mixcloud_user"):
                    self.state.mc_followers = None
                    self.state.mc_cloudcasts = None
                if new_config.get("social", {}).get("tiktok_handle") != old_social.get("tiktok_handle"):
                    self.state.tt_followers = None
            self._apply_manual_overrides()
            self._force_social.set()

    def _load_cache(self):
        if not CACHE_PATH.exists():
            return
        try:
            data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            with self.state.lock:
                self.state.gh_followers = data.get("gh_followers")
                self.state.gh_repos = data.get("gh_repos")
                self.state.gh_stars = data.get("gh_stars")
                self.state.gh_forks = data.get("gh_forks")
                self.state.gh_top_repos = [tuple(r) for r in data.get("gh_top_repos", [])]
                self.state.yt_subs = data.get("yt_subs")
                self.state.yt_subs_text = data.get("yt_subs_text")
                self.state.mc_followers = data.get("mc_followers")
                self.state.mc_cloudcasts = data.get("mc_cloudcasts")
                self.state.mc_listens = data.get("mc_listens")
                self.state.tt_followers = data.get("tt_followers")
                self.state.ig_followers = data.get("ig_followers")
                self.state.x_followers = data.get("x_followers")
        except Exception:
            pass

    def _save_cache(self):
        try:
            with self.state.lock:
                data = {
                    "gh_followers": self.state.gh_followers,
                    "gh_repos": self.state.gh_repos,
                    "gh_stars": self.state.gh_stars,
                    "gh_forks": self.state.gh_forks,
                    "gh_top_repos": [list(r) for r in self.state.gh_top_repos],
                    "yt_subs": self.state.yt_subs,
                    "yt_subs_text": self.state.yt_subs_text,
                    "mc_followers": self.state.mc_followers,
                    "mc_cloudcasts": self.state.mc_cloudcasts,
                    "mc_listens": self.state.mc_listens,
                    "tt_followers": self.state.tt_followers,
                    "ig_followers": self.state.ig_followers,
                    "x_followers": self.state.x_followers,
                }
            CACHE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _apply_manual_overrides(self):
        ov = self.config.get("social", {}).get("manual_overrides", {}) or {}
        with self.state.lock:
            if ov.get("tiktok") not in (None, ""):
                self.state.tt_followers = int(ov["tiktok"])
            if ov.get("instagram") not in (None, ""):
                self.state.ig_followers = int(ov["instagram"])
            if ov.get("x") not in (None, ""):
                self.state.x_followers = int(ov["x"])

    def start(self):
        threads = [
            threading.Thread(target=self._system_loop, daemon=True, name="sys-loop"),
            threading.Thread(target=self._bench_loop, daemon=True, name="bench-loop"),
            threading.Thread(target=self._social_loop, daemon=True, name="social-loop"),
            threading.Thread(target=self._sites_loop, daemon=True, name="sites-loop"),
        ]
        if sys.platform == "win32":
            threads.append(threading.Thread(target=self._media_loop, daemon=True, name="media-loop"))
        if self.config.get("ble", {}).get("enabled", True):
            threads.append(threading.Thread(target=self._ble_thread, daemon=True, name="ble-loop"))
        for t in threads:
            t.start()

    def stop(self):
        self._stop.set()
        self._force_social.set()
        self._force_sites.set()

    def trigger_social_refresh(self):
        self._force_social.set()

    def trigger_sites_refresh(self):
        self._force_sites.set()

    # ── 1. System & GPU Telemetry ──────────────────────────────────────────────
    def _poll_nvidia_gpu(self) -> Tuple[Optional[str], Optional[int], Optional[int]]:
        if self._has_nvidia is False:
            return None, None, None
        try:
            res = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0 and res.stdout.strip():
                self._has_nvidia = True
                parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 3:
                    name = parts[0].replace("NVIDIA GeForce ", "").replace("NVIDIA ", "")
                    return name[:18], int(float(parts[1])), int(float(parts[2]))
            self._has_nvidia = False
        except Exception:
            self._has_nvidia = False
        return None, None, None

    def _system_loop(self):
        psutil.cpu_percent(interval=None)
        prev_net = psutil.net_io_counters()
        prev_t = time.monotonic()
        gpu_tick = 0
        disk_root = "C:\\" if sys.platform == "win32" else "/"

        while not self._stop.is_set():
            cpu = psutil.cpu_percent(interval=None)
            vm = psutil.virtual_memory()
            try:
                disk = psutil.disk_usage(disk_root).percent
            except Exception:
                disk = 0.0

            now = time.monotonic()
            net = psutil.net_io_counters()
            dt = max(0.1, now - prev_t)
            down_kbps = max(0.0, (net.bytes_recv - prev_net.bytes_recv) / dt / 1024.0)
            up_kbps = max(0.0, (net.bytes_sent - prev_net.bytes_sent) / dt / 1024.0)
            prev_net, prev_t = net, now

            gpu_name, gpu_pct, gpu_temp = None, None, None
            if gpu_tick % 2 == 0:
                gpu_name, gpu_pct, gpu_temp = self._poll_nvidia_gpu()
            gpu_tick += 1

            with self.state.lock:
                self.state.cpu_pct = cpu
                self.state.ram_pct = vm.percent
                self.state.ram_used_gb = vm.used / (1024 ** 3)
                self.state.ram_total_gb = vm.total / (1024 ** 3)
                self.state.disk_pct = disk
                self.state.net_down_kbps = down_kbps
                self.state.net_up_kbps = up_kbps
                self.state.cpu_hist.append(cpu)
                self.state.net_hist.append(down_kbps + up_kbps)
                if gpu_name is not None:
                    self.state.gpu_name = gpu_name
                    self.state.gpu_pct = gpu_pct
                    self.state.gpu_temp = gpu_temp

            self._stop.wait(1.0)

    # ── 2. USB / COM Hardware Bench ────────────────────────────────────────────
    @staticmethod
    def _classify_port(p) -> BenchDevice:
        hwid = (p.hwid or "").upper()
        desc = p.description or "Serial Device"
        ser = (p.serial_number or "").upper()

        if "USB35INCHIPSV2" in ser or "1A86:5722" in hwid:
            return BenchDevice(p.device, "DARKWATCH 3.5\" HUD", "Rev A IPS Display", "HUD")
        if "303A:" in hwid:
            return BenchDevice(p.device, "ESP32-S3 / C6", "Espressif Native USB", "ESP")
        if "FLIP" in desc.upper() or "FLIP_" in ser or "0483:5740" in hwid:
            return BenchDevice(p.device, "Flipper Zero / STM", desc[:26], "FLIP")
        if "05C6:" in hwid:
            return BenchDevice(p.device, "Qualcomm / Orbic", desc[:26], "ORBIC")
        if "10C4:EA60" in hwid:
            return BenchDevice(p.device, "CP210x UART", "ESP32 / RF Bridge", "UART")
        if "1A86:7523" in hwid or "1A86:55D4" in hwid or "1A86:55D3" in hwid:
            return BenchDevice(p.device, "CH340 / CH9102", "USB-UART Bridge", "UART")
        if "2E8A:" in hwid:
            return BenchDevice(p.device, "RP2040 / Pico", desc[:26], "ESP")
        if "0403:" in hwid:
            return BenchDevice(p.device, "FTDI Serial", desc[:26], "UART")
        clean_desc = re.sub(r"\s*\(COM\d+\)", "", desc).strip()
        return BenchDevice(p.device, clean_desc[:20] or "USB Serial", (p.manufacturer or "USB")[:24], "USB")

    def _bench_loop(self):
        while not self._stop.is_set():
            try:
                ports = sorted(
                    list_ports.comports(),
                    key=lambda p: int(re.sub(r"\D", "", p.device) or 9999),
                )
                classified = [self._classify_port(p) for p in ports]
                with self.state.lock:
                    self.state.bench_devices = classified
            except Exception:
                pass
            self._stop.wait(2.5)

    # ── 3. Social & GitHub Live Fetchers ───────────────────────────────────────
    def _fetch_github(self, username: str, exclude_forks: bool = True):
        if not username:
            return
        try:
            r = requests.get(
                f"https://api.github.com/users/{username}",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "darkwatch-hud"},
                timeout=8,
            )
            if r.status_code == 200:
                u = r.json()
                with self.state.lock:
                    self.state.gh_followers = u.get("followers")
                    self.state.gh_repos = u.get("public_repos")

            rr = requests.get(
                f"https://api.github.com/users/{username}/repos?type=owner&per_page=100&sort=updated",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "darkwatch-hud"},
                timeout=8,
            )
            if rr.status_code == 200:
                repos = rr.json()
                if exclude_forks:
                    repos = [x for x in repos if not x.get("fork")]
                total_stars = sum(int(x.get("stargazers_count", 0)) for x in repos)
                total_forks = sum(int(x.get("forks_count", 0)) for x in repos)
                top = sorted(
                    repos,
                    key=lambda x: (x.get("stargazers_count", 0), x.get("pushed_at", "")),
                    reverse=True,
                )[:4]
                top_list = [
                    (x.get("name", "")[:18], int(x.get("stargazers_count", 0)), x.get("language") or "Code")
                    for x in top
                ]
                with self.state.lock:
                    self.state.gh_repos = len(repos)
                    self.state.gh_stars = total_stars
                    self.state.gh_forks = total_forks
                    self.state.gh_top_repos = top_list
        except Exception:
            pass

    def _fetch_mixcloud(self, username: str):
        if not username:
            return
        try:
            r = requests.get(f"https://api.mixcloud.com/{username}/", headers=HTTP_HEADERS, timeout=8)
            if r.status_code == 200:
                d = r.json()
                with self.state.lock:
                    self.state.mc_followers = d.get("follower_count")
                    self.state.mc_cloudcasts = d.get("cloudcast_count")
                    self.state.mc_listens = d.get("listen_count")
        except Exception:
            pass

    def _fetch_youtube(self, handle: str):
        if not handle:
            return
        h = handle if handle.startswith("@") else f"@{handle}"
        try:
            r = requests.get(
                f"https://www.youtube.com/{h}",
                headers=HTTP_HEADERS,
                cookies={"CONSENT": "YES+cb"},
                timeout=8,
            )
            if r.status_code == 200:
                html = r.text
                patterns = [
                    r'"subscriberCountText"\s*:\s*\{\s*"simpleText"\s*:\s*"([^"]+)"',
                    r'"content"\s*:\s*"([0-9.,]+[KMB]?\s+subscribers?)"',
                    r"([0-9.,]+[KMB]?)\s+subscribers",
                ]
                for pat in patterns:
                    m = re.search(pat, html, re.IGNORECASE)
                    if m:
                        raw = m.group(1)
                        val = parse_count_str(raw)
                        if val is not None:
                            with self.state.lock:
                                self.state.yt_subs = val
                                self.state.yt_subs_text = raw.replace(" subscribers", "").replace(" subscriber", "")
                            return
        except Exception:
            pass

    def _fetch_tiktok(self, handle: str):
        if not handle:
            return
        h = handle if handle.startswith("@") else f"@{handle}"
        try:
            r = requests.get(f"https://www.tiktok.com/{h}", headers=HTTP_HEADERS, timeout=8)
            if r.status_code == 200:
                m = re.search(r'"followerCount"\s*:\s*(\d+)', r.text)
                if m:
                    with self.state.lock:
                        self.state.tt_followers = int(m.group(1))
        except Exception:
            pass

    def _fetch_instagram(self, handle: str):
        if not handle:
            return
        try:
            r = requests.get(f"https://www.instagram.com/{handle}/", headers=HTTP_HEADERS, timeout=8)
            if r.status_code == 200:
                m = re.search(r"([0-9.,]+[KMB]?)\s+Followers", r.text, re.IGNORECASE)
                if m:
                    val = parse_count_str(m.group(1))
                    if val is not None:
                        with self.state.lock:
                            self.state.ig_followers = val
        except Exception:
            pass

    def _social_loop(self):
        while not self._stop.is_set():
            self._force_social.clear()
            cfg = self.config.get("social", {})
            interval = max(60, int(cfg.get("refresh_seconds", 300)))
            self._fetch_github(cfg.get("github_user", ""), bool(cfg.get("exclude_forks", True)))
            self._fetch_mixcloud(cfg.get("mixcloud_user", ""))
            self._fetch_youtube(cfg.get("youtube_handle", ""))
            self._fetch_tiktok(cfg.get("tiktok_handle", ""))
            self._fetch_instagram(cfg.get("instagram_handle", ""))
            self._apply_manual_overrides()
            with self.state.lock:
                self.state.social_updated = time.time()
            self._save_cache()
            self._force_social.wait(timeout=interval)

    # ── 4. Fleet Site Uptime ───────────────────────────────────────────────────
    def _sites_loop(self):
        while not self._stop.is_set():
            self._force_sites.clear()
            sites_cfg = list(self.config.get("sites", []))
            for idx, s in enumerate(sites_cfg):
                if self._stop.is_set():
                    break
                url = s.get("url", "")
                if not url:
                    continue
                t0 = time.monotonic()
                ok, code, ms = False, None, None
                try:
                    r = requests.head(url, headers=HTTP_HEADERS, timeout=5, allow_redirects=True)
                    if r.status_code >= 400:
                        r = requests.get(url, headers=HTTP_HEADERS, timeout=5, allow_redirects=True)
                    ms = int((time.monotonic() - t0) * 1000)
                    code = r.status_code
                    ok = 200 <= r.status_code < 400
                except Exception:
                    ms = int((time.monotonic() - t0) * 1000)
                    ok = False
                with self.state.lock:
                    if idx < len(self.state.sites) and self.state.sites[idx].url == url:
                        self.state.sites[idx].ok = ok
                        self.state.sites[idx].code = code
                        self.state.sites[idx].ms = ms
            self._force_sites.wait(timeout=60.0)

    # ── 5. Windows Live Media (Now Playing) ────────────────────────────────────
    def _media_loop(self):
        async def poll_media():
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as MediaManager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
            )

            while not self._stop.is_set():
                try:
                    mgr = await MediaManager.request_async()
                    sess = mgr.get_current_session()
                    if sess:
                        props = await sess.try_get_media_properties_async()
                        info = sess.get_playback_info()
                        playing = info.playback_status == PlaybackStatus.PLAYING
                        with self.state.lock:
                            self.state.media_title = (props.title or "").strip()
                            self.state.media_artist = (props.artist or "").strip()
                            self.state.media_playing = playing
                    else:
                        with self.state.lock:
                            self.state.media_title = ""
                            self.state.media_artist = ""
                            self.state.media_playing = False
                except Exception:
                    pass
                await asyncio.sleep(2.0)

        try:
            asyncio.run(poll_media())
        except Exception:
            pass

    # ── 6. Passive BLE Tracker & RF Sentinel ───────────────────────────────────
    @staticmethod
    def _classify_ble(device, adv) -> Tuple[str, str, str]:
        name = (adv.local_name or device.name or "").strip()
        mfr_data = adv.manufacturer_data or {}
        uuids = [u.lower() for u in (adv.service_uuids or [])]

        for u in uuids:
            short = u[4:8] if len(u) >= 8 and u.startswith("0000") else u
            if short in TRACKER_UUID_TAGS:
                tag = TRACKER_UUID_TAGS[short]
                return name or f"{tag} Tracker", tag, "tracker"

        if 0x004C in mfr_data:
            payload = mfr_data[0x004C]
            if len(payload) >= 2 and payload[0] == 0x12:
                return name or "Apple FindMy/Tag", "Apple FindMy", "tracker"
            if len(payload) >= 2 and payload[0] == 0x07:
                return name or "AirPods / Audio", "Apple", "audio"
            return name or "Apple Device", "Apple", "apple"

        vendor = "BLE"
        for mid in mfr_data.keys():
            if mid in BLE_MFR_NAMES:
                vendor = BLE_MFR_NAMES[mid]
                break

        low_name = name.lower()
        if any(k in low_name for k in ["airtag", "tile", "smarttag", "chipolo", "tracker"]):
            return name, vendor, "tracker"
        if any(k in low_name for k in ["buds", "pods", "bose", "sony", "jbl", "beats", "headphone"]):
            return name, vendor, "audio"

        return name or f"{vendor} {device.address[-5:]}", vendor, "ble"

    def _ble_thread(self):
        async def run_ble():
            try:
                from bleak import BleakScanner
            except ImportError:
                with self.state.lock:
                    self.state.ble_status = "OFF"
                return

            def on_detect(device, adv):
                now = time.time()
                rssi = adv.rssi if adv.rssi is not None else -90
                name, vendor, kind = self._classify_ble(device, adv)
                h = int(hashlib.md5(device.address.encode()).hexdigest()[:6], 16)
                angle = (h % 3600) / 3600.0 * 6.2831853

                with self.state.lock:
                    existing = self.state.ble_devices.get(device.address)
                    if existing:
                        existing.rssi = int(existing.rssi * 0.4 + rssi * 0.6)
                        if name and not name.startswith("BLE "):
                            existing.name = name
                        if kind == "tracker":
                            existing.kind = "tracker"
                        existing.last_seen = now
                        existing.seen_count += 1
                    else:
                        self.state.ble_total_seen += 1
                        self.state.ble_devices[device.address] = BleDevice(
                            address=device.address,
                            name=name,
                            vendor=vendor,
                            rssi=rssi,
                            kind=kind,
                            angle=angle,
                            last_seen=now,
                            seen_count=1,
                        )

            try:
                scanner = BleakScanner(detection_callback=on_detect)
                await scanner.start()
                with self.state.lock:
                    self.state.ble_status = "SCANNING"
                while not self._stop.is_set():
                    stale_sec = float(self.config.get("ble", {}).get("stale_seconds", 30))
                    now = time.time()
                    with self.state.lock:
                        dead = [
                            addr
                            for addr, dev in self.state.ble_devices.items()
                            if (now - dev.last_seen) > stale_sec
                        ]
                        for addr in dead:
                            del self.state.ble_devices[addr]
                    await asyncio.sleep(1.0)
                await scanner.stop()
            except Exception:
                with self.state.lock:
                    self.state.ble_status = "NO_ADAPTER"

        try:
            asyncio.run(run_ble())
        except Exception:
            with self.state.lock:
                self.state.ble_status = "NO_ADAPTER"
