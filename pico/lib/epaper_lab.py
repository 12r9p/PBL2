"""On-device interactive e-Paper Calibration, Live Tuning & Benchmark Lab.

Built on top of epaper_ui so every voltage, speed preset, frame rate, border
color, 2-stage Auto Polish mode, and 4-band hardware calibration (White, Black,
VCOM, Polish 0/1/2, QR, Speed Bench, Ghost Stress) can be tested live and
applied immediately from the device itself (physical buttons or PC keyboard).
"""

try:
    import utime as time
except ImportError:
    import time

from epaper_2in66_b import build_partial_lut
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
    "FR5 (82Hz)":  0x5,
    "FR6 (100Hz)": 0x6,
    "FR7 (125Hz)": 0x7,
}

BORDER_MAP = {
    "Hi-Z":  "hiz",
    "White": "white",
    "Black": "black",
    "Red":   "red",
}

SPEED_MAP = {
    "Turbo260": "turbo260",
    "Balanced": "balanced",
    "Crisp":    "crisp",
}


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
    """Run ~3.8s equalize-black + deep-white wipe so prior screen ghosting is 100% gone."""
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

        time.sleep_ms(180)
        for i, (name, wf, kw) in enumerate(bands):
            x0 = i * band_w
            lut = build_partial_lut(
                profile="snap", white_frames=wf, black_frames=17, finish_black=5,
                keep_black=2, keep_white=kw, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
            )
            fb.fill_rect(x0 + 6, 24, band_w - 12, 34, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 66, band_w - 12, 24, COLOR_WHITE)
            _draw_round_rect(fb, x0 + 6, 68, band_w - 12, 20)
            fb.text("Clean?", x0 + 13, 74, COLOR_BLACK)
            ms = _partial_band(display, x0, band_w, lut)
            fb.fill_rect(x0 + 4, 98, band_w - 8, 30, COLOR_WHITE)
            fb.text(str(ms) + "ms", x0 + 12, 102, COLOR_BLACK)
            fb.text("kw=" + str(kw), x0 + 14, 116, COLOR_BLACK)
            _partial_band(display, x0, band_w, lut)
            print("White Calib {}: {} ms (w={}, kw={})".format(name, ms, wf, kw))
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
        for i, (name, wf, bf, fin) in enumerate(bands):
            x0 = i * band_w
            lut = build_partial_lut(
                profile="snap", white_frames=wf, black_frames=bf, finish_black=fin,
                keep_black=2, keep_white=3, frame_rate_code=0x6,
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
            fb.text(str(ms) + "ms", x0 + 12, 118, COLOR_BLACK)
            _partial_band(display, x0, band_w, lut)
            print("Black Calib {}: {} ms (b={}+{})".format(name, ms, bf, fin))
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
                keep_black=2, keep_white=3, frame_rate_code=0x6,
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

        time.sleep_ms(180)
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
        ("0-PASS", 0, "OFF"),
        ("1-PASS", 1, "1-Stage"),
        ("2-PASS", 2, "2-Stage"),
    ]
    prev_max = epd.polish_max_passes
    try:
        epd.polish_max_passes = 2
        for i, (label, _, _) in enumerate(cols):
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

        time.sleep_ms(180)
        for i, (label, passes, _) in enumerate(cols):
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
        display, inputs, ["P0", "P1", "P2"], initial_idx=display.polish_passes,
        band_w=col_w, margin=margin, title="Polish Calib",
    )
    if chosen is not None:
        _, passes, opt_label = cols[chosen]
        display.set_polish_passes(passes)
        if polish_item is not None:
            polish_item.value = opt_label
        print("Applied Polish Calib -> {} ({}x)".format(opt_label, passes))
        return True
    return False


def run_ghost_stress(display):
    """Flash dense alternating patterns then recover via ~3.8s clean wipe + fast draw."""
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

    # Recover via fast partial (so user sees raw partial ghosting + Auto Polish recovery!)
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
    t_p2 = 0
    if epd.polish_max_passes >= 1 and epd.needs_polish():
        tp = time.ticks_ms()
        epd.polish(pass_num=1)
        t_p1 = time.ticks_diff(time.ticks_ms(), tp)
    if epd.polish_max_passes >= 2 and epd.needs_polish():
        tp = time.ticks_ms()
        epd.polish(pass_num=2)
        t_p2 = time.ticks_diff(time.ticks_ms(), tp)

    lines = [
        "Preset:{}  Polish:{}x".format(epd.speed_preset, epd.polish_max_passes),
        "Toggle: {}ms  Row: {}ms".format(t_tog, t_row),
        "Popup:  {}ms  Page:{}ms".format(t_pop, t_page),
        "Polish1:{}ms  Pol2:{}ms".format(t_p1, t_p2),
        "VCOM:0x{:02X} VSH1:0x{:02X}".format(epd.vcom, epd.vsh1),
    ]
    print("Speed Bench:", " | ".join(lines))
    display.show_text("SPEED BENCHMARK", lines, footer="LEFT/CTR: Clean back to menu")


def create_lab_menu(display, inputs=None, on_exit=None):
    """Build the full 4-page e-Paper Config, Calibration & Benchmark Menu."""
    menu_ref = [None]

    def on_speed(val):
        if val == "Quality":
            display.set_mode(MODE_QUALITY)
        else:
            display.set_mode(MODE_FAST)
            display.set_speed_preset(SPEED_MAP[val])
        print("Speed ->", val)

    def on_polish(val):
        passes = {"2-Stage": 2, "1-Stage": 1, "OFF": 0}[val]
        display.set_polish_passes(passes)
        print("Auto Polish ->", val)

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
        print("Frame rate ->", val)

    def on_border(val):
        display.set_border(BORDER_MAP[val])
        print("Border ->", val)

    def on_theme(val):
        display.set_theme(THEME_DARK if val == "Dark" else THEME_LIGHT)
        print("Theme ->", val)

    def show_qr_preview():
        display.show_qr(
            "QR PREVIEW",
            "https://pbl.s-t.work/#lab",
            [
                display.epd.speed_preset,
                "Pol:{}x V:0x{:02X}".format(display.polish_passes, display.epd.vcom),
                "LEFT: back",
            ],
            clean=True,
        )

    speed_item = ChoiceItem("Speed", ["Turbo260", "Balanced", "Crisp", "Quality"], value="Turbo260", on_change=on_speed)
    polish_item = ChoiceItem("Auto Polish", ["2-Stage", "1-Stage", "OFF"], value="2-Stage", on_change=on_polish)
    vcom_item = ChoiceItem("VCOM 0x2C", list(VCOM_MAP.keys()), value="-0.90V(24)", on_change=on_vcom)
    source_v_item = ChoiceItem("Source V", list(SOURCE_V_MAP.keys()), value="15.0V Std", on_change=on_source_v)
    fr_item = ChoiceItem("Frame rate", list(FR_MAP.keys()), value="Auto", on_change=on_fr)
    border_item = ChoiceItem("Border 3C", list(BORDER_MAP.keys()), value="Hi-Z", on_change=on_border)
    theme_item = ChoiceItem("Theme", ["Light", "Dark"], value="Light", on_change=on_theme)

    def reset_all_defaults():
        display.reset_defaults()
        speed_item.value = "Turbo260"
        polish_item.value = "2-Stage"
        vcom_item.value = "-0.90V(24)"
        source_v_item.value = "15.0V Std"
        fr_item.value = "Auto"
        border_item.value = "Hi-Z"
        theme_item.value = "Light"
        print("All e-Paper settings reset to defaults!")
        if menu_ref[0] is not None:
            menu_ref[0].page = 0
            menu_ref[0].row_in_page = 0
            menu_ref[0].show(clean=True)

    def _run_interactive_calib(fn):
        fn()
        if inputs is not None and menu_ref[0] is not None:
            menu_ref[0].show(clean=True)

    items = [
        # Page 1: Live Speed & Voltage Tuning
        speed_item,
        polish_item,
        vcom_item,
        source_v_item,
        # Page 2: Panel & Timing Options
        fr_item,
        border_item,
        theme_item,
        ActionItem("Fast Clean 4s", tag="[Run]", on_select=lambda: display.force_clean(fast=True)),
        # Page 3: Interactive Hardware Calibration Screens (LEFT/RIGHT pick, Enter applies!)
        ActionItem("White Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_white_calibration(display, inputs))),
        ActionItem("Black Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_black_calibration(display, inputs))),
        ActionItem("VCOM Calib", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_vcom_calibration(display, inputs, vcom_item))),
        ActionItem("Polish 0/1/2", tag="[Cal]", on_select=lambda: _run_interactive_calib(lambda: run_polish_comparison(display, inputs, polish_item))),
        # Page 4: Real-World Preview & Benchmark
        ActionItem("QR Preview", tag="[QR]", on_select=show_qr_preview),
        ActionItem("Speed Bench", tag="[Ms]", on_select=lambda: run_speed_benchmark(display)),
        ActionItem("Ghost Stress", tag="[Run]", on_select=lambda: run_ghost_stress(display)),
        ActionItem("Reset Default", tag="[Rst]", on_select=reset_all_defaults),
        # Page 5: Full OTP Clear & Sleep
        ActionItem("Full 20s Clear", tag="[OTP]", on_select=lambda: display.force_clean(fast=False)),
        ActionItem("Sleep & Exit", tag="[Quit]", on_select=on_exit),
    ]
    menu = Menu(display, items=items, title="e-Paper LAB")
    menu_ref[0] = menu
    return menu


def run_lab(display=None, inputs=None):
    """Run the interactive on-device e-Paper Calibration & Config Lab loop."""
    own_display = display is None
    own_inputs = inputs is None
    if own_display:
        display = Display(mode=MODE_FAST, speed_preset="turbo260", polish_passes=2)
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
                        # Major screen transition back to Menu -> ~3.8s spotless reset!
                        menu.show(clean=True)
            display.tick()
            time.sleep_ms(2)
    finally:
        if own_inputs:
            inputs.stop()
        if own_display:
            display.sleep()
        print("e-Paper Lab exited cleanly.")
