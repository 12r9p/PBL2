#!/usr/bin/env python3
"""Generate pico/lib/jp_font.py (12x12 1-bit Japanese bitmap font) from macOS Hiragino Sans.

Scans pico/main.py, pico/lib/epaper_ui.py, and pico/lib/epaper_lab.py for all
non-ASCII characters, renders each character at 12x12 px via macOS CoreGraphics
(Swift), and emits a compact, zero-dependency MicroPython module (~6-10 KB).

Usage:
    python3 scripts/build_jp_font.py
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_FILES = (
    ROOT / "pico" / "main.py",
    ROOT / "pico" / "lib" / "epaper_ui.py",
    ROOT / "pico" / "lib" / "epaper_lab.py",
)
OUT_FILE = ROOT / "pico" / "lib" / "jp_font.py"

# Extra common Japanese characters useful for status/dates/messages even if not in static UI strings
EXTRA_CHARS = (
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
    "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽぁぃぅぇぉゃゅょっー"
    "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン"
    "ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポァィゥェォャュョッ・"
    "、。！？「」（）：・＋−×÷％℃度秒分時間回階室前中後上下左右決定戻済未済"
)

SWIFT_RENDERER = r'''
import AppKit
import CoreGraphics
import Foundation

let args = CommandLine.arguments
guard args.count >= 3 else {
    fputs("Usage: render <chars_json_path> <out_json_path>\n", stderr)
    exit(1)
}
let charsData = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let chars = try JSONDecoder().decode([String].self, from: charsData)

let size = 12
let font = NSFont(name: "HiraginoSans-W3", size: 11.5)
    ?? NSFont(name: "HiraginoSans-W4", size: 11.0)
    ?? NSFont.systemFont(ofSize: 11.0, weight: .regular)

var result: [String: [Int]] = [:]

let colorSpace = CGColorSpaceCreateDeviceGray()

for ch in chars {
    var pixels = [UInt8](repeating: 255, count: size * size)
    guard let ctx = CGContext(
        data: &pixels,
        width: size,
        height: size,
        bitsPerComponent: 8,
        bytesPerRow: size,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.none.rawValue
    ) else { continue }

    ctx.setFillColor(gray: 1.0, alpha: 1.0)
    ctx.fill(CGRect(x: 0, y: 0, width: size, height: size))
    ctx.setAllowsAntialiasing(true)
    ctx.setShouldAntialias(true)

    let nsCtx = NSGraphicsContext(cgContext: ctx, flipped: false)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = nsCtx

    let attrs: [NSAttributedString.Key: Any] = [
        .font: font,
        .foregroundColor: NSColor.black,
    ]
    let attrStr = NSAttributedString(string: ch, attributes: attrs)
    let textSize = attrStr.size()
    let dx = floor((CGFloat(size) - textSize.width) / 2.0)
    let dy = floor((CGFloat(size) - textSize.height) / 2.0) + 1.0
    attrStr.draw(at: NSPoint(x: dx, y: dy))

    NSGraphicsContext.restoreGraphicsState()

    // Pack 12x12 grayscale pixels into 24 bytes (2 bytes/row, MSB = left pixel, 1 = ink)
    var packed: [Int] = []
    packed.reserveCapacity(size * 2)
    for y in 0..<size {
        var rowBits: UInt16 = 0
        for x in 0..<size {
            // Threshold 150 preserves crisp 1px gaps between kanji strokes on 2.66" e-Paper
            if pixels[y * size + x] < 150 {
                rowBits |= (1 << (15 - x))
            }
        }
        packed.append(Int((rowBits >> 8) & 0xFF))
        packed.append(Int(rowBits & 0xFF))
    }
    result[ch] = packed
}

let outData = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
try outData.write(to: URL(fileURLWithPath: args[2]))
'''


def collect_chars() -> list[str]:
    found: set[str] = set()
    for ch in EXTRA_CHARS:
        if ord(ch) > 0x7F:
            found.add(ch)
    for path in SCAN_FILES:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for ch in text:
            if ord(ch) > 0x7F and not ch.isspace():
                found.add(ch)
    return sorted(found, key=ord)


def render_glyphs(chars: list[str]) -> dict[str, list[int]]:
    with tempfile.TemporaryDirectory(prefix="jp-font-") as td:
        tmp = Path(td)
        swift_path = tmp / "render.swift"
        chars_path = tmp / "chars.json"
        out_path = tmp / "glyphs.json"
        swift_path.write_text(SWIFT_RENDERER, encoding="utf-8")
        chars_path.write_text(json.dumps(chars, ensure_ascii=False), encoding="utf-8")
        res = subprocess.run(
            ["swift", str(swift_path), str(chars_path), str(out_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Swift font renderer failed:\n{res.stderr}")
        return json.loads(out_path.read_text(encoding="utf-8"))


def write_font_module(glyphs: dict[str, list[int]]) -> None:
    chars = sorted(glyphs.keys(), key=ord)
    blob = bytearray()
    for ch in chars:
        blob.extend(glyphs[ch])

    # Format as compact MicroPython module: CHARS string + raw bytes table (24 bytes per glyph)
    # Using sorted CHARS allows O(log N) binary search with zero dict RAM overhead!
    lines = [
        '"""Auto-generated 12x12 1-bit Japanese bitmap font for Pico e-Paper UI.',
        "",
        "Generated by scripts/build_jp_font.py using macOS Hiragino Sans.",
        f"Glyph count: {len(chars)} ({len(blob)} bytes bitmap data, 24 bytes/glyph).",
        '"""',
        "",
        "FONT_W = 12",
        "FONT_H = 12",
        "GLYPH_BYTES = 24",
        "",
        f"CHARS = {''.join(chars)!r}",
        "",
        "DATA = (",
    ]
    # Emit DATA in 24-byte (1 glyph) chunks as escaped bytes literals
    chunk = 24
    for i in range(0, len(blob), chunk):
        part = bytes(blob[i : i + chunk])
        lines.append("    " + repr(part))
    lines.extend(
        [
            ")",
            "",
            "",
            "def get_glyph_offset(ch):",
            '    """Return byte offset into DATA for 12x12 glyph, or -1 if not present."""',
            "    lo = 0",
            "    hi = len(CHARS) - 1",
            "    while lo <= hi:",
            "        mid = (lo + hi) >> 1",
            "        c = CHARS[mid]",
            "        if c == ch:",
            "            return mid * GLYPH_BYTES",
            "        if c < ch:",
            "            lo = mid + 1",
            "        else:",
            "            hi = mid - 1",
            "    return -1",
            "",
        ]
    )
    OUT_FILE.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_FILE} ({len(chars)} glyphs, {OUT_FILE.stat().st_size} bytes)")


def preview_samples(glyphs: dict[str, list[int]], sample: str = "設定画面黒白教員") -> None:
    for ch in sample:
        data = glyphs.get(ch)
        if not data:
            continue
        print(f"--- {ch} ---")
        for y in range(12):
            row = (data[y * 2] << 8) | data[y * 2 + 1]
            line = "".join("#" if (row & (1 << (15 - x))) else "." for x in range(12))
            print(line)


def main() -> int:
    chars = collect_chars()
    print(f"Rendering {len(chars)} Japanese glyphs at 12x12 px...")
    glyphs = render_glyphs(chars)
    write_font_module(glyphs)
    preview_samples(glyphs, "設定黒白")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
