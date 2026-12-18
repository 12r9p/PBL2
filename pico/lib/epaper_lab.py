"""On-device interactive e-Paper Calibration, Live Tuning & Beginner Easy-Fix Lab.

Provides both:
  - Beginner-friendly symptom-based Easy Fix controls (Darker black, Whiter white,
    Fix black ghosting, Fix white ghosting/blur, More refresh, Fix red tint)
  - Full expert controls & 4-band hardware calibrations (Source V, VCOM, White,
    Black, Polish 0/1/2) with live interactive selection & one-click Reset Default.
"""

try:
    import utime as time
except ImportError:
    import time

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
    THEME_DARK,
    THEME_LIGHT,
)

VCOM_MAP = {
    "-0.90V(24)": 0x24,
    "-1.10V(2C)": 0x2C,
    "-1.35V(36)": 0x36,
    "-0.60V(18)": 0x18,
    "-0.40V(10)": 0x10,
}

SOURCE_V_MAP = {
    "15.0V Std":  (0x41, 0x32),
    "14.0V Soft": (0x3C, 0x2E),
    "13.0V Mild": (0x37, 0x2A),
    "16.0V Hi":   (0x46, 0x36),
}

FR_MAP = {
    "Auto":        None,
    "FR5 ~0.46s":  0x5,
    "FR6 ~0.38s":  0x6,
    "FR7 ~0.30s":  0x7,
}

BORDER_MAP = {
    "Hi-Z (0s)":  "hiz",
    "White 1.0s": "white",
    "Black 1.2s": "black",
    "Red  2.2s":  "red",
}

SPEED_MAP = {
    "Ultra .19s": "ultra",
    "Turbo .38s": "turbo260",
    "Balnc .52s": "balanced",
    "Crisp .84s": "crisp",
}

POLISH_STEPS = (0, 1, 2, 3, 4, 5)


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
        opts.append("{}x (+{:.2f}s)".format(n, tot / 1000.0))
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
    t0 = time.ticks_ms()
    epd.display_partial(0, lx, LANDSCAPE_HEIGHT, lw)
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
    epd = display.epd
    epd.display_partial(0, 0, bar_h, LANDSCAPE_WIDTH)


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
        ("13V", 0x37, 0x2A, "13.0V Mild"),
        ("14V", 0x3C, 0x2E, "14.0V Soft"),
        ("15V", 0x41, 0x32, "15.0V Std"),
        ("16V", 0x46, 0x36, "16.0V Hi"),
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
        epd.display_partial(LANDSCAPE_HEIGHT - 130, 0, 34, LANDSCAPE_WIDTH)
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
        epd.display_partial(LANDSCAPE_HEIGHT - 131, 0, 16, LANDSCAPE_WIDTH)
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
    """3-column comparison (0 / 1 / 2-Pass Polish); Enter directly applies chosen pass count."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    col_w = 96
    margin = 4
    cols = [
        ("0-PASS", 0),
        ("1-PASS", 1),
        ("2-PASS", 2),
    ]
    prev_max = epd.polish_max_passes
    try:
        epd.polish_max_passes = 2
        for i, (label, _) in enumerate(cols):
            x0 = margin + i * col_w
            fb.fill_rect(x0, 0, col_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(label, x0 + 18, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, col_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 8, 24, col_w - 16, 26, COLOR_BLACK)
        display._sync_black((0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT))
        epd.display_partial(0, 0, epd.width, epd.height)
        if epd._unpolished_rect is not None:
            ux0, uy0, ux1, uy1 = epd._unpolished_rect
            epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
            epd._unpolished_rect = None
            epd._polish_stage = 0

        for i, (label, passes) in enumerate(cols):
            x0 = margin + i * col_w
            fb.fill_rect(x0 + 8, 24, col_w - 16, 26, COLOR_WHITE)
            _draw_round_rect(fb, x0 + 6, 26, col_w - 12, 20)
            fb.text("Erased", x0 + 22, 32, COLOR_BLACK)
            fb.text("AaBb1234", x0 + 14, 58, COLOR_BLACK)
            _draw_mini_qr(fb, x0 + 12, 74, size=24)
            fb.fill_rect(x0 + 44, 74, 42, 24, COLOR_BLACK)
            fb.text("BLK", x0 + 53, 82, COLOR_WHITE)

            display._sync_black((x0, 0, col_w, LANDSCAPE_HEIGHT))
            t0 = time.ticks_ms()
            epd.display_partial(0, x0, LANDSCAPE_HEIGHT, col_w)
            t_main = time.ticks_diff(time.ticks_ms(), t0)

            t_pol = 0
            if passes >= 1:
                time.sleep_ms(200)
                tp = time.ticks_ms()
                epd.polish(pass_num=1)
                t_pol += time.ticks_diff(time.ticks_ms(), tp)
            if passes >= 2:
                time.sleep_ms(300)
                tp = time.ticks_ms()
                epd.polish(pass_num=2)
                t_pol += time.ticks_diff(time.ticks_ms(), tp)

            if epd._unpolished_rect is not None:
                ux0, uy0, ux1, uy1 = epd._unpolished_rect
                epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
                epd._unpolished_rect = None
                epd._polish_stage = 0

            fb.text("{}ms".format(t_main), x0 + 14, 106, COLOR_BLACK)
            fb.text("+{}ms".format(t_pol), x0 + 14, 118, COLOR_BLACK)
            display._sync_black((x0, 102, col_w, 28))
            epd.display_partial(LANDSCAPE_HEIGHT - 130, x0, 28, col_w)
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
        display, inputs, ["P0", "P1", "P2"], initial_idx=min(2, display.polish_passes),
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

    display.clear_canvas()
    fb.text("GHOSTING STRESS RESULT", 8, 10, COLOR_BLACK)
    fb.hline(6, 24, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
    fb.text("4x full-area inverted stress", 8, 36, COLOR_BLACK)
    fb.text("recovered via fast partial", 8, 54, COLOR_BLACK)
    fb.text("Watch Auto-Polish clean white!", 8, 76, COLOR_BLACK)
    fb.text("VCOM=0x{:02X}  VSH1=0x{:02X}".format(display.epd.vcom, display.epd.vsh1), 8, 102, COLOR_BLACK)
    fb.hline(6, 132, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
    fb.text("LEFT/CTR: Clean back to menu", 8, 139, COLOR_BLACK)
    display.flush(_internal=True)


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
        "Pre:{} Est:{} +P{}:{}".format(epd.speed_preset, _fmt_sec(est_ms), est_n, _fmt_sec(est_pol)),
        "Toggle:{}ms  Row:{}ms".format(t_tog, t_row),
        "Popup: {}ms  Page:{}ms".format(t_pop, t_page),
        "Pol1:{}ms  P2-{}:{}ms".format(t_p1, max(2, pol_ran), t_prest),
        "VCOM:0x{:02X} VSH1:0x{:02X}".format(epd.vcom, epd.vsh1),
    ]
    print("Speed Bench:", " | ".join(lines))
    display.show_text("SPEED BENCHMARK", lines, footer="LEFT/CTR: Clean back to menu")


def create_lab_menu(display, inputs=None, on_exit=None):
    """Build the full Easy-Fix + Expert Config + Calibration Lab Menu."""
    menu_ref = [None]

    def sync_timing_display():
        polish_item.options = _make_polish_options(display.epd)
        polish_item.index = max(0, min(5, display.polish_passes))
        act_ms, pol_n, pol_ms = display.estimate_timing_ms()
        if display.mode == MODE_QUALITY:
            footer = "20.0s (3-Color)"
        elif pol_n > 0:
            footer = "{} +P{}:{}".format(_fmt_sec(act_ms), pol_n, _fmt_sec(pol_ms))
        else:
            footer = "{} (Polish OFF)".format(_fmt_sec(act_ms))
        if menu_ref[0] is not None:
            menu_ref[0].footer = footer
        print("[Timing] active={}ms ({}) | polish={}x ({}ms / {})".format(
            act_ms, _fmt_sec(act_ms), pol_n, pol_ms, _fmt_sec(pol_ms)
        ))

    # Expert ChoiceItems (declared upfront so Easy Fix & Calibs stay synced with them)
    def on_speed(val):
        if val.startswith("Qual"):
            display.set_mode(MODE_QUALITY)
        else:
            display.set_mode(MODE_FAST)
            display.set_speed_preset(SPEED_MAP[val])
        sync_timing_display()
        print("Speed ->", val)

    def on_polish(_val):
        passes = polish_item.index
        display.set_polish_passes(passes)
        sync_timing_display()
        print("Auto Polish ->", polish_item.value)

    def on_vcom(val):
        code = VCOM_MAP[val]
        display.set_voltages(vcom=code)
        print("VCOM -> 0x{:02X} ({})".format(code, val))

    def on_source_v(val):
        vsh1, vsl = SOURCE_V_MAP[val]
        display.set_voltages(vsh1=vsh1, vsl=vsl)
        print("Source V -> {} (VSH1=0x{:02X}, VSL=0x{:02X})".format(val, vsh1, vsl))

    def on_fr(val):
        display.set_frame_rate(FR_MAP[val])
        sync_timing_display()
        print("Frame rate ->", val)

    def on_border(val):
        display.set_border(BORDER_MAP[val])
        print("Border ->", val)

    def on_theme(val):
        display.set_theme(THEME_DARK if val == "Dark" else THEME_LIGHT)
        print("Theme ->", val)

    speed_item = ChoiceItem(
        "Speed",
        ["Ultra .19s", "Turbo .38s", "Balnc .52s", "Crisp .84s", "Qual 20.0s"],
        value="Turbo .38s",
        on_change=on_speed,
    )
    polish_item = ChoiceItem(
        "Auto Polish",
        _make_polish_options(display.epd),
        index=display.polish_passes,
        on_change=on_polish,
    )
    vcom_item = ChoiceItem("VCOM 0x2C", list(VCOM_MAP.keys()), value="-0.90V(24)", on_change=on_vcom)
    source_v_item = ChoiceItem("Source V", list(SOURCE_V_MAP.keys()), value="15.0V Std", on_change=on_source_v)
    fr_item = ChoiceItem("Frame rate", list(FR_MAP.keys()), value="Auto", on_change=on_fr)
    border_item = ChoiceItem("Border 3C", list(BORDER_MAP.keys()), value="Hi-Z (0s)", on_change=on_border)
    theme_item = ChoiceItem("Theme", ["Light", "Dark"], value="Light", on_change=on_theme)

    # Beginner-friendly Easy Fix ChoiceItems (each shows exact time delta in seconds!)
    easy_dark_item = ChoiceItem("Darker black", ["Std (+0s)", "+1 (+0.05s)", "+2 (+0.10s)"], index=0)
    easy_white_item = ChoiceItem("Whiter white", ["Std (+0s)", "+1 (+0.16s)", "+2 (+0.32s)"], index=0)
    easy_blk_ghost_item = ChoiceItem("Fix blk ghost", ["Std (+0s)", "Str +0.25s", "Max +0.50s"], index=0)
    easy_wht_ghost_item = ChoiceItem("Fix wht ghost", ["Std (+0s)", "Str +0.02s", "Max +0.04s"], index=0)
    easy_refresh_item = ChoiceItem("More refresh", ["Manual", "10x (3.6s)", "5x  (3.6s)", "Str (3.6s)"], index=0)
    easy_red_item = ChoiceItem("Fix red tint", ["Std (+0s)", "Mid +0.03s", "Max +0.06s"], index=0)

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

        # 1. Darker black (黒をもっと濃く)
        db = easy_dark_item.index
        black_f += db * 3
        fin_b += db * 2
        p1_b += db * 2

        # 2. Whiter white (白をもっと白く)
        ww = easy_white_item.index
        if ww == 1:
            vcom_val = min(vcom_val, 0x1E)
        elif ww == 2:
            vcom_val = min(vcom_val, 0x18)
        keep_w += ww
        p2_w += ww * 4

        # 3. Fix black ghosting on white (黒残像対策)
        bg = easy_blk_ghost_item.index
        white_f += bg * 5
        keep_w += bg
        p1_w += bg * 4
        p2_w += bg * 4
        if bg > 0 and display.polish_passes < 2:
            display.set_polish_passes(2)

        # 4. Fix white ghosting / pale text (白残像・文字ぼけ対策)
        wg = easy_wht_ghost_item.index
        fin_b += wg * 2
        if wg > 0:
            keep_b = min(3, keep_b + 1)
        p1_b += wg * 2

        # 5. Fix red tint (赤み対策)
        rt = easy_red_item.index
        if rt > 0:
            reset_f += rt * 3
            keep_b = 0
            black_f = max(12, black_f - rt * 2)
            fin_b = max(3, fin_b - rt)
            p1_b = max(0, p1_b - rt * 3)

        # 6. More refresh (画面リフレッシュ不足対策)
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
        sync_timing_display()
        print(
            "Easy Tune applied: w={} b={}+{} rst={} kb={} kw={} vcom=0x{:02X} p1={}/{} p2={}/{} every={}".format(
                white_f, black_f, fin_b, reset_f, keep_b, keep_w, vcom_val,
                p1_w, p1_b, p2_w, p2_b, display.full_refresh_every,
            )
        )

    for easy_it in (
        easy_dark_item,
        easy_white_item,
        easy_blk_ghost_item,
        easy_wht_ghost_item,
        easy_refresh_item,
        easy_red_item,
    ):
        easy_it.on_change = apply_easy_tune

    def show_qr_preview():
        act_ms, pol_n, _ = display.estimate_timing_ms()
        display.show_qr(
            "QR PREVIEW",
            "https://pbl.s-t.work/#lab",
            [
                display.epd.speed_preset + " " + _fmt_sec(act_ms),
                "Pol:{}x V:0x{:02X}".format(pol_n, display.epd.vcom),
                "LEFT: back",
            ],
            clean=True,
        )

    def reset_all_defaults():
        display.reset_defaults()
        speed_item.value = "Turbo .38s"
        vcom_item.value = "-0.90V(24)"
        source_v_item.value = "15.0V Std"
        fr_item.value = "Auto"
        border_item.value = "Hi-Z (0s)"
        theme_item.value = "Light"
        easy_dark_item.index = 0
        easy_white_item.index = 0
        easy_blk_ghost_item.index = 0
        easy_wht_ghost_item.index = 0
        easy_refresh_item.index = 0
        easy_red_item.index = 0
        sync_timing_display()
        print("All e-Paper settings reset to defaults!")
        if menu_ref[0] is not None:
            menu_ref[0].page = 0
            menu_ref[0].row_in_page = 0
            menu_ref[0].show(clean=True)

    def _run_interactive_calib(fn):
        fn()
        sync_timing_display()
        if inputs is not None and menu_ref[0] is not None:
            menu_ref[0].show(clean=True)

    items = [
        # Page 1: Easy Fix (初心者向け・お悩み別クイック調整 1)
        easy_dark_item,
        easy_white_item,
        easy_blk_ghost_item,
        easy_wht_ghost_item,
        # Page 2: Easy Fix (お悩み別クイック調整 2) & Reset
        easy_refresh_item,
        easy_red_item,
        ActionItem("Fast Clean", tag="[3.6s]", on_select=lambda: display.force_clean(fast=True)),
        ActionItem("Reset Default", tag="[3.6s]", on_select=reset_all_defaults),
        # Page 3: Expert Speed & Voltage
        speed_item,
        polish_item,
        vcom_item,
        source_v_item,
        # Page 4: Expert Panel & Base-Voltage Calibration
        fr_item,
        border_item,
        theme_item,
        ActionItem("Source V Cal", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_source_v_calibration(display, inputs, source_v_item))),
        # Page 5: All Other Interactive Hardware Calibrations
        ActionItem("White Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_white_calibration(display, inputs))),
        ActionItem("Black Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_black_calibration(display, inputs))),
        ActionItem("VCOM Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_vcom_calibration(display, inputs, vcom_item))),
        ActionItem("Polish 0/1/2", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_polish_comparison(display, inputs, polish_item))),
        # Page 6: Preview, Benchmark & Full OTP Clear
        ActionItem("QR Preview", tag="[QR]", on_select=show_qr_preview),
        ActionItem("Speed Bench", tag="[Ms]", on_select=lambda: run_speed_benchmark(display)),
        ActionItem("Ghost Stress", tag="[Run]", on_select=lambda: run_ghost_stress(display)),
        ActionItem("Full Clear", tag="[20s]", on_select=lambda: display.force_clean(fast=False)),
        # Page 7: Exit
        ActionItem("Sleep & Exit", tag="[Quit]", on_select=on_exit),
    ]
    menu = Menu(display, items=items, title="e-Paper LAB")
    menu_ref[0] = menu
    sync_timing_display()
    return menu


def run_lab(display=None, inputs=None):
    """Run the interactive on-device e-Paper Calibration & Config Lab loop."""
    own_display = display is None
    own_inputs = inputs is None
    if own_display:
        display = Display(mode=MODE_FAST, speed_preset="turbo260", polish_passes=5)
    if own_inputs:
        inputs = ButtonInput(enable_serial=True)

    running = [True]

    def stop_lab():
        running[0] = False

    menu = create_lab_menu(display, inputs=inputs, on_exit=stop_lab)
    print(
        "e-Paper Lab ready! (preset={}, polish={}x, serial={}, irq={})".format(
            display.epd.speed_preset, display.polish_passes, inputs.serial_enabled, inputs.irq_enabled
        )
    )
    menu.show()
    print("Lab menu shown. U/D:Move R/Enter:Open L:Back")

    try:
        while running[0]:
            keys = inputs.poll()
            if keys:
                print("Keys:", keys)
                if menu.visible:
                    menu.handle_keys(keys)
                else:
                    if any(k in ("UP", "DOWN", "LEFT", "CENTER") for k in keys):
                        menu.show(clean=True)
            display.tick()
            time.sleep_ms(2)
    finally:
        if own_inputs:
            inputs.stop()
        if own_display:
            display.sleep()
        print("e-Paper Lab exited cleanly.")
