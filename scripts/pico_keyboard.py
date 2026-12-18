#!/usr/bin/env python3
"""Control the connected Pico e-Paper UI directly from your Mac/PC keyboard over USB serial.

Usage:
  # Operate whatever is currently running on the Pico (e.g. main.py):
  python3 scripts/pico_keyboard.py

  # Or launch the interactive epaper_ui Settings demo and drive it with your keyboard:
  python3 scripts/pico_keyboard.py --demo

Keys:
  Arrow keys or W/A/S/D (or H/J/K/L) : UP / DOWN / LEFT / RIGHT
  Enter or Space                      : CENTER (Open / Select / Toggle)
  Backspace                           : LEFT (Close popup / Previous page)
  b                                   : BOOTSEL
  q or Ctrl-C                         : Quit controller
"""

from __future__ import annotations

import argparse
import os
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = ROOT / "pico" / "lib"

# Allow running with system python3 even when pyserial/mpremote live inside .venv
for _sp in sorted((ROOT / ".venv" / "lib").glob("python*/site-packages"), reverse=True):
    if (_sp / "serial").is_dir() and str(_sp) not in sys.path:
        sys.path.insert(0, str(_sp))

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    print("pyserial not found. Install mpremote/pyserial first.", file=sys.stderr)
    raise SystemExit(1)


PICO_KB_DEMO = """\
import utime
from epaper_ui import (
    ActionItem,
    ButtonInput,
    ChoiceItem,
    Display,
    MODE_FAST,
    MODE_QUALITY,
    Menu,
    ToggleItem,
)

display = Display(mode=MODE_FAST)
inputs = ButtonInput(enable_serial=True)
running = [True]


def on_mode(val):
    display.set_mode(MODE_FAST if val == "FAST" else MODE_QUALITY)
    print("Refresh mode ->", display.mode)


def show_qr_demo():
    display.show_qr(
        "QR PREVIEW",
        "https://pbl.s-t.work/#demo",
        ["Keyboard control", "Auto-polish ON", "LEFT: back to menu"],
    )


def show_info():
    display.show_text(
        "Device Info",
        [
            "Panel: 2.66-B (SSD1680)",
            "Mode: " + display.mode.upper(),
            "Auto-polish: ON",
            "Input: USB Keyboard + IRQ",
        ],
        footer="Press UP/DOWN/LEFT for Menu",
    )


def stop_demo():
    running[0] = False


menu = Menu(
    display,
    title="SETTINGS",
    items=[
        ChoiceItem("Refresh mode", ["FAST", "Quality"], value="FAST", on_change=on_mode),
        ChoiceItem("Auto sleep", ["30s", "1m", "5m", "OFF"], value="1m", on_change=lambda v: print("Auto sleep ->", v)),
        ChoiceItem("Poll cycle", ["5s", "15s", "30s", "60s"], value="5s", on_change=lambda v: print("Poll cycle ->", v)),
        ToggleItem("Status LED", value=True, on_change=lambda v: print("Status LED ->", v)),
        ActionItem("QR preview", tag="[QR]", on_select=show_qr_demo),
        ActionItem("Device info", tag="[Info]", on_select=show_info),
        ActionItem("Clean screen", tag="[Run]", on_select=display.force_clean),
        ActionItem("Sleep & Exit", tag="[Quit]", on_select=stop_demo),
    ],
)

print("Keyboard Demo ready! (serial_enabled={}, irq_enabled={})".format(inputs.serial_enabled, inputs.irq_enabled))
menu.show()
print("Menu shown. Use PC keyboard: Arrows/WASD, Enter/Space, Backspace.")

try:
    while running[0]:
        keys = inputs.poll()
        if keys:
            print("Keys:", keys)
            if menu.visible:
                menu.handle_keys(keys)
            else:
                if any(k in ("UP", "DOWN", "LEFT", "CENTER") for k in keys):
                    menu.show()
        display.tick()
        utime.sleep_ms(10)
finally:
    inputs.stop()
    display.sleep()
    print("Keyboard demo exited cleanly.")
"""


def find_mpremote() -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    local_bin = ROOT / ".venv" / "bin" / "mpremote"
    local_py = ROOT / ".venv" / "bin" / "python"
    if local_bin.exists() and local_py.exists():
        return [str(local_bin)], env
    for sp in sorted((ROOT / ".venv" / "lib").glob("python*/site-packages"), reverse=True):
        if (sp / "mpremote").is_dir():
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(sp) + (os.pathsep + existing if existing else "")
            return [sys.executable, "-m", "mpremote"], env
    installed = shutil.which("mpremote")
    if installed:
        return [installed], env
    raise RuntimeError("mpremote not found")


def find_pico_port() -> str | None:
    return next((port.device for port in list_ports.comports() if port.vid == 0x2E8A), None)


def deploy_demo_files(no_copy_libs: bool) -> None:
    mpremote_cmd, env = find_mpremote()
    if not no_copy_libs:
        for fname in ("epaper_2in66_b.py", "epaper_ui.py", "uQR.py"):
            src = LIB_DIR / fname
            if src.is_file():
                print(f"Syncing {fname} to Pico...", flush=True)
                cp = subprocess.run(
                    mpremote_cmd + ["connect", "auto", "fs", "cp", str(src), ":" + fname],
                    cwd=ROOT,
                    env=env,
                )
                if cp.returncode != 0:
                    raise RuntimeError(f"Failed to copy {fname} to Pico")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(PICO_KB_DEMO)
        tmp = Path(f.name)
    try:
        cp = subprocess.run(
            mpremote_cmd + ["connect", "auto", "fs", "cp", str(tmp), ":kb_demo.py"],
            cwd=ROOT,
            env=env,
        )
        if cp.returncode != 0:
            raise RuntimeError("Failed to copy kb_demo.py to Pico")
    finally:
        tmp.unlink(missing_ok=True)


def read_local_key(fd: int) -> str | None:
    """Read a keypress from stdin (handling macOS/Linux ANSI arrow sequences)."""
    r, _, _ = select.select([fd], [], [], 0.05)
    if not r:
        return None
    ch = os.read(fd, 1)
    if not ch:
        return None
    if ch == b"\x1b":
        # Check for ANSI escape sequence like \x1b[A
        r2, _, _ = select.select([fd], [], [], 0.02)
        if r2:
            b2 = os.read(fd, 1)
            if b2 == b"[":
                r3, _, _ = select.select([fd], [], [], 0.02)
                if r3:
                    b3 = os.read(fd, 1)
                    return {
                        b"A": "UP",
                        b"B": "DOWN",
                        b"D": "LEFT",
                        b"C": "RIGHT",
                    }.get(b3)
        return "LEFT"
    if ch in (b"\x03", b"q", b"Q"):
        return "QUIT"
    return {
        b"w": "UP", b"W": "UP", b"k": "UP", b"K": "UP",
        b"s": "DOWN", b"S": "DOWN", b"j": "DOWN", b"J": "DOWN",
        b"a": "LEFT", b"A": "LEFT", b"h": "LEFT", b"H": "LEFT", b"\x7f": "LEFT",
        b"d": "RIGHT", b"D": "RIGHT", b"l": "RIGHT", b"L": "RIGHT",
        b"\r": "CENTER", b"\n": "CENTER", b" ": "CENTER", b"z": "CENTER", b"Z": "CENTER",
        b"b": "BOOTSEL", b"B": "BOOTSEL",
    }.get(ch)


KEY_TO_WIRE = {
    "UP": b"w",
    "DOWN": b"s",
    "LEFT": b"a",
    "RIGHT": b"d",
    "CENTER": b"\r",
    "BOOTSEL": b"b",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", help="USB serial port (auto-detected by default)")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="upload and launch the interactive epaper_ui Settings demo on the Pico",
    )
    parser.add_argument(
        "--no-copy",
        action="store_true",
        help="with --demo, skip copying epaper_2in66_b.py / epaper_ui.py / uQR.py",
    )
    args = parser.parse_args()

    if args.demo:
        try:
            deploy_demo_files(no_copy_libs=args.no_copy)
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        time.sleep(0.2)

    port = args.port or find_pico_port()
    if not port:
        print("Pico USB serial port not found. Connect Pico or pass --port.", file=sys.stderr)
        return 1

    conn = serial.Serial(port=port, baudrate=115200, timeout=0.1)
    stop_event = threading.Event()

    def reader() -> None:
        buf = b""
        while not stop_event.is_set():
            try:
                chunk = conn.read(256)
            except (OSError, serial.SerialException):
                break
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace").rstrip("\r")
                if text and text != ">>> ":
                    sys.stdout.write(f"\r\x1b[2K[Pico] {text}\r\n")
                    sys.stdout.flush()

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    if args.demo:
        # Interrupt any running script cleanly and launch kb_demo
        conn.write(b"\x03\x03")
        conn.flush()
        time.sleep(0.25)
        conn.write(b"import sys; sys.modules.pop('kb_demo', None); import kb_demo\r")
        conn.flush()

    print("=" * 68)
    print(f"Connected to Pico on {port}")
    print("  [↑↓←→ / WASD] Move   [Enter / Space] Select   [Backspace] Back")
    print("  [b] BOOTSEL          [q / Ctrl-C] Quit")
    print("=" * 68, flush=True)

    stdin_fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(stdin_fd) if sys.stdin.isatty() else None
    try:
        if old_settings is not None:
            tty.setcbreak(stdin_fd)
        while not stop_event.is_set():
            key = read_local_key(stdin_fd)
            if key is None:
                continue
            if key == "QUIT":
                if args.demo:
                    conn.write(b"\x03")
                    conn.flush()
                    time.sleep(0.2)
                break
            wire = KEY_TO_WIRE.get(key)
            if wire:
                conn.write(wire)
                conn.flush()
                sys.stdout.write(f"\r\x1b[2K[PC -> Pico] {key}\r\n")
                sys.stdout.flush()
    except KeyboardInterrupt:
        if args.demo:
            try:
                conn.write(b"\x03")
                conn.flush()
            except Exception:
                pass
    finally:
        stop_event.set()
        if old_settings is not None:
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_settings)
        t.join(timeout=0.5)
        if conn.is_open:
            conn.close()
        print("\nDisconnected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
