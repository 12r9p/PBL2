"""Unified Hierarchical Product UI & Calibration Lab for Pico e-Paper Cloud.

Implements the complete 3-level product UI tree:
  Level 0: Resting Home / Cloud Message Board
  Level 1: MENU (Back to Board, Get Message, Device Status, Settings >)
  Level 2: < SETTINGS (Display & Easy >, Hardware & Net >, Expert & Calib >, System & Power >)
  Level 3:
    - < SET > DISPLAY : Beginner Easy Fix, Theme, 180-deg Rotation
    - < SET > HW/NET  : Status LED, Alert Border, Poll cycle, Auto sleep, Keep Warm, Border 3C, Save
    - < SET > EXPERT  : Speed, Auto Polish 0..5x, VCOM, Source V, FR, 5 Calibrations, Bench, Stress
    - < SET > SYSTEM  : System Info, Fast Clean, Full Clear, Reset Default, Re-pair QR, Reboot, Exit
"""

import machine
try:
    import utime as time
except ImportError:
    import time
try:
    import gc
except ImportError:
    gc = None
try:
    import micropython
except ImportError:
    micropython = None
try:
    import ustruct as struct
except ImportError:
    import struct
try:
    import deflate
    import io as _io
except ImportError:
    deflate = None
    _io = None
try:
    import zlib as _zlib
except ImportError:
    try:
        import uzlib as _zlib
    except ImportError:
        _zlib = None

from epaper_2in66_b import PARTIAL_PROFILES, SPEED_PRESETS, build_partial_lut
from epaper_ui import (
    ActionItem,
    ButtonInput,
    COLOR_BLACK,
    COLOR_WHITE,
    ChoiceItem,
    Display,
    LANDSCAPE_HEIGHT,
    LANDSCAPE_WIDTH,
    MODE_FAST,
    MODE_QUALITY,
    Menu,
    MenuNavigator,
    SubmenuItem,
    THEME_DARK,
    THEME_LIGHT,
    ToggleItem,
    draw_text,
    load_settings,
    save_settings,
    text_width,
)

SETTINGS_PATH = "settings.json"

VCOM_MAP = {
    "-0.90V(24)": 0x24,
    "-1.10V(2C)": 0x2C,
    "-1.35V(36)": 0x36,
    "-0.60V(18)": 0x18,
    "-0.40V(10)": 0x10,
}

SOURCE_V_MAP = {
    "15.0V 標準": (0x41, 0x32),
    "14.0V 弱め": (0x3C, 0x2E),
    "13.0V 軽め": (0x37, 0x2A),
    "16.0V 強め": (0x46, 0x36),
}

FR_MAP = {
    "自動":       None,
    "FR5 ~0.46s": 0x5,
    "FR6 ~0.38s": 0x6,
    "FR7 ~0.30s": 0x7,
}

BORDER_MAP = {
    "Hi-Z": "hiz",
    "白":   "white",
    "黒":   "black",
    "赤":   "red",
}

SPEED_MAP = {
    "最速 .19s": "ultra",
    "高速 .38s": "turbo260",
    "標準 .52s": "balanced",
    "精細 .84s": "crisp",
}

POLL_MAP = {
    "5秒":  5,
    "15秒": 15,
    "30秒": 30,
    "60秒": 60,
    "5分":  300,
}

AUTO_SLEEP_MAP = {
    "OFF": 0,
    "1分":  60,
    "5分":  300,
    "15分": 900,
}

HOME_CLEAN_MAP = {
    "1分":  60,
    "3分":  180,
    "5分":  300,
    "OFF":  0,
}

ROTATION_MAP = {
    "0度":   0,
    "180度": 180,
}

ACCENT_MAP = {
    "赤+黒": "red",
    "黒のみ": "black",
}

QUICK_STATUS_PRESETS = (
    ("在室中", "white", "[白枠]"),
    ("授業中", "black", "[黒枠]"),
    ("会議中", "black", "[黒枠]"),
    ("すぐ戻ります", "white", "[白枠]"),
    ("帰宅済み", "red", "[赤枠]"),
)

POLISH_STEPS = (0, 1, 2, 3, 4, 5)

DEFAULT_APP_CONFIG = {
    "led": True,
    "alert_border": True,
    "poll_s": 5,
    "auto_sleep_s": 0,
    "home_full_clean_s": 60,
    "keep_warm": True,
    "rotation": 0,
    "accent_color": "red",
    "theme": THEME_LIGHT,
    "mode": MODE_FAST,
    "speed_preset": "turbo260",
    "polish_passes": 5,
    "vcom": 0x24,
    "vsh1": 0x41,
    "vsl": 0x32,
    "fr_code": None,
    "easy_dark": 0,
    "easy_white": 0,
    "easy_blk_ghost": 0,
    "easy_wht_ghost": 0,
    "easy_refresh": 0,
    "easy_red": 0,
}


def load_app_config(path=SETTINGS_PATH):
    """Load persisted product settings merged onto DEFAULT_APP_CONFIG."""
    cfg = dict(DEFAULT_APP_CONFIG)
    saved = load_settings(path)
    if saved:
        for k in DEFAULT_APP_CONFIG:
            if k in saved:
                cfg[k] = saved[k]
    return cfg


def save_app_config(cfg, path=SETTINGS_PATH):
    """Save current product settings dict to flash."""
    out = {}
    for k, default in DEFAULT_APP_CONFIG.items():
        out[k] = cfg.get(k, default)
    return save_settings(out, path)


def _key_for_value(mapping, target, fallback):
    for k, v in mapping.items():
        if v == target:
            return k
    return fallback


def _phys_rect(display, lx, ly, lw, lh):
    """Convert landscape rect (lx, ly, lw, lh) to physical portrait rect respecting rotation."""
    if display.rotation == 180:
        return (ly, LANDSCAPE_WIDTH - (lx + lw), lh, lw)
    return (LANDSCAPE_HEIGHT - (ly + lh), lx, lh, lw)


def _fmt_sec(ms):
    return "{:.2f}s".format(ms / 1000.0)


def _make_polish_options(epd):
    p1_ms = 0
    p2_ms = 0
    # Estimate per-pass ms directly from active polish LUTs
    prev = epd.polish_max_passes
    epd.polish_max_passes = 2
    p1_ms, tot2 = epd.estimate_polish_ms()
    p2_ms = max(0, tot2 - p1_ms)
    epd.polish_max_passes = prev
    opts = ["OFF (0.0s)"]
    for n in range(1, 6):
        tot = p1_ms + p2_ms * (n - 1)
        opts.append("{}回(+{:.2f}s)".format(n, tot / 1000.0))
    return opts


def _draw_round_rect(fb, x, y, w, h):
    fb.hline(x + 1, y, w - 2, COLOR_BLACK)
    fb.hline(x + 1, y + h - 1, w - 2, COLOR_BLACK)
    fb.vline(x, y + 1, h - 2, COLOR_BLACK)
    fb.vline(x + w - 1, y + 1, h - 2, COLOR_BLACK)


def _draw_mini_qr(fb, x, y, size=24):
    cell = 3
    cols = size // cell
    for r in range(cols):
        for c in range(cols):
            if r < 3 and c < 3:
                dark = not (r == 1 and c == 1)
            else:
                dark = ((r + c) & 1) == 0
            if dark:
                fb.fill_rect(x + c * cell, y + r * cell, cell, cell, COLOR_BLACK)


def _partial_band(display, lx, lw, lut):
    epd = display.epd
    rect = (lx, 0, lw, LANDSCAPE_HEIGHT)
    display._sync_black(rect)
    epd.lut = lut
    epd._loaded_lut = None
    px, py, pw, ph = _phys_rect(display, lx, 0, lw, LANDSCAPE_HEIGHT)
    t0 = time.ticks_ms()
    epd.display_partial(px, py, pw, ph)
    return time.ticks_diff(time.ticks_ms(), t0)


def _begin_calib_screen(display):
    """Run ~4s white-first red-sinking wipe so prior screen ghosting is 100% gone."""
    display.wait_idle()
    display._content_epoch += 1
    t0 = time.ticks_ms()
    display.fast_clear()
    display.clear_canvas()
    print("Clean transition wipe: {} ms".format(time.ticks_diff(time.ticks_ms(), t0)))


def _draw_picker_bar(display, labels, selected, band_w=74, margin=0):
    """Render only the bottom 19px selection bar under calibration columns."""
    fb = display.canvas
    bar_y = 133
    bar_h = LANDSCAPE_HEIGHT - bar_y
    fb.fill_rect(0, bar_y, LANDSCAPE_WIDTH, bar_h, COLOR_WHITE)
    fb.hline(4, bar_y, LANDSCAPE_WIDTH - 8, COLOR_BLACK)
    for i, label in enumerate(labels):
        x0 = margin + i * band_w
        if i == selected:
            _draw_round_rect(fb, x0 + 3, bar_y + 2, band_w - 6, bar_h - 3)
            fb.fill_rect(x0 + 5, bar_y + 4, 3, bar_h - 7, COLOR_BLACK)
            tag = ">" + label
        else:
            tag = " " + label
        tx = x0 + max(6, (band_w - len(tag) * 8) // 2)
        fb.text(tag, tx, bar_y + 6, COLOR_BLACK)
    rect = (0, bar_y, LANDSCAPE_WIDTH, bar_h)
    display._sync_black(rect)
    px, py, pw, ph = _phys_rect(display, 0, bar_y, LANDSCAPE_WIDTH, bar_h)
    display.epd.display_partial(px, py, pw, ph)


def _pick_calibration_choice(display, inputs, labels, initial_idx=1, band_w=74, margin=0, title="Calib"):
    """Interactive bottom selector: LEFT/RIGHT picks band, CENTER applies, UP/DOWN cancels."""
    idx = max(0, min(len(labels) - 1, int(initial_idx)))
    _draw_picker_bar(display, labels, idx, band_w=band_w, margin=margin)
    print("{}: LEFT/RIGHT select, Enter=Apply [{}], UP=Cancel".format(title, labels[idx]))
    if inputs is None:
        return None
    while True:
        keys = inputs.poll()
        for key in keys:
            if key == "LEFT":
                idx = (idx - 1) % len(labels)
                _draw_picker_bar(display, labels, idx, band_w=band_w, margin=margin)
                print("  Select ->", labels[idx])
            elif key == "RIGHT":
                idx = (idx + 1) % len(labels)
                _draw_picker_bar(display, labels, idx, band_w=band_w, margin=margin)
                print("  Select ->", labels[idx])
            elif key == "CENTER":
                return idx
            elif key in ("UP", "DOWN", "BOOTSEL"):
                print("  {} cancelled.".format(title))
                return None
        time.sleep_ms(5)


def run_source_v_calibration(display, inputs=None, source_v_item=None):
    """4-band base Source Voltage (0x04 VSH1/VSL) calibration: 13V / 14V / 15V / 16V."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    bands = [
        ("13V", 0x37, 0x2A, "13.0V 軽め"),
        ("14V", 0x3C, 0x2E, "14.0V 弱め"),
        ("15V", 0x41, 0x32, "15.0V 標準"),
        ("16V", 0x46, 0x36, "16.0V 強め"),
    ]
    try:
        epd.adaptive_partial = False
        luts = [
            build_partial_lut(
                profile="snap", white_frames=21, black_frames=17, finish_black=5,
                keep_black=1, keep_white=3, frame_rate_code=0x6,
                vsh1=vsh1, vsl=vsl, vcom=epd.vcom,
            )
            for _, vsh1, vsl, _ in bands
        ]
        # Pass 1: lay down identical solid black blocks across all 4 voltage bands
        for i, (name, vsh1, vsl, _) in enumerate(bands):
            x0 = i * band_w
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name, x0 + 22, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 24, band_w - 12, 30, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 62, band_w - 12, 24, COLOR_BLACK)
            _partial_band(display, x0, band_w, luts[i])

        # Pass 2: erase right half of top block & bottom block + draw crisp text & mini QR
        for i, (name, vsh1, vsl, _) in enumerate(bands):
            x0 = i * band_w
            half = (band_w - 12) // 2
            fb.fill_rect(x0 + 6 + half, 24, (band_w - 12) - half, 30, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 62, band_w - 12, 24, COLOR_WHITE)
            fb.text("NEW 123", x0 + 8, 70, COLOR_BLACK)
            _draw_mini_qr(fb, x0 + 22, 92, size=24)
            ms = _partial_band(display, x0, band_w, luts[i])
            print("Source V Calib {} (VSH1=0x{:02X}, VSL=0x{:02X}): {} ms".format(name, vsh1, vsl, ms))
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0

    init_i = 2
    for i, (_, vsh1, _, _) in enumerate(bands):
        if vsh1 == epd.vsh1:
            init_i = i
            break
    chosen = _pick_calibration_choice(
        display, inputs, [b[0] for b in bands], initial_idx=init_i, band_w=band_w, title="Source V Calib"
    )
    if chosen is not None:
        name, vsh1, vsl, opt_label = bands[chosen]
        display.set_voltages(vsh1=vsh1, vsl=vsl)
        if source_v_item is not None:
            source_v_item.value = opt_label
        print("Applied Source V Calib {} -> VSH1=0x{:02X}, VSL=0x{:02X}".format(name, vsh1, vsl))
        return True
    return False


def run_white_calibration(display, inputs=None):
    """4-band white-erase calibration (W0..W3); Enter directly applies chosen white pulse."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    bands = [
        ("W0", 16, 2),
        ("W1", 21, 3),
        ("W2", 26, 4),
        ("W3", 32, 5),
    ]
    try:
        epd.adaptive_partial = False
        draw_lut = build_partial_lut(
            profile="snap", white_frames=22, black_frames=20, finish_black=6,
            frame_rate_code=0x6, vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
        )
        for i, (name, wf, kw) in enumerate(bands):
            x0 = i * band_w
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name + " w" + str(wf), x0 + 6, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 24, band_w - 12, 34, COLOR_BLACK)
            fb.text("SOLID", x0 + 16, 37, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 66, band_w - 12, 24, COLOR_BLACK)
            fb.text("GHOST?", x0 + 12, 74, COLOR_WHITE)
            _partial_band(display, x0, band_w, draw_lut)

        ms_list = []
        for i, (name, wf, kw) in enumerate(bands):
            x0 = i * band_w
            lut = build_partial_lut(
                profile="snap", white_frames=wf, black_frames=17, finish_black=5,
                keep_black=1, keep_white=kw, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
            )
            fb.fill_rect(x0 + 6, 24, band_w - 12, 34, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 66, band_w - 12, 24, COLOR_WHITE)
            _draw_round_rect(fb, x0 + 6, 68, band_w - 12, 20)
            fb.text("Clean?", x0 + 13, 74, COLOR_BLACK)
            ms = _partial_band(display, x0, band_w, lut)
            ms_list.append((x0, ms, kw))
            print("White Calib {}: {} ms (w={}, kw={})".format(name, ms, wf, kw))
        for x0, ms, kw in ms_list:
            fb.fill_rect(x0 + 4, 98, band_w - 8, 30, COLOR_WHITE)
            fb.text(str(ms) + "ms", x0 + 12, 102, COLOR_BLACK)
            fb.text("kw=" + str(kw), x0 + 14, 116, COLOR_BLACK)
        display._sync_black((0, 96, LANDSCAPE_WIDTH, 34))
        epd.lut = epd.lut_fresh
        epd._loaded_lut = None
        px, py, pw, ph = _phys_rect(display, 0, 96, LANDSCAPE_WIDTH, 34)
        epd.display_partial(px, py, pw, ph)
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0

    chosen = _pick_calibration_choice(
        display, inputs, [b[0] for b in bands], initial_idx=1, band_w=band_w, title="White Calib"
    )
    if chosen is not None:
        name, wf, kw = bands[chosen]
        display.set_fresh_pulses(white_frames=wf, keep_white=kw)
        print("Applied White Calib {} -> white_frames={}, keep_white={}".format(name, wf, kw))
        return True
    return False


def run_black_calibration(display, inputs=None):
    """4-band black depth calibration (B0..B3); Enter directly applies chosen black pulse."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    bands = [
        ("B0", 21, 15, 4),   # 19f
        ("B1", 21, 17, 5),   # 22f (default snap)
        ("B2", 24, 21, 7),   # 28f
        ("B3", 28, 25, 10),  # 35f
    ]
    try:
        epd.adaptive_partial = False
        ms_list = []
        for i, (name, wf, bf, fin) in enumerate(bands):
            x0 = i * band_w
            lut = build_partial_lut(
                profile="snap", white_frames=wf, black_frames=bf, finish_black=fin,
                keep_black=1, keep_white=3, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
            )
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name + " " + str(bf + fin) + "f", x0 + 6, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 22, band_w - 12, 24, COLOR_BLACK)
            fb.text("SOLID", x0 + 16, 30, COLOR_WHITE)
            _draw_mini_qr(fb, x0 + 22, 52, size=24)
            fb.text("AaBb123", x0 + 8, 82, COLOR_BLACK)
            _draw_round_rect(fb, x0 + 5, 95, band_w - 10, 18)
            fb.fill_rect(x0 + 7, 98, 3, 12, COLOR_BLACK)
            fb.text(">Item", x0 + 14, 100, COLOR_BLACK)
            ms = _partial_band(display, x0, band_w, lut)
            ms_list.append((x0, ms))
            print("Black Calib {}: {} ms (b={}+{})".format(name, ms, bf, fin))
        for x0, ms in ms_list:
            fb.text(str(ms) + "ms", x0 + 12, 118, COLOR_BLACK)
        display._sync_black((0, 115, LANDSCAPE_WIDTH, 16))
        epd.lut = epd.lut_fresh
        epd._loaded_lut = None
        px, py, pw, ph = _phys_rect(display, 0, 115, LANDSCAPE_WIDTH, 16)
        epd.display_partial(px, py, pw, ph)
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0

    chosen = _pick_calibration_choice(
        display, inputs, [b[0] for b in bands], initial_idx=1, band_w=band_w, title="Black Calib"
    )
    if chosen is not None:
        name, _, bf, fin = bands[chosen]
        display.set_fresh_pulses(black_frames=bf, finish_black=fin)
        print("Applied Black Calib {} -> black_frames={}, finish_black={}".format(name, bf, fin))
        return True
    return False


def run_vcom_calibration(display, inputs=None, vcom_item=None):
    """4-band VCOM calibration (V36 / V24 / V18 / V10); Enter directly applies chosen VCOM."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    bands = [
        ("V36", 0x36, "-1.35V(36)"),
        ("V24", 0x24, "-0.90V(24)"),
        ("V18", 0x18, "-0.60V(18)"),
        ("V10", 0x10, "-0.40V(10)"),
    ]
    try:
        epd.adaptive_partial = False
        luts = [
            build_partial_lut(
                profile="snap", white_frames=21, black_frames=17, finish_black=5,
                keep_black=1, keep_white=3, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=vc,
            )
            for _, vc, _ in bands
        ]
        for i, (name, vc, _) in enumerate(bands):
            x0 = i * band_w
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name, x0 + 22, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 24, band_w - 12, 32, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 64, band_w - 12, 24, COLOR_BLACK)
            _partial_band(display, x0, band_w, luts[i])

        for i, (name, vc, _) in enumerate(bands):
            x0 = i * band_w
            half = (band_w - 12) // 2
            fb.fill_rect(x0 + 6 + half, 24, (band_w - 12) - half, 32, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 64, band_w - 12, 24, COLOR_WHITE)
            fb.text("NEW 123", x0 + 8, 72, COLOR_BLACK)
            _draw_mini_qr(fb, x0 + 22, 96, size=24)
            ms = _partial_band(display, x0, band_w, luts[i])
            print("VCOM Calib {} (0x{:02X}): {} ms".format(name, vc, ms))
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0

    init_i = 1
    for i, (_, vc, _) in enumerate(bands):
        if vc == epd.vcom:
            init_i = i
            break
    chosen = _pick_calibration_choice(
        display, inputs, [b[0] for b in bands], initial_idx=init_i, band_w=band_w, title="VCOM Calib"
    )
    if chosen is not None:
        name, vc, opt_label = bands[chosen]
        display.set_voltages(vcom=vc)
        if vcom_item is not None:
            vcom_item.value = opt_label
        print("Applied VCOM Calib {} -> 0x{:02X}".format(name, vc))
        return True
    return False


def run_polish_comparison(display, inputs=None, polish_item=None):
    """6-column comparison (0..5-Pass Polish); Enter directly applies chosen pass count (0..5)."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    col_w = 48
    margin = 4
    cols = [
        ("0x", 0),
        ("1x", 1),
        ("2x", 2),
        ("3x", 3),
        ("4x", 4),
        ("5x", 5),
    ]
    prev_max = epd.polish_max_passes
    try:
        epd.polish_max_passes = 5
        for i, (label, _) in enumerate(cols):
            x0 = margin + i * col_w
            fb.fill_rect(x0, 0, col_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(label, x0 + 16, 6, COLOR_BLACK)
            fb.hline(x0 + 3, 17, col_w - 6, COLOR_BLACK)
            fb.fill_rect(x0 + 5, 24, col_w - 10, 26, COLOR_BLACK)
        display._sync_black((0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT))
        epd.display_partial(0, 0, epd.width, epd.height)
        if epd._unpolished_rect is not None:
            ux0, uy0, ux1, uy1 = epd._unpolished_rect
            epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
            epd._unpolished_rect = None
            epd._polish_stage = 0

        for i, (label, passes) in enumerate(cols):
            x0 = margin + i * col_w
            fb.fill_rect(x0 + 5, 24, col_w - 10, 26, COLOR_WHITE)
            _draw_round_rect(fb, x0 + 4, 26, col_w - 8, 20)
            fb.text("OK", x0 + 16, 32, COLOR_BLACK)
            fb.text("Aa12", x0 + 8, 56, COLOR_BLACK)
            _draw_mini_qr(fb, x0 + 12, 70, size=24)
            fb.fill_rect(x0 + 6, 98, col_w - 12, 12, COLOR_BLACK)

            display._sync_black((x0, 0, col_w, LANDSCAPE_HEIGHT))
            px, py, pw, ph = _phys_rect(display, x0, 0, col_w, LANDSCAPE_HEIGHT)
            t0 = time.ticks_ms()
            epd.display_partial(px, py, pw, ph)
            t_main = time.ticks_diff(time.ticks_ms(), t0)

            t_pol = 0
            for p_num in range(1, passes + 1):
                time.sleep_ms(40 if p_num == 1 else 60)
                tp = time.ticks_ms()
                epd.polish(pass_num=p_num)
                t_pol += time.ticks_diff(time.ticks_ms(), tp)

            if epd._unpolished_rect is not None:
                ux0, uy0, ux1, uy1 = epd._unpolished_rect
                epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
                epd._unpolished_rect = None
                epd._polish_stage = 0

            fb.text("+{}m".format(t_pol), x0 + 4, 116, COLOR_BLACK)
            display._sync_black((x0, 112, col_w, 18))
            px, py, pw, ph = _phys_rect(display, x0, 112, col_w, 18)
            epd.display_partial(px, py, pw, ph)
            if epd._unpolished_rect is not None:
                ux0, uy0, ux1, uy1 = epd._unpolished_rect
                epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
                epd._unpolished_rect = None
                epd._polish_stage = 0
            print("Polish Compare {}: main={}ms, polish=+{}ms".format(label, t_main, t_pol))
    finally:
        epd.polish_max_passes = prev_max
        epd._polish_stage = 0

    chosen = _pick_calibration_choice(
        display, inputs, ["P0", "P1", "P2", "P3", "P4", "P5"], initial_idx=min(5, display.polish_passes),
        band_w=col_w, margin=margin, title="Polish Calib",
    )
    if chosen is not None:
        _, passes = cols[chosen]
        display.set_polish_passes(passes)
        if polish_item is not None:
            polish_item.index = passes
        print("Applied Polish Calib -> {}x".format(passes))
        return True
    return False


def run_ghost_stress(display):
    """Flash dense alternating patterns then recover to clean white + 2-stage polish."""
    _begin_calib_screen(display)
    fb = display.canvas
    for step in range(4):
        fb.fill(COLOR_WHITE if (step & 1) == 0 else COLOR_BLACK)
        fg = COLOR_BLACK if (step & 1) == 0 else COLOR_WHITE
        for y in range(8, 136, 16):
            for x in range(8, 288, 16):
                if ((x // 16 + y // 16 + step) & 1) == 0:
                    fb.fill_rect(x, y, 14, 14, fg)
        display.flush(_internal=True)

    display.show_text(
        "残像テスト結果",
        [
            "4回の全面反転ストレスを実行",
            "高速部分書き換えで白へ復帰",
            "自動仕上げで残像が消えます",
            "VCOM=0x{:02X}  VSH1=0x{:02X}".format(display.epd.vcom, display.epd.vsh1),
        ],
        footer="◀/決定: メニューに戻る",
    )


def run_speed_benchmark(display):
    """Measure real partial/polish timings for current settings and display scorecard."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas

    def timed_rect(rect, draw_fn):
        draw_fn()
        t0 = time.ticks_ms()
        display.flush(rect=rect, _internal=True)
        return time.ticks_diff(time.ticks_ms(), t0)

    t_tog = timed_rect(
        (240, 30, 44, 22),
        lambda: fb.fill_rect(242, 32, 36, 16, COLOR_BLACK),
    )
    t_row = timed_rect(
        (8, 26, 280, 52),
        lambda: _draw_round_rect(fb, 8, 28, 280, 22),
    )
    t_pop = timed_rect(
        (157, 14, 136, 127),
        lambda: _draw_round_rect(fb, 160, 14, 130, 124),
    )
    t_page = timed_rect(
        (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT),
        lambda: (fb.fill(COLOR_WHITE), fb.text("BENCHMARK...", 8, 10, COLOR_BLACK)),
    )
    t_p1 = 0
    t_prest = 0
    pol_ran = 0
    if epd.polish_max_passes >= 1 and epd.needs_polish():
        tp = time.ticks_ms()
        epd.polish(pass_num=1)
        t_p1 = time.ticks_diff(time.ticks_ms(), tp)
        pol_ran = 1
    while epd.needs_polish():
        tp = time.ticks_ms()
        epd.polish()
        t_prest += time.ticks_diff(time.ticks_ms(), tp)
        pol_ran += 1

    est_ms, est_n, est_pol = display.estimate_timing_ms()
    lines = [
        "設定:{} 予想:{} +仕上{}:{}".format(epd.speed_preset, _fmt_sec(est_ms), est_n, _fmt_sec(est_pol)),
        "トグル:{}ms  行移動:{}ms".format(t_tog, t_row),
        "ポップアップ:{}ms  全面:{}ms".format(t_pop, t_page),
        "仕上1:{}ms  仕上2-{}:{}ms".format(t_p1, max(2, pol_ran), t_prest),
        "VCOM:0x{:02X} VSH1:0x{:02X}".format(epd.vcom, epd.vsh1),
    ]
    print("Speed Bench:", " | ".join(lines))
    display.show_text("描画速度ベンチマーク", lines, footer="◀/決定: メニューに戻る")


def run_before_after_demo(display, inputs=None):
    """Interactive Before/After hands-on demo: operate the same UI in 20s Official vs 0.38s Custom!"""
    _begin_calib_screen(display)
    fb = display.canvas
    demo_items = ("項目 A: 在室中", "項目 B: 授業中", "項目 C: 会議中")
    cursor = 0
    official_mode = False  # False = Custom Fast (~0.38s), True = Official Full (~20.0s)
    last_fast_ms = 0
    last_full_ms = 0
    last_ms = 0

    def draw_screen(full_frame=True):
        if full_frame:
            display.clear_canvas()
        # Header
        fb.fill_rect(0, 0, LANDSCAPE_WIDTH, 21, COLOR_WHITE)
        draw_text(fb, "ビフォー / アフター体験", 8, 5, COLOR_BLACK)
        badge = "純正20秒" if official_mode else "独自高速"
        bw = text_width(badge) + 8
        bx = LANDSCAPE_WIDTH - 8 - bw
        if official_mode:
            fb.fill_rect(bx, 3, bw, 16, COLOR_BLACK)
            draw_text(fb, badge, bx + 4, 5, COLOR_WHITE)
        else:
            _draw_round_rect(fb, bx, 3, bw, 16)
            draw_text(fb, badge, bx + 4, 5, COLOR_BLACK)
        fb.hline(6, 21, LANDSCAPE_WIDTH - 12, COLOR_BLACK)

        # Interactive 3-row demo list
        for i, label in enumerate(demo_items):
            y = 26 + i * 22
            fb.fill_rect(8, y, 280, 21, COLOR_WHITE)
            if i == cursor:
                _draw_round_rect(fb, 8, y, 280, 20)
                fb.fill_rect(10, y + 3, 4, 14, COLOR_BLACK)
                fb.text(">", 18, y + 6, COLOR_BLACK)
            draw_text(fb, label, 30, y + 4, COLOR_BLACK)

        # Live timing comparison strip
        fb.fill_rect(6, 94, LANDSCAPE_WIDTH - 12, 36, COLOR_WHITE)
        fb.hline(6, 94, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        if last_ms > 0:
            mode_name = "純正" if official_mode else "独自"
            ratio = (last_full_ms or 20000) / max(1, last_fast_ms or last_ms)
            info = "前回({}): {}  比:{:.0f}倍速".format(mode_name, _fmt_sec(last_ms), ratio)
            bar_w = max(6, min(276, int(276 * min(last_ms, 20000) / 20000)))
        else:
            info = "▲▼で操作して速度差を体感!"
            bar_w = 0
        draw_text(fb, info, 8, 98, COLOR_BLACK)
        fb.rect(8, 115, 280, 12, COLOR_BLACK)
        if bar_w > 0:
            fb.fill_rect(10, 117, bar_w, 8, COLOR_BLACK)

        # Footer
        fb.hline(6, 132, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.fill_rect(0, 134, LANDSCAPE_WIDTH, 18, COLOR_WHITE)
        draw_text(fb, "◀戻る ▶/決定:切替 ▲▼操作", 8, 137, COLOR_BLACK)

    draw_screen(full_frame=True)
    display.flush(_internal=True)
    print("Before/After Interactive Demo ready (UP/DOWN: move, RIGHT/CENTER: toggle 20s/Fast, LEFT: exit)")

    def commit_move():
        nonlocal last_ms, last_fast_ms, last_full_ms
        draw_screen(full_frame=official_mode)
        t0 = time.ticks_ms()
        if official_mode:
            display.flush(force_full=True, _internal=True)
            last_ms = max(1, time.ticks_diff(time.ticks_ms(), t0))
            last_full_ms = last_ms
        else:
            display.flush(rect=(6, 24, LANDSCAPE_WIDTH - 12, 108), _internal=True)
            last_ms = max(1, time.ticks_diff(time.ticks_ms(), t0))
            last_fast_ms = last_ms
        # Update the timing bar immediately after measuring (fast partial if fast mode)
        draw_screen(full_frame=False)
        if not official_mode:
            display.flush(rect=(6, 94, LANDSCAPE_WIDTH - 12, 36), _internal=True)
        print("Before/After [{}]: {} ms".format("OFFICIAL 20s" if official_mode else "FAST", last_ms))

    if inputs is None:
        # Non-interactive simulator test: run 1 fast move + toggle + 1 official move
        cursor = 1
        commit_move()
        official_mode = True
        cursor = 2
        commit_move()
        return

    while True:
        keys = inputs.poll()
        for k in keys:
            if k in ("LEFT", "BOOTSEL"):
                return
            if k == "UP":
                cursor = (cursor - 1) % len(demo_items)
                commit_move()
            elif k == "DOWN":
                cursor = (cursor + 1) % len(demo_items)
                commit_move()
            elif k in ("RIGHT", "CENTER"):
                official_mode = not official_mode
                draw_screen(full_frame=False)
                display.flush(rect=(0, 0, LANDSCAPE_WIDTH, 22), _internal=True)
                print("Before/After mode ->", "OFFICIAL 20s" if official_mode else "FAST")
        display.tick()
        time.sleep_ms(5)


def run_snake_game(display, inputs=None):
    """Playable Snake mini-game running on Ultra (~0.19s) A2 partial refresh!"""
    prev_preset = display.epd.speed_preset
    prev_polish = display.polish_passes
    prev_mode = display.mode

    grid_x, grid_y = 6, 24
    cell = 10
    cols, rows = 21, 12  # 210 x 120 px playfield
    side_x = grid_x + cols * cell + 6  # x = 222

    def spawn_food(snake, seed):
        for offset in range(cols * rows):
            idx = (seed * 37 + offset * 17 + 11) % (cols * rows)
            pos = (idx % cols, idx // cols)
            if pos not in snake:
                return pos
        return (0, 0)

    try:
        display.set_mode(MODE_FAST)
        display.set_speed_preset("ultra")
        display.set_polish_passes(0)
        _begin_calib_screen(display)
        fb = display.canvas

        best = 0
        playing = True
        while playing:
            snake = [(7, 6), (6, 6), (5, 6)]
            direction = (1, 0)
            score = 0
            seed = time.ticks_ms() & 0xFFFF
            food = spawn_food(snake, seed)

            # Draw full game frame
            display.clear_canvas()
            draw_text(fb, "スネーク (最速0.19s)", 6, 5, COLOR_BLACK)
            fb.hline(4, 20, LANDSCAPE_WIDTH - 8, COLOR_BLACK)
            fb.rect(grid_x - 1, grid_y - 1, cols * cell + 2, rows * cell + 2, COLOR_BLACK)
            draw_text(fb, "得点", side_x, 28, COLOR_BLACK)
            draw_text(fb, str(score), side_x + 4, 44, COLOR_BLACK)
            draw_text(fb, "最高", side_x, 66, COLOR_BLACK)
            draw_text(fb, str(best), side_x + 4, 82, COLOR_BLACK)
            draw_text(fb, "決定:", side_x, 108, COLOR_BLACK)
            draw_text(fb, "終了", side_x + 8, 124, COLOR_BLACK)
            for sx, sy in snake:
                fb.fill_rect(grid_x + sx * cell + 1, grid_y + sy * cell + 1, cell - 2, cell - 2, COLOR_BLACK)
            fb.rect(grid_x + food[0] * cell + 2, grid_y + food[1] * cell + 2, cell - 4, cell - 4, COLOR_BLACK)
            display.flush(_internal=True)

            alive = True
            steps = 0
            while alive:
                if inputs is not None:
                    keys = inputs.poll()
                    for k in keys:
                        if k in ("CENTER", "BOOTSEL"):
                            return
                        if k == "UP" and direction != (0, 1):
                            direction = (0, -1)
                        elif k == "DOWN" and direction != (0, -1):
                            direction = (0, 1)
                        elif k == "LEFT" and direction != (1, 0):
                            direction = (-1, 0)
                        elif k == "RIGHT" and direction != (-1, 0):
                            direction = (1, 0)
                else:
                    # Non-interactive simulator verification: run 4 ticks and exit cleanly
                    if steps >= 4:
                        return

                hx, hy = snake[0]
                nx, ny = hx + direction[0], hy + direction[1]
                if nx < 0 or nx >= cols or ny < 0 or ny >= rows or (nx, ny) in snake[:-1]:
                    alive = False
                    break

                snake.insert(0, (nx, ny))
                ate = (nx, ny) == food
                tail = None
                if ate:
                    score += 1
                    if score > best:
                        best = score
                    seed += 13
                    food = spawn_food(snake, seed)
                else:
                    tail = snake.pop()

                # Minimal dirty-rect update: head + tail (and food/score if eaten)
                fb.fill_rect(grid_x + nx * cell + 1, grid_y + ny * cell + 1, cell - 2, cell - 2, COLOR_BLACK)
                min_x = grid_x + nx * cell
                min_y = grid_y + ny * cell
                max_x = min_x + cell
                max_y = min_y + cell
                if tail is not None:
                    tx, ty = tail
                    fb.fill_rect(grid_x + tx * cell, grid_y + ty * cell, cell, cell, COLOR_WHITE)
                    min_x = min(min_x, grid_x + tx * cell)
                    min_y = min(min_y, grid_y + ty * cell)
                    max_x = max(max_x, grid_x + tx * cell + cell)
                    max_y = max(max_y, grid_y + ty * cell + cell)
                if ate:
                    fx, fy = food
                    fb.rect(grid_x + fx * cell + 2, grid_y + fy * cell + 2, cell - 4, cell - 4, COLOR_BLACK)
                    fb.fill_rect(side_x, 42, 68, 16, COLOR_WHITE)
                    draw_text(fb, str(score), side_x + 4, 44, COLOR_BLACK)
                    fb.fill_rect(side_x, 80, 68, 16, COLOR_WHITE)
                    draw_text(fb, str(best), side_x + 4, 82, COLOR_BLACK)
                    display.flush(rect=(grid_x, grid_y, LANDSCAPE_WIDTH - grid_x, rows * cell), _internal=True)
                else:
                    display.flush(rect=(min_x, min_y, max_x - min_x, max_y - min_y), _internal=True)
                steps += 1
                time.sleep_ms(30)

            # Game Over box
            bx, by, bw, bh = 32, 46, 164, 62
            fb.fill_rect(bx, by, bw, bh, COLOR_WHITE)
            _draw_round_rect(fb, bx, by, bw, bh)
            draw_text(fb, "ゲームオーバー", bx + 36, by + 8, COLOR_BLACK)
            draw_text(fb, "得点: {}  最高: {}".format(score, best), bx + 20, by + 26, COLOR_BLACK)
            draw_text(fb, "◀戻る 決定:再戦", bx + 20, by + 44, COLOR_BLACK)
            display.flush(rect=(bx, by, bw, bh), _internal=True)

            if inputs is None:
                return
            while True:
                keys = inputs.poll()
                if any(k == "CENTER" for k in keys):
                    break
                if any(k in ("LEFT", "BOOTSEL") for k in keys):
                    playing = False
                    break
                time.sleep_ms(10)
    finally:
        display.set_mode(prev_mode)
        display.set_speed_preset(prev_preset)
        display.set_polish_passes(prev_polish)


_viper_decode_packbits = None
if micropython is not None:
    @micropython.viper
    def _viper_decode_packbits(src: ptr8, src_len: int, dst: ptr8, dst_len: int) -> int:
        si = 0
        di = 0
        while si < src_len and di < dst_len:
            b = src[si]
            si += 1
            if b < 128:
                cnt = b + 1
                if si + cnt > src_len:
                    cnt = src_len - si
                if di + cnt > dst_len:
                    cnt = dst_len - di
                for _ in range(cnt):
                    dst[di] = src[si]
                    di += 1
                    si += 1
            else:
                cnt = 257 - b
                if si >= src_len:
                    break
                val = src[si]
                si += 1
                if di + cnt > dst_len:
                    cnt = dst_len - di
                for _ in range(cnt):
                    dst[di] = val
                    di += 1
        return di


_NIBBLE_2X = bytes((
    0x00, 0x03, 0x0C, 0x0F, 0x30, 0x33, 0x3C, 0x3F,
    0xC0, 0xC3, 0xCC, 0xCF, 0xF0, 0xF3, 0xFC, 0xFF,
))

_viper_upscale_2x = None
if micropython is not None:
    @micropython.viper
    def _viper_upscale_2x(src: ptr8, dst: ptr8, lut: ptr8):
        # Upscale 148x76 (19 B/row) -> 296x152 (37 B/row) in ~0.2ms
        for sy in range(76):
            srow = sy * 19
            drow0 = (sy * 2) * 37
            drow1 = drow0 + 37
            for bx in range(18):
                b = src[srow + bx]
                hi = lut[b >> 4]
                lo = lut[b & 0x0F]
                di = bx * 2
                dst[drow0 + di] = hi
                dst[drow0 + di + 1] = lo
                dst[drow1 + di] = hi
                dst[drow1 + di + 1] = lo
            last = lut[src[srow + 18] >> 4]
            dst[drow0 + 36] = last
            dst[drow1 + 36] = last


def _upscale_2x_148x76(src, dst):
    if _viper_upscale_2x is not None:
        _viper_upscale_2x(src, dst, _NIBBLE_2X)
        return
    lut = _NIBBLE_2X
    for sy in range(76):
        srow = sy * 19
        drow0 = (sy * 2) * 37
        drow1 = drow0 + 37
        for bx in range(18):
            b = src[srow + bx]
            hi = lut[b >> 4]
            lo = lut[b & 0x0F]
            di = bx * 2
            dst[drow0 + di] = hi
            dst[drow0 + di + 1] = lo
            dst[drow1 + di] = hi
            dst[drow1 + di + 1] = lo
        last = lut[src[srow + 18] >> 4]
        dst[drow0 + 36] = last
        dst[drow1 + 36] = last


_viper_xor_inplace = None
if micropython is not None:
    @micropython.viper
    def _viper_xor_inplace(dst: ptr8, delta: ptr8, n: int):
        i = 0
        while i < n:
            dst[i] = dst[i] ^ delta[i]
            i += 1


def _xor_inplace(dst, delta):
    n = len(dst)
    if _viper_xor_inplace is not None:
        _viper_xor_inplace(dst, delta, n)
        return
    for i in range(n):
        dst[i] ^= delta[i]


def _decode_epv3_frame(payload, dst):
    """Decompress raw DEFLATE (wbits=-10, 1KB window) frame into dst bytearray."""
    if deflate is not None and _io is not None:
        with deflate.DeflateIO(_io.BytesIO(payload), deflate.RAW, 10) as stream:
            n = stream.readinto(dst)
        return n
    if _zlib is not None:
        raw = _zlib.decompress(payload, -10)
        n = min(len(raw), len(dst))
        dst[:n] = raw[:n]
        return n
    raise RuntimeError("Neither deflate nor zlib available for EPV3")


def _decode_packbits(src, dst):
    """Decode PackBits RLE payload into dst bytearray (Viper-accelerated on Pico)."""
    if _viper_decode_packbits is not None:
        return int(_viper_decode_packbits(src, len(src), dst, len(dst)))
    si = 0
    di = 0
    src_len = len(src)
    dst_len = len(dst)
    while si < src_len and di < dst_len:
        b = src[si]
        si += 1
        if b < 128:
            cnt = min(b + 1, src_len - si, dst_len - di)
            dst[di:di + cnt] = src[si:si + cnt]
            di += cnt
            si += cnt
        else:
            cnt = min(257 - b, dst_len - di)
            if si >= src_len:
                break
            val = src[si]
            si += 1
            for _ in range(cnt):
                dst[di] = val
                di += 1
    return di


def _run_bad_apple_builtin_preview(display, inputs):
    """Built-in silhouette animation preview shown when bad_apple.bin is not yet uploaded."""
    fb = display.canvas
    cx, cy = LANDSCAPE_WIDTH // 2, 62
    step = 0
    while True:
        inv = (step // 4) & 1
        bg = COLOR_BLACK if inv else COLOR_WHITE
        fg = COLOR_WHITE if inv else COLOR_BLACK
        fb.fill(bg)
        # Expanding/pulsing bitten apple silhouette
        r = 26 + (step % 4) * 4
        r2 = r * r
        bite_x = cx + r - 5
        bite_y = cy - 4
        for dy in range(-r, r + 1, 2):
            y = cy + dy
            for dx in range(-r, r + 1, 2):
                if dx * dx + dy * dy <= r2:
                    x = cx + dx
                    if (x - bite_x) * (x - bite_x) + (y - bite_y) * (y - bite_y) > 144:
                        fb.fill_rect(x, y, 2, 2, fg)
        # Stem & leaf
        fb.fill_rect(cx - 2, cy - r - 8, 4, 8, fg)
        fb.fill_rect(cx + 2, cy - r - 10, 8, 4, fg)

        fb.fill_rect(0, 114, LANDSCAPE_WIDTH, 38, COLOR_WHITE)
        fb.hline(6, 114, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        draw_text(fb, "bad_apple.bin が未転送です", 8, 118, COLOR_BLACK)
        draw_text(fb, "convert_bad_apple.py --copy", 8, 134, COLOR_BLACK)
        display.flush(_internal=True)
        step += 1
        if inputs is None:
            if step >= 3:
                return
            continue
        keys = inputs.poll()
        if any(k in ("LEFT", "CENTER", "BOOTSEL") for k in keys):
            return


def run_bad_apple(display, inputs=None, path="bad_apple.bin"):
    """Stream EPV1/EPV2/EPV3 Bad Apple!! at exact 1x real-time playback speed."""
    epd = display.epd
    prev_preset = epd.speed_preset
    prev_polish = display.polish_passes
    prev_mode = display.mode
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut

    # Single crisp zero-idle-voltage video LUT (~112ms @ FR7, kb=0, kw=0)
    video_lut = build_partial_lut(
        swap_polarity=epd.partial_swap_polarity,
        shake_frames=0,
        reset_frames=0,
        white_frames=12,
        black_frames=9,
        finish_black=0,
        keep_black=0,
        keep_white=0,
        frame_rate_code=0x7,
        vgh=epd.vgh,
        vsh1=epd.vsh1,
        vsh2=epd.vsh2,
        vsl=epd.vsl,
        vcom=epd.vcom,
    )

    try:
        display.set_mode(MODE_FAST)
        display.set_polish_passes(0)
        _begin_calib_screen(display)

        try:
            fh = open(path, "rb")
        except OSError:
            print("Bad Apple: {} not found, playing built-in preview.".format(path))
            epd.adaptive_partial = False
            epd.lut = video_lut
            epd._loaded_lut = None
            _run_bad_apple_builtin_preview(display, inputs)
            return

        with fh:
            hdr = fh.read(11)
            if len(hdr) < 11:
                display.show_text("Bad Apple エラー", ["ファイルが壊れています"], footer="◀/決定: 戻る")
                return
            magic, w, h, fps, frame_count = struct.unpack("<4sHHBH", hdr)
            is_deflate = (magic == b"EPV3")
            is_delta = magic in (b"EPV2", b"EPV3")
            half_res = (w == LANDSCAPE_WIDTH // 2 and h == LANDSCAPE_HEIGHT // 2)
            full_res = (w == LANDSCAPE_WIDTH and h == LANDSCAPE_HEIGHT)
            if magic not in (b"EPV1", b"EPV2", b"EPV3") or not (full_res or half_res) or frame_count == 0:
                display.show_text("Bad Apple エラー", ["非対応のフォーマットです"], footer="◀/決定: 戻る")
                return

            epd.adaptive_partial = False
            epd.lut = video_lut
            epd._loaded_lut = None

            raw_bytes = ((w + 7) // 8) * h
            small_buf = bytearray(raw_bytes) if half_res else None
            delta_buf = bytearray(raw_bytes) if is_delta else None
            decode_fn = _decode_epv3_frame if is_deflate else _decode_packbits
            full_rect = (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT)
            fps = max(1, int(fps))
            played = 0
            print("Bad Apple {}: {}x{}, {} frames @ {}fps (1x real-time, CTR:Pause, LEFT:Exit)".format(
                magic.decode(), w, h, frame_count, fps
            ))

            while True:
                fh.seek(11)
                play_start_ms = time.ticks_ms()
                f_idx = 0
                while f_idx < frame_count:
                    if inputs is not None:
                        keys = inputs.poll()
                        if any(k in ("LEFT", "BOOTSEL") for k in keys):
                            epd.finish_partial(wait=True)
                            return
                        if "CENTER" in keys:
                            epd.finish_partial(wait=True)
                            pause_t0 = time.ticks_ms()
                            print("Bad Apple: Paused")
                            while True:
                                keys = inputs.poll()
                                if any(k in ("LEFT", "BOOTSEL") for k in keys):
                                    return
                                if "CENTER" in keys:
                                    play_start_ms = time.ticks_add(
                                        play_start_ms,
                                        time.ticks_diff(time.ticks_ms(), pause_t0),
                                    ) if hasattr(time, "ticks_add") else (
                                        play_start_ms + time.ticks_diff(time.ticks_ms(), pause_t0)
                                    )
                                    print("Bad Apple: Resumed")
                                    break
                                time.sleep_ms(20)
                    else:
                        if played >= 6:
                            epd.finish_partial(wait=True)
                            return

                    # Compute target frame for exact 1x real-time playback.
                    # If slightly behind wall clock, fast-forward delta state without
                    # redrawing skipped frames so total duration matches 1.00x!
                    now_ms = time.ticks_ms()
                    target_idx = (max(0, time.ticks_diff(now_ms, play_start_ms)) * fps) // 1000
                    if target_idx >= frame_count:
                        break
                    decode_until = target_idx if target_idx > f_idx else f_idx

                    while f_idx <= decode_until and f_idx < frame_count:
                        len_bytes = fh.read(2)
                        if len(len_bytes) < 2:
                            f_idx = frame_count
                            break
                        plen = struct.unpack("<H", len_bytes)[0]
                        payload = fh.read(plen)
                        if len(payload) < plen:
                            f_idx = frame_count
                            break

                        if half_res:
                            if is_delta and f_idx > 0:
                                decode_fn(payload, delta_buf)
                                _xor_inplace(small_buf, delta_buf)
                            else:
                                decode_fn(payload, small_buf)
                        else:
                            if is_delta and f_idx > 0:
                                decode_fn(payload, delta_buf)
                                _xor_inplace(display.black_buf, delta_buf)
                            else:
                                decode_fn(payload, display.black_buf)
                        f_idx += 1

                    if f_idx > frame_count:
                        break
                    if half_res:
                        _upscale_2x_148x76(small_buf, display.black_buf)

                    # Wait for previous refresh to complete, then pace to exact 1x timestamp
                    epd.finish_partial(wait=True)
                    shown_frame = f_idx - 1
                    due_ms = (shown_frame * 1000) // fps
                    wait_ms = due_ms - time.ticks_diff(time.ticks_ms(), play_start_ms)
                    if wait_ms > 2 and inputs is not None:
                        time.sleep_ms(wait_ms)

                    display._sync_black(full_rect)
                    epd.start_partial(0, 0, epd.width, epd.height)
                    played += 1
                epd.finish_partial(wait=True)
    finally:
        epd.finish_partial(wait=True)
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        display.set_mode(prev_mode)
        display.set_speed_preset(prev_preset)
        display.set_polish_passes(prev_polish)


def show_system_info_screen(display, cfg, extra_lines=None, boot_ms=0):
    """Display system diagnostics: Wi-Fi/extra info, uptime, free RAM, timing & voltages."""
    up_s = max(0, time.ticks_diff(time.ticks_ms(), boot_ms) // 1000)
    up_h = up_s // 3600
    up_m = (up_s % 3600) // 60
    up_sec = up_s % 60
    mem_str = "N/A"
    if gc is not None and hasattr(gc, "mem_free"):
        try:
            gc.collect()
            mem_str = "{} KB".format(gc.mem_free() // 1024)
        except Exception:
            pass
    act_ms, pol_n, pol_ms = display.estimate_timing_ms()
    lines = []
    if extra_lines:
        lines.extend(list(extra_lines)[:2])
    lines.append("稼働:{:02d}:{:02d}:{:02d}  RAM:{}".format(up_h, up_m, up_sec, mem_str))
    lines.append("取得:{}秒 休止:{}秒 向き:{}度".format(
        cfg.get("poll_s", 5), cfg.get("auto_sleep_s", 0), display.rotation
    ))
    lines.append("描画:{} +仕上{}:{}".format(
        _fmt_sec(act_ms), pol_n, _fmt_sec(pol_ms)
    ))
    if len(lines) < 5:
        lines.append("VCOM:0x{:02X} VSH1:0x{:02X} 待機:{}".format(
            display.epd.vcom, display.epd.vsh1, "ON" if display.keep_analog else "OFF"
        ))
    display.show_text("システム情報", lines[:5], footer="◀/決定: メニューに戻る", clean=True)


def create_product_ui(display, inputs=None, cfg=None, callbacks=None, settings_path=SETTINGS_PATH):
    """Build the complete 3-level Pico e-Paper Cloud hierarchical UI.

    Returns (navigator, ui_state) where:
      - navigator is a MenuNavigator rooted at Level 1 (MENU)
      - ui_state exposes {"cfg", "menus", "sync_timing", "save", "apply_cfg", "show_info"}
    """
    if cfg is None:
        cfg = load_app_config(settings_path)
    cb = callbacks or {}
    boot_ms = cb.get("boot_ms", time.ticks_ms())
    timing_menus = []
    nav_ref = [None]

    def sync_timing_display():
        polish_item.options = _make_polish_options(display.epd)
        polish_item.index = max(0, min(5, display.polish_passes))
        act_ms, pol_n, pol_ms = display.estimate_timing_ms()
        if display.mode == MODE_QUALITY:
            footer = "20.0s (3色) ◀戻る"
        elif pol_n > 0:
            footer = "{} +仕上{}:{} ◀戻る".format(_fmt_sec(act_ms), pol_n, _fmt_sec(pol_ms))
        else:
            footer = "{} (仕上OFF) ◀戻る".format(_fmt_sec(act_ms))
        for m in timing_menus:
            m.footer = footer
        print("[Timing] active={}ms ({}) | polish={}x ({}ms / {})".format(
            act_ms, _fmt_sec(act_ms), pol_n, pol_ms, _fmt_sec(pol_ms)
        ))

    def _capture_cfg():
        cfg["led"] = bool(led_item.value)
        cfg["alert_border"] = bool(alert_border_item.value)
        cfg["poll_s"] = POLL_MAP.get(poll_item.value, 5)
        cfg["auto_sleep_s"] = AUTO_SLEEP_MAP.get(auto_sleep_item.value, 0)
        cfg["home_full_clean_s"] = HOME_CLEAN_MAP.get(home_clean_item.value, 60)
        cfg["keep_warm"] = bool(keep_warm_item.value)
        cfg["rotation"] = display.rotation
        cfg["accent_color"] = display.accent_color
        cfg["theme"] = display.theme
        cfg["mode"] = display.mode
        cfg["speed_preset"] = display.epd.speed_preset
        cfg["polish_passes"] = display.polish_passes
        cfg["vcom"] = display.epd.vcom
        cfg["vsh1"] = display.epd.vsh1
        cfg["vsl"] = display.epd.vsl
        cfg["fr_code"] = FR_MAP.get(fr_item.value, None)
        cfg["easy_dark"] = easy_dark_item.index
        cfg["easy_white"] = easy_white_item.index
        cfg["easy_blk_ghost"] = easy_blk_ghost_item.index
        cfg["easy_wht_ghost"] = easy_wht_ghost_item.index
        cfg["easy_refresh"] = easy_refresh_item.index
        cfg["easy_red"] = easy_red_item.index
        return cfg

    # --- Callbacks for Hardware & Net items ---
    def on_led(val):
        cfg["led"] = bool(val)
        if inputs is not None:
            inputs.set_led_enabled(cfg["led"])
        print("Status LED ->", "ON" if cfg["led"] else "OFF")

    def on_alert_border(val):
        cfg["alert_border"] = bool(val)
        print("Alert Border ->", "ON" if cfg["alert_border"] else "OFF")

    def on_poll(val):
        cfg["poll_s"] = POLL_MAP.get(val, 5)
        print("Poll cycle ->", val, "({}s)".format(cfg["poll_s"]))

    def on_auto_sleep(val):
        cfg["auto_sleep_s"] = AUTO_SLEEP_MAP.get(val, 0)
        print("Auto sleep ->", val, "({}s)".format(cfg["auto_sleep_s"]))

    def on_home_clean(val):
        cfg["home_full_clean_s"] = HOME_CLEAN_MAP.get(val, 60)
        print("Home full clean ->", val, "({}s)".format(cfg["home_full_clean_s"]))

    def on_keep_warm(val):
        cfg["keep_warm"] = bool(val)
        display.set_keep_analog(cfg["keep_warm"])
        print("Keep Warm ->", "ON" if cfg["keep_warm"] else "OFF")

    def on_rotation(val):
        deg = ROTATION_MAP.get(val, 0)
        cfg["rotation"] = deg
        display.set_rotation(deg)
        if inputs is not None:
            inputs.set_rotated_180(deg == 180)
        print("Rotation -> {} deg".format(deg))

    def on_accent(val):
        col = ACCENT_MAP.get(val, "red")
        cfg["accent_color"] = col
        display.set_accent_color(col)
        print("Accent color ->", col)

    def on_save_settings():
        ok = save_app_config(_capture_cfg(), settings_path)
        tag_msg = "Saved to " + settings_path if ok else "Save failed!"
        print(tag_msg)
        display.show_text(
            "設定を保存しました" if ok else "保存に失敗しました",
            [
                "保存先: " + settings_path,
                "LED:{} 赤枠:{} 高速待機:{}".format(
                    "ON" if cfg["led"] else "OFF",
                    "ON" if cfg["alert_border"] else "OFF",
                    "ON" if cfg["keep_warm"] else "OFF",
                ),
                "取得:{}秒 休止:{}秒 向き:{}度".format(
                    cfg["poll_s"], cfg["auto_sleep_s"], cfg["rotation"]
                ),
                "速度:{} 仕上げ:{}回".format(cfg["speed_preset"], cfg["polish_passes"]),
            ],
            footer="◀/決定: メニューに戻る",
            clean=False,
        )

    # --- Expert ChoiceItems ---
    def on_speed(val):
        if val.startswith("3色"):
            display.set_mode(MODE_QUALITY)
        else:
            display.set_mode(MODE_FAST)
            display.set_speed_preset(SPEED_MAP[val])
        cfg["mode"] = display.mode
        cfg["speed_preset"] = display.epd.speed_preset
        sync_timing_display()
        print("Speed ->", val)

    def on_polish(_val):
        passes = polish_item.index
        display.set_polish_passes(passes)
        cfg["polish_passes"] = passes
        sync_timing_display()
        print("Auto Polish ->", polish_item.value)

    def on_vcom(val):
        code = VCOM_MAP[val]
        display.set_voltages(vcom=code)
        cfg["vcom"] = code
        print("VCOM -> 0x{:02X} ({})".format(code, val))

    def on_source_v(val):
        vsh1, vsl = SOURCE_V_MAP[val]
        display.set_voltages(vsh1=vsh1, vsl=vsl)
        cfg["vsh1"] = vsh1
        cfg["vsl"] = vsl
        print("Source V -> {} (VSH1=0x{:02X}, VSL=0x{:02X})".format(val, vsh1, vsl))

    def on_fr(val):
        code = FR_MAP[val]
        display.set_frame_rate(code)
        cfg["fr_code"] = code
        sync_timing_display()
        print("Frame rate ->", val)

    def on_border(val):
        display.set_border(BORDER_MAP[val])
        print("Border ->", val)

    def on_theme(val):
        display.set_theme(THEME_DARK if val == "ダーク" else THEME_LIGHT)
        cfg["theme"] = display.theme
        print("Theme ->", val)

    # --- Instantiate Widgets initialized from cfg ---
    led_item = ToggleItem("状態LED", value=cfg.get("led", True), on_change=on_led)
    alert_border_item = ToggleItem("新着の赤枠通知", value=cfg.get("alert_border", True), on_change=on_alert_border)
    poll_item = ChoiceItem(
        "取得間隔",
        ["5秒", "15秒", "30秒", "60秒", "5分"],
        value=_key_for_value(POLL_MAP, cfg.get("poll_s", 5), "5秒"),
        on_change=on_poll,
    )
    auto_sleep_item = ChoiceItem(
        "自動スリープ",
        ["OFF", "1分", "5分", "15分"],
        value=_key_for_value(AUTO_SLEEP_MAP, cfg.get("auto_sleep_s", 0), "OFF"),
        on_change=on_auto_sleep,
    )
    home_clean_item = ChoiceItem(
        "ホーム自動清書",
        ["1分", "3分", "5分", "OFF"],
        value=_key_for_value(HOME_CLEAN_MAP, cfg.get("home_full_clean_s", 60), "1分"),
        on_change=on_home_clean,
    )
    keep_warm_item = ToggleItem("高速待機", value=cfg.get("keep_warm", True), on_change=on_keep_warm)
    rotation_item = ChoiceItem(
        "画面の向き",
        ["0度", "180度"],
        value=_key_for_value(ROTATION_MAP, cfg.get("rotation", 0), "0度"),
        on_change=on_rotation,
    )
    accent_item = ChoiceItem(
        "清書の色",
        ["赤+黒", "黒のみ"],
        value=_key_for_value(ACCENT_MAP, cfg.get("accent_color", "red"), "赤+黒"),
        on_change=on_accent,
    )

    speed_val = "3色 20.0s" if cfg.get("mode") == MODE_QUALITY else _key_for_value(
        SPEED_MAP, cfg.get("speed_preset", "turbo260"), "高速 .38s"
    )
    speed_item = ChoiceItem(
        "更新速度",
        ["最速 .19s", "高速 .38s", "標準 .52s", "精細 .84s", "3色 20.0s"],
        value=speed_val,
        on_change=on_speed,
    )
    polish_item = ChoiceItem(
        "自動仕上げ",
        _make_polish_options(display.epd),
        index=max(0, min(5, int(cfg.get("polish_passes", 5)))),
        on_change=on_polish,
    )
    vcom_item = ChoiceItem(
        "VCOM電圧",
        list(VCOM_MAP.keys()),
        value=_key_for_value(VCOM_MAP, cfg.get("vcom", 0x24), "-0.90V(24)"),
        on_change=on_vcom,
    )
    source_v_item = ChoiceItem(
        "駆動電圧",
        list(SOURCE_V_MAP.keys()),
        value=_key_for_value(SOURCE_V_MAP, (cfg.get("vsh1", 0x41), cfg.get("vsl", 0x32)), "15.0V 標準"),
        on_change=on_source_v,
    )
    fr_item = ChoiceItem(
        "フレーム速度",
        list(FR_MAP.keys()),
        value=_key_for_value(FR_MAP, cfg.get("fr_code", None), "自動"),
        on_change=on_fr,
    )
    border_item = ChoiceItem("外枠の色", list(BORDER_MAP.keys()), value="Hi-Z", on_change=on_border)
    theme_item = ChoiceItem(
        "テーマ",
        ["ライト", "ダーク"],
        value="ダーク" if cfg.get("theme") == THEME_DARK else "ライト",
        on_change=on_theme,
    )

    # 初心者向けかんたん調整（更新時間に影響する項目だけ秒表示）
    easy_dark_item = ChoiceItem("黒を濃く", ["標準 (+0s)", "+1 (+0.05s)", "+2 (+0.10s)"], index=int(cfg.get("easy_dark", 0)))
    easy_white_item = ChoiceItem("白を白く", ["標準 (+0s)", "+1 (+0.16s)", "+2 (+0.32s)"], index=int(cfg.get("easy_white", 0)))
    easy_blk_ghost_item = ChoiceItem("黒の残像対策", ["標準 (+0s)", "強 +0.25s", "最大 +0.50s"], index=int(cfg.get("easy_blk_ghost", 0)))
    easy_wht_ghost_item = ChoiceItem("白の残像対策", ["標準 (+0s)", "強 +0.02s", "最大 +0.04s"], index=int(cfg.get("easy_wht_ghost", 0)))
    easy_refresh_item = ChoiceItem("自動リフレッシュ", ["手動", "10回ごと", "5回ごと", "強め"], index=int(cfg.get("easy_refresh", 0)))
    easy_red_item = ChoiceItem("赤み対策", ["標準 (+0s)", "中 +0.03s", "最大 +0.06s"], index=int(cfg.get("easy_red", 0)))

    def apply_easy_tune(_val=None):
        base_preset = SPEED_PRESETS.get(display.epd.speed_preset, SPEED_PRESETS["turbo260"])
        base_prof = PARTIAL_PROFILES.get(base_preset[0], PARTIAL_PROFILES["snap"])
        reset_f = base_prof[2]
        white_f = base_prof[3]
        black_f = base_prof[4]
        fin_b = base_prof[5]
        keep_b = base_prof[6]
        keep_w = base_prof[7]
        p1_w, p1_b, p2_w, p2_b, p_fr = base_preset[1], base_preset[2], base_preset[3], base_preset[4], base_preset[5]
        vcom_val = VCOM_MAP.get(vcom_item.value, 0x24)

        db = easy_dark_item.index
        black_f += db * 3
        fin_b += db * 2
        p1_b += db * 2

        ww = easy_white_item.index
        if ww == 1:
            vcom_val = min(vcom_val, 0x1E)
        elif ww == 2:
            vcom_val = min(vcom_val, 0x18)
        keep_w += ww
        p2_w += ww * 4

        bg = easy_blk_ghost_item.index
        white_f += bg * 5
        keep_w += bg
        p1_w += bg * 4
        p2_w += bg * 4
        if bg > 0 and display.polish_passes < 2:
            display.set_polish_passes(2)

        wg = easy_wht_ghost_item.index
        fin_b += wg * 2
        if wg > 0:
            keep_b = min(3, keep_b + 1)
        p1_b += wg * 2

        rt = easy_red_item.index
        if rt > 0:
            reset_f += rt * 3
            keep_b = 0
            black_f = max(12, black_f - rt * 2)
            fin_b = max(3, fin_b - rt)
            p1_b = max(0, p1_b - rt * 3)

        mr_idx = easy_refresh_item.index
        if mr_idx == 0:
            display.full_refresh_every = 0
        elif mr_idx == 1:
            display.full_refresh_every = 10
        elif mr_idx == 2:
            display.full_refresh_every = 5
        elif mr_idx == 3:
            display.full_refresh_every = 8
            white_f += 4
            if display.polish_passes < 2:
                display.set_polish_passes(2)

        display.epd.vcom = vcom_val
        display.epd._p1_w, display.epd._p1_b = p1_w, p1_b
        display.epd._p2_w, display.epd._p2_b = p2_w, p2_b
        display.epd._polish_fr = p_fr
        display.set_fresh_pulses(
            white_frames=white_f,
            black_frames=black_f,
            finish_black=fin_b,
            keep_white=keep_w,
            keep_black=keep_b,
            reset_frames=reset_f,
        )
        _capture_cfg()
        sync_timing_display()

    for easy_it in (
        easy_dark_item,
        easy_white_item,
        easy_blk_ghost_item,
        easy_wht_ghost_item,
        easy_refresh_item,
        easy_red_item,
    ):
        easy_it.on_change = apply_easy_tune

    def apply_loaded_cfg():
        display.set_theme(cfg.get("theme", THEME_LIGHT))
        display.set_rotation(cfg.get("rotation", 0))
        display.set_accent_color(cfg.get("accent_color", "red"))
        display.set_keep_analog(cfg.get("keep_warm", True))
        if inputs is not None:
            inputs.set_led_enabled(cfg.get("led", True))
            inputs.set_rotated_180(cfg.get("rotation", 0) == 180)
        if cfg.get("mode") == MODE_QUALITY:
            display.set_mode(MODE_QUALITY)
        else:
            display.set_mode(MODE_FAST)
            preset = cfg.get("speed_preset", "turbo260")
            if preset in SPEED_PRESETS:
                display.set_speed_preset(preset)
        display.set_polish_passes(cfg.get("polish_passes", 5))
        display.set_voltages(
            vsh1=cfg.get("vsh1", 0x41),
            vsl=cfg.get("vsl", 0x32),
            vcom=cfg.get("vcom", 0x24),
        )
        if cfg.get("fr_code") is not None:
            display.set_frame_rate(cfg["fr_code"])
        if any(
            int(cfg.get(k, 0)) > 0
            for k in ("easy_dark", "easy_white", "easy_blk_ghost", "easy_wht_ghost", "easy_refresh", "easy_red")
        ):
            apply_easy_tune()
        sync_timing_display()

    def show_info():
        extra = cb["get_system_info"]() if cb.get("get_system_info") else None
        show_system_info_screen(display, _capture_cfg(), extra_lines=extra, boot_ms=boot_ms)

    def on_status():
        if cb.get("on_status"):
            cb["on_status"]()
        else:
            show_info()

    def on_sync():
        if cb.get("on_sync"):
            if nav_ref[0] is not None:
                nav_ref[0].close()
            cb["on_sync"]()
        else:
            display.show_text(
                "最新メッセージ取得",
                ["デモモード（Wi-Fi未接続）", "本番は main.py で同期します"],
                footer="◀/決定: メニューに戻る",
            )

    def on_back_home():
        if nav_ref[0] is not None:
            nav_ref[0].close()
        if cb.get("on_home"):
            cb["on_home"]()

    def on_repair_qr():
        if cb.get("on_repair_qr"):
            if nav_ref[0] is not None:
                nav_ref[0].close()
            cb["on_repair_qr"]()
        else:
            act_ms, pol_n, _ = display.estimate_timing_ms()
            display.show_qr(
                "QR再ペアリング",
                "https://pbl.s-t.work/#demo",
                [
                    "スマホでQR読取",
                    "速度 " + _fmt_sec(act_ms),
                    "仕上げ:{}回".format(pol_n),
                    "◀戻る",
                ],
                clean=True,
            )

    def on_reboot():
        if cb.get("on_reboot"):
            cb["on_reboot"]()
            return
        display.show_text(
            "再起動しています...",
            ["状態を保存して再起動します", "教員the room"],
            footer="しばらくお待ちください",
        )
        display.wait_idle()
        if hasattr(machine, "reset"):
            try:
                machine.reset()
                return
            except Exception:
                pass
        print("Reboot requested (simulator fallback: returning to menu).")

    def reset_all_defaults():
        display.reset_defaults()
        cfg.clear()
        cfg.update(DEFAULT_APP_CONFIG)
        if inputs is not None:
            inputs.set_led_enabled(True)
            inputs.set_rotated_180(False)
        led_item.value = True
        alert_border_item.value = True
        poll_item.value = "5秒"
        auto_sleep_item.value = "OFF"
        home_clean_item.value = "1分"
        keep_warm_item.value = True
        rotation_item.value = "0度"
        accent_item.value = "赤+黒"
        speed_item.value = "高速 .38s"
        vcom_item.value = "-0.90V(24)"
        source_v_item.value = "15.0V 標準"
        fr_item.value = "自動"
        border_item.value = "Hi-Z"
        theme_item.value = "ライト"
        easy_dark_item.index = 0
        easy_white_item.index = 0
        easy_blk_ghost_item.index = 0
        easy_wht_ghost_item.index = 0
        easy_refresh_item.index = 0
        easy_red_item.index = 0
        save_app_config(cfg, settings_path)
        sync_timing_display()
        print("All settings reset to defaults!")
        if nav_ref[0] is not None:
            nav_ref[0].reshow(clean=True)

    def _run_interactive_calib(fn):
        fn()
        _capture_cfg()
        sync_timing_display()
        if inputs is not None and nav_ref[0] is not None:
            nav_ref[0].reshow(clean=True)

    def _apply_quick_status(loc, border_mode):
        if nav_ref[0] is not None:
            nav_ref[0].close()
        if cb.get("on_quick_status"):
            cb["on_quick_status"](loc, border_mode)
        else:
            display.show_teacher_board(loc, "", clean=False)
            if border_mode and border_mode != "hiz":
                display.set_border(border_mode)

    # --- Level 2 (from Root): ワンタッチ在室クイック切替（現在地のみ変更・本文はWeb専用） ---
    quick_status_menu = Menu(
        display,
        title="◀ 在室クイック切替",
        items=[
            ActionItem(
                loc,
                tag=tag,
                on_select=(lambda l=loc, b=bdr: _apply_quick_status(l, b)),
            )
            for loc, bdr, tag in QUICK_STATUS_PRESETS
        ],
    )

    # --- Level 3A: 画面・かんたん調整 ---
    display_menu = Menu(
        display,
        title="◀ 設定 ▶ 画面",
        items=[
            easy_dark_item,
            easy_white_item,
            easy_blk_ghost_item,
            easy_wht_ghost_item,
            easy_refresh_item,
            easy_red_item,
            theme_item,
            rotation_item,
            accent_item,
        ],
    )

    # --- Level 3B: 本体・通信設定 ---
    hw_menu = Menu(
        display,
        title="◀ 設定 ▶ 本体・通信",
        items=[
            led_item,
            alert_border_item,
            poll_item,
            auto_sleep_item,
            keep_warm_item,
            home_clean_item,
            border_item,
            ActionItem("設定を保存", tag="[保存]", on_select=on_save_settings),
        ],
    )

    # --- Level 3C: 詳細・キャリブ ---
    expert_menu = Menu(
        display,
        title="◀ 設定 ▶ 詳細",
        items=[
            speed_item,
            polish_item,
            vcom_item,
            source_v_item,
            fr_item,
            ActionItem("駆動電圧テスト", tag="[調整]", on_select=lambda: _run_interactive_calib(lambda: run_source_v_calibration(display, inputs, source_v_item))),
            ActionItem("白レベル調整", tag="[調整]", on_select=lambda: _run_interactive_calib(lambda: run_white_calibration(display, inputs))),
            ActionItem("黒レベル調整", tag="[調整]", on_select=lambda: _run_interactive_calib(lambda: run_black_calibration(display, inputs))),
            ActionItem("VCOM調整", tag="[調整]", on_select=lambda: _run_interactive_calib(lambda: run_vcom_calibration(display, inputs, vcom_item))),
            ActionItem("仕上げ回数比較", tag="[比較]", on_select=lambda: _run_interactive_calib(lambda: run_polish_comparison(display, inputs, polish_item))),
            ActionItem("ビフォーアフター", tag="[体験]", on_select=lambda: _run_interactive_calib(lambda: run_before_after_demo(display, inputs))),
            ActionItem("スネークゲーム", tag="[遊]", on_select=lambda: _run_interactive_calib(lambda: run_snake_game(display, inputs))),
            ActionItem("Bad Apple再生", tag="[動画]", on_select=lambda: _run_interactive_calib(lambda: run_bad_apple(display, inputs))),
            ActionItem("描画速度計測", tag="[計測]", on_select=lambda: run_speed_benchmark(display)),
            ActionItem("残像テスト", tag="[実行]", on_select=lambda: run_ghost_stress(display)),
        ],
    )

    # --- Level 3D: システム・電源 ---
    system_items = [
        ActionItem("システム情報", tag="[情報]", on_select=show_info),
        ActionItem("高速リフレッシュ", tag="[実行]", on_select=lambda: display.force_clean(fast=True)),
        ActionItem("完全リフレッシュ", tag="[実行]", on_select=lambda: display.force_clean(fast=False)),
        ActionItem("初期設定に戻す", tag="[初期化]", on_select=reset_all_defaults),
        ActionItem("QR再ペアリング", tag="[QR]", on_select=on_repair_qr),
        ActionItem("再起動", tag="[実行]", on_select=on_reboot),
    ]
    if cb.get("on_exit") is not None:
        system_items.append(ActionItem("スリープ終了", tag="[終了]", on_select=cb["on_exit"]))
    system_menu = Menu(display, title="◀ 設定 ▶ システム", items=system_items)

    # --- Level 2: 設定ハブ ---
    settings_menu = Menu(
        display,
        title="◀ 設定",
        items=[
            SubmenuItem("画面・かんたん調整", target=display_menu),
            SubmenuItem("本体・通信設定", target=hw_menu),
            SubmenuItem("詳細・キャリブ", target=expert_menu),
            SubmenuItem("システム・電源", target=system_menu),
        ],
    )

    # --- Level 1: メインメニュー ---
    root_menu = Menu(
        display,
        title="メニュー",
        items=[
            ActionItem("ボードに戻る", tag="[戻る]", on_select=on_back_home),
            SubmenuItem("在室クイック切替", target=quick_status_menu),
            ActionItem("最新を取得", tag="[更新]", on_select=on_sync),
            ActionItem("端末の状態", tag="[情報]", on_select=on_status),
            SubmenuItem("設定", target=settings_menu),
        ],
    )

    timing_menus.extend([display_menu, expert_menu])
    nav = MenuNavigator(display, root_menu, on_exit=cb.get("on_home"))
    nav_ref[0] = nav
    apply_loaded_cfg()

    ui_state = {
        "cfg": cfg,
        "menus": {
            "root": root_menu,
            "quick_status": quick_status_menu,
            "settings": settings_menu,
            "display": display_menu,
            "hw": hw_menu,
            "expert": expert_menu,
            "system": system_menu,
        },
        "sync_timing": sync_timing_display,
        "save": lambda: save_app_config(_capture_cfg(), settings_path),
        "apply_cfg": apply_loaded_cfg,
        "show_info": show_info,
    }
    return nav, ui_state


def create_lab_menu(display, inputs=None, on_exit=None):
    """Compatibility wrapper returning the hierarchical MenuNavigator."""
    nav, _ = create_product_ui(display, inputs=inputs, callbacks={"on_exit": on_exit})
    return nav


def run_lab(display=None, inputs=None):
    """Run the full Pico e-Paper Cloud interactive product UI demo (Level 0..3)."""
    own_display = display is None
    own_inputs = inputs is None
    if own_display:
        display = Display(mode=MODE_FAST, speed_preset="turbo260", polish_passes=5)
    if own_inputs:
        inputs = ButtonInput(enable_serial=True)

    running = [True]
    boot_ms = time.ticks_ms()
    demo_msgs = [
        ("2階 職員室", "授業中です。15時ごろ職員室へ戻ります。"),
        ("体育館前", "部活動の指導中です。急用は職員室までお願いします。"),
        ("3階 302教室", "会議中です（14:30〜）。終了後すぐ戻ります。"),
    ]
    state = {
        "screen": "home",   # "home", "menu", "overlay", "sleeping"
        "msg_idx": 0,
        "alert_active": False,
        "last_input_ms": time.ticks_ms(),
        "home_entered_ms": time.ticks_ms(),
        "home_needs_full_clean": True,
    }

    def render_home(clean=False, force_full=False):
        state["screen"] = "home"
        loc, msg = demo_msgs[state["msg_idx"]]
        display.show_teacher_board(
            loc,
            msg,
            force_full=force_full,
            clean=clean,
        )
        state["home_entered_ms"] = time.ticks_ms()
        state["home_needs_full_clean"] = not force_full

    def demo_sync():
        state["msg_idx"] = (state["msg_idx"] + 1) % len(demo_msgs)
        render_home(clean=False, force_full=False)
        if ui_state["cfg"].get("alert_border", True):
            display.set_border("red")
            state["alert_active"] = True

    def demo_quick_status(loc, border_mode):
        state["screen"] = "home"
        _, existing_msg = demo_msgs[state["msg_idx"]]
        demo_msgs[state["msg_idx"]] = (loc, existing_msg)
        render_home(clean=False, force_full=False)
        if border_mode and border_mode != "hiz":
            display.set_border(border_mode)
            state["alert_active"] = (border_mode == "red")

    def stop_lab():
        running[0] = False

    nav, ui_state = create_product_ui(
        display,
        inputs=inputs,
        callbacks={
            "boot_ms": boot_ms,
            "on_home": lambda: render_home(clean=False),
            "on_sync": demo_sync,
            "on_quick_status": demo_quick_status,
            "on_exit": stop_lab,
            "get_system_info": lambda: ["モード: スタンドアロンデモ", "Wi-Fi: 未接続"],
        },
    )

    print(
        "Pico e-Paper Cloud UI ready! (preset={}, polish={}x, rot={}, serial={}, irq={})".format(
            display.epd.speed_preset,
            display.polish_passes,
            display.rotation,
            inputs.serial_enabled,
            inputs.irq_enabled,
        )
    )
    render_home(clean=False)
    print("Home Board shown. Arrows:Menu  Enter:Sync  L:Back")

    try:
        while running[0]:
            keys = inputs.poll()
            if keys:
                state["last_input_ms"] = time.ticks_ms()
                print("Keys:", keys)
                if state["screen"] == "sleeping":
                    state["screen"] = "home"
                    render_home(clean=False)
                elif nav.visible:
                    nav.handle_keys(keys)
                    if not nav.visible and state["screen"] == "menu":
                        # Action opened an overlay screen (Info/Bench/QR/Saved)
                        state["screen"] = "overlay"
                elif state["screen"] == "overlay":
                    if any(k in ("LEFT", "CENTER", "UP", "DOWN") for k in keys):
                        state["screen"] = "menu"
                        nav.reshow(clean=True)
                else:
                    # Level 0: Home / Message Board
                    if "CENTER" in keys:
                        if state["alert_active"]:
                            display.set_border("white")
                            state["alert_active"] = False
                        else:
                            demo_sync()
                    else:
                        if state["alert_active"]:
                            display.set_border("white")
                            state["alert_active"] = False
                        state["screen"] = "menu"
                        nav.open(clean=False, reset_cursor=True)

            # Home 1-minute auto 20s full refresh (draws crisp zero-ghosting final board once)
            clean_s = ui_state["cfg"].get("home_full_clean_s", 60)
            if (
                clean_s > 0
                and state["screen"] == "home"
                and state["home_needs_full_clean"]
                and not display.is_busy()
                and time.ticks_diff(time.ticks_ms(), state["home_entered_ms"]) >= clean_s * 1000
            ):
                print("Home 20s full clean refresh triggered after {}s.".format(clean_s))
                render_home(force_full=True)

            # Honor Auto Sleep timer when idle on Home
            auto_s = ui_state["cfg"].get("auto_sleep_s", 0)
            if (
                auto_s > 0
                and state["screen"] == "home"
                and not display.is_busy()
                and time.ticks_diff(time.ticks_ms(), state["last_input_ms"]) >= auto_s * 1000
            ):
                print("Auto sleep triggered after {}s idle.".format(auto_s))
                display.sleep()
                state["screen"] = "sleeping"

            display.tick()
            time.sleep_ms(2)
    finally:
        if own_inputs:
            inputs.stop()
        if own_display:
            display.sleep()
        print("Pico e-Paper Cloud UI exited cleanly.")
