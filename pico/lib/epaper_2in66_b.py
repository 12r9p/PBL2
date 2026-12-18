# *****************************************************************************
# * | File        :   Pico_ePaper-2.66-B.py
# * | Author      :   Waveshare team (extended for SSD1680 B/W partial refresh)
# * | Function    :   Electronic paper driver
# * | Info        :
# *----------------
# * | This version:   V2.0
# * | Date        :   2026-12-18
# -----------------------------------------------------------------------------
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documnetation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to  whom the Software is
# furished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS OR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#

from machine import Pin, SPI
import framebuf
import utime
try:
    import micropython
except ImportError:
    micropython = None

# Display resolution (SSD1680, 2.66-inch 3-color B/W/R panel)
EPD_WIDTH       = 152
EPD_HEIGHT      = 296

RST_PIN         = 12
DC_PIN          = 8
CS_PIN          = 9
BUSY_PIN        = 13

# SSD1680 Display Update Control 2 (0x22) option bytes:
#   Bit7: Enable clock, Bit6: Enable analog, Bit5: Load temp, Bit4: Load OTP LUT,
#   Bit3: Display Mode 2, Bit2: Display start, Bit1: Disable analog, Bit0: Disable clock
_UPDATE_FULL_OTP            = 0xF7  # Clock+Analog ON, Load temp+OTP Mode 1, Display, Power OFF
_UPDATE_PREPARE_ANALOG      = 0xC0  # Clock+Analog ON only (no display activation)
_UPDATE_PARTIAL_MODE2       = 0x0F  # Display Mode 2 using loaded 0x32 LUT, then Power OFF
_UPDATE_PARTIAL_KEEP_ANALOG = 0x0C  # Display Mode 2 keeping Clock+Analog ON for rapid bursts
_UPDATE_POWER_OFF_ANALOG    = 0x03  # Disable Analog + Clock cleanly after a burst

# SSD1680 Display Option (0x37) for Display Mode 2 + RAM Ping-Pong enable (byte 5 bit 6)
_DISPLAY_OPTION_PARTIAL = bytes((0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00))


# Preset timings for 3-color (BWR) SSD1680 partial refresh waveforms:
#   (shake_frames, shake_pairs, reset_frames, white_frames, black_frames,
#    finish_black, keep_black, keep_white, group0_fr, main_fr)
#   Hardware polarity verified on Waveshare Pico-ePaper-2.66-B:
#     VSL  (-15V, code 10) drives WHITE (pushes black & red pigments down)
#     VSH1 (+15V, code 01) drives BLACK (faster than heavy red pigment)
#   SSD1680 FR[n] (3-bit): 0 = slowest (~10Hz), 1 = ~20Hz, 2 = ~30Hz, ..., 6 = ~100Hz, 7 = fastest.
#   - Group 0 (FR=6 ~100Hz): ultra-fast +/- shake loosens stuck B/W particles
#     while heavy red particles cannot follow.
#   - Group 1 (FR=4 ~55Hz): white reset pulse (VSL) sinks red pigment.
#   - Group 2 (FR=4 ~55Hz): RIGHT-ALIGNED drive so white erase & black drive
#     finish together.
#   - Group 3 (FR=4 ~55Hz): isolated post-drive black sharpening (finish_black on
#     LUT2, tiny keep_black on LUT0) paired with keep_white (VSL on LUT1/LUT3) so
#     white background self-cleans faint black traces on every update.
_BORDER_CODES = {
    "hiz":   0x80,  # Floating (Hi-Z) - zero border flicker during partial updates
    "white": 0x60,  # Fix VSL (-15V)  - crisp white bezel border
    "black": 0x50,  # Fix VSH1 (+15V) - black bezel border
    "red":   0x70,  # Fix VSH2 (+5V)  - red bezel border (3-color BWR panel)
}

PARTIAL_PROFILES = {
    "clean":  (5, 2, 10, 42, 22, 7, 2, 4, 0x6, 0x4),  # crisp black & bright white (~1.15s)
    "fast":   (4, 2,  8, 34, 20, 6, 2, 4, 0x6, 0x4),  # strong erase for baked pixels (~0.85s)
    "turbo":  (4, 1,  6, 28, 18, 6, 2, 3, 0x6, 0x4),  # balanced sub-second (~0.68s)
    "fresh":  (3, 1,  3, 26, 24, 8, 0, 4, 0x7, 0x5),  # balanced partial (~0.40s, dark +1, LUT0/LUT3=0V)
    "snap":   (2, 1,  5, 21, 20, 7, 0, 3, 0x7, 0x6),  # fast ~0.35s active UI (dark +1 baked in, zero red!)
    "hyper":  (3, 1,  4, 24, 17, 6, 0, 3, 0x7, 0x5),  # ~0.38s light partial
    "ultra":  (0, 0,  0, 16, 17, 5, 0, 2, 0x7, 0x7),  # extreme A2-style ~0.18s max speed @ FR=7 (125Hz)
    "deep":   (6, 2, 14, 56, 24, 8, 3, 5, 0x6, 0x4),  # strongest erase (~1.5s)
    "simple": (0, 0,  0, 40, 22, 6, 0, 3, 0x4, 0x4),  # single-pulse + white clean
}

# Paired speed presets: (fresh_profile, p1_white, p1_black, p2_white, p2_black, polish_fr)
# Note: Passes 2..5 are pure white-scrub (p2_black=0) so black pixels never drift reddish!
SPEED_PRESETS = {
    "ultra":    ("ultra", 14, 6, 14, 0, 0x7),  # ~184ms max-speed A2 nav @ FR7 + ~128ms polish
    "turbo260": ("snap",  14, 7, 14, 0, 0x6),  # ~350ms Dark+1 nav + P1(w+b) + P2..5(white-only)
    "balanced": ("fresh", 16, 6, 14, 0, 0x5),  # ~400ms nav + P1(w+b) + P2..5(white-only)
    "crisp":    ("turbo", 14, 5, 14, 0, 0x5),  # ~650ms nav + white-focused polish
}


def build_partial_lut(swap_polarity=False, profile="clean",
                      shake_frames=None, shake_pairs=None,
                      reset_frames=None, white_frames=None, black_frames=None,
                      finish_black=None, keep_black=None, keep_white=None,
                      static_white_clean=False,
                      frames=None, repeats=None, frame_rate_code=None,
                      vgh=0x17, vsh1=0x41, vsh2=0xB0, vsl=0x32, vcom=0x24):
    """Build a 159-byte SSD1680 differential B/W partial LUT tuned for 3-color panels.

    RAM 0x24 polarity matches SSD1680 / EPD_2in66b.c: 1 = white, 0 = black.
    In Display Mode 2, SSD1680 selects LUT0..LUT3 from (OLD=0x26, NEW=0x24):
      LUT0 (0->0, black->black): VSS during main drive, tiny VSH1 edge-hold at end
      LUT1 (0->1, black->white): shake -> white reset (VSL) -> long white drive (VSL) + guard
      LUT2 (1->0, white->black): shake -> white reset (VSL) -> right-aligned VSH1 + finish VSH1
      LUT3 (1->1, white->white): VSS during main drive, short VSL self-clean pulse at end
      LUT4 (VCOM):               DCVCOM (0x00)
    VSH2 (code 11, red-pigment voltage) is never used during partial updates.
    """
    preset = PARTIAL_PROFILES.get(profile, PARTIAL_PROFILES["clean"])
    s_frames = preset[0] if shake_frames is None else max(0, int(shake_frames))
    s_pairs = preset[1] if shake_pairs is None else max(0, int(shake_pairs))
    r_frames = preset[2] if reset_frames is None else max(0, int(reset_frames))
    w_frames = preset[3] if white_frames is None else max(0, int(white_frames))
    b_frames = preset[4] if black_frames is None else max(0, int(black_frames))
    fb_frames = preset[5] if finish_black is None else max(0, int(finish_black))
    kb_frames = preset[6] if keep_black is None else max(0, int(keep_black))
    kw_frames = preset[7] if keep_white is None else max(0, int(keep_white))
    g0_fr = preset[8]
    main_fr = preset[9] if frame_rate_code is None else (frame_rate_code & 0x0F)
    main_fr_byte = ((main_fr & 0x0F) << 4) | (main_fr & 0x0F)

    # Backward compatibility when caller explicitly passes legacy frames/repeats.
    if frames is not None or repeats is not None:
        legacy_total = max(1, (16 if frames is None else int(frames)) * ((2 if repeats is None else int(repeats)) + 1))
        if white_frames is None:
            w_frames = legacy_total
        if black_frames is None:
            b_frames = max(8, legacy_total // 2) if profile != "simple" else legacy_total

    # 2-bit voltage codes: 00 = VSS, 01 = VSH1 (+15V, black), 10 = VSL (-15V, white)
    c_white = 0x01 if swap_polarity else 0x02
    c_black = 0x02 if swap_polarity else 0x01

    def pack_phases(a=0, b=0, c=0, d=0):
        return ((a & 3) << 6) | ((b & 3) << 4) | ((c & 3) << 2) | (d & 3)

    lut = bytearray(159)

    def set_group(group, l1_byte, l2_byte, tp_a=0, tp_b=0, sr_ab=0, tp_c=0, tp_d=0, sr_cd=0, rp=0,
                  l0_byte=0x00, l3_byte=0x00):
        lut[0 + group] = l0_byte   # LUT0 (0->0: black -> black)
        lut[12 + group] = l1_byte  # LUT1 (0->1: black -> white)
        lut[24 + group] = l2_byte  # LUT2 (1->0: white -> black)
        lut[36 + group] = l3_byte  # LUT3 (1->1: white -> white)
        base = 60 + group * 7
        lut[base + 0] = tp_a & 0xFF
        lut[base + 1] = tp_b & 0xFF
        lut[base + 2] = sr_ab & 0xFF
        lut[base + 3] = tp_c & 0xFF
        lut[base + 4] = tp_d & 0xFF
        lut[base + 5] = sr_cd & 0xFF
        lut[base + 6] = rp & 0xFF

    # Group 0: high-frequency bipolar shake to break particle sticking without moving red.
    if s_frames > 0 and s_pairs > 0:
        set_group(
            0,
            pack_phases(c_black, c_white),
            pack_phases(c_white, c_black),
            tp_a=s_frames,
            tp_b=s_frames,
            sr_ab=max(0, s_pairs - 1),
        )

    # Group 1: white-reset pulse for BOTH transitions so red pigment settles to the bottom.
    if r_frames > 0:
        set_group(
            1,
            pack_phases(c_white),
            pack_phases(c_white),
            tp_a=min(255, r_frames),
        )

    # Group 2: RIGHT-ALIGNED main drive so white erase finishes at the same instant as black
    # drive (eliminates trailing -15V white field that previously washed out 1px black text).
    if b_frames <= w_frames:
        set_group(
            2,
            pack_phases(c_white, c_white),
            pack_phases(0, c_black),
            tp_a=min(255, w_frames - b_frames),
            tp_b=min(255, b_frames),
        )
    else:
        set_group(
            2,
            pack_phases(0, c_white),
            pack_phases(c_black, c_black),
            tp_a=min(255, b_frames - w_frames),
            tp_b=min(255, w_frames),
        )

    # Group 3: post-drive black sharpening + white background self-cleaning,
    # followed by a 2-frame VSS discharge/settle phase.
    #   Phase A (min(kw, fb)): VSL on LUT1 & LUT3 (white guard + self-clean) + VSH1 on LUT2 (+ LUT0 if kb)
    #   Phase B (remaining):   finish remaining black/white pulses
    #   Phase C (2f):          VSS discharge
    max_fin = max(fb_frames, kb_frames, kw_frames)
    if max_fin > 0:
        # Build up to 3 sorted duration cutpoints (A, B, C) and VSS in Phase D
        cuts = sorted(set(v for v in (fb_frames, kb_frames, kw_frames) if v > 0))
        while len(cuts) < 3:
            cuts.append(cuts[-1])
        t0, t1, t2 = cuts[0], cuts[1] - cuts[0], cuts[2] - cuts[1]
        l0_a = c_black if kb_frames >= cuts[0] else 0
        l0_b = c_black if t1 > 0 and kb_frames >= cuts[1] else 0
        l0_c = c_black if t2 > 0 and kb_frames >= cuts[2] else 0
        l1_a = c_white if kw_frames >= cuts[0] else 0
        l1_b = c_white if t1 > 0 and kw_frames >= cuts[1] else 0
        l1_c = c_white if t2 > 0 and kw_frames >= cuts[2] else 0
        l2_a = c_black if fb_frames >= cuts[0] else 0
        l2_b = c_black if t1 > 0 and fb_frames >= cuts[1] else 0
        l2_c = c_black if t2 > 0 and fb_frames >= cuts[2] else 0
        # Keep LUT3 (unchanged white->white) at 0V by default so stationary 1px black text
        # is never washed out by lateral -15V fringing from neighboring unchanged white!
        l3_a = l1_a if static_white_clean else 0
        l3_b = l1_b if static_white_clean else 0
        l3_c = l1_c if static_white_clean else 0
        set_group(
            3,
            pack_phases(l1_a, l1_b, l1_c, 0),
            pack_phases(l2_a, l2_b, l2_c, 0),
            tp_a=min(255, t0),
            tp_b=min(255, t1),
            tp_c=min(255, t2),
            tp_d=2,
            l0_byte=pack_phases(l0_a, l0_b, l0_c, 0),
            l3_byte=pack_phases(l3_a, l3_b, l3_c, 0),
        )
    else:
        set_group(3, 0x00, 0x00, tp_a=2)

    # Frame rate codes FR[0..11]: Group 0 fast (g0_fr), others main_fr.
    for i in range(144, 150):
        lut[i] = main_fr_byte
    if s_frames > 0 and s_pairs > 0:
        lut[144] = ((g0_fr & 0x0F) << 4) | (main_fr & 0x0F)

    # Trailing 6 register bytes (NOT sent to 0x32; sent to 0x3F, 0x03, 0x04, 0x2C)
    lut[153] = 0x22             # 0x3F EOPT
    lut[154] = vgh & 0xFF       # 0x03 Gate driving voltage (VGH)
    lut[155] = vsh1 & 0xFF      # 0x04 Source voltage VSH1 (+15V)
    lut[156] = vsh2 & 0xFF      # 0x04 Source voltage VSH2 (unused in partial LUT)
    lut[157] = vsl & 0xFF       # 0x04 Source voltage VSL (-15V)
    lut[158] = vcom & 0xFF      # 0x2C VCOM register
    return bytes(lut)


def build_polish_lut(swap_polarity=False, white_frames=18, black_frames=6,
                     frame_rate_code=0x5, vgh=0x17, vsh1=0x41, vsh2=0xB0,
                     vsl=0x32, vcom=0x24):
    """Build a short, flash-free SSD1680 polish LUT (~0.24s) to reinforce newly changed pixels.

    Used with 0x26 = displayed ^ unpolished_mask and 0x24 = displayed:
      LUT0 (0->0, untouched black): VSS (0V) - zero wear / zero red drift
      LUT3 (1->1, untouched white): VSS (0V) - zero flicker
      LUT1 (0->1, newly-erased white): VSL (-15V) scrubs faint ghosting into pure white
      LUT2 (1->0, newly-drawn black):  VSH1 (+15V) deepens black into crisp dark ink
    Both pulses are right-aligned and end with a 2-frame VSS discharge.
    """
    w_frames = max(0, min(255, int(white_frames)))
    b_frames = max(0, min(255, int(black_frames)))
    c_white = 0x01 if swap_polarity else 0x02
    c_black = 0x02 if swap_polarity else 0x01

    def pack_phases(a=0, b=0, c=0, d=0):
        return ((a & 3) << 6) | ((b & 3) << 4) | ((c & 3) << 2) | (d & 3)

    lut = bytearray(159)
    if b_frames <= w_frames:
        tp_a = w_frames - b_frames
        tp_b = b_frames
        l1 = pack_phases(c_white if tp_a > 0 else 0, c_white if tp_b > 0 else 0, 0, 0)
        l2 = pack_phases(0, c_black if tp_b > 0 else 0, 0, 0)
    else:
        tp_a = b_frames - w_frames
        tp_b = w_frames
        l1 = pack_phases(0, c_white if tp_b > 0 else 0, 0, 0)
        l2 = pack_phases(c_black if tp_a > 0 else 0, c_black if tp_b > 0 else 0, 0, 0)

    # Group 0: right-aligned white scrub + black deepen, then 2-frame VSS settle
    lut[0] = 0x00   # LUT0 (untouched black -> 0V)
    lut[12] = l1    # LUT1 (newly-erased white -> VSL)
    lut[24] = l2    # LUT2 (newly-drawn black -> VSH1)
    lut[36] = 0x00  # LUT3 (untouched white -> 0V)
    lut[60] = tp_a
    lut[61] = tp_b
    lut[62] = 0
    lut[63] = 2     # 2f VSS discharge
    lut[64] = 0
    lut[65] = 0
    lut[66] = 0

    fr_byte = ((frame_rate_code & 0x0F) << 4) | (frame_rate_code & 0x0F)
    for i in range(144, 150):
        lut[i] = fr_byte

    lut[153] = 0x22
    lut[154] = vgh & 0xFF
    lut[155] = vsh1 & 0xFF
    lut[156] = vsh2 & 0xFF
    lut[157] = vsl & 0xFF
    lut[158] = vcom & 0xFF
    return bytes(lut)


_FR_HZ = (10.0, 20.0, 30.0, 42.0, 55.0, 82.0, 100.0, 125.0)


def lut_duration_ms(lut):
    """Calculate exact SSD1680 waveform duration in milliseconds from a 159-byte LUT."""
    total_s = 0.0
    for group in range(12):
        base = 60 + group * 7
        tp_a = lut[base]
        tp_b = lut[base + 1]
        sr_ab = lut[base + 2]
        tp_c = lut[base + 3]
        tp_d = lut[base + 4]
        sr_cd = lut[base + 5]
        rp = lut[base + 6]
        frames = ((tp_a + tp_b) * (sr_ab + 1) + (tp_c + tp_d) * (sr_cd + 1)) * (rp + 1)
        if frames == 0:
            continue
        fr_byte = lut[144 + (group >> 1)]
        fr_code = (fr_byte >> (4 if (group & 1) == 0 else 0)) & 0x07
        total_s += frames / _FR_HZ[fr_code]
    return int(total_s * 1000.0 + 0.5)


WF_PARTIAL_2IN66 = build_partial_lut()

_viper_erases_baked = None
_viper_commit_partial = None
_viper_invert_copy = None
_viper_mark_unpolished = None
_viper_pack_rect = None
_viper_pack_rect_xor = None
_viper_fill = None

if micropython is not None:
    @micropython.viper
    def _viper_erases_baked(baked: ptr8, old_b: ptr8, new_b: ptr8,
                            bytes_per_row: int, start_byte: int, row_bytes: int,
                            y0: int, y1: int) -> int:
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            end = offset + row_bytes
            i = offset
            while i < end:
                if baked[i] & (old_b[i] ^ 0xFF) & new_b[i]:
                    return 1
                i += 1
        return 0

    @micropython.viper
    def _viper_commit_partial(baked: ptr8, old_b: ptr8, new_b: ptr8,
                              bytes_per_row: int, start_byte: int, row_bytes: int,
                              y0: int, y1: int):
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            end = offset + row_bytes
            i = offset
            while i < end:
                nv = new_b[i]
                changed = old_b[i] ^ nv
                if changed:
                    baked[i] = baked[i] & (changed ^ 0xFF)
                    old_b[i] = nv
                i += 1

    @micropython.viper
    def _viper_mark_unpolished(unpolished: ptr8, old_b: ptr8, new_b: ptr8,
                               bytes_per_row: int, start_byte: int, row_bytes: int,
                               y0: int, y1: int) -> int:
        any_changed = 0
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            end = offset + row_bytes
            i = offset
            while i < end:
                changed = old_b[i] ^ new_b[i]
                if changed:
                    unpolished[i] = unpolished[i] | changed
                    any_changed = 1
                i += 1
        return any_changed

    @micropython.viper
    def _viper_invert_copy(src: ptr8, dst: ptr8, length: int):
        i = 0
        while i < length:
            dst[i] = src[i] ^ 0xFF
            i += 1

    @micropython.viper
    def _viper_pack_rect(src: ptr8, dst: ptr8, bytes_per_row: int,
                         start_byte: int, row_bytes: int, y0: int, y1: int):
        out = 0
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            end = offset + row_bytes
            i = offset
            while i < end:
                dst[out] = src[i]
                out += 1
                i += 1

    @micropython.viper
    def _viper_pack_rect_xor(src: ptr8, mask: ptr8, dst: ptr8, bytes_per_row: int,
                             start_byte: int, row_bytes: int, y0: int, y1: int):
        out = 0
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            end = offset + row_bytes
            i = offset
            while i < end:
                dst[out] = src[i] ^ mask[i]
                out += 1
                i += 1

    @micropython.viper
    def _viper_fill(dst: ptr8, value: int, length: int):
        i = 0
        while i < length:
            dst[i] = value
            i += 1


class EPD_2in66_B:
    def __init__(self, partial_swap_polarity=False, partial_profile="clean",
                 partial_frames=None, partial_repeats=None,
                 spi_baudrate=20_000_000, keep_analog_in_partial=False,
                 adaptive_partial=False, baked_erase_profile="fast",
                 fresh_partial_profile="snap", vgh=0x17, vsh1=0x41, vsh2=0xB0,
                 vsl=0x32, vcom=0x24, speed_preset="turbo260",
                 polish_white_frames=None, polish_black_frames=None,
                 polish2_white_frames=None, polish2_black_frames=None,
                 polish_max_passes=5, static_resharpen_every=4, border="hiz"):
        self.reset_pin = Pin(RST_PIN, Pin.OUT)

        self.busy_pin = Pin(BUSY_PIN, Pin.IN, Pin.PULL_UP)
        self.cs_pin = Pin(CS_PIN, Pin.OUT)
        self.width = EPD_WIDTH
        self.height = EPD_HEIGHT
        self.partial_swap_polarity = partial_swap_polarity
        self.partial_profile = partial_profile
        self.baked_profile = baked_erase_profile
        self.keep_analog_in_partial = keep_analog_in_partial
        self.adaptive_partial = adaptive_partial
        self.vgh = vgh
        self.vsh1 = vsh1
        self.vsh2 = vsh2
        self.vsl = vsl
        self.vcom = vcom
        self.frame_rate_override = None
        self.border_mode = border if border in _BORDER_CODES else "hiz"
        self.border_code = _BORDER_CODES[self.border_mode]
        self.polish_max_passes = max(0, min(5, int(polish_max_passes)))
        self.static_resharpen_every = max(0, int(static_resharpen_every))
        # Per-8px-row activity counter: tracks how many partial updates touched a band
        # so stationary 1px black text gets a gentle +15V re-sharpen ONLY every N updates.
        self._band_activity = bytearray((self.height + 7) // 8)

        self._analog_warm = False
        self._loaded_lut = None
        self._pending_partial = None
        self._pending_is_polish = False
        self._pending_polish_stage = 0
        self._polish_stage = 0
        self.last_partial_kind = partial_profile
        self.last_update_ms = 0
        self._pending_start_ms = 0

        preset = SPEED_PRESETS.get(speed_preset, SPEED_PRESETS["turbo260"])
        self.speed_preset = speed_preset if speed_preset in SPEED_PRESETS else "turbo260"
        self.fresh_profile = fresh_partial_profile if fresh_partial_profile is not None else preset[0]
        self._p1_w = preset[1] if polish_white_frames is None else int(polish_white_frames)
        self._p1_b = preset[2] if polish_black_frames is None else int(polish_black_frames)
        self._p2_w = preset[3] if polish2_white_frames is None else int(polish2_white_frames)
        self._p2_b = preset[4] if polish2_black_frames is None else int(polish2_black_frames)
        self._polish_fr = preset[5]

        self._partial_frames = partial_frames
        self._partial_repeats = partial_repeats
        self._fresh_white_ovr = None
        self._fresh_black_ovr = None
        self._fresh_finish_ovr = None
        self._fresh_keep_w_ovr = None
        self._fresh_keep_b_ovr = None
        self._fresh_reset_ovr = None
        self._rebuild_all_luts()

        self.spi = SPI(1)
        self.spi.init(baudrate=spi_baudrate)
        self.dc_pin = Pin(DC_PIN, Pin.OUT)

        frame_bytes = self.height * self.width // 8
        self.buffer_black = bytearray(frame_bytes)
        self.buffer_red = bytearray(frame_bytes)
        self._tx_buf = bytearray(frame_bytes)
        self._tx_mv = memoryview(self._tx_buf)
        self.imageblack = framebuf.FrameBuffer(self.buffer_black, self.width, self.height, framebuf.MONO_HLSB)
        self.imagered = framebuf.FrameBuffer(self.buffer_red, self.width, self.height, framebuf.MONO_HLSB)
        self.imageblack.fill(0xff)
        self.imagered.fill(0xff)

        # Tracks the B/W frame currently visible on the panel (framebuf polarity: 1=white, 0=black).
        self._displayed_black = bytearray(b'\xff' * frame_bytes)
        # Bitmask of pixels whose black state was laid down by a full 20s refresh (1 = full-baked black).
        # Erasing full-baked black takes a stronger pulse than erasing partial-drawn black.
        self._full_baked_black = bytearray(frame_bytes)
        # Bitmask of pixels flipped during partial updates that have not yet finished polish passes.
        self._unpolished_mask = bytearray(frame_bytes)
        self._unpolished_rect = None
        self._last_partial_rect = None
        self._has_full_frame = False
        self.partial_mode = False
        self.partial_update_count = 0
        self.partial_full_refresh_limit = 5
        self.red_plane_visible = False
        self.init()

    def _rebuild_all_luts(self):
        fr_ovr = self.frame_rate_override
        p_fr = self._polish_fr if fr_ovr is None else fr_ovr
        self.lut = build_partial_lut(
            swap_polarity=self.partial_swap_polarity,
            profile=self.partial_profile,
            frames=self._partial_frames,
            repeats=self._partial_repeats,
            frame_rate_code=fr_ovr,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        self.lut_baked = build_partial_lut(
            swap_polarity=self.partial_swap_polarity,
            profile=self.baked_profile,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        self.lut_fresh = build_partial_lut(
            swap_polarity=self.partial_swap_polarity,
            profile=self.fresh_profile,
            reset_frames=self._fresh_reset_ovr,
            white_frames=self._fresh_white_ovr,
            black_frames=self._fresh_black_ovr,
            finish_black=self._fresh_finish_ovr,
            keep_black=self._fresh_keep_b_ovr,
            keep_white=self._fresh_keep_w_ovr,
            frame_rate_code=fr_ovr,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        self.lut_polish = build_polish_lut(
            swap_polarity=self.partial_swap_polarity,
            white_frames=self._p1_w,
            black_frames=self._p1_b,
            frame_rate_code=p_fr,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        self.lut_polish2 = build_polish_lut(
            swap_polarity=self.partial_swap_polarity,
            white_frames=self._p2_w,
            black_frames=self._p2_b,
            frame_rate_code=p_fr,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        self._loaded_lut = None

    def apply_speed_preset(self, name):
        """Switch paired fresh + 2-stage polish preset ('turbo260', 'balanced', 'crisp')."""
        if name not in SPEED_PRESETS:
            raise ValueError("Unknown speed preset: " + str(name))
        preset = SPEED_PRESETS[name]
        self.speed_preset = name
        self.fresh_profile = preset[0]
        self._p1_w, self._p1_b = preset[1], preset[2]
        self._p2_w, self._p2_b = preset[3], preset[4]
        self._polish_fr = preset[5]
        self.frame_rate_override = None
        self._fresh_white_ovr = None
        self._fresh_black_ovr = None
        self._fresh_finish_ovr = None
        self._fresh_keep_w_ovr = None
        self._fresh_keep_b_ovr = None
        self._fresh_reset_ovr = None
        self._rebuild_all_luts()

    def set_fresh_pulses(self, white_frames=None, black_frames=None,
                         finish_black=None, keep_white=None,
                         keep_black=None, reset_frames=None):
        """Apply calibrated pulse lengths directly to the active fresh LUT."""
        if white_frames is not None:
            self._fresh_white_ovr = max(4, int(white_frames))
        if black_frames is not None:
            self._fresh_black_ovr = max(4, int(black_frames))
        if finish_black is not None:
            self._fresh_finish_ovr = max(0, int(finish_black))
        if keep_white is not None:
            self._fresh_keep_w_ovr = max(0, int(keep_white))
        if keep_black is not None:
            self._fresh_keep_b_ovr = max(0, int(keep_black))
        if reset_frames is not None:
            self._fresh_reset_ovr = max(0, int(reset_frames))
        self._rebuild_all_luts()

    def set_voltages(self, vsh1=None, vsl=None, vcom=None, vgh=None):
        """Live-update SSD1680 source/VCOM voltages and rebuild all active LUTs."""
        if vsh1 is not None:
            self.vsh1 = int(vsh1) & 0xFF
        if vsl is not None:
            self.vsl = int(vsl) & 0xFF
        if vcom is not None:
            self.vcom = int(vcom) & 0xFF
        if vgh is not None:
            self.vgh = int(vgh) & 0xFF
        self._rebuild_all_luts()

    def estimate_partial_ms(self):
        """Return estimated active partial refresh duration (ms) for current LUT."""
        lut = self.lut_fresh if self.adaptive_partial else self.lut
        return lut_duration_ms(lut)

    def estimate_polish_ms(self):
        """Return (pass1_ms, total_polish_ms) for current polish_max_passes setting."""
        n = self.polish_max_passes
        if n <= 0:
            return (0, 0)
        p1 = lut_duration_ms(self.lut_polish)
        p2 = lut_duration_ms(self.lut_polish2) if n > 1 else 0
        return (p1, p1 + p2 * (n - 1))

    def set_frame_rate(self, fr_code):
        """Override main frame rate code (0x4..0x7, or None for preset default)."""
        self.frame_rate_override = None if fr_code is None else (int(fr_code) & 0x07)
        self._rebuild_all_luts()

    def _build_border_only_lut(self, frames, frame_rate_code=0x4):
        """Build a 0V-pixel LUT (LUT0..LUT3 = VSS) that drives ONLY the 0x3C VBD border."""
        lut = bytearray(159)
        lut[60] = max(1, min(255, int(frames)))
        lut[61] = 2  # settle
        fr_byte = ((frame_rate_code & 0x0F) << 4) | (frame_rate_code & 0x0F)
        for i in range(144, 150):
            lut[i] = fr_byte
        lut[153] = 0x22
        lut[154] = self.vgh & 0xFF
        lut[155] = self.vsh1 & 0xFF
        lut[156] = self.vsh2 & 0xFF
        lut[157] = self.vsl & 0xFF
        lut[158] = self.vcom & 0xFF
        return bytes(lut)

    def drive_border(self, mode):
        """Reset & drive ONLY the bezel border (0x3C) to white/black/red, then hold Hi-Z.

        Main display pixels receive 0V (untouched) while the bezel electrode gets a
        clean white reset followed by the target color drive (including a longer +5V
        pulse for red), then parks at Hi-Z (0x80) so partial updates never flicker it.
        """
        if mode not in _BORDER_CODES:
            raise ValueError("Border must be one of: hiz, white, black, red")
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        self.border_mode = mode
        self.border_code = 0x80  # keep Hi-Z during subsequent partial updates
        if mode == "hiz" or not self._has_full_frame:
            if self._analog_warm:
                self.send_command(0x3C)
                self.send_data(0x80)
            return

        reset_lut = self._build_border_only_lut(32, frame_rate_code=0x4)  # ~0.58s white clear
        if not self.partial_mode or not (self.keep_analog_in_partial and self._analog_warm):
            self._prepare_partial_controller(lut=reset_lut)
            self.partial_mode = True
        else:
            self.set_lut(reset_lut)

        # Step 1: Reset bezel to clean white first (clears prior black/red border pigment)
        self.send_command(0x3C)
        self.send_data(_BORDER_CODES["white"])
        self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG)

        # Step 2: Drive target bezel color cleanly
        if mode == "white":
            utime.sleep_ms(60)
            lock_lut = self._build_border_only_lut(24, frame_rate_code=0x4)  # ~0.44s white lock
            self.set_lut(lock_lut)
            self.send_command(0x3C)
            self.send_data(_BORDER_CODES["white"])
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2)
        elif mode == "black":
            # Keep +15V pulse compact (~270ms @ FR4) so Black rises cleanly without lifting Red!
            blk_lut = self._build_border_only_lut(15, frame_rate_code=0x4)
            self.set_lut(blk_lut)
            self.send_command(0x3C)
            self.send_data(_BORDER_CODES["black"])
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2)
        elif mode == "red":
            # Physics-optimized Red bezel drive:
            #   1) Black pre-lift (+15V, ~0.55s) clears White cap downward & lifts Red partway
            #   2) Brief White drop (-15V, ~0.22s) drops fast Black while heavy Red lags high
            #   3) VSH2 Red drive (+5V, ~1.15s) raises ONLY Red (V_th_R < 5V < V_th_B) to top!
            pre_blk = self._build_border_only_lut(30, frame_rate_code=0x4)
            self.set_lut(pre_blk)
            self.send_command(0x3C)
            self.send_data(_BORDER_CODES["black"])
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG)

            drop_w = self._build_border_only_lut(12, frame_rate_code=0x4)
            self.set_lut(drop_w)
            self.send_command(0x3C)
            self.send_data(_BORDER_CODES["white"])
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG)

            red_lut = self._build_border_only_lut(64, frame_rate_code=0x4)
            self.set_lut(red_lut)
            self.send_command(0x3C)
            self.send_data(_BORDER_CODES["red"])
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2)

        # Step 3: Park bezel at Hi-Z (0x80) so normal partial updates never flicker or erase it
        self.send_command(0x3C)
        self.send_data(0x80)
        self._analog_warm = bool(self.keep_analog_in_partial)
        self._loaded_lut = None

    def set_border(self, mode, apply_now=True):
        """Set bezel border color ('hiz', 'white', 'black', 'red') with clean border drive."""
        if apply_now:
            self.drive_border(mode)
        else:
            if mode not in _BORDER_CODES:
                raise ValueError("Border must be one of: hiz, white, black, red")
            self.border_mode = mode
            self.border_code = 0x80

    def reset_defaults(self):
        """Restore factory-tuned Dark+1 speed preset, voltages, clean white border, and 5x polish."""
        self.vgh = 0x17
        self.vsh1 = 0x41
        self.vsh2 = 0xB0
        self.vsl = 0x32
        self.vcom = 0x24
        self.polish_max_passes = 5
        self.apply_speed_preset("turbo260")
        if self._has_full_frame and self.border_mode != "hiz":
            self.drive_border("white")
        self.border_mode = "hiz"
        self.border_code = 0x80

    def set_partial_waveform(self, swap_polarity=False, profile="clean",
                             shake_frames=None, shake_pairs=None,
                             reset_frames=None, white_frames=None, black_frames=None,
                             finish_black=None, keep_black=None, keep_white=None,
                             frames=None, repeats=None, frame_rate_code=None,
                             vgh=0x17, vsh1=0x41, vsh2=0xB0, vsl=0x32, vcom=0x24):
        """Rebuild the partial LUT at runtime (handy for bench tuning on real hardware)."""
        self.partial_swap_polarity = swap_polarity
        self.partial_profile = profile
        self._loaded_lut = None
        self.lut = build_partial_lut(
            swap_polarity=swap_polarity,
            profile=profile,
            shake_frames=shake_frames,
            shake_pairs=shake_pairs,
            reset_frames=reset_frames,
            white_frames=white_frames,
            black_frames=black_frames,
            finish_black=finish_black,
            keep_black=keep_black,
            keep_white=keep_white,
            frames=frames,
            repeats=repeats,
            frame_rate_code=frame_rate_code,
            vgh=vgh,
            vsh1=vsh1,
            vsh2=vsh2,
            vsl=vsl,
            vcom=vcom,
        )

    def configure_adaptive_waveforms(self, baked_profile="fast", fresh_profile="fresh",
                                     swap_polarity=None, vcom=0x24):
        """Configure the two LUTs used when adaptive_partial=True."""
        if swap_polarity is None:
            swap_polarity = self.partial_swap_polarity
        self.lut_baked = build_partial_lut(swap_polarity=swap_polarity, profile=baked_profile, vcom=vcom)
        self.lut_fresh = build_partial_lut(swap_polarity=swap_polarity, profile=fresh_profile, vcom=vcom)
        self._loaded_lut = None

    def digital_write(self, pin, value):
        pin.value(value)

    def digital_read(self, pin):
        return pin.value()

    def delay_ms(self, delaytime):
        utime.sleep(delaytime / 1000.0)

    def spi_writebyte(self, data):
        self.spi.write(bytearray(data))

    def module_exit(self):
        self.digital_write(self.reset_pin, 0)

    # Hardware reset (full)
    def reset(self):
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(50)
        self.digital_write(self.reset_pin, 0)
        self.delay_ms(2)
        self.digital_write(self.reset_pin, 1)
        self.delay_ms(50)

    # Short hardware reset pulse used before partial refresh (preserves controller SRAM)
    def _reset_pulse(self):
        self.digital_write(self.reset_pin, 0)
        utime.sleep_ms(1)
        self.digital_write(self.reset_pin, 1)
        utime.sleep_ms(2)

    def send_command(self, command):
        self.digital_write(self.dc_pin, 0)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([command])
        self.digital_write(self.cs_pin, 1)

    def send_data(self, data):
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        self.spi_writebyte([data])
        self.digital_write(self.cs_pin, 1)

    def send_data1(self, buf):
        self.digital_write(self.dc_pin, 1)
        self.digital_write(self.cs_pin, 0)
        self.spi.write(buf if isinstance(buf, (bytes, bytearray, memoryview)) else bytearray(buf))
        self.digital_write(self.cs_pin, 1)

    def SetWindow(self, x_start, y_start, x_end, y_end):
        self.send_command(0x44)
        self.send_data((x_start >> 3) & 0x1f)
        self.send_data((x_end >> 3) & 0x1f)

        self.send_command(0x45)
        self.send_data(y_start & 0xff)
        self.send_data((y_start & 0x100) >> 8)
        self.send_data(y_end & 0xff)
        self.send_data((y_end & 0x100) >> 8)

    def SetCursor(self, x_start, y_start):
        self.send_command(0x4E)
        self.send_data(x_start & 0x1f)

        self.send_command(0x4F)
        self.send_data(y_start & 0xff)
        self.send_data((y_start & 0x100) >> 8)

    def ReadBusy(self, timeout_ms=30000):
        utime.sleep_ms(1)
        start = utime.ticks_ms()
        while self.busy_pin.value() == 1:      # 0: idle, 1: busy
            if utime.ticks_diff(utime.ticks_ms(), start) > timeout_ms:
                raise RuntimeError('e-Paper busy timeout')
            utime.sleep_ms(1)

    def TurnOnDisplay(self, option=_UPDATE_FULL_OTP):
        self.send_command(0x22)
        self.send_data(option)
        self.send_command(0x20)
        self.ReadBusy()

    def set_lut(self, lut):
        """Program SSD1680 153-byte LUT (0x32) plus voltage & option registers."""
        self.send_command(0x32)
        self.send_data1(lut[:153])
        self.ReadBusy()

        self.send_command(0x3F)  # EOPT
        self.send_data(lut[153])
        self.send_command(0x03)  # Gate driving voltage (VGH)
        self.send_data(lut[154])
        self.send_command(0x04)  # Source driving voltage (VSH1, VSH2, VSL)
        self.send_data(lut[155])
        self.send_data(lut[156])
        self.send_data(lut[157])
        self.send_command(0x2C)  # VCOM
        self.send_data(lut[158])

    def _configure_panel_geometry(self):
        self.send_command(0x01)  # Driver Output Control: MUX = height - 1
        self.send_data((self.height - 1) & 0xFF)
        self.send_data(((self.height - 1) >> 8) & 0x01)
        self.send_data(0x00)

        self.send_command(0x11)  # Data Entry Mode: X+, Y+
        self.send_data(0x03)

        self.send_command(0x21)  # Display Update Control 1: Normal RAM, Source S8..S167
        self.send_data(0x00)
        self.send_data(0x80)

        self.send_command(0x18)  # Internal temperature sensor
        self.send_data(0x80)

    def _write_plane(self, command, source, x0, y0, x1, y1, invert=False):
        bytes_per_row = self.width // 8
        start_byte = x0 // 8
        row_bytes = (x1 - x0) // 8
        self.SetWindow(x0, y0, x1 - 1, y1 - 1)
        self.SetCursor(start_byte, y0)
        self.send_command(command)

        if start_byte == 0 and row_bytes == bytes_per_row and y0 == 0 and y1 == self.height:
            if not invert:
                self.send_data1(source)
                return
            if _viper_invert_copy is not None:
                _viper_invert_copy(source, self._tx_buf, len(source))
                self.send_data1(self._tx_buf)
                return
            payload = self._tx_buf
            for idx, value in enumerate(source):
                payload[idx] = (~value) & 0xFF
            self.send_data1(payload)
            return

        total = (y1 - y0) * row_bytes
        if not invert and _viper_pack_rect is not None:
            _viper_pack_rect(source, self._tx_buf, bytes_per_row, start_byte, row_bytes, y0, y1)
            self.send_data1(self._tx_mv[:total])
            return

        payload = self._tx_buf
        out_index = 0
        if not invert:
            for row in range(y0, y1):
                offset = row * bytes_per_row + start_byte
                payload[out_index:out_index + row_bytes] = source[offset:offset + row_bytes]
                out_index += row_bytes
        else:
            for row in range(y0, y1):
                offset = row * bytes_per_row + start_byte
                for column in range(row_bytes):
                    payload[out_index] = (~source[offset + column]) & 0xFF
                    out_index += 1
        self.send_data1(self._tx_mv[:total])

    def _prepare_partial_controller(self, lut=None):
        """Wake controller analog rails and load the custom partial LUT without drawing."""
        active_lut = self.lut if lut is None else lut
        self._reset_pulse()
        self.ReadBusy()
        self._configure_panel_geometry()
        self.set_lut(active_lut)

        self.send_command(0x37)
        self.send_data1(_DISPLAY_OPTION_PARTIAL)

        self.send_command(0x3C)  # Border waveform (default Hi-Z 0x80)
        self.send_data(self.border_code)

        # Enable clock + analog ONLY (0xC0); do not trigger a display refresh here.
        self.TurnOnDisplay(_UPDATE_PREPARE_ANALOG)
        self._analog_warm = True
        self._loaded_lut = active_lut

    def _window_erases_baked_black(self, x0, y0, x1, y1):
        """Return True if any full-refresh-baked black pixel in the window turns white."""
        bytes_per_row = self.width // 8
        start_byte = x0 // 8
        row_bytes = (x1 - x0) // 8
        if _viper_erases_baked is not None:
            return bool(_viper_erases_baked(
                self._full_baked_black, self._displayed_black, self.buffer_black,
                bytes_per_row, start_byte, row_bytes, y0, y1
            ))
        baked = self._full_baked_black
        old_b = self._displayed_black
        new_b = self.buffer_black
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            for col in range(row_bytes):
                idx = offset + col
                if baked[idx] & (~old_b[idx]) & new_b[idx]:
                    return True
        return False

    def is_busy(self):
        """Non-blocking check: True while the SSD1680 controller is actively driving the panel."""
        return self.busy_pin.value() == 1

    def configure_polish_waveform(self, white_frames=14, black_frames=7,
                                  white2_frames=14, black2_frames=3,
                                  frame_rate_code=0x6, swap_polarity=None, vcom=None):
        """Configure the 1- or 2-stage post-partial polish LUTs."""
        if swap_polarity is not None:
            self.partial_swap_polarity = swap_polarity
        if vcom is not None:
            self.vcom = int(vcom) & 0xFF
        self._p1_w, self._p1_b = int(white_frames), int(black_frames)
        self._p2_w, self._p2_b = int(white2_frames), int(black2_frames)
        self._polish_fr = int(frame_rate_code) & 0x07
        self._rebuild_all_luts()

    def _write_plane_xor(self, command, source, mask, x0, y0, x1, y1, resharpen_bands=None):
        bytes_per_row = self.width // 8
        start_byte = x0 // 8
        row_bytes = (x1 - x0) // 8
        self.SetWindow(x0, y0, x1 - 1, y1 - 1)
        self.SetCursor(start_byte, y0)
        self.send_command(command)

        total = (y1 - y0) * row_bytes
        if resharpen_bands is None and _viper_pack_rect_xor is not None:
            _viper_pack_rect_xor(source, mask, self._tx_buf, bytes_per_row, start_byte, row_bytes, y0, y1)
            self.send_data1(self._tx_mv[:total])
            return

        payload = self._tx_buf
        out_index = 0
        if resharpen_bands is None:
            for row in range(y0, y1):
                offset = row * bytes_per_row + start_byte
                for col in range(row_bytes):
                    idx = offset + col
                    payload[out_index] = source[idx] ^ mask[idx]
                    out_index += 1
        else:
            # In heavily-active bands, also flip stationary BLACK bits (~source[idx]) in 0x26
            # so they hit LUT2 (+15V) ONCE during Polish Pass 1 to stay razor-sharp!
            for row in range(y0, y1):
                offset = row * bytes_per_row + start_byte
                resharpen = resharpen_bands[row >> 3]
                if resharpen:
                    for col in range(row_bytes):
                        idx = offset + col
                        s = source[idx]
                        m = mask[idx] | ((~s) & 0xFF)
                        payload[out_index] = s ^ m
                        out_index += 1
                else:
                    for col in range(row_bytes):
                        idx = offset + col
                        payload[out_index] = source[idx] ^ mask[idx]
                        out_index += 1
        self.send_data1(self._tx_mv[:total])

    def _clear_unpolished_rect(self, x0, y0, x1, y1):
        bytes_per_row = self.width // 8
        start_byte = x0 // 8
        row_bytes = (x1 - x0) // 8
        zeros = bytes(row_bytes)
        mask = self._unpolished_mask
        for row in range(y0, y1):
            offset = row * bytes_per_row + start_byte
            mask[offset:offset + row_bytes] = zeros

    def _expand_unpolished_rect(self, x0, y0, x1, y1):
        if self._unpolished_rect is None:
            self._unpolished_rect = (x0, y0, x1, y1)
        else:
            ux0, uy0, ux1, uy1 = self._unpolished_rect
            self._unpolished_rect = (min(ux0, x0), min(uy0, y0), max(ux1, x1), max(uy1, y1))

    def pending_polish_pass(self):
        """Return next polish pass number (1 or 2), or 0 if no polish is pending."""
        if (
            self.polish_max_passes <= 0
            or self._polish_stage <= 0
            or self._polish_stage > self.polish_max_passes
            or self._unpolished_rect is None
            or not self._has_full_frame
            or self.red_plane_visible
        ):
            return 0
        return self._polish_stage

    def needs_polish(self):
        """Return True if newly changed partial pixels are waiting for a polish pass."""
        return self.pending_polish_pass() > 0

    def finish_partial(self, wait=True):
        """Finalize a non-blocking start_partial() or start_polish() once idle."""
        if self._pending_partial is None:
            return True
        if wait:
            self.ReadBusy()
        elif self.is_busy():
            return False

        x0, y0, x1, y1 = self._pending_partial
        is_polish = self._pending_is_polish
        stage = self._pending_polish_stage
        self._pending_partial = None
        self._pending_is_polish = False
        self._pending_polish_stage = 0
        if self._pending_start_ms:
            self.last_update_ms = utime.ticks_diff(utime.ticks_ms(), self._pending_start_ms)
            self._pending_start_ms = 0

        if is_polish:
            self._last_partial_rect = (x0, y0, x1, y1)
            if stage < self.polish_max_passes:
                self._polish_stage = stage + 1
            else:
                self._clear_unpolished_rect(x0, y0, x1, y1)
                self._unpolished_rect = None
                self._polish_stage = 0
            return True

        bytes_per_row = self.width // 8
        start_byte = x0 // 8
        row_bytes = (x1 - x0) // 8
        if _viper_mark_unpolished is not None and _viper_commit_partial is not None:
            any_changed = _viper_mark_unpolished(
                self._unpolished_mask, self._displayed_black, self.buffer_black,
                bytes_per_row, start_byte, row_bytes, y0, y1
            )
            _viper_commit_partial(
                self._full_baked_black, self._displayed_black, self.buffer_black,
                bytes_per_row, start_byte, row_bytes, y0, y1
            )
        else:
            any_changed = 0
            baked = self._full_baked_black
            unpol = self._unpolished_mask
            old_b = self._displayed_black
            new_b = self.buffer_black
            for row in range(y0, y1):
                offset = row * bytes_per_row + start_byte
                for col in range(row_bytes):
                    idx = offset + col
                    changed = old_b[idx] ^ new_b[idx]
                    if changed:
                        baked[idx] &= (~changed) & 0xFF
                        unpol[idx] |= changed
                        old_b[idx] = new_b[idx]
                        any_changed = 1
        if any_changed:
            self._expand_unpolished_rect(x0, y0, x1, y1)
            if self.static_resharpen_every > 0:
                b0 = y0 >> 3
                b1 = min(len(self._band_activity), ((y1 + 7) >> 3))
                for b in range(b0, b1):
                    v = self._band_activity[b]
                    if v < 250:
                        self._band_activity[b] = v + 1
            if self.polish_max_passes > 0:
                self._polish_stage = 1
        self._last_partial_rect = (x0, y0, x1, y1)

        self.partial_update_count += 1
        if self.partial_full_refresh_limit and self.partial_update_count >= self.partial_full_refresh_limit:
            self.display()
        return True

    def start_polish(self, pass_num=None):
        """Non-blocking flash-free polish pass (~0.16s) over newly changed pixels only."""
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        stage = self.pending_polish_pass() if pass_num is None else int(pass_num)
        if stage <= 0 or self._unpolished_rect is None or not self._has_full_frame or self.red_plane_visible:
            return False

        x0, y0, x1, y1 = self._unpolished_rect
        # Pass 1 sharpens black + scrubs white; Passes 2..5 use white-only lut_polish2 (zero red!)
        active_lut = self.lut_polish if stage == 1 else self.lut_polish2
        self.last_partial_kind = "POLISH" + str(stage)

        is_full_rect = (x0 == 0 and y0 == 0 and x1 == self.width and y1 == self.height)
        if not self.partial_mode:
            self.init_partial(lut=active_lut, sync_ram=not is_full_rect)
        else:
            if not (self.keep_analog_in_partial and self._analog_warm):
                self._prepare_partial_controller(lut=active_lut)
            elif self._loaded_lut is not active_lut:
                self.set_lut(active_lut)
                self._loaded_lut = active_lut
            if self._last_partial_rect is not None:
                px0, py0, px1, py1 = self._last_partial_rect
                if not (px0 >= x0 and py0 >= y0 and px1 <= x1 and py1 <= y1):
                    self._write_plane(0x26, self._displayed_black, px0, py0, px1, py1, invert=False)
                    self._write_plane(0x24, self._displayed_black, px0, py0, px1, py1, invert=False)

        # On Pass 1 only, gently re-sharpen stationary 1px black text in heavily-active bands
        resharpen_flags = None
        if stage == 1 and self.static_resharpen_every > 0:
            b0 = y0 >> 3
            b1 = min(len(self._band_activity), ((y1 + 7) >> 3))
            thresh = self.static_resharpen_every
            need_any = False
            for b in range(b0, b1):
                if self._band_activity[b] >= thresh:
                    need_any = True
                    break
            if need_any:
                resharpen_flags = bytearray(len(self._band_activity))
                for b in range(b0, b1):
                    if self._band_activity[b] >= thresh:
                        resharpen_flags[b] = 1
                        self._band_activity[b] = 0

        self._write_plane_xor(
            0x26, self._displayed_black, self._unpolished_mask, x0, y0, x1, y1,
            resharpen_bands=resharpen_flags,
        )
        self._write_plane(0x24, self._displayed_black, x0, y0, x1, y1, invert=False)

        option = _UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2
        self._analog_warm = bool(self.keep_analog_in_partial)
        self.send_command(0x22)
        self.send_data(option)
        self.send_command(0x20)
        self._pending_partial = (x0, y0, x1, y1)
        self._pending_is_polish = True
        self._pending_polish_stage = stage
        self._pending_start_ms = utime.ticks_ms()
        return True

    def polish(self, pass_num=None):
        """Blocking wrapper over start_polish() + finish_partial()."""
        if self.start_polish(pass_num=pass_num):
            self.finish_partial(wait=True)
            return True
        return False

    def start_partial(self, x, y, width, height):
        """Non-blocking partial refresh: uploads RAM and triggers 0x20, then returns immediately.

        While is_busy() is True, the caller (or Core 0 in dual-core mode) can continue
        polling buttons, coalescing rapid key presses, or preparing the next frame.
        Call finish_partial() (or the next start_partial/display) once idle.
        """
        if self._pending_partial is not None:
            self.finish_partial(wait=True)

        # Prevent pixels that already received Polish Pass 1 from ever receiving Pass 1 again
        if self._polish_stage >= 2 and self._unpolished_rect is not None:
            ux0, uy0, ux1, uy1 = self._unpolished_rect
            self._clear_unpolished_rect(ux0, uy0, ux1, uy1)
            self._unpolished_rect = None
            self._polish_stage = 0

        if not self._has_full_frame:
            self.display()
            return False

        x0 = max(0, (x // 8) * 8)
        y0 = max(0, y)
        x1 = min(self.width, ((x + width + 7) // 8) * 8)
        y1 = min(self.height, y + height)
        if x0 >= x1 or y0 >= y1:
            return False

        if self.adaptive_partial:
            if self._window_erases_baked_black(x0, y0, x1, y1):
                active_lut = self.lut_baked
                self.last_partial_kind = "BAKED"
            else:
                active_lut = self.lut_fresh
                self.last_partial_kind = "FRESH"
        else:
            active_lut = self.lut
            self.last_partial_kind = self.partial_profile

        is_full_rect = (x0 == 0 and y0 == 0 and x1 == self.width and y1 == self.height)
        if not self.partial_mode:
            self.init_partial(lut=active_lut, sync_ram=not is_full_rect)
        else:
            if not (self.keep_analog_in_partial and self._analog_warm):
                self._prepare_partial_controller(lut=active_lut)
            elif self._loaded_lut is not active_lut:
                self.set_lut(active_lut)
                self._loaded_lut = active_lut
            if self._last_partial_rect is not None:
                px0, py0, px1, py1 = self._last_partial_rect
                if not (px0 >= x0 and py0 >= y0 and px1 <= x1 and py1 <= y1):
                    self._write_plane(0x26, self._displayed_black, px0, py0, px1, py1, invert=False)
                    self._write_plane(0x24, self._displayed_black, px0, py0, px1, py1, invert=False)

        self._write_plane(0x26, self._displayed_black, x0, y0, x1, y1, invert=False)
        self._write_plane(0x24, self.buffer_black, x0, y0, x1, y1, invert=False)

        option = _UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2
        self._analog_warm = bool(self.keep_analog_in_partial)
        self.send_command(0x22)
        self.send_data(option)
        self.send_command(0x20)
        self._pending_partial = (x0, y0, x1, y1)
        self._pending_is_polish = False
        self._pending_start_ms = utime.ticks_ms()
        return True

    def power_off_analog(self):
        """Safely power down analog rails after a keep_analog_in_partial burst."""
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        if self._analog_warm:
            self.TurnOnDisplay(_UPDATE_POWER_OFF_ANALOG)
            self._analog_warm = False

    def init(self):
        print('init')
        self._pending_partial = None
        self._pending_is_polish = False
        self._pending_polish_stage = 0
        self._polish_stage = 0
        self.partial_mode = False
        self.partial_update_count = 0
        self._last_partial_rect = None
        self._analog_warm = False
        self._loaded_lut = None
        self.reset()
        self.ReadBusy()
        self.send_command(0x12)  # SWRESET
        self.ReadBusy()

        self._configure_panel_geometry()
        self.SetWindow(0, 0, self.width - 1, self.height - 1)
        self.SetCursor(0, 0)
        self.ReadBusy()

    def init_partial(self, lut=None, sync_ram=True):
        """Enter SSD1680 Display Mode 2 and optionally synchronize 0x26 (OLD) and 0x24 (NEW) RAM."""
        self.partial_mode = False
        self.partial_update_count = 0
        self._last_partial_rect = None
        self._prepare_partial_controller(lut=lut)

        if sync_ram:
            # Sync both RAM banks to the currently visible B/W image (1=white, 0=black)
            # so pixels outside any partial window see OLD == NEW (LUT0/LUT3 -> 0V).
            self._write_plane(0x26, self._displayed_black, 0, 0, self.width, self.height, invert=False)
            self._write_plane(0x24, self._displayed_black, 0, 0, self.width, self.height, invert=False)
        self.partial_mode = True

    def display_partial(self, x, y, width, height):
        """Blocking partial refresh wrapper over start_partial() + finish_partial()."""
        if self.start_partial(x, y, width, height):
            self.finish_partial(wait=True)

    def display_fast(self):
        """Refresh the black/white frame with the fast partial waveform.

        This updates the whole panel using B/W pulses only. If red was on the
        panel or no full baseline exists yet, run a single full refresh instead.
        """
        if self.red_plane_visible or not self._has_full_frame:
            self.display()
            return
        self.display_partial(0, 0, self.width, self.height)

    def display(self):
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        if self.partial_mode:
            self.init()

        # 0x24 B/W RAM: 1 = white, 0 = black (no inversion).
        self._write_plane(0x24, self.buffer_black, 0, 0, self.width, self.height, invert=False)

        # 0x26 Red RAM: 1 = red, 0 = no red (inverted from framebuf where 0x00 = red, 0xFF = white).
        red_plane_visible = False
        for value in self.buffer_red:
            if value != 0xff:
                red_plane_visible = True
                break
        self._write_plane(0x26, self.buffer_red, 0, 0, self.width, self.height, invert=True)

        self.TurnOnDisplay(_UPDATE_FULL_OTP)
        self._displayed_black[:] = self.buffer_black
        if _viper_invert_copy is not None:
            _viper_invert_copy(self.buffer_black, self._full_baked_black, len(self.buffer_black))
        else:
            baked = self._full_baked_black
            src_b = self.buffer_black
            for i in range(len(src_b)):
                baked[i] = (~src_b[i]) & 0xFF
        self._has_full_frame = True
        self.red_plane_visible = red_plane_visible
        self._unpolished_rect = None
        self._polish_stage = 0
        self._fill_buf(self._unpolished_mask, 0)

    def _fill_buf(self, buf, val):
        v = val & 0xFF
        if _viper_fill is not None:
            _viper_fill(buf, v, len(buf))
        else:
            buf[:] = bytes([v]) * len(buf)

    def fast_white_wipe(self, allow_cold=False, clear_red=False):
        """Official-style ~3.6s blinking B/W reset (W->B->W->B->W->B->Deep-W) with zero dead wait.

        Breaks stubborn microcapsule particle clumping like the 20s OTP reset while
        keeping analog rails warm so the very next screen draws immediately after white!
        When clear_red=True, uses boosted white-first negative pulses (-15V) to sink
        surface red (+) particles as well, replacing the 20s OTP Clear with ~3.8s!
        """
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        had_red = bool(self.red_plane_visible)
        if (not self._has_full_frame and not allow_cold) or (had_red and not clear_red):
            self.Clear(0xFF, 0xFF)
            return
        if not self._has_full_frame:
            self._has_full_frame = True

        frame_bytes = self.height * (self.width // 8)
        all_black = bytes([0x00]) * frame_bytes
        all_white = bytes([0xFF]) * frame_bytes

        # Boost white-sink frames slightly when clearing baked red (+) ink (~3.8s total)
        w_frames = 30 if had_red else 24
        final_w_frames = 46 if had_red else 38

        w_blink_lut = build_partial_lut(
            swap_polarity=self.partial_swap_polarity,
            shake_frames=4, shake_pairs=1, reset_frames=0,
            white_frames=w_frames, black_frames=0, finish_black=0,
            keep_black=0, keep_white=3, frame_rate_code=0x4,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        b_blink_lut = build_polish_lut(
            swap_polarity=self.partial_swap_polarity,
            white_frames=0,
            black_frames=14,
            frame_rate_code=0x4,  # ~55Hz -> ~270ms brief black blink (below red threshold!)
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )
        final_w_lut = build_partial_lut(
            swap_polarity=self.partial_swap_polarity,
            profile="deep",
            white_frames=final_w_frames,
            keep_white=4,
            vgh=self.vgh, vsh1=self.vsh1, vsh2=self.vsh2, vsl=self.vsl, vcom=self.vcom,
        )

        if not self.partial_mode or not (self.keep_analog_in_partial and self._analog_warm):
            self._prepare_partial_controller(lut=w_blink_lut)
            self.partial_mode = True
        else:
            self.set_lut(w_blink_lut)
            self._loaded_lut = w_blink_lut

        # 3 brisk White -> Black blinks (always White first to sink lurking red!)
        for _ in range(3):
            self.set_lut(w_blink_lut)
            self._write_plane(0x26, all_black, 0, 0, self.width, self.height, invert=False)
            self._write_plane(0x24, all_white, 0, 0, self.width, self.height, invert=False)
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG)

            self.set_lut(b_blink_lut)
            self._write_plane(0x26, all_white, 0, 0, self.width, self.height, invert=False)
            self._write_plane(0x24, all_black, 0, 0, self.width, self.height, invert=False)
            self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG)

        # Final high-freq shake + clean white settle (no trailing blank sleep!)
        self.set_lut(final_w_lut)
        self._write_plane(0x26, all_black, 0, 0, self.width, self.height, invert=False)
        self._write_plane(0x24, all_white, 0, 0, self.width, self.height, invert=False)
        self.TurnOnDisplay(_UPDATE_PARTIAL_KEEP_ANALOG if self.keep_analog_in_partial else _UPDATE_PARTIAL_MODE2)
        self._analog_warm = bool(self.keep_analog_in_partial)
        self._loaded_lut = None

        # Mark 0x26/0x24 state cleanly via instant Viper fill (0.1ms instead of 150ms Python loop!)
        # _last_partial_rect ensures any sub-window partial syncs 0x26=0xFF, while a full-window
        # partial immediately overwrites both 0x26 and 0x24 with zero redundant SPI writes!
        self._fill_buf(self.buffer_black, 0xFF)
        self._fill_buf(self.buffer_red, 0xFF)
        self._fill_buf(self._displayed_black, 0xFF)
        self._fill_buf(self._full_baked_black, 0x00)
        self._fill_buf(self._unpolished_mask, 0x00)
        self._fill_buf(self._band_activity, 0x00)
        self._unpolished_rect = None
        self._last_partial_rect = (0, 0, self.width, self.height)
        self._polish_stage = 0
        self.red_plane_visible = False
        self.partial_update_count = 0
        self.last_partial_kind = "WIPE"

    def Clear(self, colorblack, colorred):
        if self._pending_partial is not None:
            self.finish_partial(wait=True)
        if self.partial_mode:
            self.init()

        frame_bytes = self.height * (self.width // 8)
        self.SetWindow(0, 0, self.width - 1, self.height - 1)
        self.SetCursor(0, 0)

        self.send_command(0x24)
        self.send_data1(bytes([colorblack & 0xff]) * frame_bytes)

        self.send_command(0x26)
        self.send_data1(bytes([(~colorred) & 0xff]) * frame_bytes)

        self.TurnOnDisplay(_UPDATE_FULL_OTP)
        fill_black = colorblack & 0xff
        fill_red = colorred & 0xff
        baked_fill = (~fill_black) & 0xff
        self._fill_buf(self.buffer_black, fill_black)
        self._fill_buf(self.buffer_red, fill_red)
        self._fill_buf(self._displayed_black, fill_black)
        self._fill_buf(self._full_baked_black, baked_fill)
        self._fill_buf(self._unpolished_mask, 0x00)
        self._fill_buf(self._band_activity, 0x00)
        self._unpolished_rect = None
        self._polish_stage = 0
        self._has_full_frame = True
        self.red_plane_visible = fill_red != 0xff

    def sleep(self):
        self.power_off_analog()
        self.send_command(0x10)  # deep sleep
        self.send_data(0x01)


if __name__ == '__main__':
    epd = EPD_2in66_B()
    epd.Clear(0xff, 0xff)

    epd.imageblack.fill(0xff)
    epd.imagered.fill(0xff)
    epd.imageblack.text("Waveshare", 0, 10, 0x00)
    epd.imagered.text("ePaper-2.66-B", 0, 25, 0x00)
    epd.imageblack.text("RPi Pico", 0, 40, 0x00)
    epd.imagered.text("Hello World", 0, 55, 0x00)
    epd.display()
    epd.delay_ms(2000)

    epd.imagered.fill(0xff)
    epd.imageblack.fill(0xff)
    epd.imageblack.text("Partial test", 0, 10, 0x00)
    epd.display()
    epd.delay_ms(1000)

    for count in range(4):
        epd.imageblack.fill_rect(0, 40, 120, 24, 0xff)
        epd.imageblack.text("Count: " + str(count), 0, 48, 0x00)
        epd.display_partial(0, 40, 120, 24)
        epd.delay_ms(500)

    epd.Clear(0xff, 0xff)
    epd.delay_ms(2000)
    print("sleep")
    epd.sleep()
