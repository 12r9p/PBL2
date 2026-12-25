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
SIMULATOR_DIR = Path(__file__).resolve().parent
PICO_LIB = SIMULATOR_DIR.parent / "pico" / "lib"
sys.path.insert(0, str(SIMULATOR_DIR))
from framebuffer import FrameBuffer as MicroPythonFrameBuffer
from ssd1680 import SSD1680

CONFIG = json.loads((ROOT / "simulator_config.json").read_text(encoding="utf-8"))
BUTTONS: dict[str, bool] = {}
BUTTON_LOCK = threading.Lock()
STOP = threading.Event()
DRAW_COMMANDS: list[dict] = []
FRAME_LOCK = threading.Lock()
STARTED = host_time.monotonic()
CURRENT_UPDATED = host_time.strftime("%Y-%m-%dT%H:%M:%SZ", host_time.gmtime())
PIN_VALUES: dict[str, int] = {}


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
            elif event.get("type") == "config" and isinstance(event.get("config"), dict):
                CONFIG.update(event["config"])
        except (ValueError, TypeError):
            continue


threading.Thread(target=read_controls, daemon=True).start()


def _record(command: dict) -> None:
    with FRAME_LOCK:
        if len(DRAW_COMMANDS) < 20000:
            DRAW_COMMANDS.append(command)


def _take_draw_commands() -> list[dict]:
    with FRAME_LOCK:
        commands = DRAW_COMMANDS[:]
        DRAW_COMMANDS.clear()
    return commands


PANEL = SSD1680(emit_frame=emit, take_commands=_take_draw_commands)


class FrameBuffer(MicroPythonFrameBuffer):
    def __init__(self, *args, **kwargs):
        kwargs["record"] = _record
        super().__init__(*args, **kwargs)


class Pin:
    IN, OUT, PULL_UP = 0, 1, 2

    def __init__(self, pin, mode=None, pull=None):
        self.pin = pin
        self.mode = mode
        self.pull = pull
        self.output = 1
        PIN_VALUES[str(pin)] = 1

    def value(self, value=None):
        if value is not None:
            self.output = int(value)
            PIN_VALUES[str(self.pin)] = self.output
            if str(self.pin) == "12" and self.output == 1:
                PANEL.reset()
            return None
        if self.mode == self.OUT:
            return self.output
        if self._button_name() == "BUSY":
            return 1 if PANEL.is_busy() else 0
        with BUTTON_LOCK:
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
    def write(self, data):
        return PANEL.spi_write(data, PIN_VALUES.get("8", 0))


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
    STOP.wait(max(seconds, 0))
    if STOP.is_set(): raise SimulationStopped()


modules = {
    "machine": machine, "framebuf": framebuf, "network": network, "socket": socket_module,
    "ssl": ssl_module, "rp2": rp2, "ntptime": ntptime, "ujson": ujson,
    "ubinascii": ubinascii, "time": time_module,
    "utime": time_module,
    "config": make_module("config", WIFI_SSID="SIMULATED" if CONFIG.get("wifi") else "", WIFI_PASSWORD="", WORKER_URL="https://simulator.invalid", TLS_CA_FILE="", LOCAL_DEBUG_HTTP=False, DEVICE_TOKEN_FILE=str(ROOT / "device_token.txt")),
}

firmware_paths = {
    "epaper_2in66_b": PICO_LIB / "epaper_2in66_b.py",
    "epaper_2in66": PICO_LIB / "epaper_2in66.py",
    "jp_font": PICO_LIB / "jp_font.py",
    "epaper_ui": PICO_LIB / "epaper_ui.py",
    "epaper_lab": PICO_LIB / "epaper_lab.py",
    "uQR": PICO_LIB / "uQR.py",
}


def import_module(name, globals=None, locals=None, fromlist=(), level=0):
    if level:
        caller = (globals or {}).get("__file__")
        if caller:
            package = Path(caller).stem
            candidate = package + "." + name
            if candidate in uploaded:
                return uploaded[candidate]
    if name in uploaded:
        return uploaded[name]
    if name in modules:
        return modules[name]
    if name in firmware_paths and firmware_paths[name].is_file():
        module = types.ModuleType(name)
        module.__file__ = str(firmware_paths[name])
        module.__dict__["__builtins__"] = safe_builtins
        try:
            exec(compile(firmware_paths[name].read_text(encoding="utf-8"), str(firmware_paths[name]), "exec"), module.__dict__)
        except Exception:
            raise
        uploaded[name] = module
        return module
    allowed = {"math", "random", "re", "collections", "itertools", "statistics", "typing", "dataclasses", "enum"}
    if name.split(".")[0] in allowed:
        return original_import(name, globals, locals, fromlist, level)
    raise ImportError("Simulator does not provide module: " + name)


original_import = builtins.__import__
uploaded = {}
safe_builtins = dict(vars(builtins))
safe_builtins["__import__"] = import_module
safe_builtins["print"] = lambda *args, **kwargs: log(" ".join(map(str, args)))
source_paths = [path for path in sorted(ROOT.glob("*.py")) if path.name not in (ENTRY, "runner.py", "server.py")]
for path in source_paths:
    module = types.ModuleType(path.stem)
    module.__file__ = str(path)
    module.__dict__["__builtins__"] = safe_builtins
    uploaded[path.stem] = module
for path in source_paths:
    if path.name in (ENTRY, "runner.py", "server.py"):
        continue
    module = uploaded[path.stem]
    try:
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    except Exception as exc:
        log("{} の読み込みに失敗しました: {}".format(path.name, exc), "error")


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
