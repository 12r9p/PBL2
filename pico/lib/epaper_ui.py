"""High-level landscape UI & display library for Waveshare Pico-ePaper-2.66-B.

Hides SSD1680 partial waveforms, baked-vs-fresh adaptive LUT switching,
keep-analog rail management, white-start ghosting prevention, 90-degree Viper
framebuffer rotation, async non-blocking partial refreshes, hardware IRQ input
queuing, and low-ghosting light-mode UI widgets (paged menus, right-side radio
popups, toggle switches, text/QR/bitmap screens).

Example::

    from epaper_ui import Display, ButtonInput, Menu, ActionItem, ChoiceItem, ToggleItem

    display = Display()  # light mode, fast adaptive partial, white-start enabled
    inputs = ButtonInput()

    menu = Menu(
        display,
        title="MENU",
        items=[
            ActionItem("Get message", tag="[Get]", on_select=fetch_msg),
            ChoiceItem("Refresh mode", ["FAST", "Quality"], value="FAST", on_change=set_mode),
            ToggleItem("Status LED", value=True, on_change=set_led),
        ],
    )
    menu.show()

    while True:
        keys = inputs.poll()
        if keys:
            menu.handle_keys(keys)
        display.tick()
"""

import framebuf
import machine
try:
    import utime as time
except ImportError:
    import time
try:
    import micropython
except ImportError:
    micropython = None
try:
    import rp2
except ImportError:
    rp2 = None
try:
    import sys
    import uselect
except ImportError:
    sys = None
    uselect = None
try:
    import ubinascii as binascii
except ImportError:
    import binascii
try:
    import ujson as json
except ImportError:
    try:
        import json
    except ImportError:
        json = None
try:
    import jp_font
except ImportError:
    jp_font = None

from epaper_2in66_b import EPD_2in66_B

LANDSCAPE_WIDTH = 296
LANDSCAPE_HEIGHT = 152

COLOR_BLACK = 0x00
COLOR_WHITE = 0xFF

MODE_FAST = "fast"
MODE_QUALITY = "quality"

THEME_LIGHT = "light"
THEME_DARK = "dark"

DEFAULT_BUTTON_PINS = {
    "UP": 14,
    "DOWN": 15,
    "LEFT": 16,
    "RIGHT": 17,
    "CENTER": 18,
}


# ---------------------------------------------------------------------------
# Fast 90-degree landscape (296x152) -> physical portrait (152x296) rotation
# ---------------------------------------------------------------------------

def _detect_bit_order():
    probe = bytearray([0xFF])
    fb = framebuf.FrameBuffer(probe, 8, 1, framebuf.MONO_HLSB)
    fb.pixel(0, 0, 0)
    if probe[0] == 0x7F:
        return "msb"
    if probe[0] == 0xFE:
        return "lsb"
    return "py"


_BIT_ORDER = _detect_bit_order()
_rotate_rect_viper = None
_rotate_rect_viper_180 = None

if micropython is not None and _BIT_ORDER == "lsb":
    @micropython.viper
    def _rotate_rect_viper(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
        # src: 296x152 (37 bytes/row), dst: 152x296 (19 bytes/row), bit 0 = leftmost
        for y in range(y0, y1):
            src_row = y * 37
            tx = 151 - y
            dst_col = tx >> 3
            dst_mask = 1 << (tx & 7)
            dst_inv = 0xFF ^ dst_mask
            for x in range(x0, x1):
                src_bit = 1 if (src[src_row + (x >> 3)] & (1 << (x & 7))) else 0
                dst_idx = x * 19 + dst_col
                if src_bit ^ invert_out:
                    dst[dst_idx] = dst[dst_idx] | dst_mask
                else:
                    dst[dst_idx] = dst[dst_idx] & dst_inv

    @micropython.viper
    def _rotate_rect_viper_180(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
        # 180-deg rotated landscape: (x, y) -> physical (y, 295 - x)
        for y in range(y0, y1):
            src_row = y * 37
            dst_col = y >> 3
            dst_mask = 1 << (y & 7)
            dst_inv = 0xFF ^ dst_mask
            for x in range(x0, x1):
                src_bit = 1 if (src[src_row + (x >> 3)] & (1 << (x & 7))) else 0
                dst_idx = (295 - x) * 19 + dst_col
                if src_bit ^ invert_out:
                    dst[dst_idx] = dst[dst_idx] | dst_mask
                else:
                    dst[dst_idx] = dst[dst_idx] & dst_inv
elif micropython is not None and _BIT_ORDER == "msb":
    @micropython.viper
    def _rotate_rect_viper(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
        # src: 296x152 (37 bytes/row), dst: 152x296 (19 bytes/row), bit 7 = leftmost
        for y in range(y0, y1):
            src_row = y * 37
            tx = 151 - y
            dst_col = tx >> 3
            dst_mask = 0x80 >> (tx & 7)
            dst_inv = 0xFF ^ dst_mask
            for x in range(x0, x1):
                src_bit = 1 if (src[src_row + (x >> 3)] & (0x80 >> (x & 7))) else 0
                dst_idx = x * 19 + dst_col
                if src_bit ^ invert_out:
                    dst[dst_idx] = dst[dst_idx] | dst_mask
                else:
                    dst[dst_idx] = dst[dst_idx] & dst_inv

    @micropython.viper
    def _rotate_rect_viper_180(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
        # 180-deg rotated landscape: (x, y) -> physical (y, 295 - x)
        for y in range(y0, y1):
            src_row = y * 37
            dst_col = y >> 3
            dst_mask = 0x80 >> (y & 7)
            dst_inv = 0xFF ^ dst_mask
            for x in range(x0, x1):
                src_bit = 1 if (src[src_row + (x >> 3)] & (0x80 >> (x & 7))) else 0
                dst_idx = (295 - x) * 19 + dst_col
                if src_bit ^ invert_out:
                    dst[dst_idx] = dst[dst_idx] | dst_mask
                else:
                    dst[dst_idx] = dst[dst_idx] & dst_inv


def _union_rect(a, b):
    if a is None:
        return b
    if b is None:
        return a
    x0 = min(a[0], b[0])
    y0 = min(a[1], b[1])
    x1 = max(a[0] + a[2], b[0] + b[2])
    y1 = max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def _clamp_rect(rect):
    if rect is None:
        return (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT)
    x0 = max(0, int(rect[0]))
    y0 = max(0, int(rect[1]))
    x1 = min(LANDSCAPE_WIDTH, int(rect[0] + rect[2]))
    y1 = min(LANDSCAPE_HEIGHT, int(rect[1] + rect[3]))
    if x0 >= x1 or y0 >= y1:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


_viper_has_ink = None
if micropython is not None:
    @micropython.viper
    def _viper_has_ink(buf: ptr8, length: int) -> int:
        i = 0
        while i < length:
            if buf[i] != 0xFF:
                return 1
            i += 1
        return 0


def _buffer_has_ink(buf):
    if _viper_has_ink is not None:
        return bool(_viper_has_ink(buf, len(buf)))
    for value in buf:
        if value != 0xFF:
            return True
    return False


def load_settings(path="settings.json"):
    """Load persisted JSON settings dict from flash (returns {} if absent/corrupt)."""
    if json is None:
        return {}
    try:
        with open(path, "r") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data, path="settings.json"):
    """Persist settings dict as JSON to flash (returns True on success)."""
    if json is None or not isinstance(data, dict):
        return False
    try:
        with open(path, "w") as fh:
            json.dump(data, fh)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Mixed Japanese (12x12 bitmap) + ASCII (8x8 framebuf) text rendering
# ---------------------------------------------------------------------------

def _has_native_24():
    return (
        jp_font is not None
        and hasattr(jp_font, "DATA24")
        and hasattr(jp_font, "ASCII24")
        and hasattr(jp_font, "ASCII24_ADV")
    )


def _ascii24_advance(code):
    if 0x20 <= code <= 0x7E:
        return jp_font.ASCII24_ADV[code - 0x20]
    return 8


def text_width(text, scale=1):
    """Return pixel width of a mixed ASCII / Japanese string (proportional 24px for scale=2)."""
    s = max(1, int(scale))
    native24 = (s == 2) and _has_native_24()
    w = 0
    for ch in str(text):
        code = ord(ch)
        if code < 0x80:
            w += _ascii24_advance(code) if native24 else (8 * s)
        elif jp_font is not None:
            w += jp_font.FONT24_W if native24 else (jp_font.FONT_W * s)
        else:
            w += 8 * s
    return w


def clip_text(text, max_px, scale=1):
    """Clip a mixed ASCII/Japanese string so its pixel width fits within max_px."""
    sc = max(1, int(scale))
    native24 = (sc == 2) and _has_native_24()
    s = str(text)
    w = 0
    out = []
    for ch in s:
        code = ord(ch)
        if code < 0x80:
            cw = _ascii24_advance(code) if native24 else (8 * sc)
        elif jp_font is not None:
            cw = jp_font.FONT24_W if native24 else (jp_font.FONT_W * sc)
        else:
            cw = 8 * sc
        if w + cw > max_px:
            break
        out.append(ch)
        w += cw
    return "".join(out)


def wrap_text(text, max_px, max_lines=3, scale=1):
    """Wrap mixed ASCII/Japanese text into lines fitting within max_px."""
    sc = max(1, int(scale))
    native24 = (sc == 2) and _has_native_24()
    lines = []
    for para in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not para:
            if len(lines) < max_lines:
                lines.append("")
            continue
        cur = []
        w = 0
        for ch in para:
            code = ord(ch)
            if code < 0x80:
                cw = _ascii24_advance(code) if native24 else (8 * sc)
            elif jp_font is not None:
                cw = jp_font.FONT24_W if native24 else (jp_font.FONT_W * sc)
            else:
                cw = 8 * sc
            if cur and w + cw > max_px:
                lines.append("".join(cur))
                if len(lines) >= max_lines:
                    return lines
                cur = [ch]
                w = cw
            else:
                cur.append(ch)
                w += cw
        if cur and len(lines) < max_lines:
            lines.append("".join(cur))
        if len(lines) >= max_lines:
            return lines
    return lines or [""]


def _draw_ascii_scaled(fb, text, x, y, color, scale):
    """Draw 8x8 framebuf ASCII string scaled by integer factor (fallback if ASCII24 absent)."""
    if not text:
        return
    w = len(text) * 8
    tmp_buf = bytearray(((w + 7) // 8) * 8)
    tmp_fb = framebuf.FrameBuffer(tmp_buf, w, 8, framebuf.MONO_HLSB)
    tmp_fb.fill(0)
    tmp_fb.text(text, 0, 0, 1)
    for ry in range(8):
        for rx in range(w):
            if tmp_fb.pixel(rx, ry):
                fb.fill_rect(x + rx * scale, y + ry * scale, scale, scale, color)


def _draw_native_24(fb, s, x, y, color):
    """Draw high-resolution native 24x24 Japanese + proportional 24px ASCII glyphs."""
    cx = x
    data24 = jp_font.DATA24
    ascii24 = jp_font.ASCII24
    adv_tbl = jp_font.ASCII24_ADV
    get_off24 = jp_font.get_glyph24_offset
    ab = jp_font.ASCII24_BYTES
    fw = jp_font.FONT24_W
    fh = jp_font.FONT24_H

    for ch in s:
        code = ord(ch)
        if 0x20 <= code <= 0x7E:
            idx = code - 0x20
            off = idx * ab
            adv = adv_tbl[idx]
            for row in range(fh):
                bits = (ascii24[off] << 16) | (ascii24[off + 1] << 8) | ascii24[off + 2]
                off += 3
                if bits:
                    ry = y + row
                    for col in range(adv):
                        if bits & (0x800000 >> col):
                            fb.pixel(cx + col, ry, color)
            cx += adv
        elif code < 0x80:
            cx += 8
        else:
            off = get_off24(ch)
            if off >= 0:
                for row in range(fh):
                    bits = (data24[off] << 16) | (data24[off + 1] << 8) | data24[off + 2]
                    off += 3
                    if bits:
                        ry = y + row
                        for col in range(fw):
                            if bits & (0x800000 >> col):
                                fb.pixel(cx + col, ry, color)
                cx += fw
            else:
                idx = ord("?") - 0x20
                off = idx * ab
                adv = adv_tbl[idx]
                for row in range(fh):
                    bits = (ascii24[off] << 16) | (ascii24[off + 1] << 8) | ascii24[off + 2]
                    off += 3
                    if bits:
                        ry = y + row
                        for col in range(adv):
                            if bits & (0x800000 >> col):
                                fb.pixel(cx + col, ry, color)
                cx += adv


def draw_text(fb, text, x, y, color=COLOR_BLACK, scale=1):
    """Draw mixed Japanese and ASCII text (native 12px for scale=1, native 24px for scale=2)."""
    s = str(text)
    if not s:
        return
    sc = max(1, int(scale))
    if sc == 2 and _has_native_24():
        _draw_native_24(fb, s, x, y, color)
        return
    has_non_ascii = False
    for ch in s:
        if ord(ch) >= 0x80:
            has_non_ascii = True
            break
    if not has_non_ascii or jp_font is None:
        if sc == 1:
            fb.text(s, x, y + 2, color)
        else:
            _draw_ascii_scaled(fb, s, x, y + 2 * sc, color, sc)
        return

    cx = x
    data = jp_font.DATA
    get_off = jp_font.get_glyph_offset
    fw = jp_font.FONT_W
    fh = jp_font.FONT_H
    ascii_run = []
    ascii_x = cx

    def flush_ascii():
        if ascii_run:
            run_s = "".join(ascii_run)
            if sc == 1:
                fb.text(run_s, ascii_x, y + 2, color)
            else:
                _draw_ascii_scaled(fb, run_s, ascii_x, y + 2 * sc, color, sc)
            ascii_run[:] = []

    for ch in s:
        if ord(ch) < 0x80:
            if not ascii_run:
                ascii_x = cx
            ascii_run.append(ch)
            cx += 8 * sc
        else:
            flush_ascii()
            off = get_off(ch)
            if off >= 0:
                for row in range(fh):
                    bits = (data[off] << 8) | data[off + 1]
                    off += 2
                    if bits:
                        ry = y + row * sc
                        for col in range(fw):
                            if bits & (0x8000 >> col):
                                if sc == 1:
                                    fb.pixel(cx + col, ry, color)
                                else:
                                    fb.fill_rect(cx + col * sc, ry, sc, sc, color)
                cx += fw * sc
            else:
                if sc == 1:
                    fb.text("?", cx, y + 2, color)
                else:
                    _draw_ascii_scaled(fb, "?", cx, y + 2 * sc, color, sc)
                cx += 8 * sc
    flush_ascii()


# ---------------------------------------------------------------------------
# Display: high-level landscape 296x152 display manager
# ---------------------------------------------------------------------------

class Display:
    """High-level landscape (296x152) abstraction over EPD_2in66_B.

    Callers draw in standard landscape coordinates (0..295, 0..151) or use
    built-in helpers (show_text, show_qr, show_bitmap) and Menu without ever
    managing LUTs, rotation, baked pixels, or analog rails.
    """

    def __init__(
        self,
        epd=None,
        mode=MODE_FAST,
        theme=THEME_LIGHT,
        white_start=True,
        full_refresh_every=0,
        keep_analog=True,
        idle_power_off_ms=3000,
        auto_polish=True,
        polish_passes=5,
        polish_delay_ms=40,
        polish2_delay_ms=70,
        speed_preset="turbo260",
        baked_profile="fast",
        fresh_profile=None,
        vcom=0x24,
        rotation=0,
        accent_color="red",
    ):
        self.width = LANDSCAPE_WIDTH
        self.height = LANDSCAPE_HEIGHT
        self.mode = mode if mode in (MODE_FAST, MODE_QUALITY) else MODE_FAST
        self.theme = theme if theme in (THEME_LIGHT, THEME_DARK) else THEME_LIGHT
        self.rotation = 180 if int(rotation) == 180 else 0
        self.accent_color = "red" if accent_color == "red" else "black"
        self.white_start = bool(white_start)
        self.full_refresh_every = max(0, int(full_refresh_every))
        self.keep_analog = bool(keep_analog)
        self.idle_power_off_ms = max(500, int(idle_power_off_ms))
        self.polish_passes = max(0, min(5, int(polish_passes))) if auto_polish else 0
        self.auto_polish = self.polish_passes > 0
        self.polish_delay_ms = max(0, int(polish_delay_ms))
        self.polish2_delay_ms = max(0, int(polish2_delay_ms))

        if epd is None:
            self.epd = EPD_2in66_B(
                partial_profile=baked_profile,
                keep_analog_in_partial=self.keep_analog,
                adaptive_partial=True,
                baked_erase_profile=baked_profile,
                fresh_partial_profile=fresh_profile,
                speed_preset=speed_preset,
                polish_max_passes=self.polish_passes,
                vcom=vcom,
            )
        else:
            self.epd = epd
            self.epd.keep_analog_in_partial = self.keep_analog
            self.epd.adaptive_partial = True
            self.epd.polish_max_passes = self.polish_passes

        # Display manages periodic clean refreshes (via white_start when enabled)
        # so the low-level driver does not silently bake black pixels mid-session.
        self.epd.partial_full_refresh_limit = 0

        frame_bytes = self.width * self.height // 8
        self.black_buf = bytearray(frame_bytes)
        self.red_buf = bytearray(frame_bytes)
        self.canvas = framebuf.FrameBuffer(self.black_buf, self.width, self.height, framebuf.MONO_HLSB)
        self.red = framebuf.FrameBuffer(self.red_buf, self.width, self.height, framebuf.MONO_HLSB)
        self.clear_canvas()

        self._partial_count = 0
        self._pending_dirty = None
        self._pending_render_fn = None
        self._render_dirty = False
        self._last_activity_ms = time.ticks_ms()
        self._content_epoch = 0

    def set_mode(self, mode):
        if mode not in (MODE_FAST, MODE_QUALITY):
            raise ValueError("mode must be 'fast' or 'quality'")
        self.mode = mode

    def set_theme(self, theme):
        if theme not in (THEME_LIGHT, THEME_DARK):
            raise ValueError("theme must be 'light' or 'dark'")
        self.theme = theme

    def set_rotation(self, degrees):
        """Set landscape orientation: 0 (standard) or 180 (upside-down)."""
        deg = 180 if int(degrees) == 180 else 0
        self.rotation = deg

    def set_accent_color(self, color):
        """Set accent color for full-clean boards ('red' or 'black')."""
        self.accent_color = "red" if color == "red" else "black"

    def set_keep_analog(self, enabled):
        """Toggle Keep-Warm analog rails between consecutive partial updates."""
        self.wait_idle()
        self.keep_analog = bool(enabled)
        self.epd.keep_analog_in_partial = self.keep_analog
        if not self.keep_analog and getattr(self.epd, "_analog_warm", False):
            self.epd.power_off_analog()

    def set_speed_preset(self, preset):
        """Switch paired partial/polish preset ('turbo260', 'balanced', 'crisp')."""
        self.wait_idle()
        self.epd.apply_speed_preset(preset)

    def set_polish_passes(self, passes):
        """Set auto-polish pass count (0 = OFF, 1..5 passes; passes 2..5 are white-only)."""
        n = max(0, min(5, int(passes)))
        self.polish_passes = n
        self.auto_polish = n > 0
        self.epd.polish_max_passes = n

    def set_voltages(self, vsh1=None, vsl=None, vcom=None):
        """Live-update SSD1680 driving voltages (VSH1/VSL/VCOM)."""
        self.wait_idle()
        self.epd.set_voltages(vsh1=vsh1, vsl=vsl, vcom=vcom)

    def set_frame_rate(self, fr_code):
        """Override partial/polish frame rate code (0x5..0x7, or None for preset)."""
        self.wait_idle()
        self.epd.set_frame_rate(fr_code)

    def set_fresh_pulses(self, white_frames=None, black_frames=None,
                         finish_black=None, keep_white=None,
                         keep_black=None, reset_frames=None):
        """Apply calibrated pulse timings directly to the active fresh LUT."""
        self.wait_idle()
        self.epd.set_fresh_pulses(
            white_frames=white_frames,
            black_frames=black_frames,
            finish_black=finish_black,
            keep_white=keep_white,
            keep_black=keep_black,
            reset_frames=reset_frames,
        )

    def set_border(self, mode):
        """Change bezel border color ('hiz', 'white', 'black', 'red')."""
        self.wait_idle()
        self.epd.set_border(mode)

    def estimate_timing_ms(self):
        """Return (active_ms, polish_passes, polish_total_ms) for current settings."""
        if self.mode == MODE_QUALITY:
            return (20000, 0, 0)
        act_ms = self.epd.estimate_partial_ms()
        _, pol_ms = self.epd.estimate_polish_ms()
        return (act_ms, self.polish_passes, pol_ms)

    def reset_defaults(self):
        """Restore default mode, theme, rotation, keep-analog, speed preset, voltages, border, and 5x polish."""
        self.wait_idle()
        self.mode = MODE_FAST
        self.theme = THEME_LIGHT
        self.rotation = 0
        self.accent_color = "red"
        self.keep_analog = True
        self.epd.keep_analog_in_partial = True
        self.full_refresh_every = 0
        self.polish_passes = 5
        self.auto_polish = True
        self.epd.reset_defaults()

    def clear_canvas(self):
        """Fill both black and red landscape canvases with white (blank)."""
        self.canvas.fill(COLOR_WHITE)
        self.red.fill(COLOR_WHITE)

    def _rotate_plane_to_epd(self, src_buf, src_fb, dst_buf, dst_fb, rect, invert_out=0):
        x0, y0, w, h = rect
        x1 = x0 + w
        y1 = y0 + h
        if self.rotation == 180:
            if _rotate_rect_viper_180 is not None:
                _rotate_rect_viper_180(src_buf, dst_buf, x0, y0, x1, y1, invert_out)
                return
            for y in range(y0, y1):
                for x in range(x0, x1):
                    val = src_fb.pixel(x, y)
                    dst_fb.pixel(y, LANDSCAPE_WIDTH - 1 - x, (1 - val) if invert_out else val)
            return
        if _rotate_rect_viper is not None:
            _rotate_rect_viper(src_buf, dst_buf, x0, y0, x1, y1, invert_out)
            return
        for y in range(y0, y1):
            tx = LANDSCAPE_HEIGHT - 1 - y
            for x in range(x0, x1):
                val = src_fb.pixel(x, y)
                dst_fb.pixel(tx, x, (1 - val) if invert_out else val)

    def _sync_black(self, rect):
        inv = 1 if self.theme == THEME_DARK else 0
        self._rotate_plane_to_epd(
            self.black_buf, self.canvas, self.epd.buffer_black, self.epd.imageblack, rect, inv
        )

    def _sync_red(self, rect):
        self._rotate_plane_to_epd(
            self.red_buf, self.red, self.epd.buffer_red, self.epd.imagered, rect, 0
        )

    def wait_idle(self):
        """Wait until any in-flight non-blocking partial refresh finishes."""
        if self.epd._pending_partial is not None:
            self.epd.finish_partial(wait=True)

    def is_busy(self):
        return self.epd._pending_partial is not None or self.epd.is_busy()

    def _needs_clean_baseline(self):
        if not self.epd._has_full_frame:
            return True
        if self.epd.red_plane_visible:
            return True
        if self.full_refresh_every and self._partial_count >= self.full_refresh_every:
            return True
        return False

    def flush(self, rect=None, force_full=False, async_update=False, _internal=False):
        """Push the landscape canvas (or a sub-rectangle) to the e-Paper panel.

        Automatically chooses fast B/W partial refresh (~0.4s) or 3-color full
        refresh based on display.mode, red plane contents, and clean-refresh policy.
        """
        if not _internal:
            self._pending_dirty = None
            self._pending_render_fn = None
            self._render_dirty = False
            self._content_epoch += 1

        self.wait_idle()
        full_rect = (0, 0, self.width, self.height)
        has_red = _buffer_has_ink(self.red_buf)

        if force_full or self.mode == MODE_QUALITY or has_red:
            self._sync_black(full_rect)
            if has_red:
                self._sync_red(full_rect)
            else:
                self.epd.imagered.fill(COLOR_WHITE)
            self.epd.display()
            self._partial_count = 0
            self._last_activity_ms = time.ticks_ms()
            return

        # Fast B/W mode
        if self._needs_clean_baseline():
            if self.white_start:
                # Use ~3.6-3.8s white-first blinking wipe (clears both black ghosting AND red ink!)
                # instead of stalling for 20s OTP Clear when returning from a red-accented Home screen.
                if self.epd._has_full_frame:
                    self.epd.fast_white_wipe(clear_red=True)
                else:
                    self.epd.Clear(0xFF, 0xFF)
                self._sync_black(full_rect)
                self.epd.display_partial(0, 0, self.epd.width, self.epd.height)
                self._partial_count = 0
                self._last_activity_ms = time.ticks_ms()
                return
            self._sync_black(full_rect)
            self.epd.imagered.fill(COLOR_WHITE)
            self.epd.display()
            self._partial_count = 0
            self._last_activity_ms = time.ticks_ms()
            return

        target = _clamp_rect(rect)
        if target is None:
            return
        lx, ly, lw, lh = target
        self._sync_black(target)

        if self.rotation == 180:
            phys_x = ly
            phys_y = LANDSCAPE_WIDTH - (lx + lw)
        else:
            phys_x = LANDSCAPE_HEIGHT - (ly + lh)
            phys_y = lx
        phys_w = lh
        phys_h = lw

        if async_update:
            self.epd.start_partial(phys_x, phys_y, phys_w, phys_h)
        else:
            self.epd.display_partial(phys_x, phys_y, phys_w, phys_h)
        self._partial_count += 1
        self._last_activity_ms = time.ticks_ms()

    def fast_clear(self, allow_cold=False, clear_red=True):
        """Run a ~3.6s B/W equalize + deep white wipe (clears red ink too when clear_red=True)."""
        self.wait_idle()
        self._pending_dirty = None
        self._render_dirty = False
        self.epd.fast_white_wipe(allow_cold=allow_cold, clear_red=clear_red)
        self._partial_count = 0
        self._last_activity_ms = time.ticks_ms()

    def force_clean(self, fast=True):
        """Force a clean refresh (~3.6s fast wipe or 20s full OTP clear) and redraw canvas."""
        self.wait_idle()
        self._pending_dirty = None
        self._render_dirty = False
        has_red = _buffer_has_ink(self.red_buf)
        full_rect = (0, 0, self.width, self.height)
        if self.mode == MODE_FAST and self.white_start and not has_red:
            if fast and self.epd._has_full_frame:
                self.epd.fast_white_wipe(clear_red=True)
            else:
                self.epd.Clear(0xFF, 0xFF)
            self._sync_black(full_rect)
            self.epd.display_partial(0, 0, self.epd.width, self.epd.height)
            self._partial_count = 0
            self._last_activity_ms = time.ticks_ms()
            return
        self.flush(force_full=True, _internal=True)

    def request_partial(self, rect=None, render_fn=None):
        """Queue a non-blocking partial update to be coalesced and driven by tick()."""
        target = _clamp_rect(rect)
        if target is None:
            return
        self._pending_dirty = _union_rect(self._pending_dirty, target)
        if render_fn is not None:
            self._pending_render_fn = render_fn
        self._render_dirty = True
        self._last_activity_ms = time.ticks_ms()

    def polish(self, passes=None):
        """Immediately run pending flash-free polish pass(es) over changed pixels."""
        self.wait_idle()
        ran = False
        if self.mode != MODE_FAST:
            return False
        limit = self.polish_passes if passes is None else max(0, min(5, int(passes)))
        for _ in range(limit):
            if not self.epd.needs_polish():
                break
            if self.epd.polish():
                ran = True
                self._last_activity_ms = time.ticks_ms()
        return ran

    def tick(self):
        """Service non-blocking partial refreshes, 2-stage polish, and analog power-down.

        Call this periodically from the main loop (e.g. every 2-10 ms).
        """
        # 1. Draw the next frame into the back-buffer canvas while SSD1680 is busy
        if self._pending_dirty is not None and self._render_dirty:
            if self._pending_render_fn is not None:
                self._pending_render_fn()
            self._render_dirty = False

        # 2. Commit a completed in-flight partial/polish refresh once BUSY drops
        if self.epd._pending_partial is not None and not self.epd.is_busy():
            self.epd.finish_partial(wait=False)
            self._last_activity_ms = time.ticks_ms()

        # 3. Kick the next queued partial update the instant the panel is idle
        if self._pending_dirty is not None and self.epd._pending_partial is None and not self.epd.is_busy():
            rect = self._pending_dirty
            self._pending_dirty = None
            self.flush(rect=rect, async_update=True, _internal=True)
            return

        # 4. Quietly run 2-stage progressive Auto Polish once the user pauses
        if (
            self.auto_polish
            and self.mode == MODE_FAST
            and self.epd._pending_partial is None
            and not self.epd.is_busy()
        ):
            next_pass = self.epd.pending_polish_pass()
            if next_pass > 0:
                delay = self.polish_delay_ms if next_pass == 1 else self.polish2_delay_ms
                if time.ticks_diff(time.ticks_ms(), self._last_activity_ms) >= delay:
                    self.epd.start_polish(pass_num=next_pass)
                    self._last_activity_ms = time.ticks_ms()
                    return

        # 5. Safely power down analog rails after burst inactivity
        if (
            self.keep_analog
            and self.epd._pending_partial is None
            and self.epd._analog_warm
            and time.ticks_diff(time.ticks_ms(), self._last_activity_ms) >= self.idle_power_off_ms
        ):
            self.epd.power_off_analog()

    def sleep(self):
        """Flush pending work, run pending polish passes if needed, and enter deep sleep."""
        self.wait_idle()
        if self.auto_polish and self.mode == MODE_FAST:
            while self.epd.needs_polish():
                self.epd.polish()
        self.epd.sleep()

    # -----------------------------------------------------------------------
    # High-level screen helpers (used directly from main.py)
    # -----------------------------------------------------------------------

    def show_boot_logo(
        self,
        title="教員the room",
        subtitle="Teacher Location Board",
        status="起動しています...",
        fast_boot=True,
    ):
        """Render a clean startup splash logo (~4s with fast_boot, zero 20s stall)."""
        self.clear_canvas()
        fb = self.canvas
        # Outer double-line card frame
        fb.rect(8, 8, self.width - 16, self.height - 16, COLOR_BLACK)
        fb.rect(11, 11, self.width - 22, self.height - 22, COLOR_BLACK)

        # Mini e-paper icon badge centered at top
        bx = (self.width - 36) // 2
        fb.rect(bx, 22, 36, 22, COLOR_BLACK)
        fb.fill_rect(bx + 3, 25, 30, 5, COLOR_BLACK)
        fb.hline(bx + 4, 34, 24, COLOR_BLACK)
        fb.hline(bx + 4, 38, 18, COLOR_BLACK)

        # Centered Japanese title, English subtitle, and status line
        tw = text_width(title)
        draw_text(fb, title, max(16, (self.width - tw) // 2), 56, COLOR_BLACK)
        sw = text_width(subtitle)
        draw_text(fb, subtitle, max(16, (self.width - sw) // 2), 78, COLOR_BLACK)
        for dx in range(44, self.width - 44, 3):
            fb.pixel(dx, 99, COLOR_BLACK)
        stw = text_width(status)
        draw_text(fb, status, max(16, (self.width - stw) // 2), 110, COLOR_BLACK)

        if fast_boot and self.mode == MODE_FAST:
            self.fast_clear(allow_cold=True)
        self.flush()

    def show_text(self, title, lines=(), footer=None, accent_red=False, force_full=False, clean=False):
        """Render a clean titled text screen (renders canvas BEFORE wipe for zero blank pause)."""
        self.clear_canvas()
        use_red_title = accent_red or (self.mode == MODE_QUALITY)
        title_plane = self.red if use_red_title else self.canvas
        draw_text(title_plane, clip_text(title, self.width - 12), 6, 7, COLOR_BLACK)
        self.canvas.hline(6, 24, self.width - 12, COLOR_BLACK)

        max_lines = 5 if footer else 6
        for idx, line in enumerate(lines[:max_lines]):
            draw_text(self.canvas, clip_text(line, self.width - 12), 6, 33 + idx * 19, COLOR_BLACK)

        if footer:
            self.canvas.hline(6, 132, self.width - 12, COLOR_BLACK)
            draw_text(self.canvas, clip_text(footer, self.width - 12), 6, 137, COLOR_BLACK)

        if clean and self.mode == MODE_FAST and not accent_red and not force_full:
            self.fast_clear()
        self.flush(force_full=force_full)

    def show_teacher_board(
        self,
        location,
        message,
        updated_at=None,
        footer=None,
        force_full=False,
        clean=False,
    ):
        """Render the 教員the room layout (2x large location, clean message, no instructions)."""
        self.clear_canvas()
        fb = self.canvas
        use_red = (self.mode == MODE_QUALITY or force_full) and (self.accent_color == "red")
        title_plane = self.red if use_red else fb
        draw_text(title_plane, "教員the room", 8, 4, COLOR_BLACK)
        if updated_at and len(str(updated_at)) >= 16 and "T" in str(updated_at):
            right_tag = str(updated_at)[11:16]
            draw_text(fb, right_tag, self.width - 8 - text_width(right_tag), 4, COLOR_BLACK)
        fb.hline(6, 20, self.width - 12, COLOR_BLACK)

        # Location section (現在地 — 2x large 24px font!)
        loc_str = str(location or "").strip() or "場所未設定"
        draw_text(title_plane, "現在地", 8, 24, COLOR_BLACK)
        loc_scale = 2 if text_width(loc_str, scale=2) <= (self.width - 16) else 1
        loc_y = 38 if loc_scale == 2 else 44
        draw_text(fb, clip_text(loc_str, self.width - 16, scale=loc_scale), 8, loc_y, COLOR_BLACK, scale=loc_scale)
        for dx in range(6, self.width - 6, 3):
            fb.pixel(dx, 67, COLOR_BLACK)

        # Message section (no redundant label or footer instructions)
        msg_str = str(message or "").strip() or "メッセージ未登録"
        max_lines = 3 if footer else 4
        wrapped = wrap_text(msg_str, self.width - 16, max_lines=max_lines)
        for idx, line in enumerate(wrapped):
            draw_text(fb, line, 8, 74 + idx * 19, COLOR_BLACK)

        if footer:
            fb.hline(6, 132, self.width - 12, COLOR_BLACK)
            draw_text(fb, clip_text(footer, self.width - 16), 8, 137, COLOR_BLACK)

        if clean and self.mode == MODE_FAST and not force_full:
            self.fast_clear()
        self.flush(force_full=force_full)

    def show_qr(self, title, payload, lines=(), accent_red=False, force_full=False, clean=False):
        """Render a landscape QR screen (computes QR matrix BEFORE wipe for zero white pause)."""
        from uQR import ERROR_CORRECT_M, QRCode

        self.clear_canvas()
        use_red_title = accent_red or (self.mode == MODE_QUALITY)
        title_plane = self.red if use_red_title else self.canvas
        draw_text(title_plane, clip_text(title, 132), 6, 7, COLOR_BLACK)
        self.canvas.hline(6, 24, 132, COLOR_BLACK)
        for idx, line in enumerate(lines[:5]):
            draw_text(self.canvas, clip_text(line, 132), 6, 34 + idx * 19, COLOR_BLACK)

        qr = QRCode(error_correction=ERROR_CORRECT_M, border=4)
        qr.add_data(payload)
        matrix = qr.get_matrix()
        scale = max(1, min(3, 144 // len(matrix)))
        qr_size = len(matrix) * scale
        qr_x = self.width - qr_size - 4
        qr_y = (self.height - qr_size) // 2
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    self.canvas.fill_rect(qr_x + x * scale, qr_y + y * scale, scale, scale, COLOR_BLACK)

        if clean and self.mode == MODE_FAST and not accent_red and not force_full:
            self.fast_clear()
        self.flush(force_full=force_full)

    def show_bitmap(self, black_data, red_data=None, force_full=False, clean=False):
        """Render pre-rendered landscape bitmaps (decodes BEFORE wipe for zero blank pause)."""
        if isinstance(black_data, str):
            black_bytes = binascii.a2b_base64(black_data)
        else:
            black_bytes = black_data
        expected = self.width * self.height // 8
        if len(black_bytes) != expected:
            raise ValueError("Invalid black bitmap size")

        if red_data is None:
            red_bytes = None
        else:
            if isinstance(red_data, str):
                red_bytes = binascii.a2b_base64(red_data)
            else:
                red_bytes = red_data
            if len(red_bytes) != expected:
                raise ValueError("Invalid red bitmap size")

        self.black_buf[:] = black_bytes
        if red_bytes is None:
            self.red.fill(COLOR_WHITE)
        else:
            self.red_buf[:] = red_bytes

        if clean and self.mode == MODE_FAST and not force_full and (red_bytes is None or not _buffer_has_ink(red_bytes)):
            self.fast_clear()
        self.flush(force_full=force_full)


# ---------------------------------------------------------------------------
# ButtonInput: Hardware GPIO IRQ ring-buffer + BOOTSEL (with polling fallback)
# ---------------------------------------------------------------------------

class ButtonInput:
    """Non-blocking button input manager using hardware GPIO falling-edge IRQs.

    On Raspberry Pi Pico / Pico W, hardware IRQs capture every button press into
    a zero-allocation ring buffer even while the e-Paper panel is refreshing,
    without spawning Core 1 threads (keeping Wi-Fi CYW43 and rp2.bootsel_button()
    100% XIP-flash safe). Falls back cleanly to edge-detect polling in the
    desktop simulator where Pin.irq is absent.
    """

    _ROT180_MAP = {
        "UP": "DOWN",
        "DOWN": "UP",
        "LEFT": "RIGHT",
        "RIGHT": "LEFT",
    }

    def __init__(
        self,
        pins=None,
        enable_bootsel=True,
        enable_serial=True,
        use_irq=True,
        debounce_ms=160,
        hold_ms=650,
        repeat_delay_ms=500,
        repeat_interval_ms=260,
        led_pin="LED",
        led_enabled=True,
        rotated_180=False,
    ):
        pin_map = DEFAULT_BUTTON_PINS if pins is None else pins
        self.buttons = {
            name: machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP)
            for name, pin in pin_map.items()
        }
        self._names = list(self.buttons.keys())
        self.led = machine.Pin(led_pin, machine.Pin.OUT) if led_pin is not None else None
        self.led_enabled = bool(led_enabled)
        self.rotated_180 = bool(rotated_180)
        self._debounce_ms = max(20, int(debounce_ms))
        self._hold_ms = max(250, int(hold_ms))
        self._repeat_delay_ms = max(200, int(repeat_delay_ms))
        self._repeat_interval_ms = max(80, int(repeat_interval_ms))
        self._bootsel_enabled = bool(enable_bootsel) and rp2 is not None and hasattr(rp2, "bootsel_button")
        self._prev_state = {name: 1 for name in self.buttons}
        self._press_start_ms = {name: 0 for name in self.buttons}
        self._hold_fired = {name: False for name in self.buttons}
        self._last_repeat_ms = {name: 0 for name in self.buttons}
        self._prev_bootsel = False
        self._last_bootsel_ms = time.ticks_ms()

        self._ring = bytearray(32)
        self._head = 0
        self._tail = 0
        self._last_irq_ms = [time.ticks_ms() for _ in self._names]
        self._soft_queue = []
        self.irq_enabled = False
        self.serial_enabled = False
        self._serial_poll = None
        self._esc_state = 0
        self._last_was_cr = False

        if enable_serial and uselect is not None and sys is not None and hasattr(sys, "stdin"):
            try:
                poller = uselect.poll()
                poller.register(sys.stdin, uselect.POLLIN)
                # Drain any leftover newline from REPL launch before capturing keys
                while poller.poll(0):
                    sys.stdin.read(1)
                self._serial_poll = poller
                self.serial_enabled = True
            except Exception:
                self._serial_poll = None
                self.serial_enabled = False

        if use_irq and hasattr(machine.Pin, "IRQ_FALLING"):
            all_attached = True
            for idx, name in enumerate(self._names):
                pin = self.buttons[name]
                if not hasattr(pin, "irq"):
                    all_attached = False
                    break
                pin.irq(trigger=machine.Pin.IRQ_FALLING, handler=self._make_irq_handler(idx))
            self.irq_enabled = all_attached

    def _make_irq_handler(self, idx):
        def _handler(_pin):
            now = time.ticks_ms()
            if time.ticks_diff(now, self._last_irq_ms[idx]) < self._debounce_ms:
                return
            self._last_irq_ms[idx] = now
            nxt = (self._head + 1) & 31
            if nxt != self._tail:
                self._ring[self._head] = idx
                self._head = nxt
        return _handler

    def set_led_enabled(self, enabled):
        """Enable or disable the Pico status LED feedback on input."""
        self.led_enabled = bool(enabled)
        if not self.led_enabled and self.led is not None:
            try:
                self.led.value(0)
            except Exception:
                pass

    def set_rotated_180(self, flipped):
        """Rotate physical 5-way switch directions 180 degrees (UP<->DOWN, LEFT<->RIGHT)."""
        self.rotated_180 = bool(flipped)

    def _remap_physical(self, name):
        if self.rotated_180:
            return self._ROT180_MAP.get(name, name)
        return name

    def _toggle_led(self):
        if self.led_enabled and self.led is not None:
            try:
                self.led.toggle()
            except Exception:
                pass

    def _check_bootsel(self, events):
        if not self._bootsel_enabled:
            return
        now = time.ticks_ms()
        if time.ticks_diff(now, self._last_bootsel_ms) < 50:
            return
        self._last_bootsel_ms = now
        try:
            pressed = bool(rp2.bootsel_button())
        except Exception:
            self._bootsel_enabled = False
            return
        if pressed and not self._prev_bootsel:
            self._toggle_led()
            events.append("BOOTSEL")
        self._prev_bootsel = pressed

    def _poll_gpio_edges(self, events):
        for name, pin in self.buttons.items():
            val = pin.value()
            if val == 0 and self._prev_state[name] == 1:
                time.sleep_ms(18)
                if pin.value() == 0:
                    self._toggle_led()
                    events.append(self._remap_physical(name))
            self._prev_state[name] = val

    def _poll_serial_keys(self, events):
        if not self.serial_enabled:
            return
        # Drain up to 32 bytes non-blockingly so rapid arrow/WASD presses coalesce cleanly.
        for _ in range(32):
            if not self._serial_poll.poll(0):
                break
            ch = sys.stdin.read(1)
            if not ch:
                break
            if self._esc_state == 1:
                if ch == "[":
                    self._esc_state = 2
                    continue
                self._esc_state = 0
            elif self._esc_state == 2:
                self._esc_state = 0
                mapped = {"A": "UP", "B": "DOWN", "D": "LEFT", "C": "RIGHT"}.get(ch)
                if mapped:
                    self._toggle_led()
                    events.append(mapped)
                continue

            if ch == "\x1b":
                self._esc_state = 1
                continue
            if ch == "\n" and self._last_was_cr:
                self._last_was_cr = False
                continue
            self._last_was_cr = (ch == "\r")

            mapped = {
                "w": "UP", "W": "UP", "k": "UP", "K": "UP",
                "s": "DOWN", "S": "DOWN", "j": "DOWN", "J": "DOWN",
                "a": "LEFT", "A": "LEFT", "h": "LEFT", "H": "LEFT", "\x7f": "LEFT",
                "d": "RIGHT", "D": "RIGHT", "l": "RIGHT", "L": "RIGHT",
                "\r": "CENTER", "\n": "CENTER", " ": "CENTER", "z": "CENTER", "Z": "CENTER",
                "x": "LONG_LEFT", "X": "LONG_LEFT",
                "c": "LONG_CENTER", "C": "LONG_CENTER",
                "b": "BOOTSEL", "B": "BOOTSEL",
            }.get(ch)
            if mapped:
                self._toggle_led()
                events.append(mapped)

    def _poll_holds_and_repeats(self, events):
        """Detect physical GPIO long-presses (LONG_<KEY>) and UP/DOWN key repeats."""
        now = time.ticks_ms()
        for name, pin in self.buttons.items():
            pressed = (pin.value() == 0)
            if pressed:
                if self._press_start_ms[name] == 0:
                    self._press_start_ms[name] = now
                    self._hold_fired[name] = False
                    self._last_repeat_ms[name] = now
                else:
                    held = time.ticks_diff(now, self._press_start_ms[name])
                    logical = self._remap_physical(name)
                    if logical in ("UP", "DOWN"):
                        if held >= self._repeat_delay_ms and time.ticks_diff(now, self._last_repeat_ms[name]) >= self._repeat_interval_ms:
                            self._last_repeat_ms[name] = now
                            self._toggle_led()
                            events.append(logical)
                    elif not self._hold_fired[name] and held >= self._hold_ms:
                        self._hold_fired[name] = True
                        self._toggle_led()
                        events.append("LONG_" + logical)
            else:
                self._press_start_ms[name] = 0
                self._hold_fired[name] = False

    def poll(self):
        """Return all queued button press events (non-blocking list of names)."""
        events = []
        if self._soft_queue:
            events.extend(self._soft_queue)
            self._soft_queue[:] = []

        if self.irq_enabled:
            while self._tail != self._head:
                idx = self._ring[self._tail]
                self._tail = (self._tail + 1) & 31
                self._toggle_led()
                events.append(self._remap_physical(self._names[idx]))
        else:
            self._poll_gpio_edges(events)

        self._poll_holds_and_repeats(events)
        self._check_bootsel(events)
        self._poll_serial_keys(events)
        return events

    def read(self):
        """Return the next queued button name, or None if no press is waiting."""
        events = self.poll()
        if not events:
            return None
        if len(events) > 1:
            self._soft_queue.extend(events[1:])
        return events[0]

    def raw_states(self):
        """Return current raw pin levels (0=pressed, 1=released) for telemetry."""
        return {name: pin.value() for name, pin in self.buttons.items()}

    def stop(self):
        """Detach hardware GPIO IRQs cleanly."""
        if self.irq_enabled:
            for pin in self.buttons.values():
                try:
                    pin.irq(handler=None)
                except Exception:
                    pass
            self.irq_enabled = False


# ---------------------------------------------------------------------------
# Low-ghosting Light-mode Menu Widgets (Paged list + right-side radio popup)
# ---------------------------------------------------------------------------

class ActionItem:
    """Menu row that runs a callback when CENTER is pressed."""

    kind = "action"

    def __init__(self, label, on_select=None, tag="[Open]"):
        self.label = str(label)
        self.on_select = on_select
        self.tag = str(tag)


class SubmenuItem:
    """Menu row that opens a child Menu on RIGHT or CENTER (shows '>')."""

    kind = "submenu"

    def __init__(self, label, target=None, on_open=None, tag=">"):
        self.label = str(label)
        self.target = target
        self.on_open = on_open
        self.tag = str(tag)


class ToggleItem:
    """Menu row with a pill toggle switch (flips immediately on CENTER)."""

    kind = "toggle"

    def __init__(self, label, value=False, on_change=None):
        self.label = str(label)
        self.value = bool(value)
        self.on_change = on_change


class ChoiceItem:
    """Menu row that opens a right-side radio popup window to pick an option."""

    kind = "choice"

    def __init__(self, label, options, value=None, index=0, on_change=None):
        self.label = str(label)
        self.options = [str(opt) for opt in options]
        if not self.options:
            raise ValueError("ChoiceItem requires at least one option")
        if value is not None and str(value) in self.options:
            self.index = self.options.index(str(value))
        else:
            self.index = max(0, min(len(self.options) - 1, int(index)))
        self.on_change = on_change

    @property
    def value(self):
        return self.options[self.index]

    @value.setter
    def value(self, val):
        sval = str(val)
        if sval in self.options:
            self.index = self.options.index(sval)


class Menu:
    """Low-ghosting paged menu with a right-side radio popup window.

    Designed for fast B/W partial refresh on 2.66-inch e-Paper:
    - Fixed black-on-white text slots (no inverted black bar over text)
    - Rounded thin focus frame + narrow left pill indicator
    - Automatic 4-row pagination (no scrolling ghost trails)
    - Right-side popup window with dotted shadow for ChoiceItem rows
    - Automatic input coalescing when fed via handle_keys(inputs.poll())
    """

    PAGE_SIZE = 4
    LIST_TOP = 26
    ROW_STEP = 26
    ROW_H = 22
    ROW_X = 8
    ROW_W = 280

    POP_X = 148
    POP_Y = 8
    POP_W = 142
    POP_H = 134
    POP_SHADOW = 3
    POP_ROW_TOP = POP_Y + 20
    POP_ROW_STEP = 16
    POP_ROW_H = 15

    def __init__(self, display, items, title="MENU", footer=None, on_back=None):
        self.display = display
        self.items = list(items)
        self.title = str(title)
        self.footer = footer
        self.on_back = on_back
        self._navigator = None
        self.page = 0
        self.row_in_page = 0
        self.popup_open = False
        self.popup_cursor = 0
        self.visible = False
        self._shown_epoch = -1

    def total_pages(self):
        return max(1, (len(self.items) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)

    def _row_width(self):
        return (self.ROW_W - 10) if self.total_pages() > 1 else self.ROW_W

    def selected_index(self):
        if not self.items:
            return 0
        return min(len(self.items) - 1, self.page * self.PAGE_SIZE + self.row_in_page)

    def selected_item(self):
        if not self.items:
            return None
        return self.items[self.selected_index()]

    # -- Drawing primitives (always black-on-white light style) --

    def _draw_dotted_hline(self, x, y, w):
        fb = self.display.canvas
        for dx in range(0, w, 3):
            fb.pixel(x + dx, y, COLOR_BLACK)

    def _draw_round_rect(self, x, y, w, h):
        fb = self.display.canvas
        fb.hline(x + 1, y, w - 2, COLOR_BLACK)
        fb.hline(x + 1, y + h - 1, w - 2, COLOR_BLACK)
        fb.vline(x, y + 1, h - 2, COLOR_BLACK)
        fb.vline(x + w - 1, y + 1, h - 2, COLOR_BLACK)

    def _draw_radio(self, cx, cy, checked):
        fb = self.display.canvas
        fb.fill_rect(cx - 4, cy - 4, 9, 9, COLOR_WHITE)
        fb.hline(cx - 2, cy - 4, 5, COLOR_BLACK)
        fb.hline(cx - 2, cy + 4, 5, COLOR_BLACK)
        fb.vline(cx - 4, cy - 2, 5, COLOR_BLACK)
        fb.vline(cx + 4, cy - 2, 5, COLOR_BLACK)
        fb.pixel(cx - 3, cy - 3, COLOR_BLACK)
        fb.pixel(cx + 3, cy - 3, COLOR_BLACK)
        fb.pixel(cx - 3, cy + 3, COLOR_BLACK)
        fb.pixel(cx + 3, cy + 3, COLOR_BLACK)
        if checked:
            fb.fill_rect(cx - 2, cy - 2, 5, 5, COLOR_BLACK)

    def _draw_toggle(self, x, y, on):
        fb = self.display.canvas
        self._draw_round_rect(x, y, 34, 12)
        if on:
            fb.fill_rect(x + 20, y + 2, 11, 8, COLOR_BLACK)
            fb.text("1", x + 6, y + 2, COLOR_BLACK)
        else:
            fb.rect(x + 3, y + 2, 11, 8, COLOR_BLACK)
            fb.text("0", x + 20, y + 2, COLOR_BLACK)

    def _draw_header(self):
        fb = self.display.canvas
        fb.fill_rect(0, 0, LANDSCAPE_WIDTH, 21, COLOR_WHITE)
        title_plane = self.display.red if self.display.mode == MODE_QUALITY else fb
        if self.total_pages() > 1:
            right_text = "{}/{}".format(self.page + 1, self.total_pages())
        else:
            right_text = "高速" if self.display.mode == MODE_FAST else "3色"
        rw = text_width(right_text)
        draw_text(title_plane, clip_text(self.title, LANDSCAPE_WIDTH - rw - 24), 8, 5, COLOR_BLACK)
        draw_text(fb, right_text, LANDSCAPE_WIDTH - 8 - rw, 5, COLOR_BLACK)
        fb.hline(6, 21, LANDSCAPE_WIDTH - 12, COLOR_BLACK)

    def _draw_main_row(self, slot):
        fb = self.display.canvas
        item_idx = self.page * self.PAGE_SIZE + slot
        y = self.LIST_TOP + slot * self.ROW_STEP
        rw = self._row_width()
        is_sel = (slot == self.row_in_page) and (item_idx < len(self.items))

        fb.fill_rect(self.ROW_X, y, rw, self.ROW_STEP, COLOR_WHITE)
        if item_idx >= len(self.items):
            return
        item = self.items[item_idx]

        if is_sel:
            self._draw_round_rect(self.ROW_X, y, rw, self.ROW_H)
            fb.fill_rect(self.ROW_X + 2, y + 3, 4, self.ROW_H - 6, COLOR_BLACK)
            fb.text(">", self.ROW_X + 10, y + 7, COLOR_BLACK)
        elif slot < self.PAGE_SIZE - 1:
            self._draw_dotted_hline(self.ROW_X + 6, y + self.ROW_H + 2, rw - 12)

        right_w = 0
        if item.kind == "toggle":
            self._draw_toggle(self.ROW_X + rw - 42, y + 5, item.value)
            right_w = 48
        elif item.kind == "choice":
            val = item.value + " >"
            right_w = text_width(val) + 12
            draw_text(fb, val, self.ROW_X + rw - 8 - text_width(val), y + 5, COLOR_BLACK)
        else:
            val = item.tag
            if val:
                right_w = text_width(val) + 12
                draw_text(fb, val, self.ROW_X + rw - 8 - text_width(val), y + 5, COLOR_BLACK)

        max_label_px = max(60, rw - 26 - right_w)
        draw_text(fb, clip_text(item.label, max_label_px), self.ROW_X + 22, y + 5, COLOR_BLACK)

    def _draw_scrollbar(self):
        pages = self.total_pages()
        if pages <= 1:
            return
        fb = self.display.canvas
        sx = LANDSCAPE_WIDTH - 13
        sy = self.LIST_TOP
        sw = 7
        sh = self.PAGE_SIZE * self.ROW_STEP - 4
        fb.fill_rect(sx - 1, sy, sw + 2, sh, COLOR_WHITE)
        self._draw_round_rect(sx, sy, sw, sh)
        inner_h = sh - 4
        thumb_h = max(14, inner_h // pages)
        travel = max(0, inner_h - thumb_h)
        thumb_y = sy + 2 + (travel * self.page) // max(1, pages - 1)
        fb.fill_rect(sx + 2, thumb_y, sw - 4, thumb_h, COLOR_BLACK)

    def _draw_footer(self):
        fb = self.display.canvas
        fb.hline(6, 132, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.fill_rect(0, 134, LANDSCAPE_WIDTH, 18, COLOR_WHITE)
        if self.footer is not None:
            hint = str(self.footer)
        elif self.on_back is not None:
            hint = "上下:選択 右:開く 左:戻る"
        else:
            hint = "上下:選択 右/決定:開く"
        draw_text(fb, clip_text(hint, LANDSCAPE_WIDTH - 16), 8, 137, COLOR_BLACK)

    def _draw_popup_row(self, opt_idx):
        fb = self.display.canvas
        item = self.selected_item()
        y = self.POP_ROW_TOP + opt_idx * self.POP_ROW_STEP
        is_sel = opt_idx == self.popup_cursor
        is_cur = opt_idx == item.index
        rx = self.POP_X + 6
        rw = self.POP_W - 12

        fb.fill_rect(rx, y, rw, self.POP_ROW_H, COLOR_WHITE)
        if is_sel:
            self._draw_round_rect(rx, y, rw, self.POP_ROW_H)
            fb.fill_rect(rx + 2, y + 3, 3, self.POP_ROW_H - 6, COLOR_BLACK)
        self._draw_radio(rx + 12, y + 7, is_cur)
        draw_text(fb, clip_text(item.options[opt_idx], rw - 24), rx + 22, y + 2, COLOR_BLACK)

    def _draw_popup(self):
        fb = self.display.canvas
        item = self.selected_item()
        px, py, pw, ph, sh = self.POP_X, self.POP_Y, self.POP_W, self.POP_H, self.POP_SHADOW
        fb.fill_rect(px - 3, py, pw + sh + 3, ph + sh, COLOR_WHITE)

        # Dotted shadow (zero heavy-black ghosting when dismissed)
        for sx in range(px + sh, px + pw + sh, 2):
            for sy in range(py + ph, py + ph + sh):
                if (sx + sy) % 2 == 0:
                    fb.pixel(sx, sy, COLOR_BLACK)
        for sy in range(py + sh, py + ph, 2):
            for sx in range(px + pw, px + pw + sh):
                if (sx + sy) % 2 == 0:
                    fb.pixel(sx, sy, COLOR_BLACK)

        fb.fill_rect(px, py, pw, ph, COLOR_WHITE)
        self._draw_round_rect(px, py, pw, ph)
        fb.rect(px + 2, py + 2, pw - 4, ph - 4, COLOR_BLACK)
        draw_text(fb, clip_text(item.label, pw - 14), px + 8, py + 4, COLOR_BLACK)
        fb.hline(px + 6, py + 18, pw - 12, COLOR_BLACK)

        for idx in range(min(6, len(item.options))):
            self._draw_popup_row(idx)

        self._draw_dotted_hline(px + 6, py + ph - 17, pw - 12)
        draw_text(fb, clip_text("決定:OK 左:戻", pw - 14), px + 8, py + ph - 15, COLOR_BLACK)

    def _render_canvas(self):
        self.display.clear_canvas()
        self._draw_header()
        for slot in range(self.PAGE_SIZE):
            self._draw_main_row(slot)
        self._draw_scrollbar()
        self._draw_footer()
        if self.popup_open:
            self._draw_popup()

    # -- Public control API --

    def show(self, force_full=False, clean=False):
        """Render the menu onto the display (prepares canvas BEFORE wipe for zero blank pause)."""
        self.visible = True
        self._render_canvas()
        if clean and self.display.mode == MODE_FAST and not force_full:
            self.display.fast_clear()
        self.display.flush(force_full=force_full)
        self._shown_epoch = self.display._content_epoch

    def hide(self):
        """Mark the menu hidden (e.g. when navigating to another screen)."""
        self.visible = False
        self.popup_open = False

    def _popup_rect(self):
        return (
            self.POP_X - 3,
            self.POP_Y,
            self.POP_W + self.POP_SHADOW + 3,
            self.POP_H + self.POP_SHADOW,
        )

    def _apply_key_state(self, key):
        """Mutate menu state for one key; returns (dirty_rect, action_callback)."""
        if not self.items:
            return None, None
        full = (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT)

        if self.popup_open:
            item = self.selected_item()
            opts = item.options
            if key in ("UP", "DOWN"):
                prev = self.popup_cursor
                delta = -1 if key == "UP" else 1
                self.popup_cursor = (self.popup_cursor + delta) % len(opts)
                if self.popup_cursor != prev:
                    y0 = self.POP_ROW_TOP + min(prev, self.popup_cursor) * self.POP_ROW_STEP
                    y1 = self.POP_ROW_TOP + max(prev, self.popup_cursor) * self.POP_ROW_STEP + self.POP_ROW_H
                    return (self.POP_X + 4, y0, self.POP_W - 8, y1 - y0), None
                return None, None
            if key == "CENTER":
                old_idx = item.index
                item.index = self.popup_cursor
                self.popup_open = False
                cb = (lambda it=item: it.on_change(it.value)) if (old_idx != item.index and item.on_change) else None
                return self._popup_rect(), cb
            if key == "LEFT":
                self.popup_open = False
                return self._popup_rect(), None
            return None, None

        items_on_page = min(self.PAGE_SIZE, len(self.items) - self.page * self.PAGE_SIZE)
        if key == "UP":
            if self.row_in_page > 0:
                prev = self.row_in_page
                self.row_in_page -= 1
                y0 = self.LIST_TOP + self.row_in_page * self.ROW_STEP
                y1 = self.LIST_TOP + prev * self.ROW_STEP + self.ROW_STEP
                return (self.ROW_X, y0, self.ROW_W, y1 - y0), None
            if self.total_pages() > 1:
                self.page = (self.page - 1) % self.total_pages()
                items_new = min(self.PAGE_SIZE, len(self.items) - self.page * self.PAGE_SIZE)
                self.row_in_page = max(0, items_new - 1)
                return full, None
            if items_on_page > 1:
                self.row_in_page = items_on_page - 1
                return (self.ROW_X, self.LIST_TOP, self.ROW_W, self.PAGE_SIZE * self.ROW_STEP), None
            return None, None

        if key == "DOWN":
            if self.row_in_page + 1 < items_on_page:
                prev = self.row_in_page
                self.row_in_page += 1
                y0 = self.LIST_TOP + prev * self.ROW_STEP
                y1 = self.LIST_TOP + self.row_in_page * self.ROW_STEP + self.ROW_STEP
                return (self.ROW_X, y0, self.ROW_W, y1 - y0), None
            if self.total_pages() > 1:
                self.page = (self.page + 1) % self.total_pages()
                self.row_in_page = 0
                return full, None
            if items_on_page > 1:
                self.row_in_page = 0
                return (self.ROW_X, self.LIST_TOP, self.ROW_W, self.PAGE_SIZE * self.ROW_STEP), None
            return None, None

        if key == "LEFT":
            if self.on_back is not None:
                return None, self.on_back
            return None, None

        if key == "RIGHT":
            item = self.selected_item()
            if item.kind == "choice":
                self.popup_open = True
                self.popup_cursor = item.index
                return self._popup_rect(), None
            if item.kind == "submenu":
                return None, self._submenu_callback(item)
            return None, None

        if key == "CENTER":
            item = self.selected_item()
            if item.kind == "choice":
                self.popup_open = True
                self.popup_cursor = item.index
                return self._popup_rect(), None
            if item.kind == "submenu":
                return None, self._submenu_callback(item)
            if item.kind == "toggle":
                item.value = not item.value
                y0 = self.LIST_TOP + self.row_in_page * self.ROW_STEP
                cb = (lambda it=item: it.on_change(it.value)) if item.on_change else None
                return (self.ROW_X + self._row_width() - 46, y0, 44, self.ROW_H), cb
            if item.kind == "action":
                return None, item.on_select
        return None, None

    def _submenu_callback(self, item):
        if item.on_open is not None:
            return item.on_open
        if item.target is not None and self._navigator is not None:
            def _open(it=item, nav=self._navigator):
                dest = it.target() if callable(it.target) else it.target
                if dest is not None:
                    nav.push(dest)
            return _open
        return None

    def handle_keys(self, keys, async_update=True):
        """Process a batch of keys with automatic coalescing and partial refresh.

        If async_update=True (recommended with display.tick() in the main loop),
        queued keys collapse into a single minimal partial update that launches
        the instant the panel is idle.
        """
        if not keys:
            return False
        if not self.visible:
            self.show()
            return True

        dirty = None
        handled = False
        for key in keys:
            rect, callback = self._apply_key_state(key)
            if rect is not None:
                dirty = _union_rect(dirty, rect)
                handled = True
            if callback is not None:
                handled = True
                # Flush any pending visual change cleanly before invoking user callback
                self.display.wait_idle()
                epoch_before = self.display._content_epoch
                mode_before = self.display.mode
                theme_before = self.display.theme
                rotation_before = self.display.rotation
                footer_before = self.footer
                callback()
                if not self.visible or (
                    self.display._content_epoch != epoch_before
                    and self._shown_epoch != self.display._content_epoch
                ):
                    # Callback navigated to another screen; do not overwrite it.
                    self.visible = False
                    self.popup_open = False
                    return True
                if (
                    self.display.mode != mode_before
                    or self.display.theme != theme_before
                    or self.display.rotation != rotation_before
                ):
                    dirty = (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT)
                elif self.footer != footer_before:
                    dirty = _union_rect(dirty, (0, 132, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT - 132))

        if dirty is not None and self.visible:
            if async_update and self.display.mode == MODE_FAST:
                self.display.request_partial(dirty, render_fn=self._render_canvas)
            else:
                self._render_canvas()
                self.display.flush(rect=dirty, async_update=False)
        return handled

    def handle_key(self, key, async_update=True):
        """Convenience wrapper to handle a single button name."""
        if not key:
            return False
        return self.handle_keys([key], async_update=async_update)


class MenuNavigator:
    """Stack-based hierarchical menu controller with universal LEFT=Back navigation.

    Pushing a submenu hides the parent and wires LEFT to pop back; popping from
    the root menu closes the menu stack and invokes on_exit() (e.g. returning
    to the Level 0 Home / Message Board).
    """

    def __init__(self, display, root_menu, on_exit=None):
        self.display = display
        self.root_menu = root_menu
        self.on_exit = on_exit
        self._stack = []

    @property
    def visible(self):
        return bool(self._stack) and self._stack[-1].visible

    @property
    def current(self):
        return self._stack[-1] if self._stack else None

    @property
    def depth(self):
        return len(self._stack)

    def _bind(self, menu):
        menu._navigator = self
        menu.on_back = self.pop

    def open(self, clean=False, reset_cursor=False):
        """Open the root menu (clearing any prior stack)."""
        self.close()
        self._bind(self.root_menu)
        if reset_cursor:
            self.root_menu.page = 0
            self.root_menu.row_in_page = 0
        self.root_menu.popup_open = False
        self._stack.append(self.root_menu)
        self.root_menu.show(clean=clean)

    def push(self, menu, clean=False):
        """Push a child menu onto the navigation stack and display it."""
        if self._stack:
            self._stack[-1].hide()
        self._bind(menu)
        menu.popup_open = False
        self._stack.append(menu)
        menu.show(clean=clean)

    def pop(self, clean=False):
        """Pop the current menu (LEFT=Back). Exits to Home when popping root."""
        if not self._stack:
            return False
        top = self._stack.pop()
        top.hide()
        if self._stack:
            parent = self._stack[-1]
            parent.popup_open = False
            parent.show(clean=clean)
            return True
        if self.on_exit is not None:
            self.on_exit()
        return False

    def close(self):
        """Hide all menus and clear the stack without invoking on_exit()."""
        while self._stack:
            self._stack.pop().hide()

    def reshow(self, clean=False):
        """Redraw the currently active menu (e.g. after returning from a calibration screen)."""
        if self._stack:
            self._stack[-1].show(clean=clean)

    def handle_keys(self, keys, async_update=True):
        """Route keys to the top menu on the stack (or open root if closed).

        LONG_LEFT jumps straight back to Home from any menu depth!
        """
        if not keys:
            return False
        if "LONG_LEFT" in keys:
            self.close()
            if self.on_exit is not None:
                self.on_exit()
            return True
        if not self._stack:
            self.open()
            return True
        return self._stack[-1].handle_keys(keys, async_update=async_update)
