#!/usr/bin/env python3
"""Run a low-ghosting paged settings UI demo with a right-side radio popup on the Pico e-Paper."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRIVER_FILE = ROOT / "pico" / "lib" / "epaper_2in66_b.py"

PICO_DEMO_TEMPLATE = """
import framebuf
import machine
import rp2
import utime
from epaper_2in66_b import EPD_2in66_B

AUTO_DEMO = {auto_demo!r}
SWAP_POLARITY = {swap_polarity!r}
PROFILE = {profile!r}
SHAKE_FRAMES = {shake_frames!r}
SHAKE_PAIRS = {shake_pairs!r}
RESET_FRAMES = {reset_frames!r}
WHITE_FRAMES = {white_frames!r}
BLACK_FRAMES = {black_frames!r}
FINISH_BLACK = {finish_black!r}
KEEP_WHITE = {keep_white!r}
FULL_EVERY = {full_every!r}
SELECT_STYLE = {select_style!r}

LANDSCAPE_W = 296
LANDSCAPE_H = 152

# Main paged list layout (4 items per page, fixed text slots)
PAGE_SIZE = 4
LIST_TOP = 26
ROW_STEP = 26
ROW_H = 22
ROW_X = 8
ROW_W = 280

# Right-side popup radio-selector window layout
POP_X = 160
POP_Y = 14
POP_W = 130
POP_H = 124
POP_SHADOW = 3
POP_ROW_TOP = POP_Y + 23
POP_ROW_STEP = 17
POP_ROW_H = 15

BUTTON_PINS = {{
    "UP": 14,
    "DOWN": 15,
    "LEFT": 16,
    "RIGHT": 17,
    "CENTER": 18,
}}
buttons = {{name: machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP) for name, pin in BUTTON_PINS.items()}}
led = machine.Pin("LED", machine.Pin.OUT)

epd = EPD_2in66_B(
    partial_swap_polarity=SWAP_POLARITY,
    partial_profile=PROFILE,
)
epd.set_partial_waveform(
    swap_polarity=SWAP_POLARITY,
    profile=PROFILE,
    shake_frames=SHAKE_FRAMES,
    shake_pairs=SHAKE_PAIRS,
    reset_frames=RESET_FRAMES,
    white_frames=WHITE_FRAMES,
    black_frames=BLACK_FRAMES,
    finish_black=FINISH_BLACK,
    keep_white=KEEP_WHITE,
)
epd.partial_full_refresh_limit = FULL_EVERY

canvas_buf = bytearray(LANDSCAPE_W * LANDSCAPE_H // 8)
canvas = framebuf.FrameBuffer(canvas_buf, LANDSCAPE_W, LANDSCAPE_H, framebuf.MONO_HLSB)

PROFILE_OPTIONS = ["turbo", "fast", "clean", "deep"]
STYLE_OPTIONS = ["epaper", "invert"]

settings = [
    # Page 1
    {{"label": "Refresh mode", "kind": "choice", "options": ["FAST", "Quality"], "index": 0}},
    {{"label": "Auto sleep",   "kind": "choice", "options": ["30s", "1m", "5m", "OFF"], "index": 1}},
    {{"label": "Poll cycle",   "kind": "choice", "options": ["5s", "15s", "30s", "60s"], "index": 0}},
    {{"label": "LUT profile",  "kind": "choice", "options": PROFILE_OPTIONS, "index": PROFILE_OPTIONS.index(PROFILE) if PROFILE in PROFILE_OPTIONS else 0}},
    # Page 2
    {{"label": "Status LED",   "kind": "toggle", "value": True}},
    {{"label": "Select style", "kind": "choice", "options": STYLE_OPTIONS, "index": STYLE_OPTIONS.index(SELECT_STYLE) if SELECT_STYLE in STYLE_OPTIONS else 0}},
    {{"label": "Full refresh", "kind": "action", "tag": "[Run]"}},
    {{"label": "Exit demo",    "kind": "action", "tag": "[Quit]"}},
]

page = 0
row_in_page = 0
popup_open = False
popup_cursor = 0


def total_pages():
    return (len(settings) + PAGE_SIZE - 1) // PAGE_SIZE


def selected_index():
    return page * PAGE_SIZE + row_in_page


def current_style():
    item = settings[5]
    return item["options"][item["index"]]


def draw_dotted_hline(x, y, w):
    for dx in range(0, w, 3):
        canvas.pixel(x + dx, y, 0x00)


def draw_round_rect(x, y, w, h, color=0x00):
    canvas.hline(x + 1, y, w - 2, color)
    canvas.hline(x + 1, y + h - 1, w - 2, color)
    canvas.vline(x, y + 1, h - 2, color)
    canvas.vline(x + w - 1, y + 1, h - 2, color)


def draw_radio(cx, cy, checked, fg=0x00, bg=0xff):
    # 9x9 crisp pixel radio circle
    canvas.fill_rect(cx - 4, cy - 4, 9, 9, bg)
    canvas.hline(cx - 2, cy - 4, 5, fg)
    canvas.hline(cx - 2, cy + 4, 5, fg)
    canvas.vline(cx - 4, cy - 2, 5, fg)
    canvas.vline(cx + 4, cy - 2, 5, fg)
    canvas.pixel(cx - 3, cy - 3, fg)
    canvas.pixel(cx + 3, cy - 3, fg)
    canvas.pixel(cx - 3, cy + 3, fg)
    canvas.pixel(cx + 3, cy + 3, fg)
    if checked:
        canvas.fill_rect(cx - 2, cy - 2, 5, 5, fg)


def draw_toggle(x, y, on, fg=0x00, bg=0xff):
    # Pill toggle switch (34x12) with fixed label so only knob flips
    draw_round_rect(x, y, 34, 12, fg)
    if on:
        canvas.fill_rect(x + 20, y + 2, 11, 8, fg)
        canvas.text("1", x + 6, y + 2, fg)
    else:
        canvas.rect(x + 3, y + 2, 11, 8, fg)
        canvas.text("0", x + 20, y + 2, fg)


def draw_header():
    canvas.fill_rect(0, 0, LANDSCAPE_W, 21, 0xff)
    canvas.text("SETTINGS", 8, 7, 0x00)
    pg_text = "Page {{}}/{{}}".format(page + 1, total_pages())
    canvas.text(pg_text, LANDSCAPE_W - 8 - len(pg_text) * 8, 7, 0x00)
    canvas.hline(6, 21, LANDSCAPE_W - 12, 0x00)


def draw_main_row(slot):
    item_idx = page * PAGE_SIZE + slot
    y = LIST_TOP + slot * ROW_STEP
    is_sel = (slot == row_in_page) and (item_idx < len(settings))
    style = current_style()

    # Always clear the full row slot (including separator line below)
    canvas.fill_rect(ROW_X, y, ROW_W, ROW_STEP, 0xff)

    if item_idx >= len(settings):
        return
    item = settings[item_idx]

    if is_sel and style == "invert":
        bg, fg = 0x00, 0xff
        canvas.fill_rect(ROW_X, y, ROW_W, ROW_H, bg)
    else:
        bg, fg = 0xff, 0x00
        if is_sel:
            # Low-ghosting e-paper focus: rounded thin frame + narrow left pill bar;
            # text stays black-on-white so text pixels NEVER invert or blur!
            draw_round_rect(ROW_X, y, ROW_W, ROW_H, 0x00)
            canvas.fill_rect(ROW_X + 2, y + 3, 4, ROW_H - 6, 0x00)
        elif slot < PAGE_SIZE - 1:
            draw_dotted_hline(ROW_X + 6, y + ROW_H + 2, ROW_W - 12)

    # Fixed text position whether selected or not -> zero horizontal text shift
    if is_sel:
        canvas.text(">", ROW_X + 10, y + 7, fg)
    canvas.text(item["label"], ROW_X + 22, y + 7, fg)

    kind = item["kind"]
    if kind == "toggle":
        draw_toggle(ROW_X + ROW_W - 42, y + 5, item["value"], fg=fg, bg=bg)
    elif kind == "choice":
        val = item["options"][item["index"]] + " >"
        canvas.text(val, ROW_X + ROW_W - 8 - len(val) * 8, y + 7, fg)
    else:
        val = item["tag"]
        canvas.text(val, ROW_X + ROW_W - 8 - len(val) * 8, y + 7, fg)


def draw_footer():
    canvas.hline(6, 132, LANDSCAPE_W - 12, 0x00)
    canvas.fill_rect(0, 134, LANDSCAPE_W, 18, 0xff)
    if AUTO_DEMO:
        canvas.text("AUTO  e-paper UI / " + epd.partial_profile, 8, 140, 0x00)
    else:
        canvas.text("U/D:Sel L/R:Pg CTR:Open", 8, 140, 0x00)
    # Visual page pills on the right
    px = LANDSCAPE_W - 8 - total_pages() * 14
    for p in range(total_pages()):
        if p == page:
            canvas.fill_rect(px + p * 14, 141, 10, 6, 0x00)
        else:
            canvas.rect(px + p * 14, 141, 10, 6, 0x00)


def draw_main_screen():
    canvas.fill(0xff)
    draw_header()
    for slot in range(PAGE_SIZE):
        draw_main_row(slot)
    draw_footer()


def draw_popup_row(opt_idx):
    item = settings[selected_index()]
    options = item["options"]
    y = POP_ROW_TOP + opt_idx * POP_ROW_STEP
    is_sel = opt_idx == popup_cursor
    is_cur = opt_idx == item["index"]
    rx = POP_X + 6
    rw = POP_W - 12
    style = current_style()

    if is_sel and style == "invert":
        bg, fg = 0x00, 0xff
        canvas.fill_rect(rx, y, rw, POP_ROW_H, bg)
    else:
        bg, fg = 0xff, 0x00
        canvas.fill_rect(rx, y, rw, POP_ROW_H, bg)
        if is_sel:
            draw_round_rect(rx, y, rw, POP_ROW_H, 0x00)
            canvas.fill_rect(rx + 2, y + 3, 3, POP_ROW_H - 6, 0x00)

    draw_radio(rx + 12, y + 7, is_cur, fg=fg, bg=bg)
    canvas.text(options[opt_idx], rx + 22, y + 4, fg)


def draw_popup():
    item = settings[selected_index()]
    # Clear popup + soft dotted shadow area
    canvas.fill_rect(POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW, 0xff)
    # Dotted shadow (lightweight -> leaves zero dark band ghosting when closed)
    for sx in range(POP_X + POP_SHADOW, POP_X + POP_W + POP_SHADOW, 2):
        for sy in range(POP_Y + POP_H, POP_Y + POP_H + POP_SHADOW):
            if (sx + sy) % 2 == 0:
                canvas.pixel(sx, sy, 0x00)
    for sy in range(POP_Y + POP_SHADOW, POP_Y + POP_H, 2):
        for sx in range(POP_X + POP_W, POP_X + POP_W + POP_SHADOW):
            if (sx + sy) % 2 == 0:
                canvas.pixel(sx, sy, 0x00)
    # Crisp double border on white paper
    canvas.fill_rect(POP_X, POP_Y, POP_W, POP_H, 0xff)
    draw_round_rect(POP_X, POP_Y, POP_W, POP_H, 0x00)
    canvas.rect(POP_X + 2, POP_Y + 2, POP_W - 4, POP_H - 4, 0x00)
    # Title
    canvas.text(item["label"][:14], POP_X + 8, POP_Y + 7, 0x00)
    canvas.hline(POP_X + 6, POP_Y + 18, POP_W - 12, 0x00)
    # Radio options
    for idx in range(len(item["options"])):
        draw_popup_row(idx)
    # Footer hint
    draw_dotted_hline(POP_X + 6, POP_Y + POP_H - 16, POP_W - 12)
    canvas.text("CTR:OK L:Back", POP_X + 12, POP_Y + POP_H - 12, 0x00)


def sync_landscape_rect_to_epd(lx, ly, lw, lh):
    x_end = min(LANDSCAPE_W, lx + lw)
    y_end = min(LANDSCAPE_H, ly + lh)
    for y in range(max(0, ly), y_end):
        target_x = LANDSCAPE_H - 1 - y
        for x in range(max(0, lx), x_end):
            epd.imageblack.pixel(target_x, x, canvas.pixel(x, y))


def partial_landscape_rect(lx, ly, lw, lh):
    sync_landscape_rect_to_epd(lx, ly, lw, lh)
    phys_x = LANDSCAPE_H - (ly + lh)
    phys_y = lx
    phys_w = lh
    phys_h = lw
    t0 = utime.ticks_ms()
    epd.display_partial(phys_x, phys_y, phys_w, phys_h)
    return utime.ticks_diff(utime.ticks_ms(), t0)


def render_full():
    draw_main_screen()
    if popup_open:
        draw_popup()
    epd.imagered.fill(0xff)
    sync_landscape_rect_to_epd(0, 0, LANDSCAPE_W, LANDSCAPE_H)
    t0 = utime.ticks_ms()
    epd.display()
    elapsed = utime.ticks_diff(utime.ticks_ms(), t0)
    print("Full refresh: {{}} ms".format(elapsed))


def switch_page(new_page, new_row=0):
    global page, row_in_page
    page = new_page % total_pages()
    items_on_page = min(PAGE_SIZE, len(settings) - page * PAGE_SIZE)
    row_in_page = max(0, min(items_on_page - 1, new_row))
    draw_main_screen()
    elapsed = partial_landscape_rect(0, 0, LANDSCAPE_W, LANDSCAPE_H)
    print("Page={{}}/{{}} sel={{}} partial={{}} ms".format(
        page + 1, total_pages(), settings[selected_index()]["label"], elapsed
    ))


def open_popup():
    global popup_open, popup_cursor
    item = settings[selected_index()]
    popup_open = True
    popup_cursor = item["index"]
    draw_popup()
    elapsed = partial_landscape_rect(POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW)
    print("Popup OPEN ({{}}) partial={{}} ms".format(item["label"], elapsed))


def close_popup(commit=False):
    global popup_open
    item = settings[selected_index()]
    redraw_all = False
    if commit:
        old_idx = item["index"]
        item["index"] = popup_cursor
        if item["label"] == "LUT profile" and old_idx != popup_cursor:
            new_prof = item["options"][popup_cursor]
            epd.set_partial_waveform(swap_polarity=SWAP_POLARITY, profile=new_prof)
            redraw_all = True
            print("Switched LUT profile to:", new_prof)
        if item["label"] == "Select style" and old_idx != popup_cursor:
            redraw_all = True
    popup_open = False
    draw_main_screen()
    if redraw_all:
        elapsed = partial_landscape_rect(0, 0, LANDSCAPE_W, LANDSCAPE_H)
    else:
        elapsed = partial_landscape_rect(POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW)
    print("Popup CLOSE (commit={{}}, val={{}}) partial={{}} ms".format(
        commit, item["options"][item["index"]], elapsed
    ))


def handle_action(key):
    global row_in_page, popup_cursor
    if popup_open:
        item = settings[selected_index()]
        opts = item["options"]
        if key in ("UP", "DOWN"):
            prev = popup_cursor
            delta = -1 if key == "UP" else 1
            popup_cursor = (popup_cursor + delta) % len(opts)
            if popup_cursor != prev:
                draw_popup_row(prev)
                draw_popup_row(popup_cursor)
                y0 = POP_ROW_TOP + min(prev, popup_cursor) * POP_ROW_STEP
                y1 = POP_ROW_TOP + max(prev, popup_cursor) * POP_ROW_STEP + POP_ROW_H
                elapsed = partial_landscape_rect(POP_X + 4, y0, POP_W - 8, y1 - y0)
                print("Popup {{}} -> {{}} partial={{}} ms".format(key, opts[popup_cursor], elapsed))
            return True
        if key == "CENTER":
            close_popup(commit=True)
            return True
        if key == "LEFT":
            close_popup(commit=False)
            return True
        return True

    items_on_page = min(PAGE_SIZE, len(settings) - page * PAGE_SIZE)
    if key == "UP":
        if row_in_page > 0:
            prev = row_in_page
            row_in_page -= 1
            draw_main_row(prev)
            draw_main_row(row_in_page)
            y0 = LIST_TOP + row_in_page * ROW_STEP
            y1 = LIST_TOP + prev * ROW_STEP + ROW_STEP
            elapsed = partial_landscape_rect(ROW_X, y0, ROW_W, y1 - y0)
            print("Key=UP sel={{}} partial={{}} ms".format(settings[selected_index()]["label"], elapsed))
        elif page > 0:
            switch_page(page - 1, PAGE_SIZE - 1)
        return True

    if key == "DOWN":
        if row_in_page + 1 < items_on_page:
            prev = row_in_page
            row_in_page += 1
            draw_main_row(prev)
            draw_main_row(row_in_page)
            y0 = LIST_TOP + prev * ROW_STEP
            y1 = LIST_TOP + row_in_page * ROW_STEP + ROW_STEP
            elapsed = partial_landscape_rect(ROW_X, y0, ROW_W, y1 - y0)
            print("Key=DOWN sel={{}} partial={{}} ms".format(settings[selected_index()]["label"], elapsed))
        elif page + 1 < total_pages():
            switch_page(page + 1, 0)
        return True

    if key == "LEFT":
        switch_page(page - 1, 0)
        return True

    if key == "RIGHT":
        switch_page(page + 1, 0)
        return True

    if key == "CENTER":
        item = settings[selected_index()]
        if item["kind"] == "choice":
            open_popup()
            return True
        if item["kind"] == "toggle":
            item["value"] = not item["value"]
            draw_main_row(row_in_page)
            y0 = LIST_TOP + row_in_page * ROW_STEP
            elapsed = partial_landscape_rect(ROW_X + ROW_W - 46, y0, 44, ROW_H)
            print("Toggle {{}} -> {{}} partial={{}} ms".format(item["label"], item["value"], elapsed))
            return True
        if item["label"] == "Full refresh":
            render_full()
            return True
        if item["label"] == "Exit demo":
            print("Exiting settings UI demo.")
            return False

    return True


def read_button():
    for name, pin in buttons.items():
        if pin.value() == 0:
            utime.sleep_ms(25)
            if pin.value() == 0:
                while pin.value() == 0:
                    utime.sleep_ms(10)
                return name
    return None


print("Starting e-Paper Settings UI demo (auto={{}}, profile={{}}, style={{}}, swap={{}}, full_every={{}})".format(
    AUTO_DEMO, PROFILE, SELECT_STYLE, SWAP_POLARITY, FULL_EVERY
))
render_full()

if AUTO_DEMO:
    script = [
        "DOWN", "DOWN",            # move to Poll cycle (only thin frame + left pill move!)
        "CENTER",                  # open right radio popup
        "DOWN", "DOWN",            # pick 30s inside radio popup
        "CENTER",                  # commit & close popup
        "RIGHT",                   # switch to Page 2/2
        "CENTER",                  # flip Status LED toggle switch!
        "DOWN",                    # move to Select style
        "LEFT",                    # return to Page 1/2
    ]
    for step_key in script:
        utime.sleep_ms(550)
        led.toggle()
        if not handle_action(step_key):
            break
    utime.sleep_ms(700)
    print("Auto demo finished. Entering sleep.")
    epd.sleep()
else:
    print("Ready: UP/DOWN select, LEFT/RIGHT page, CENTER open/toggle, BOOTSEL full refresh.")
    bootsel_was_pressed = False
    bootsel_enabled = hasattr(rp2, "bootsel_button")
    running = True
    while running:
        if bootsel_enabled:
            pressed = bool(rp2.bootsel_button())
            if pressed and not bootsel_was_pressed:
                render_full()
            bootsel_was_pressed = pressed
        key = read_button()
        if key:
            led.toggle()
            running = handle_action(key)
        utime.sleep_ms(20)
    epd.sleep()
"""


def find_mpremote() -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    local_bin = ROOT / ".venv" / "bin" / "mpremote"
    local_py = ROOT / ".venv" / "bin" / "python"
    if local_bin.exists() and local_py.exists():
        return [str(local_bin)], env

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
        "--auto",
        action="store_true",
        help="run an automated paged-menu & right-popup walkthrough",
    )
    parser.add_argument(
        "--swap-polarity",
        action="store_true",
        help="swap VSH1/VSL polarity in the partial LUT",
    )
    parser.add_argument(
        "--profile",
        choices=("turbo", "fast", "clean", "deep", "simple"),
        default="turbo",
        help="partial LUT waveform profile (default: turbo ~1.0s)",
    )
    parser.add_argument(
        "--style",
        choices=("epaper", "invert"),
        default="epaper",
        help="selection style: epaper (low-ghosting frame + left pill) or invert (solid black bar)",
    )
    parser.add_argument("--shake-frames", type=int, default=None, help="override Group 0 shake frames")
    parser.add_argument("--shake-pairs", type=int, default=None, help="override Group 0 shake +/- pairs")
    parser.add_argument("--reset-frames", type=int, default=None, help="override Group 1 white-reset frames")
    parser.add_argument("--white-frames", type=int, default=None, help="override Group 2 white drive frames")
    parser.add_argument("--black-frames", type=int, default=None, help="override Group 2 black drive frames")
    parser.add_argument("--finish-black", type=int, default=None, help="override Group 3 finish_black frames")
    parser.add_argument("--keep-white", type=int, default=None, help="override Group 3 keep_white frames")
    parser.add_argument(
        "--full-every",
        type=int,
        default=15,
        help="automatic full-refresh interval during partial updates (0 disables; default: 15)",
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

    script_source = PICO_DEMO_TEMPLATE.format(
        auto_demo=args.auto,
        swap_polarity=args.swap_polarity,
        profile=args.profile,
        shake_frames=args.shake_frames,
        shake_pairs=args.shake_pairs,
        reset_frames=args.reset_frames,
        white_frames=args.white_frames,
        black_frames=args.black_frames,
        finish_black=args.finish_black,
        keep_white=args.keep_white,
        full_every=args.full_every,
        select_style=args.style,
    )
    with tempfile.TemporaryDirectory(prefix="pico-settings-demo-") as directory:
        demo_file = Path(directory) / "settings_ui_demo.py"
        demo_file.write_text(script_source, encoding="utf-8")
        mode_label = "automated walkthrough" if args.auto else "interactive button mode"
        print("Running e-Paper settings UI demo on Pico ({})...".format(mode_label))
        result = subprocess.run(mpremote_cmd + ["connect", "auto", "run", str(demo_file)], cwd=ROOT, env=env)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
