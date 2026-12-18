#!/usr/bin/env python3
"""Copy the updated e-Paper driver to a connected Pico and run a partial-refresh bench test."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER_FILE = ROOT / "pico" / "lib" / "epaper_2in66_b.py"

PICO_TEST_TEMPLATE = """
import utime
from epaper_2in66_b import EPD_2in66_B

SWAP_POLARITY = {swap_polarity!r}
FRAMES = {frames!r}
REPEATS = {repeats!r}
VCOM = {vcom!r}

epd = EPD_2in66_B(
    partial_swap_polarity=SWAP_POLARITY,
    partial_frames=FRAMES,
    partial_repeats=REPEATS,
)
if VCOM is not None:
    epd.set_partial_waveform(
        swap_polarity=SWAP_POLARITY,
        frames=FRAMES,
        repeats=REPEATS,
        vcom=VCOM,
    )

print("Test config: swap_polarity={{}}, frames={{}}, repeats={{}}, vcom={{}}".format(
    SWAP_POLARITY, FRAMES, REPEATS, hex(VCOM) if VCOM is not None else "default"
))

# 1. Full refresh baseline (black/white only so partial updates can run immediately)
epd.imageblack.fill(0xff)
epd.imagered.fill(0xff)
epd.imageblack.text("PARTIAL BENCH", 8, 12, 0x00)
epd.imageblack.hline(8, 26, 136, 0x00)
epd.imageblack.text("swap={{}}".format(int(SWAP_POLARITY)), 8, 36, 0x00)
epd.imageblack.text("F={{}} R={{}}".format(FRAMES, REPEATS), 8, 52, 0x00)
epd.imageblack.rect(8, 80, 136, 140, 0x00)

t0 = utime.ticks_ms()
epd.display()
print("Full baseline refresh: {{}} ms".format(utime.ticks_diff(utime.ticks_ms(), t0)))
utime.sleep_ms(1000)

# 2. Four partial updates moving a black highlight bar and incrementing a counter
for step in range(4):
    # Clear inside the test box and draw the updated counter + moving bar
    epd.imageblack.fill_rect(16, 88, 120, 124, 0xff)
    epd.imageblack.text("Step: {{}}".format(step + 1), 24, 96, 0x00)
    bar_y = 120 + step * 22
    epd.imageblack.fill_rect(24, bar_y, 104, 16, 0x00)
    epd.imageblack.text("ITEM {{}}".format(step + 1), 36, bar_y + 4, 0xff)

    t1 = utime.ticks_ms()
    epd.display_partial(16, 88, 120, 124)
    elapsed = utime.ticks_diff(utime.ticks_ms(), t1)
    print("Partial step {{}}: {{}} ms".format(step + 1, elapsed))
    utime.sleep_ms(800)

print("Done. Putting panel to sleep.")
epd.sleep()
"""


def find_mpremote() -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    local_bin = ROOT / ".venv" / "bin" / "mpremote"
    local_py = ROOT / ".venv" / "bin" / "python"
    if local_bin.exists() and local_py.exists():
        return [str(local_bin)], env

    # Fallback when .venv's Python symlink is stale (e.g. Homebrew upgraded Python 3.14 -> 3.15)
    for site_packages in sorted((ROOT / ".venv" / "lib").glob("python*/site-packages"), reverse=True):
        if (site_packages / "mpremote").is_dir():
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(site_packages) + (os.pathsep + existing if existing else "")
            return [sys.executable, "-m", "mpremote"], env

    installed = shutil.which("mpremote")
    if installed:
        return [installed], env
    raise RuntimeError("mpremote not found. Install it with: python3 -m pip install mpremote")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--swap-polarity",
        action="store_true",
        help="swap VSH1/VSL polarity in the partial LUT (use if black/white appear inverted)",
    )
    parser.add_argument("--frames", type=int, default=16, help="Group 0 TP0A frames (default: 16)")
    parser.add_argument("--repeats", type=int, default=2, help="Group 0 RP0 additional repeats (default: 2)")
    parser.add_argument(
        "--vcom",
        type=lambda s: int(s, 0),
        default=None,
        help="optional VCOM hex value for 0x2C (e.g. 0x36)",
    )
    parser.add_argument(
        "--no-copy",
        action="store_true",
        help="skip copying pico/lib/epaper_2in66_b.py to the Pico before running",
    )
    args = parser.parse_args()

    try:
        mpremote_cmd, env = find_mpremote()
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1

    if not args.no_copy:
        print("Copying", DRIVER_FILE.relative_to(ROOT), "to Pico...")
        cp = subprocess.run(
            mpremote_cmd + ["connect", "auto", "fs", "cp", str(DRIVER_FILE), ":epaper_2in66_b.py"],
            cwd=ROOT,
            env=env,
        )
        if cp.returncode:
            print("Failed to copy driver to Pico.", file=sys.stderr)
            return cp.returncode

    script_source = PICO_TEST_TEMPLATE.format(
        swap_polarity=args.swap_polarity,
        frames=args.frames,
        repeats=args.repeats,
        vcom=args.vcom,
    )
    with tempfile.TemporaryDirectory(prefix="pico-partial-test-") as directory:
        test_file = Path(directory) / "bench_partial.py"
        test_file.write_text(script_source, encoding="utf-8")
        print("Running partial refresh bench test on Pico...")
        result = subprocess.run(mpremote_cmd + ["connect", "auto", "run", str(test_file)], cwd=ROOT, env=env)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
