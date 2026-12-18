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
    "、。！？「」（）：・＋−×÷％℃度秒分時間回階室前中後上下左右決定戻済未済▲▼◀▶"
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

let size12 = 12
let font12 = NSFont(name: "HiraginoSans-W3", size: 11.5)
    ?? NSFont(name: "HiraginoSans-W4", size: 11.0)
    ?? NSFont.systemFont(ofSize: 11.0, weight: .regular)

let size24 = 24
let font24 = NSFont(name: "HiraginoSans-W4", size: 22.0)
    ?? NSFont(name: "HiraginoSans-W3", size: 22.0)
    ?? NSFont.systemFont(ofSize: 22.0, weight: .medium)

let asciiBoxW = 24
let asciiFont24 = NSFont(name: "HiraginoSans-W4", size: 20.0)
    ?? NSFont.systemFont(ofSize: 20.0, weight: .medium)

let colorSpace = CGColorSpaceCreateDeviceGray()

func renderPixels(ch: String, font: NSFont, width: Int, height: Int, dyAdjust: CGFloat) -> [UInt8] {
    var pixels = [UInt8](repeating: 255, count: width * height)
    guard let ctx = CGContext(
        data: &pixels,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: width,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.none.rawValue
    ) else { return pixels }

    ctx.setFillColor(gray: 1.0, alpha: 1.0)
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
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
    let dx = floor((CGFloat(width) - textSize.width) / 2.0)
    let dy = floor((CGFloat(height) - textSize.height) / 2.0) + dyAdjust
    attrStr.draw(at: NSPoint(x: dx, y: dy))

    NSGraphicsContext.restoreGraphicsState()
    return pixels
}

func packPixels(pixels: [UInt8], width: Int, height: Int, threshold: UInt8) -> [Int] {
    let rowBytes = (width + 7) / 8
    var packed: [Int] = []
    packed.reserveCapacity(height * rowBytes)
    for y in 0..<height {
        for b in 0..<rowBytes {
            var byteVal: UInt8 = 0
            for bit in 0..<8 {
                let x = b * 8 + bit
                if x < width && pixels[y * width + x] < threshold {
                    byteVal |= (1 << (7 - bit))
                }
            }
            packed.append(Int(byteVal))
        }
    }
    return packed
}

func renderBitmap(ch: String, font: NSFont, width: Int, height: Int, dyAdjust: CGFloat, threshold: UInt8) -> [Int] {
    let px = renderPixels(ch: ch, font: font, width: width, height: height, dyAdjust: dyAdjust)
    return packPixels(pixels: px, width: width, height: height, threshold: threshold)
}

func renderProportionalAscii(ch: String, font: NSFont, boxW: Int, height: Int, dyAdjust: CGFloat, threshold: UInt8) -> ([Int], Int) {
    if ch == " " {
        return ([Int](repeating: 0, count: height * ((boxW + 7) / 8)), 7)
    }
    let px = renderPixels(ch: ch, font: font, width: boxW, height: height, dyAdjust: dyAdjust)
    var minX = boxW
    var maxX = -1
    for y in 0..<height {
        for x in 0..<boxW {
            if px[y * boxW + x] < threshold {
                if x < minX { minX = x }
                if x > maxX { maxX = x }
            }
        }
    }
    if maxX < minX {
        return ([Int](repeating: 0, count: height * ((boxW + 7) / 8)), 7)
    }
    // Left-align ink cleanly to x=0 so every glyph (even wide 'W'/'M') has zero clipping
    let inkW = maxX - minX + 1
    var aligned = [UInt8](repeating: 255, count: boxW * height)
    for y in 0..<height {
        for x in minX...maxX {
            aligned[y * boxW + (x - minX)] = px[y * boxW + x]
        }
    }
    let packed = packPixels(pixels: aligned, width: boxW, height: height, threshold: threshold)
    let advance = min(boxW, inkW + 2)
    return (packed, advance)
}

var glyphs12: [String: [Int]] = [:]
var glyphs24: [String: [Int]] = [:]
for ch in chars {
    glyphs12[ch] = renderBitmap(ch: ch, font: font12, width: size12, height: size12, dyAdjust: 1.0, threshold: 150)
    glyphs24[ch] = renderBitmap(ch: ch, font: font24, width: size24, height: size24, dyAdjust: 1.5, threshold: 145)
}

var ascii24: [[Int]] = []
var ascii24Adv: [Int] = []
for code in 0x20...0x7E {
    let ch = String(UnicodeScalar(code)!)
    let (packed, adv) = renderProportionalAscii(ch: ch, font: asciiFont24, boxW: asciiBoxW, height: size24, dyAdjust: 1.0, threshold: 145)
    ascii24.append(packed)
    ascii24Adv.append(adv)
}

let payload: [String: Any] = [
    "g12": glyphs12,
    "g24": glyphs24,
    "a24": ascii24,
    "a24_adv": ascii24Adv,
]
let outData = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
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


def write_font_module(payload: dict) -> None:
    g12: dict[str, list[int]] = payload["g12"]
    g24: dict[str, list[int]] = payload["g24"]
    a24: list[list[int]] = payload["a24"]
    a24_adv: list[int] = payload["a24_adv"]
    chars = sorted(g12.keys(), key=ord)
    blob12 = bytearray()
    blob24 = bytearray()
    blob_a24 = bytearray()
    for ch in chars:
        blob12.extend(g12[ch])
        blob24.extend(g24[ch])
    for entry in a24:
        blob_a24.extend(entry)

    lines = [
        '"""Auto-generated 12x12 + native 24x24 Japanese & proportional 24px ASCII bitmap font.',
        "",
        "Generated by scripts/build_jp_font.py using macOS Hiragino Sans.",
        f"Glyph count: {len(chars)} (12x12: {len(blob12)}B, 24x24: {len(blob24)}B, ASCII24: {len(blob_a24)}B).",
        '"""',
        "",
        "FONT_W = 12",
        "FONT_H = 12",
        "GLYPH_BYTES = 24",
        "",
        "FONT24_W = 24",
        "FONT24_H = 24",
        "GLYPH24_BYTES = 72",
        "ASCII24_W = 24",
        "ASCII24_BYTES = 72",
        f"ASCII24_ADV = {bytes(a24_adv)!r}",
        "",
        f"CHARS = {''.join(chars)!r}",
        "",
        "DATA = (",
    ]
    for i in range(0, len(blob12), 24):
        lines.append("    " + repr(bytes(blob12[i : i + 24])))
    lines.extend([")", "", "DATA24 = ("])
    for i in range(0, len(blob24), 72):
        lines.append("    " + repr(bytes(blob24[i : i + 72])))
    lines.extend([")", "", "ASCII24 = ("])
    for i in range(0, len(blob_a24), 72):
        lines.append("    " + repr(bytes(blob_a24[i : i + 72])))
    lines.extend(
        [
            ")",
            "",
            "",
            "def _char_index(ch):",
            "    lo = 0",
            "    hi = len(CHARS) - 1",
            "    while lo <= hi:",
            "        mid = (lo + hi) >> 1",
            "        c = CHARS[mid]",
            "        if c == ch:",
            "            return mid",
            "        if c < ch:",
            "            lo = mid + 1",
            "        else:",
            "            hi = mid - 1",
            "    return -1",
            "",
            "",
            "def get_glyph_offset(ch):",
            '    """Return byte offset into DATA for 12x12 glyph, or -1 if not present."""',
            "    idx = _char_index(ch)",
            "    return idx * GLYPH_BYTES if idx >= 0 else -1",
            "",
            "",
            "def get_glyph24_offset(ch):",
            '    """Return byte offset into DATA24 for native 24x24 glyph, or -1 if not present."""',
            "    idx = _char_index(ch)",
            "    return idx * GLYPH24_BYTES if idx >= 0 else -1",
            "",
        ]
    )
    OUT_FILE.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_FILE} ({len(chars)} glyphs, {OUT_FILE.stat().st_size} bytes)")


def preview_samples(payload: dict, sample: str = "Wi-Fi") -> None:
    a24 = payload["a24"]
    adv = payload["a24_adv"]
    print(f"--- Proportional 24px '{sample}' ---")
    widths = [adv[ord(c) - 0x20] for c in sample]
    print("Advances:", list(zip(sample, widths)))
    for y in range(24):
        parts = []
        for ch in sample:
            idx = ord(ch) - 0x20
            data = a24[idx]
            w = adv[idx]
            row = (data[y * 3] << 16) | (data[y * 3 + 1] << 8) | data[y * 3 + 2]
            parts.append("".join("#" if (row & (1 << (23 - x))) else "." for x in range(w)))
        print("".join(parts))


def main() -> int:
    chars = collect_chars()
    print(f"Rendering {len(chars)} Japanese glyphs (12x12 + native 24x24 + proportional 24px ASCII)...")
    payload = render_glyphs(chars)
    write_font_module(payload)
    preview_samples(payload, "Wi-Fi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
