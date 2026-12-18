#!/usr/bin/env python3
"""Run a 4-band side-by-side LUT edge-hold & ghosting calibration on the connected Pico.

Each band tests BOTH hard transitions side-by-side:
  - Left box (x=52..192):  solid black bar -> white background + 1px black text (tests LUT1 erase + LUT0 edge hold)
  - Right box (x=196..290): solid white -> new 1px black text + black bar (tests LUT2 white->black)
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER_FILE = ROOT / "pico" / "lib" / "epaper_2in66_b.py"

PICO_CAL_TEMPLATE = """
import framebuf
import utime
from epaper_2in66_b import EPD_2in66_B

# (label, shake_f, shake_p, reset_f, white_f, black_f, keep_black, keep_white)
BANDS = [
    ("K0",  4, 2, 10, 34, 20,  0, 0),
    ("K4",  6, 2, 12, 42, 20,  4, 2),
    ("K8",  6, 3, 14, 50, 22,  8, 4),
    ("K12", 8, 3, 16, 58, 24, 12, 4),
]

LANDSCAPE_W = 296
LANDSCAPE_H = 152

epd = EPD_2in66_B()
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


# 1. Full refresh baseline:
#    x=0..46:    REF column (full-refresh black text)
#    x=52..192:  solid black bar (will become white bg + black text)
#    x=196..290: solid white area (will become new black text + black box)
canvas.fill(0xff)
epd.imagered.fill(0xff)
canvas.text("REF", 8, 4, 0x00)
canvas.vline(46, 0, LANDSCAPE_H, 0x00)

for i, cfg in enumerate(BANDS):
    label = cfg[0]
    by = 4 + i * 37
    canvas.text(label, 6, by + 13, 0x00)
    # Left: solid black highlight bar
    canvas.fill_rect(52, by + 2, 140, 30, 0x00)
    canvas.text("> OLD MENU", 58, by + 13, 0xff)
    # Right: clean white box (just thin border)
    canvas.rect(196, by + 2, 94, 30, 0x00)

sync_rect(0, 0, LANDSCAPE_W, LANDSCAPE_H)
t0 = utime.ticks_ms()
epd.display()
print("Full baseline: {} ms".format(utime.ticks_diff(utime.ticks_ms(), t0)))
utime.sleep_ms(500)

# 2. Partial refresh each band with its LUT config
for i, cfg in enumerate(BANDS):
    label, sf, sp, rf, wf, bf, kb, kw = cfg
    by = 4 + i * 37
    epd.set_partial_waveform(
        profile="clean",
        shake_frames=sf,
        shake_pairs=sp,
        reset_frames=rf,
        white_frames=wf,
        black_frames=bf,
        keep_black=kb,
        keep_white=kw,
    )
    # Left (was solid black bar -> now white bg + 1px black text)
    canvas.fill_rect(52, by + 2, 140, 30, 0xff)
    canvas.text("Auto sleep", 58, by + 6, 0x00)
    canvas.text("Poll <30s>", 58, by + 19, 0x00)

    # Right (was white -> now new black text + solid black bar)
    canvas.fill_rect(197, by + 3, 92, 28, 0xff)
    canvas.text("NEW TEXT", 202, by + 6, 0x00)
    canvas.fill_rect(202, by + 17, 82, 11, 0x00)
    canvas.text("SELECT", 218, by + 19, 0xff)

    ms = partial_rect(52, by, 240, 34)
    print("Band {} ({} sf={}x{} r={} w={} b={} kb={} kw={}): {} ms".format(
        i + 1, label, sf, sp, rf, wf, bf, kb, kw, ms
    ))
    utime.sleep_ms(300)

print("Calibration v2 ready. Entering sleep.")
epd.sleep()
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
    with tempfile.TemporaryDirectory(prefix="pico-cal2-") as directory:
        path = Path(directory) / "calibrate2.py"
        path.write_text(PICO_CAL_TEMPLATE, encoding="utf-8")
        return subprocess.run(mpremote_cmd + ["connect", "auto", "run", str(path)], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
