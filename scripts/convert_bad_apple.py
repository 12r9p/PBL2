#!/usr/bin/env python3
"""Convert a Bad Apple!! (or any) video into compact EPV1 RLE format for Pico e-Paper 2.66".

Format (EPV1):
  Header (11 bytes, little-endian):
    - 4B magic: b"EPV1"
    - 2B width  (296)
    - 2B height (152)
    - 1B fps    (default 5)
    - 2B frame_count
  Followed by `frame_count` frames, each:
    - 2B payload_len (u16LE)
    - `payload_len` bytes of PackBits RLE encoding of the 5,624-byte MONO_HLSB frame
      (0xFF = white, 0x00 = black):
        * control byte b < 128 : literal run of (b + 1) following bytes
        * control byte b >= 128: repeat next single byte (257 - b) times

Usage:
  # Convert a local mp4/webm/mkv and copy straight to Pico:
  python3 scripts/convert_bad_apple.py path/to/bad_apple.mp4 --copy

  # Generate a synthetic silhouette test clip (no ffmpeg needed) and copy to Pico:
  python3 scripts/convert_bad_apple.py --sample --copy
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 296
HEIGHT = 152
FRAME_BYTES = WIDTH * HEIGHT // 8  # 5624 bytes


def packbits_encode(data: bytes) -> bytes:
    """Compact PackBits RLE encoder (optimal for 1-bit silhouette frames like Bad Apple!!)."""
    out = bytearray()
    n = len(data)
    i = 0
    while i < n:
        # Check for run of identical bytes (length >= 3 is worth encoding as RLE)
        run = 1
        while i + run < n and run < 128 and data[i + run] == data[i]:
            run += 1
        if run >= 3:
            out.append(257 - run)
            out.append(data[i])
            i += run
            continue

        # Otherwise gather literal bytes until a run of >= 3 starts or 128 bytes reached
        lit_start = i
        i += 1
        while i < n and (i - lit_start) < 128:
            if i + 2 < n and data[i] == data[i + 1] == data[i + 2]:
                break
            i += 1
        lit_len = i - lit_start
        out.append(lit_len - 1)
        out.extend(data[lit_start:i])
    return bytes(out)


def gray_to_mono_hlsb(gray: bytes, width: int, height: int, threshold: int = 128, invert: bool = False) -> bytes:
    """Pack width x height 8-bit grayscale bytes into MicroPython MONO_HLSB (bit 7 = leftmost, 1 = white)."""
    row_bytes = (width + 7) // 8
    out = bytearray(row_bytes * height)
    for y in range(height):
        src_row = y * width
        dst_row = y * row_bytes
        for bx in range(row_bytes):
            val = 0
            x0 = bx * 8
            for bit in range(8):
                x = x0 + bit
                if x < width:
                    is_white = gray[src_row + x] >= threshold
                    if invert:
                        is_white = not is_white
                    if is_white:
                        val |= (0x80 >> bit)
                else:
                    val |= (0x80 >> bit)
            out[dst_row + bx] = val
    return bytes(out)


def xor_bytes(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def deflate_raw10(data: bytes) -> bytes:
    """Raw DEFLATE with 10-bit (1KB) window — decodable in ~1ms with 1KB RAM on Pico."""
    comp = zlib.compressobj(9, zlib.DEFLATED, -10)
    return comp.compress(data) + comp.flush()


def encode_video_with_ffmpeg(
    input_path: Path,
    width: int,
    height: int,
    fps: int,
    max_seconds: float | None,
    threshold: int,
    invert: bool,
    mode: str = "epv3",
) -> list[bytes]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg not found. Install it with: brew install ffmpeg"
        )
    vf = (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,"
        "format=gray"
    )
    cmd = [ffmpeg, "-v", "error", "-i", str(input_path)]
    if max_seconds is not None and max_seconds > 0:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-vf", vf, "-f", "rawvideo", "-pix_fmt", "gray", "-"]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    raw_size = width * height
    frames: list[bytes] = []
    prev_mono: bytes | None = None
    while True:
        buf = proc.stdout.read(raw_size)
        if len(buf) < raw_size:
            break
        mono = gray_to_mono_hlsb(buf, width, height, threshold=threshold, invert=invert)
        if mode == "epv3":
            raw = xor_bytes(mono, prev_mono) if prev_mono is not None else mono
            frames.append(deflate_raw10(raw))
        elif mode == "epv2" and prev_mono is not None:
            frames.append(packbits_encode(xor_bytes(mono, prev_mono)))
        else:
            frames.append(packbits_encode(mono))
        prev_mono = mono
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed:\n{err}")
    return frames


def generate_sample_frames(width: int, height: int, count: int = 30) -> list[bytes]:
    """Generate a synthetic silhouette test clip (apple + crescent + spinning sweep)."""
    frames: list[bytes] = []
    cx, cy = width // 2, height // 2
    scale_f = width / float(WIDTH)
    for f in range(count):
        angle = (f / count) * math.tau
        inv_bg = (f // 10) % 2 == 1
        gray = bytearray(width * height)
        bg = 255 if inv_bg else 0
        fg = 0 if inv_bg else 255
        gray[:] = bytes([bg]) * (width * height)

        ax = int(cx + math.cos(angle) * 76 * scale_f)
        ay = int(cy + math.sin(angle) * 38 * scale_f)
        r_main = max(8, int((34 + 6 * math.sin(angle * 2)) * scale_f))
        r_bite = max(4, int(16 * scale_f))
        r_orb = max(4, int(14 * scale_f))
        for y in range(height):
            row_off = y * width
            dy_c = y - cy
            dy_a = y - ay
            for x in range(width):
                dx_c = x - cx
                dx_a = x - ax
                in_apple = (dx_c * dx_c + dy_c * dy_c) <= r_main * r_main
                in_bite = ((x - (cx + r_main - int(6 * scale_f))) ** 2 + (y - (cy - int(4 * scale_f))) ** 2) <= r_bite * r_bite
                in_orb = (dx_a * dx_a + dy_a * dy_a) <= r_orb * r_orb
                if (in_apple and not in_bite) or in_orb:
                    gray[row_off + x] = fg
        frames.append(packbits_encode(gray_to_mono_hlsb(bytes(gray), width, height)))
    return frames


def write_epv(out_path: Path, frames: list[bytes], width: int, height: int, fps: int, mode: str = "epv3") -> None:
    if len(frames) > 65535:
        frames = frames[:65535]
    magic = mode.upper().encode("ascii")
    with out_path.open("wb") as fh:
        fh.write(struct.pack("<4sHHBH", magic, width, height, max(1, min(30, fps)), len(frames)))
        for payload in frames:
            fh.write(struct.pack("<H", len(payload)))
            fh.write(payload)
    total_kb = out_path.stat().st_size / 1024.0
    avg_b = (sum(len(f) for f in frames) / max(1, len(frames)))
    print(f"Wrote {out_path} ({magic.decode()} {width}x{height}, {len(frames)} frames @ {fps}fps, {total_kb:.1f} KB, avg {avg_b:.0f} B/frame)")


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


def copy_to_pico(bin_path: Path) -> None:
    import time

    cmd, env = find_mpremote()
    # Wait briefly if Pico is still re-enumerating USB right after a reset
    for attempt in range(5):
        rm = subprocess.run(
            cmd + ["connect", "auto", "exec", "import os\ntry:\n os.remove('bad_apple.bin')\nexcept OSError:\n pass"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if rm.returncode == 0:
            break
        if attempt < 4:
            time.sleep(1.0)
    print(f"Copying {bin_path.name} ({bin_path.stat().st_size / 1024.0:.1f} KB) to Pico (:bad_apple.bin)...", flush=True)
    res = subprocess.run(
        cmd + ["connect", "auto", "fs", "cp", str(bin_path), ":bad_apple.bin"],
        cwd=ROOT,
        env=env,
    )
    if res.returncode != 0:
        raise RuntimeError("Failed to copy bad_apple.bin to Pico")
    print("Copied :bad_apple.bin to Pico!")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path, help="Input video file (e.g. bad_apple.mp4)")
    parser.add_argument("-o", "--output", type=Path, default=ROOT / "pico" / "bad_apple.bin", help="Output EPV1 file")
    parser.add_argument("--fps", type=int, default=8, help="Target FPS (default: 8, matches 112ms crisp video LUT)")
    parser.add_argument("--scale", type=int, choices=(1, 2), default=1, help="1 = full 296x152 (default), 2 = 148x76")
    parser.add_argument("--codec", choices=("epv3", "epv2", "epv1"), default="epv3", help="epv3=DEFLATE+XOR (~960KB full-res, default)")
    parser.add_argument("--max-seconds", type=float, default=None, help="Optional clip length limit in seconds")
    parser.add_argument("--threshold", type=int, default=128, help="Grayscale B/W threshold 0..255 (default: 128)")
    parser.add_argument("--invert", action="store_true", help="Invert black and white")
    parser.add_argument("--sample", action="store_true", help="Generate synthetic silhouette demo instead of ffmpeg")
    parser.add_argument("--copy", action="store_true", help="Copy generated bad_apple.bin to connected Pico")
    args = parser.parse_args()

    enc_w = WIDTH // args.scale
    enc_h = HEIGHT // args.scale
    mode = "epv1" if args.sample else args.codec

    if args.sample:
        frames = generate_sample_frames(enc_w, enc_h, count=30)
    elif args.input is not None:
        if not args.input.is_file():
            print(f"Input file not found: {args.input}", file=sys.stderr)
            return 1
        frames = encode_video_with_ffmpeg(
            args.input, enc_w, enc_h, args.fps, args.max_seconds, args.threshold, args.invert, mode=mode
        )
    else:
        parser.error("Specify an input video path or --sample")

    if not frames:
        print("No frames encoded!", file=sys.stderr)
        return 1

    write_epv(args.output, frames, enc_w, enc_h, args.fps, mode=mode)
    if args.copy:
        copy_to_pico(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
