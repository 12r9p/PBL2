#!/usr/bin/env python3
"""Run a 4-band VCOM (0x2C) calibration on the connected Pico using the fast 'fresh' LUT.

Each band tests partial-drawn black -> white erase + new black text at a different VCOM:
  - 0x36 (-1.35V, default)
  - 0x24 (-0.90V)
  - 0x14 (-0.50V)
  - 0x08 (-0.20V)
Lower magnitude VCOM strengthens effective white-erase field (VSL - VCOM) without
adding any extra frames or refresh time.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER_FILE = ROOT / "pico" / "lib" / "epaper_2in66_b.py"

PICO_VCOM_TEST = """
import framebuf
import utime
from epaper_2in66_b import EPD_2in66_B

VCOMS = [
    ("V36", 0x36),  # -1.35V (current)
    ("V24", 0x24),  # -0.90V
    ("V14", 0x14),  # -0.50V
    ("V08", 0x08),  # -0.20V
]

LANDSCAPE_W = 296
LANDSCAPE_H = 152

epd = EPD_2in66_B(
    partial_profile="fresh",
    keep_analog_in_partial=True,
    spi_baudrate=20_000_000,
)
epd.partial_full_refresh_limit = 0

canvas_buf = bytearray(LANDSCAPE_W * LANDSCAPE_H // 8)
canvas = framebuf.FrameBuffer(canvas_buf, LANDSCAPE_W, LANDSCAPE_H, framebuf.MONO_HLSB)


def sync_rect(lx, ly, lw, lh):
    for y in range(ly, min(LANDSCAPE_H, ly + lh)):
        tx = LANDSCAPE_H - 1 - y
        for x in range(lx, min(LANDSCAPE_W, lx + lw)):
            epd.imageblack.pixel(tx, x, canvas.pixel(x, y))


def partial_rect(lx, ly, lw, lh):
    sync_rect(lx, ly, lw, lh)
    t0 = utime.ticks_ms()
    epd.display_partial(LANDSCAPE_H - (ly + lh), lx, lh, lw)
    return utime.ticks_diff(utime.ticks_ms(), t0)


# 1. Clean white full-refresh baseline with REF labels on the left
canvas.fill(0xff)
epd.imagered.fill(0xff)
canvas.text("VCOM", 4, 4, 0x00)
canvas.vline(44, 0, LANDSCAPE_H, 0x00)
for i, (label, _) in enumerate(VCOMS):
    by = 4 + i * 37
    canvas.text(label, 6, by + 13, 0x00)
    canvas.hline(48, by + 34, 240, 0x00)

sync_rect(0, 0, LANDSCAPE_W, LANDSCAPE_H)
t0 = utime.ticks_ms()
epd.display()
print("Full baseline: {} ms".format(utime.ticks_diff(utime.ticks_ms(), t0)))
utime.sleep_ms(300)

# 2. For each VCOM: first draw partial black bar + text, then erase & draw final crisp text
for i, (label, vcom) in enumerate(VCOMS):
    by = 4 + i * 37
    epd.set_partial_waveform(profile="fresh", vcom=vcom)

    # Step A: Draw temporary black block + old text via partial update
    canvas.fill_rect(50, by + 2, 115, 28, 0x00)
    canvas.text("OLD BAR", 62, by + 12, 0xff)
    canvas.text("TEMP TEXT 123", 174, by + 12, 0x00)
    ms_a = partial_rect(48, by, 244, 32)

    # Step B: Erase the temporary black block & text back to white, draw new black text + bar
    canvas.fill_rect(50, by + 2, 238, 28, 0xff)
    canvas.text("CLEAN WHITE?", 54, by + 6, 0x00)
    canvas.text("Poll cycle 30s", 54, by + 19, 0x00)
    canvas.fill_rect(210, by + 5, 74, 22, 0x00)
    canvas.text("BLACK", 224, by + 12, 0xff)
    ms_b = partial_rect(48, by, 244, 32)
    print("Band {} ({} = 0x{:02x}): draw={} ms, erase+draw={} ms".format(i + 1, label, vcom, ms_a, ms_b))

epd.sleep()
print("VCOM calibration complete.")
"""


def find_mpremote() -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    local_bin = ROOT / ".venv" / "bin" / "mpremote"
    local_py = ROOT / ".venv" / "bin" / "python"
    if local_bin.exists() and local_py.exists():
        return [str(local_bin)], env
    for site_packages in sorted((ROOT / ".venv" / "lib").glob("python*/site-packages"), reverse=True):
        if (site_packages / "mpremote").is_dir():
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(site_packages) + (os.pathsep + existing if existing else "")
            return [sys.executable, "-m", "mpremote"], env
    installed = shutil.which("mpremote")
    if installed:
        return [installed], env
    raise RuntimeError("mpremote not found.")


def main() -> int:
    mpremote_cmd, env = find_mpremote()
    cp = subprocess.run(
        mpremote_cmd + ["connect", "auto", "fs", "cp", str(DRIVER_FILE), ":epaper_2in66_b.py"],
        cwd=ROOT,
        env=env,
    )
    if cp.returncode:
        return cp.returncode
    with tempfile.TemporaryDirectory(prefix="pico-vcom-") as directory:
        path = Path(directory) / "vcom_cal.py"
        path.write_text(PICO_VCOM_TEST, encoding="utf-8")
        return subprocess.run(mpremote_cmd + ["connect", "auto", "run", str(path)], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
