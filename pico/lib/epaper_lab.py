"""On-device interactive e-Paper Calibration, Live Tuning & Benchmark Lab.

Built on top of epaper_ui so every voltage, speed preset, frame rate, border
color, 2-stage Auto Polish mode, and 4-band hardware calibration (White, Black,
VCOM, Polish 0/1/2, QR, Speed Bench, Ghost Stress) can be tested live from the
device itself (via physical buttons or Mac/PC keyboard over USB serial).
"""

try:
    import utime as time
except ImportError:
    import time

from epaper_2in66_b import build_partial_lut, build_polish_lut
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
    # High-contrast 4x4 checkerboard + finder square for density/red-tint inspection
    cell = 3
    cols = size // cell
    for r in range(cols):
        for c in range(cols):
            if (r < 3 and c < 3):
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
    """Blast away previous screen cleanly to spotless white (~1.6s deep partial wipe)."""
    display.wait_idle()
    display._content_epoch += 1
    epd = display.epd
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    try:
        # 1. Strong deep-erase partial pass to completely remove prior menu ghosting
        deep_lut = build_partial_lut(
            profile="deep",
            vsh1=epd.vsh1,
            vsl=epd.vsl,
            vcom=epd.vcom,
        )
        display.clear_canvas()
        display._sync_black((0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT))
        epd.adaptive_partial = False
        epd.lut = deep_lut
        epd._loaded_lut = None
        epd.display_partial(0, 0, epd.width, epd.height)

        # 2. Second pure-white relaxation + scrub pass across the whole panel
        time.sleep_ms(120)
        scrub_lut = build_polish_lut(
            white_frames=20,
            black_frames=0,
            frame_rate_code=0x5,
            vsh1=epd.vsh1,
            vsl=epd.vsl,
            vcom=epd.vcom,
        )
        # Mark entire screen dirty for pure-white scrub via LUT1 (-15V)
        for i in range(len(epd._unpolished_mask)):
            epd._unpolished_mask[i] = 0xFF
        epd._unpolished_rect = (0, 0, epd.width, epd.height)
        prev_pol = epd.lut_polish
        epd.lut_polish = scrub_lut
        epd._loaded_lut = None
        epd.polish(pass_num=1)
        epd.lut_polish = prev_pol

        # Reset unpolished state cleanly before calibration bands begin
        for i in range(len(epd._unpolished_mask)):
            epd._unpolished_mask[i] = 0
        epd._unpolished_rect = None
        epd._polish_stage = 0
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None


def run_white_calibration(display):
    """4-band side-by-side white-erase & ghosting calibration (W0..W3)."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    # (label, white_frames, keep_white) at FR=6 (100Hz)
    bands = [
        ("W0", 16, 2),
        ("W1", 21, 3),
        ("W2", 26, 4),
        ("W3", 32, 5),
    ]
    try:
        epd.adaptive_partial = False
        draw_lut = build_partial_lut(
            profile="snap", white_frames=22, black_frames=22, finish_black=7,
            frame_rate_code=0x6, vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
        )
        # Pass 1: lay down identical solid black blocks & dense text across all 4 bands
        for i, (name, wf, kw) in enumerate(bands):
            x0 = i * band_w
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name + " w" + str(wf), x0 + 6, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 24, band_w - 12, 36, COLOR_BLACK)
            fb.text("SOLID", x0 + 16, 38, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 68, band_w - 12, 24, COLOR_BLACK)
            fb.text("GHOST?", x0 + 12, 76, COLOR_WHITE)
            _partial_band(display, x0, band_w, draw_lut)

        time.sleep_ms(200)
        # Pass 2: erase blocks with each band's white pulse strength & show elapsed ms
        for i, (name, wf, kw) in enumerate(bands):
            x0 = i * band_w
            lut = build_partial_lut(
                profile="snap", white_frames=wf, black_frames=19, finish_black=5,
                keep_black=2, keep_white=kw, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=epd.vcom,
            )
            fb.fill_rect(x0 + 6, 24, band_w - 12, 36, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 68, band_w - 12, 24, COLOR_WHITE)
            _draw_round_rect(fb, x0 + 6, 70, band_w - 12, 20)
            fb.text("Clean?", x0 + 13, 76, COLOR_BLACK)
            ms = _partial_band(display, x0, band_w, lut)
            fb.fill_rect(x0 + 4, 102, band_w - 8, 34, COLOR_WHITE)
            fb.text(str(ms) + "ms", x0 + 12, 106, COLOR_BLACK)
            fb.text("kw=" + str(kw), x0 + 14, 120, COLOR_BLACK)
            _partial_band(display, x0, band_w, lut)
            print("White Calib {}: {} ms (w={}, kw={})".format(name, ms, wf, kw))

        fb.fill_rect(0, 138, LANDSCAPE_WIDTH, 14, COLOR_WHITE)
        fb.hline(6, 137, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.text("WHITE CALIB (FR6)  LEFT:Back", 12, 141, COLOR_BLACK)
        _partial_band(display, 0, LANDSCAPE_WIDTH, epd.lut_fresh)
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0


def run_black_calibration(display):
    """4-band side-by-side black depth & red-tint calibration (B0..B3)."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    # (label, white_frames, black_frames, finish_black) at FR=6 (100Hz)
    bands = [
        ("B0", 21, 18, 4),   # 22f (~220ms)
        ("B1", 23, 21, 6),   # 27f (~270ms)
        ("B2", 26, 24, 9),   # 33f (~330ms)
        ("B3", 28, 28, 12),  # 40f (~400ms)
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
            fb.fill_rect(x0 + 6, 24, band_w - 12, 26, COLOR_BLACK)
            fb.text("SOLID", x0 + 16, 33, COLOR_WHITE)
            _draw_mini_qr(fb, x0 + 22, 56, size=24)
            fb.text("AaBb123", x0 + 8, 86, COLOR_BLACK)
            _draw_round_rect(fb, x0 + 5, 100, band_w - 10, 18)
            fb.fill_rect(x0 + 7, 103, 3, 12, COLOR_BLACK)
            fb.text(">Item", x0 + 14, 105, COLOR_BLACK)
            ms = _partial_band(display, x0, band_w, lut)
            fb.text(str(ms) + "ms", x0 + 12, 123, COLOR_BLACK)
            _partial_band(display, x0, band_w, lut)
            print("Black Calib {}: {} ms (b={}+{})".format(name, ms, bf, fin))

        fb.fill_rect(0, 138, LANDSCAPE_WIDTH, 14, COLOR_WHITE)
        fb.hline(6, 137, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.text("BLACK CALIB (FR6)  LEFT:Back", 12, 141, COLOR_BLACK)
        _partial_band(display, 0, LANDSCAPE_WIDTH, epd.lut_fresh)
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0


def run_vcom_calibration(display):
    """4-band side-by-side VCOM (0x2C) calibration (V36 / V24 / V14 / V08)."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    prev_adapt = epd.adaptive_partial
    prev_lut = epd.lut
    band_w = 74
    bands = [
        ("V36", 0x36),
        ("V24", 0x24),
        ("V14", 0x14),
        ("V08", 0x08),
    ]
    try:
        epd.adaptive_partial = False
        luts = [
            build_partial_lut(
                profile="snap", white_frames=22, black_frames=20, finish_black=6,
                keep_black=2, keep_white=3, frame_rate_code=0x6,
                vsh1=epd.vsh1, vsl=epd.vsl, vcom=vc,
            )
            for _, vc in bands
        ]
        # Pass 1: draw black top bar + ERASE bar
        for i, (name, vc) in enumerate(bands):
            x0 = i * band_w
            fb.fill_rect(x0, 0, band_w, LANDSCAPE_HEIGHT, COLOR_WHITE)
            if i > 0:
                fb.vline(x0, 0, LANDSCAPE_HEIGHT, COLOR_BLACK)
            fb.text(name, x0 + 22, 6, COLOR_BLACK)
            fb.hline(x0 + 4, 17, band_w - 8, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 24, band_w - 12, 32, COLOR_BLACK)
            fb.fill_rect(x0 + 6, 64, band_w - 12, 24, COLOR_BLACK)
            _partial_band(display, x0, band_w, luts[i])

        time.sleep_ms(200)
        # Pass 2: erase right half of top block & bottom block to inspect white vs black
        for i, (name, vc) in enumerate(bands):
            x0 = i * band_w
            half = (band_w - 12) // 2
            fb.fill_rect(x0 + 6 + half, 24, (band_w - 12) - half, 32, COLOR_WHITE)
            fb.fill_rect(x0 + 6, 64, band_w - 12, 24, COLOR_WHITE)
            fb.text("NEW 123", x0 + 8, 72, COLOR_BLACK)
            _draw_mini_qr(fb, x0 + 22, 96, size=24)
            ms = _partial_band(display, x0, band_w, luts[i])
            print("VCOM Calib {} (0x{:02X}): {} ms".format(name, vc, ms))

        fb.fill_rect(0, 138, LANDSCAPE_WIDTH, 14, COLOR_WHITE)
        fb.hline(6, 137, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.text("VCOM CALIB (0x2C)  LEFT:Back", 12, 141, COLOR_BLACK)
        _partial_band(display, 0, LANDSCAPE_WIDTH, epd.lut_fresh)
    finally:
        epd.adaptive_partial = prev_adapt
        epd.lut = prev_lut
        epd._loaded_lut = None
        epd._polish_stage = 0


def run_polish_comparison(display):
    """3-column side-by-side comparison: 0-Pass vs 1-Pass vs 2-Pass Auto Polish."""
    _begin_calib_screen(display)
    epd = display.epd
    fb = display.canvas
    col_w = 96  # 3 columns x 96 = 288 (+4px margin each side)
    margin = 4
    cols = [
        ("0-PASS", 0),
        ("1-PASS", 1),
        ("2-PASS", 2),
    ]
    prev_max = epd.polish_max_passes
    try:
        epd.polish_max_passes = 2
        # Pass 1: draw identical black bars to erase in Pass 2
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
        # Clear unpolished mask before test pass
        if epd._unpolished_rect is not None:
            ux0, uy0, ux1, uy1 = epd._unpolished_rect
            epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
            epd._unpolished_rect = None
            epd._polish_stage = 0

        time.sleep_ms(200)
        # Pass 2: erase top bar + draw text & mini QR column by column, then apply 0/1/2 polish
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

            # Clear mask before next column so earlier columns aren't re-polished
            if epd._unpolished_rect is not None:
                ux0, uy0, ux1, uy1 = epd._unpolished_rect
                epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
                epd._unpolished_rect = None
                epd._polish_stage = 0

            fb.text("{}ms".format(t_main), x0 + 14, 108, COLOR_BLACK)
            fb.text("+{}ms".format(t_pol), x0 + 14, 120, COLOR_BLACK)
            display._sync_black((x0, 104, col_w, 28))
            epd.display_partial(LANDSCAPE_HEIGHT - 132, x0, 28, col_w)
            if epd._unpolished_rect is not None:
                ux0, uy0, ux1, uy1 = epd._unpolished_rect
                epd._clear_unpolished_rect(ux0, uy0, ux1, uy1)
                epd._unpolished_rect = None
                epd._polish_stage = 0
            print("Polish Compare {}: main={}ms, polish=+{}ms".format(label, t_main, t_pol))

        fb.fill_rect(0, 138, LANDSCAPE_WIDTH, 14, COLOR_WHITE)
        fb.hline(6, 137, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
        fb.text("POLISH 0 / 1 / 2   LEFT:Back", 16, 141, COLOR_BLACK)
        display._sync_black((0, 136, LANDSCAPE_WIDTH, 16))
        epd.display_partial(0, 0, 16, LANDSCAPE_WIDTH)
    finally:
        epd.polish_max_passes = prev_max
        epd._polish_stage = 0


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

    # Clear back to white with crisp thin text so any residual ghosting stands out
    display.clear_canvas()
    fb.text("GHOSTING STRESS RESULT", 8, 10, COLOR_BLACK)
    fb.hline(6, 24, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
    fb.text("4x full-area inverted stress", 8, 36, COLOR_BLACK)
    fb.text("recovered via fast partial", 8, 54, COLOR_BLACK)
    fb.text("Watch Auto-Polish clean white!", 8, 76, COLOR_BLACK)
    fb.text("VCOM=0x{:02X}  VSH1=0x{:02X}".format(display.epd.vcom, display.epd.vsh1), 8, 102, COLOR_BLACK)
    fb.hline(6, 132, LANDSCAPE_WIDTH - 12, COLOR_BLACK)
    fb.text("LEFT/CTR: Return to menu", 8, 139, COLOR_BLACK)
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

    # 1. Small toggle rect (44x22)
    t_tog = timed_rect(
        (240, 30, 44, 22),
        lambda: fb.fill_rect(242, 32, 36, 16, COLOR_BLACK),
    )
    # 2. Row-pair cursor move rect (280x52)
    t_row = timed_rect(
        (8, 26, 280, 52),
        lambda: _draw_round_rect(fb, 8, 28, 280, 22),
    )
    # 3. Right popup rect (136x127)
    t_pop = timed_rect(
        (157, 14, 136, 127),
        lambda: _draw_round_rect(fb, 160, 14, 130, 124),
    )
    # 4. Full page switch (296x152)
    t_page = timed_rect(
        (0, 0, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT),
        lambda: (fb.fill(COLOR_WHITE), fb.text("BENCHMARK...", 8, 10, COLOR_BLACK)),
    )
    # 5. Polish Pass 1 & Pass 2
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
    display.show_text("SPEED BENCHMARK", lines, footer="LEFT/CTR: Back to menu")


def create_lab_menu(display, on_exit=None):
    """Build the full 4-page e-Paper Config, Calibration & Benchmark Menu."""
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
        )

    items = [
        # Page 1: Live Speed & Voltage Tuning
        ChoiceItem("Speed", ["Turbo260", "Balanced", "Crisp", "Quality"], value="Turbo260", on_change=on_speed),
        ChoiceItem("Auto Polish", ["2-Stage", "1-Stage", "OFF"], value="2-Stage", on_change=on_polish),
        ChoiceItem("VCOM 0x2C", list(VCOM_MAP.keys()), value="-0.90V(24)", on_change=on_vcom),
        ChoiceItem("Source V", list(SOURCE_V_MAP.keys()), value="15.0V Std", on_change=on_source_v),
        # Page 2: Panel & Timing Options
        ChoiceItem("Frame rate", list(FR_MAP.keys()), value="Auto", on_change=on_fr),
        ChoiceItem("Border 3C", list(BORDER_MAP.keys()), value="Hi-Z", on_change=on_border),
        ChoiceItem("Theme", ["Light", "Dark"], value="Light", on_change=on_theme),
        ActionItem("Clean screen", tag="[Run]", on_select=display.force_clean),
        # Page 3: Hardware Calibration Screens
        ActionItem("White Calib", tag="[Cal]", on_select=lambda: run_white_calibration(display)),
        ActionItem("Black Calib", tag="[Cal]", on_select=lambda: run_black_calibration(display)),
        ActionItem("VCOM Calib", tag="[Cal]", on_select=lambda: run_vcom_calibration(display)),
        ActionItem("Polish 0/1/2", tag="[Cal]", on_select=lambda: run_polish_comparison(display)),
        # Page 4: Real-World Preview & Benchmark
        ActionItem("QR Preview", tag="[QR]", on_select=show_qr_preview),
        ActionItem("Speed Bench", tag="[Ms]", on_select=lambda: run_speed_benchmark(display)),
        ActionItem("Ghost Stress", tag="[Run]", on_select=lambda: run_ghost_stress(display)),
        ActionItem("Sleep & Exit", tag="[Quit]", on_select=on_exit),
    ]
    return Menu(display, items=items, title="e-Paper LAB")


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

    menu = create_lab_menu(display, on_exit=stop_lab)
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
                        menu.show()
            display.tick()
            time.sleep_ms(2)
    finally:
        if own_inputs:
            inputs.stop()
        if own_display:
            display.sleep()
        print("e-Paper Lab exited cleanly.")
