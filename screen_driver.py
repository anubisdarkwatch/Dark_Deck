import time
from typing import List, Optional

import numpy as np
import serial
import serial.tools.list_ports as list_ports
from PIL import Image

NATIVE_W = 320
NATIVE_H = 480

CMD_RESET = 101
CMD_CLEAR = 102
CMD_SCREEN_OFF = 108
CMD_SCREEN_ON = 109
CMD_SET_BRIGHTNESS = 110
CMD_DISPLAY_BITMAP = 197


def pack_cmd(cmd: int, x: int = 0, y: int = 0, ex: int = 0, ey: int = 0) -> bytes:
    buf = bytearray(6)
    buf[0] = (x >> 2) & 0xFF
    buf[1] = (((x & 3) << 6) + (y >> 4)) & 0xFF
    buf[2] = (((y & 15) << 4) + (ex >> 6)) & 0xFF
    buf[3] = (((ex & 63) << 2) + (ey >> 8)) & 0xFF
    buf[4] = ey & 0xFF
    buf[5] = cmd & 0xFF
    return bytes(buf)


def list_serial_ports() -> List[dict]:
    out = []
    for p in list_ports.comports():
        hwid = (p.hwid or "").upper()
        ser = (p.serial_number or "").upper()
        is_turing = "USB35INCHIPSV2" in ser or "1A86:5722" in hwid
        out.append(
            {
                "port": p.device,
                "description": p.description or "Serial Device",
                "hwid": p.hwid or "",
                "is_turing": is_turing,
            }
        )
    return out


def find_turing_port(preferred: str = "AUTO", fallback: str = "") -> Optional[str]:
    if preferred and preferred.upper() != "AUTO":
        return preferred
    for p in list_ports.comports():
        hwid = (p.hwid or "").upper()
        ser = (p.serial_number or "").upper()
        if "USB35INCHIPSV2" in ser or "1A86:5722" in hwid:
            return p.device
    return fallback or None


def pil_to_rgb565_le(img: Image.Image) -> bytes:
    arr = np.asarray(img.convert("RGB"), dtype=np.uint16)
    r = (arr[:, :, 0] & 0xF8) << 8
    g = (arr[:, :, 1] & 0xFC) << 3
    b = arr[:, :, 2] >> 3
    return (r | g | b).astype("<u2").tobytes()


class TuringRevAScreen:
    """Driver for 3.5-inch Turing Smart Screen / Turzx Revision A (1A86:5722)."""

    def __init__(self, port: str = "AUTO", fallback_port: str = "", rotation: int = 270):
        self.preferred_port = port
        self.fallback_port = fallback_port
        self.rotation = rotation
        self.active_port: Optional[str] = None
        self._ser: Optional[serial.Serial] = None
        self._brightness: int = 80
        self._sleeping: bool = False

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def configure(self, port: str = "AUTO", fallback_port: str = "", rotation: int = 270):
        port_changed = (port != self.preferred_port) or (fallback_port != self.fallback_port)
        self.preferred_port = port
        self.fallback_port = fallback_port
        self.rotation = rotation
        if port_changed:
            self.close()

    def connect(self) -> bool:
        self.close()
        port = find_turing_port(self.preferred_port, self.fallback_port)
        if not port:
            return False
        try:
            self._ser = serial.Serial(port, 115200, timeout=1, write_timeout=2, rtscts=True)
            self.active_port = port
            self.wake()
            self.set_brightness(self._brightness)
            return True
        except Exception:
            self._ser = None
            self.active_port = None
            return False

    def close(self):
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self.active_port = None

    def _write(self, data: bytes):
        if self._ser is None or not self._ser.is_open:
            raise serial.SerialException("Port not open")
        self._ser.write(data)

    def wake(self):
        self._sleeping = False
        if self._ser and self._ser.is_open:
            self._write(pack_cmd(CMD_SCREEN_ON))
            time.sleep(0.03)
            self.set_brightness(self._brightness)

    def sleep(self):
        self._sleeping = True
        if self._ser and self._ser.is_open:
            try:
                self._write(pack_cmd(CMD_SCREEN_OFF))
            except Exception:
                pass

    def set_brightness(self, pct: int):
        self._brightness = max(5, min(100, int(pct)))
        if self._ser and self._ser.is_open and not self._sleeping:
            level_abs = int(255 - (self._brightness / 100.0) * 255)
            try:
                self._write(pack_cmd(CMD_SET_BRIGHTNESS, level_abs, 0, 0, 0))
            except Exception:
                pass

    def display_image(self, img_landscape: Image.Image) -> bool:
        if self._sleeping:
            return True
        if self._ser is None or not self._ser.is_open:
            if not self.connect():
                return False

        rot = img_landscape.rotate(self.rotation, expand=True)
        if rot.size != (NATIVE_W, NATIVE_H):
            rot = rot.resize((NATIVE_W, NATIVE_H), Image.Resampling.LANCZOS)
        payload = pil_to_rgb565_le(rot)

        try:
            self._write(pack_cmd(CMD_DISPLAY_BITMAP, 0, 0, NATIVE_W - 1, NATIVE_H - 1))
            chunk = NATIVE_W * 16 * 2
            for i in range(0, len(payload), chunk):
                self._write(payload[i : i + chunk])
            self._ser.flush()
            return True
        except Exception:
            self.close()
            return False
