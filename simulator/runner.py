#!/usr/bin/env python3
"""MicroPython hardware shims used by the standalone simulator."""

from __future__ import annotations

import builtins
import json
import sys
import threading
import time as host_time
import types
from pathlib import Path


ROOT = Path(sys.argv[1]).resolve()
ENTRY = Path(sys.argv[2]).name
CONFIG = json.loads((ROOT / "simulator_config.json").read_text(encoding="utf-8"))
BUTTONS: dict[str, bool] = {}
BUTTON_LOCK = threading.Lock()
STOP = threading.Event()
DRAW_COMMANDS: list[dict] = []
FRAME_LOCK = threading.Lock()
STARTED = host_time.monotonic()
CURRENT_UPDATED = host_time.strftime("%Y-%m-%dT%H:%M:%SZ", host_time.gmtime())


def emit(event: dict) -> None:
    print("@@SIM " + json.dumps(event, ensure_ascii=False), flush=True)


def log(text: str, level: str = "info") -> None:
    emit({"type": "log", "text": str(text), "level": level})


class SimulationStopped(Exception):
    pass


def read_controls() -> None:
    for line in sys.stdin:
        try:
            event = json.loads(line)
            if event.get("type") == "stop":
                STOP.set()
            elif event.get("type") == "button":
                with BUTTON_LOCK:
                    BUTTONS[str(event.get("key"))] = bool(event.get("pressed"))
        except (ValueError, TypeError):
            continue


threading.Thread(target=read_controls, daemon=True).start()


def _record(command: dict) -> None:
    with FRAME_LOCK:
        if len(DRAW_COMMANDS) < 20000:
            DRAW_COMMANDS.append(command)


def _flush_frame(partial: bool = False, region: list[int] | None = None, mode: str = "quality") -> None:
    with FRAME_LOCK:
        commands = DRAW_COMMANDS[:]
        DRAW_COMMANDS.clear()
    emit({"type": "frame", "partial": partial, "region": region, "mode": mode, "width": 296, "height": 152, "commands": commands})


class Pin:
    IN, OUT, PULL_UP = 0, 1, 2

    def __init__(self, pin, mode=None, pull=None):
        self.pin = pin
        self.mode = mode
        self.pull = pull
        self.output = 1

    def value(self, value=None):
        if value is not None:
            self.output = int(value)
            return None
        if self.mode == self.OUT:
            return self.output
        with BUTTON_LOCK:
            if self._button_name() == "BUSY":
                return 0
            return 0 if BUTTONS.get(str(self.pin), False) or BUTTONS.get(self._button_name(), False) else 1

    def _button_name(self):
        try:
            pin = int(self.pin)
        except (ValueError, TypeError):
            return str(self.pin)
        return {13: "BUSY", 14: "UP", 15: "DOWN", 16: "LEFT", 17: "RIGHT", 18: "CENTER"}.get(pin, str(self.pin))

    def toggle(self):
        self.output = 1 - self.output


class SPI:
    def __init__(self, *args, **kwargs): pass
    def init(self, *args, **kwargs): pass
    def write(self, data): return len(data)


class FrameBuffer:
    MONO_HLSB, MONO_HMSB, MONO_VLSB, RGB565 = 0, 1, 2, 3

    def __init__(self, buffer=None, width=296, height=152, format=0):
        self.width, self.height = int(width), int(height)
        self._pixels: dict[tuple[int, int], int] = {}

    def fill(self, color):
        _record({"op": "fill", "color": int(color)})
        self._pixels.clear()

    def text(self, text, x, y, color=1):
        _record({"op": "text", "text": str(text), "x": int(x), "y": int(y), "color": int(color)})

    def hline(self, x, y, width, color):
        _record({"op": "line", "x": int(x), "y": int(y), "x2": int(x) + int(width) - 1, "y2": int(y), "color": int(color)})

    def vline(self, x, y, height, color):
        _record({"op": "line", "x": int(x), "y": int(y), "x2": int(x), "y2": int(y) + int(height) - 1, "color": int(color)})

    def line(self, x1, y1, x2, y2, color):
        _record({"op": "line", "x": int(x1), "y": int(y1), "x2": int(x2), "y2": int(y2), "color": int(color)})

    def fill_rect(self, x, y, width, height, color):
        _record({"op": "rect", "x": int(x), "y": int(y), "w": int(width), "h": int(height), "color": int(color), "fill": True})

    def rect(self, x, y, width, height, color):
        _record({"op": "rect", "x": int(x), "y": int(y), "w": int(width), "h": int(height), "color": int(color), "fill": False})

    def pixel(self, x, y, color=None):
        point = (int(x), int(y))
        if color is None:
            return self._pixels.get(point, 1)
        if len(self._pixels) < 12000:
            self._pixels[point] = int(color)
        return None


class EPD:
    def __init__(self, *args, **kwargs):
        self.width, self.height = 152, 296
        self.imageblack = FrameBuffer(bytearray(296 * 152 // 8), 152, 296, FrameBuffer.MONO_HLSB)
        self.imagered = FrameBuffer(bytearray(296 * 152 // 8), 152, 296, FrameBuffer.MONO_HLSB)
        self.partial_update_count = 0

    def init(self, *args, **kwargs): return 0
    def init_partial(self, *args, **kwargs): return 0
    def init_full(self, *args, **kwargs): return 0
    def reset(self, *args, **kwargs): return None
    def sleep(self, *args, **kwargs): return None
    def module_exit(self, *args, **kwargs): return None
    def display(self, *args, **kwargs): _flush_frame(False)
    def display_partial(self, *args, **kwargs):
        self.partial_update_count += 1
        region = None
        if len(args) >= 4:
            region = [int(value) for value in args[:4]]
        elif all(key in kwargs for key in ("x", "y", "width", "height")):
            region = [int(kwargs[key]) for key in ("x", "y", "width", "height")]
        _flush_frame(True, region, mode="fast")
    def display_fast(self, *args, **kwargs): _flush_frame(False, mode="fast")
    def display_Landscape(self, *args, **kwargs): _flush_frame(False)
    def TurnOnDisplay(self, *args, **kwargs): return None
    def send_command(self, *args, **kwargs): return None
    def send_data(self, *args, **kwargs): return None
    def digital_write(self, *args, **kwargs): return None
    def digital_read(self, *args, **kwargs): return 0
    def fill_rect(self, x, y, width, height, color): self.imageblack.fill_rect(x, y, width, height, color)
    def text(self, text, x, y, color=1): self.imageblack.text(text, x, y, color)
    def hline(self, x, y, width, color): self.imageblack.hline(x, y, width, color)
    def vline(self, x, y, height, color): self.imageblack.vline(x, y, height, color)
    def pixel(self, x, y, color=None): return self.imageblack.pixel(x, y, color)


class FakeWLAN:
    def __init__(self, *_): self.active_state = False
    def active(self, value=None):
        if value is not None: self.active_state = value
        return self.active_state
    def connect(self, *_): return None
    def isconnected(self): return bool(CONFIG.get("wifi"))
    def status(self, *_): return -56


class FakeSocket:
    def __init__(self, *args, **kwargs): self.response = b""
    def settimeout(self, *_): return None
    def connect(self, *_): return None
    def write(self, request):
        try:
            header, body = bytes(request).split(b"\r\n\r\n", 1)
            path = header.split(b"\r\n", 1)[0].split()[1].decode()
            payload = json.loads(body.decode() or "{}")
        except Exception:
            path, payload = "", {}
        if path.endswith("/api/device/pair/start"):
            answer = {"device_token": "simulated-device-token", "pair_code": "simulated", "claim_url": "https://simulator.invalid/#pair=simulated", "expires_in": 600}
        elif path.endswith("/api/device/pair/status"):
            answer = {"paired": bool(CONFIG.get("paired"))}
        elif path.endswith("/api/device/pair/refresh"):
            answer = {"pair_code": "simulated", "claim_url": "https://simulator.invalid/#pair=simulated", "expires_in": 600}
        elif path.startswith("/api/device/message"):
            if "?since=" in path:
                answer = {"unchanged": True, "updated_at": CURRENT_UPDATED}
            else:
                answer = {"message": CONFIG.get("message", "シミュレーターメッセージ"), "location": CONFIG.get("location", "仮想教室"), "updated_at": CURRENT_UPDATED}
        elif path.endswith("/ack"):
            answer = {"ok": True, "delivered": True}
        else:
            answer = {"ok": True}
        raw = json.dumps(answer, ensure_ascii=False).encode("utf-8")
        self.response = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + str(len(raw)).encode() + b"\r\nConnection: close\r\n\r\n" + raw
        return len(request)
    def read(self, size=512):
        chunk, self.response = self.response[:size], self.response[size:]
        return chunk
    def close(self): return None


class FakeSSLContext:
    def __init__(self, *_): self.verify_mode = None
    def load_verify_locations(self, *_): return None
    def wrap_socket(self, sock, **_): return sock


class QRCode:
    def __init__(self, *args, **kwargs): self.data = []
    def add_data(self, data): self.data.append(data)
    def get_matrix(self):
        n = 29
        return [[((x * 13 + y * 7 + x * y) % 5) < 2 for x in range(n)] for y in range(n)]


def make_module(name: str, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items(): setattr(module, key, value)
    return module


machine = make_module("machine", Pin=Pin, SPI=SPI, unique_id=lambda: b"SIMULATOR")
framebuf = make_module("framebuf", FrameBuffer=FrameBuffer, MONO_HLSB=FrameBuffer.MONO_HLSB, MONO_HMSB=FrameBuffer.MONO_HMSB, MONO_VLSB=FrameBuffer.MONO_VLSB, RGB565=FrameBuffer.RGB565)
network = make_module("network", STA_IF=0, WLAN=FakeWLAN)
socket_module = make_module("socket", AF_INET=2, SOCK_STREAM=1, getaddrinfo=lambda host, port: [(2, 1, 0, "", (host, port))], socket=FakeSocket)
ssl_module = make_module("ssl", PROTOCOL_TLS_CLIENT=1, CERT_REQUIRED=2, SSLContext=FakeSSLContext)
rp2 = make_module("rp2", bootsel_button=lambda: bool(BUTTONS.get("BOOTSEL")))
ntptime = make_module("ntptime", settime=lambda: None)
ujson = make_module("ujson", dumps=lambda value: json.dumps(value), loads=lambda value: json.loads(value))
import binascii
ubinascii = make_module("ubinascii", a2b_base64=binascii.a2b_base64, b2a_base64=binascii.b2a_base64, hexlify=binascii.hexlify)
time_module = make_module("time", sleep=host_time.sleep, sleep_ms=lambda ms: _sleep(ms / 1000), sleep_us=lambda us: _sleep(us / 1_000_000), ticks_ms=lambda: int((host_time.monotonic() - STARTED) * 1000), ticks_us=lambda: int((host_time.monotonic() - STARTED) * 1_000_000), ticks_diff=lambda a, b: a - b, ticks_add=lambda a, b: a + b, localtime=host_time.localtime, gmtime=host_time.gmtime)


def _sleep(seconds):
    if STOP.is_set(): raise SimulationStopped()
    host_time.sleep(min(max(seconds, 0), 0.2))
    if STOP.is_set(): raise SimulationStopped()


modules = {
    "machine": machine, "framebuf": framebuf, "network": network, "socket": socket_module,
    "ssl": ssl_module, "rp2": rp2, "ntptime": ntptime, "ujson": ujson,
    "ubinascii": ubinascii, "time": time_module,
    "utime": time_module,
    "epaper_2in66_b": make_module("epaper_2in66_b", EPD_2in66_B=EPD),
    "epaper_2in66": make_module("epaper_2in66", EPD_2in66=EPD),
    "uQR": make_module("uQR", ERROR_CORRECT_M=0, QRCode=QRCode),
    "config": make_module("config", WIFI_SSID="SIMULATED" if CONFIG.get("wifi") else "", WIFI_PASSWORD="", WORKER_URL="https://simulator.invalid", TLS_CA_FILE="", LOCAL_DEBUG_HTTP=False, DEVICE_TOKEN_FILE=str(ROOT / "device_token.txt")),
}


def import_module(name, globals=None, locals=None, fromlist=(), level=0):
    if level:
        caller = (globals or {}).get("__file__")
        if caller:
            package = Path(caller).stem
            candidate = package + "." + name
            if candidate in uploaded:
                return uploaded[candidate]
    if name in modules:
        return modules[name]
    if name in uploaded:
        return uploaded[name]
    allowed = {"math", "random", "re", "collections", "itertools", "statistics", "typing", "dataclasses", "enum"}
    if name.split(".")[0] in allowed:
        return original_import(name, globals, locals, fromlist, level)
    raise ImportError("Simulator does not provide module: " + name)


original_import = builtins.__import__
uploaded = {}
for path in ROOT.glob("*.py"):
    if path.name in (ENTRY, "runner.py", "server.py"):
        continue
    module = types.ModuleType(path.stem)
    module.__file__ = str(path)
    module.__dict__["__builtins__"] = dict(vars(builtins), __import__=import_module, print=lambda *args, **kwargs: log(" ".join(map(str, args))))
    try:
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
        uploaded[path.stem] = module
    except Exception as exc:
        log("{} の読み込みに失敗しました: {}".format(path.name, exc), "error")


safe_builtins = dict(vars(builtins))
safe_builtins["__import__"] = import_module
safe_builtins["print"] = lambda *args, **kwargs: log(" ".join(map(str, args)))
entry_path = ROOT / ENTRY
namespace = {"__name__": "__main__", "__file__": str(entry_path), "__builtins__": safe_builtins}
try:
    source = entry_path.read_text(encoding="utf-8")
    exec(compile(source, str(entry_path), "exec"), namespace)
    log("Python の実行が終了しました。")
except SimulationStopped:
    log("シミュレーションを停止しました。")
except SystemExit as exc:
    log("Python が終了しました: {}".format(exc))
except Exception as exc:
    import traceback
    for line in traceback.format_exception(type(exc), exc, exc.__traceback__):
        log(line.rstrip(), "error")
    sys.exit(1)
