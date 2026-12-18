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
try:
    import micropython
except ImportError:
    micropython = None
try:
    import _thread
except ImportError:
    _thread = None
from epaper_2in66_b import EPD_2in66_B

AUTO_DEMO = {auto_demo!r}
SWAP_POLARITY = {swap_polarity!r}
PROFILE = {profile!r}
ADAPTIVE = {adaptive!r}
BAKED_PROFILE = {baked_profile!r}
FRESH_PROFILE = {fresh_profile!r}
KEEP_ANALOG = {keep_analog!r}
WHITE_START = {white_start!r}
THEME = {theme!r}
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
    keep_analog_in_partial=KEEP_ANALOG,
    adaptive_partial=ADAPTIVE,
    baked_erase_profile=BAKED_PROFILE,
    fresh_partial_profile=FRESH_PROFILE,
)
if not ADAPTIVE:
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

PROFILE_OPTIONS = ["adaptive", "fresh", "turbo", "fast", "clean"]
THEME_OPTIONS = ["light", "dark"]

settings = [
    # Page 1
    {{"label": "Refresh mode", "kind": "choice", "options": ["FAST", "Quality"], "index": 0}},
    {{"label": "Auto sleep",   "kind": "choice", "options": ["30s", "1m", "5m", "OFF"], "index": 1}},
    {{"label": "Poll cycle",   "kind": "choice", "options": ["5s", "15s", "30s", "60s"], "index": 0}},
    {{"label": "LUT profile",  "kind": "choice", "options": PROFILE_OPTIONS, "index": 0 if ADAPTIVE else (PROFILE_OPTIONS.index(PROFILE) if PROFILE in PROFILE_OPTIONS else 0)}},
    # Page 2
    {{"label": "Status LED",   "kind": "toggle", "value": True}},
    {{"label": "Theme",        "kind": "choice", "options": THEME_OPTIONS, "index": THEME_OPTIONS.index(THEME) if THEME in THEME_OPTIONS else 0}},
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
    return SELECT_STYLE


def is_dark_theme():
    item = settings[5]
    return item["options"][item["index"]] == "dark"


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
        tag = "adaptive" if epd.adaptive_partial else epd.partial_profile
        canvas.text("AUTO  e-paper / " + tag, 8, 140, 0x00)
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


# Auto-detect framebuf.MONO_HLSB bit order (LSB-first or MSB-first)
_probe_buf = bytearray([0xFF])
_probe_fb = framebuf.FrameBuffer(_probe_buf, 8, 1, framebuf.MONO_HLSB)
_probe_fb.pixel(0, 0, 0)
_BIT_ORDER = "msb" if _probe_buf[0] == 0x7F else ("lsb" if _probe_buf[0] == 0xFE else "py")
_rotate_rect_viper = None

if micropython is not None and _BIT_ORDER == "lsb":
    @micropython.viper
    def _rotate_rect_viper(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
        # src: 296x152 (37 bytes/row), dst: 152x296 (19 bytes/row), bit 0 = leftmost (HLSB)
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
elif micropython is not None and _BIT_ORDER == "msb":
    @micropython.viper
    def _rotate_rect_viper(src: ptr8, dst: ptr8, x0: int, y0: int, x1: int, y1: int, invert_out: int):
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

print("Rotation engine:", ("viper-" + _BIT_ORDER) if _rotate_rect_viper is not None else "python")


def sync_landscape_rect_to_epd(lx, ly, lw, lh):
    x0 = max(0, lx)
    y0 = max(0, ly)
    x1 = min(LANDSCAPE_W, lx + lw)
    y1 = min(LANDSCAPE_H, ly + lh)
    inv = 1 if is_dark_theme() else 0
    if _rotate_rect_viper is not None:
        _rotate_rect_viper(canvas_buf, epd.buffer_black, x0, y0, x1, y1, inv)
        return
    for y in range(y0, y1):
        target_x = LANDSCAPE_H - 1 - y
        for x in range(x0, x1):
            val = canvas.pixel(x, y)
            epd.imageblack.pixel(target_x, x, (1 - val) if inv else val)


def partial_landscape_rect(lx, ly, lw, lh):
    t_rot0 = utime.ticks_ms()
    sync_landscape_rect_to_epd(lx, ly, lw, lh)
    t_rot = utime.ticks_diff(utime.ticks_ms(), t_rot0)
    phys_x = LANDSCAPE_H - (ly + lh)
    phys_y = lx
    phys_w = lh
    phys_h = lw
    t0 = utime.ticks_ms()
    epd.display_partial(phys_x, phys_y, phys_w, phys_h)
    t_epd = utime.ticks_diff(utime.ticks_ms(), t0)
    return "{{}} [{{}}] (rot={{}}+epd={{}})".format(t_rot + t_epd, epd.last_partial_kind, t_rot, t_epd)


def render_full(white_start=False):
    draw_main_screen()
    if popup_open:
        draw_popup()
    epd.imagered.fill(0xff)
    if white_start:
        t0 = utime.ticks_ms()
        epd.Clear(0xff, 0xff)
        t_clr = utime.ticks_diff(utime.ticks_ms(), t0)
        print("White full clear: {{}} ms (zero baked-black pixels!)".format(t_clr))
        info = partial_landscape_rect(0, 0, LANDSCAPE_W, LANDSCAPE_H)
        print("Initial fresh draw: {{}} ms".format(info))
        return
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
            if new_prof == "adaptive":
                epd.adaptive_partial = True
            else:
                epd.adaptive_partial = False
                epd.set_partial_waveform(swap_polarity=SWAP_POLARITY, profile=new_prof)
            redraw_all = True
            print("Switched LUT profile to:", new_prof)
        if item["label"] == "Theme" and old_idx != popup_cursor:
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


def apply_key_state_only(key):
    # Apply a button event purely to UI state (returns dirty_rect or action string).
    global page, row_in_page, popup_open, popup_cursor
    if key == "BOOTSEL":
        return "FULL"
    if popup_open:
        item = settings[selected_index()]
        opts = item["options"]
        if key in ("UP", "DOWN"):
            prev = popup_cursor
            delta = -1 if key == "UP" else 1
            popup_cursor = (popup_cursor + delta) % len(opts)
            if popup_cursor != prev:
                return (POP_X + 4, POP_ROW_TOP, POP_W - 8, len(opts) * POP_ROW_STEP)
            return None
        if key == "CENTER":
            old_idx = item["index"]
            item["index"] = popup_cursor
            redraw_all = False
            if item["label"] == "LUT profile" and old_idx != popup_cursor:
                new_prof = item["options"][popup_cursor]
                if new_prof == "adaptive":
                    epd.adaptive_partial = True
                else:
                    epd.adaptive_partial = False
                    epd.set_partial_waveform(swap_polarity=SWAP_POLARITY, profile=new_prof)
                redraw_all = True
            if item["label"] == "Theme" and old_idx != popup_cursor:
                redraw_all = True
            popup_open = False
            if redraw_all:
                return (0, 0, LANDSCAPE_W, LANDSCAPE_H)
            return (POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW)
        if key == "LEFT":
            popup_open = False
            return (POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW)
        return None

    items_on_page = min(PAGE_SIZE, len(settings) - page * PAGE_SIZE)
    if key == "UP":
        if row_in_page > 0:
            row_in_page -= 1
            return (ROW_X, LIST_TOP, ROW_W, PAGE_SIZE * ROW_STEP)
        elif page > 0:
            page -= 1
            row_in_page = PAGE_SIZE - 1
            return (0, 0, LANDSCAPE_W, LANDSCAPE_H)
        return None
    if key == "DOWN":
        if row_in_page + 1 < items_on_page:
            row_in_page += 1
            return (ROW_X, LIST_TOP, ROW_W, PAGE_SIZE * ROW_STEP)
        elif page + 1 < total_pages():
            page += 1
            row_in_page = 0
            return (0, 0, LANDSCAPE_W, LANDSCAPE_H)
        return None
    if key == "LEFT":
        page = (page - 1) % total_pages()
        row_in_page = 0
        return (0, 0, LANDSCAPE_W, LANDSCAPE_H)
    if key == "RIGHT":
        page = (page + 1) % total_pages()
        row_in_page = 0
        return (0, 0, LANDSCAPE_W, LANDSCAPE_H)
    if key == "CENTER":
        item = settings[selected_index()]
        if item["kind"] == "choice":
            popup_open = True
            popup_cursor = item["index"]
            return (POP_X - 3, POP_Y, POP_W + POP_SHADOW + 3, POP_H + POP_SHADOW)
        if item["kind"] == "toggle":
            item["value"] = not item["value"]
            y0 = LIST_TOP + row_in_page * ROW_STEP
            return (ROW_X + ROW_W - 46, y0, 44, ROW_H)
        if item["label"] == "Full refresh":
            return "FULL"
        if item["label"] == "Exit demo":
            return "EXIT"
    return None


def union_rect(a, b):
    if a is None:
        return b
    if b is None:
        return a
    x0 = min(a[0], b[0])
    y0 = min(a[1], b[1])
    x1 = max(a[0] + a[2], b[0] + b[2])
    y1 = max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def redraw_canvas_state():
    draw_main_screen()
    if popup_open:
        draw_popup()


print("Starting e-Paper Settings UI demo (auto={{}}, profile={{}}, theme={{}}, white_start={{}}, style={{}}, full_every={{}})".format(
    AUTO_DEMO, PROFILE, THEME, WHITE_START, SELECT_STYLE, FULL_EVERY
))
render_full(white_start=WHITE_START)

if AUTO_DEMO:
    script = [
        "DOWN", "DOWN",            # move to Poll cycle
        "CENTER",                  # open right radio popup
        "DOWN", "DOWN",            # pick 30s inside radio popup
        "CENTER",                  # commit & close popup
        "RIGHT",                   # switch to Page 2/2
        "CENTER",                  # flip Status LED toggle switch
        "DOWN",                    # move to Select style
        "LEFT",                    # return to Page 1/2
    ]
    for step_key in script:
        utime.sleep_ms(350)
        led.toggle()
        if not handle_action(step_key):
            break

    # Demonstrate non-blocking input coalescing: while a partial update is in flight,
    # 3 rapid DOWN presses arrive and collapse into ONE jump instead of 3 sequential waits!
    utime.sleep_ms(400)
    t_burst = utime.ticks_ms()
    dirty = apply_key_state_only("DOWN")  # -> Auto sleep
    redraw_canvas_state()
    sync_landscape_rect_to_epd(dirty[0], dirty[1], dirty[2], dirty[3])
    epd.start_partial(LANDSCAPE_H - (dirty[1] + dirty[3]), dirty[0], dirty[3], dirty[2])
    # Simulate 2 more rapid presses arriving WHILE the panel is busy (overlapping CPU canvas draw + EPD!)
    queued_rect = None
    queued_rect = union_rect(queued_rect, apply_key_state_only("DOWN"))  # -> Poll cycle
    queued_rect = union_rect(queued_rect, apply_key_state_only("DOWN"))  # -> LUT profile
    redraw_canvas_state()  # drawn into back-buffer while SSD1680 is driving pass 1!
    epd.finish_partial(wait=True)
    t_first = utime.ticks_diff(utime.ticks_ms(), t_burst)
    t_second0 = utime.ticks_ms()
    sync_landscape_rect_to_epd(queued_rect[0], queued_rect[1], queued_rect[2], queued_rect[3])
    epd.display_partial(LANDSCAPE_H - (queued_rect[1] + queued_rect[3]), queued_rect[0], queued_rect[3], queued_rect[2])
    t_second = utime.ticks_diff(utime.ticks_ms(), t_second0)
    print("Async coalescing (3 rapid DOWNs -> 2 passes, CPU overlapped): pass1={{}} ms [{{}}], pass2={{}} ms [{{}}]".format(
        t_first, epd.last_partial_kind, t_second, epd.last_partial_kind
    ))

    utime.sleep_ms(500)
    print("Auto demo finished. Entering sleep.")
    epd.sleep()
else:
    # Dual-core interactive loop:
    #   Core 1 polls physical buttons at 5ms intervals into a lock-protected queue
    #   even while Core 0 / SSD1680 is busy driving a refresh.
    #   Core 0 coalesces all queued presses while the panel is busy and starts the
    #   next non-blocking partial refresh the instant BUSY drops.
    key_queue = []
    stop_core1 = [False]
    queue_lock = _thread.allocate_lock() if _thread is not None else None
    bootsel_enabled = hasattr(rp2, "bootsel_button")

    def core1_button_scanner():
        prev_state = {{name: 1 for name in buttons}}
        prev_bootsel = False
        while not stop_core1[0]:
            for name, pin in buttons.items():
                val = pin.value()
                if val == 0 and prev_state[name] == 1:
                    utime.sleep_ms(18)
                    if pin.value() == 0:
                        led.toggle()
                        queue_lock.acquire()
                        key_queue.append(name)
                        queue_lock.release()
                prev_state[name] = val
            if bootsel_enabled:
                b = bool(rp2.bootsel_button())
                if b and not prev_bootsel:
                    led.toggle()
                    queue_lock.acquire()
                    key_queue.append("BOOTSEL")
                    queue_lock.release()
                prev_bootsel = b
            utime.sleep_ms(5)

    use_dual_core = _thread is not None and queue_lock is not None
    if use_dual_core:
        _thread.start_new_thread(core1_button_scanner, ())
        print("Dual-core input scanner active on Core 1 (non-blocking coalescing enabled).")
    else:
        print("Single-core interactive mode active.")

    print("Ready: UP/DOWN select (rapid-press skips frames!), LEFT/RIGHT page, CENTER open/toggle, BOOTSEL full refresh.")
    last_activity = utime.ticks_ms()
    pending_dirty = None
    canvas_prepared = False
    running = True
    try:
        while running:
            # Drain all queued keys from Core 1 (or poll on Core 0 if single-core)
            batch = []
            if use_dual_core:
                queue_lock.acquire()
                if key_queue:
                    batch = key_queue[:]
                    key_queue[:] = []
                queue_lock.release()
            else:
                k = read_button()
                if k:
                    batch.append(k)

            for key in batch:
                last_activity = utime.ticks_ms()
                res = apply_key_state_only(key)
                if res == "EXIT":
                    running = False
                    break
                if res == "FULL":
                    epd.finish_partial(wait=True)
                    render_full()
                    pending_dirty = None
                    canvas_prepared = False
                elif res is not None:
                    pending_dirty = union_rect(pending_dirty, res)
                    canvas_prepared = False

            if not running:
                break

            # Render next UI state into back-buffer canvas WHILE SSD1680 is still busy!
            if pending_dirty is not None and not canvas_prepared:
                redraw_canvas_state()
                canvas_prepared = True

            # Check if an in-flight partial refresh just completed (commits previous frame's baseline)
            if epd._pending_partial is not None and not epd.is_busy():
                epd.finish_partial(wait=False)

            # Rotate & launch the prepared back-buffer the instant the panel is idle
            if pending_dirty is not None and epd._pending_partial is None and not epd.is_busy():
                lx, ly, lw, lh = pending_dirty
                t0 = utime.ticks_ms()
                sync_landscape_rect_to_epd(lx, ly, lw, lh)
                epd.start_partial(LANDSCAPE_H - (ly + lh), lx, lh, lw)
                t_kick = utime.ticks_diff(utime.ticks_ms(), t0)
                print("Async kick [{{}}] (rot+spi={{}} ms, sel={{}})".format(
                    epd.last_partial_kind, t_kick, settings[selected_index()]["label"]
                ))
                pending_dirty = None
                canvas_prepared = False
                last_activity = utime.ticks_ms()
            elif KEEP_ANALOG and epd._pending_partial is None and utime.ticks_diff(utime.ticks_ms(), last_activity) > 3000:
                epd.power_off_analog()

            utime.sleep_ms(5)
    finally:
        stop_core1[0] = True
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
        choices=("adaptive", "ultra", "hyper", "fresh", "turbo", "fast", "clean", "deep", "simple"),
        default="adaptive",
        help="partial LUT waveform profile (default: adaptive baked/fresh auto-switch)",
    )
    parser.add_argument(
        "--baked-profile",
        default="fast",
        help="strong erase profile used in adaptive mode when erasing full-baked black (default: fast)",
    )
    parser.add_argument(
        "--fresh-profile",
        default="fresh",
        help="fast profile used in adaptive mode when erasing partial-drawn pixels (default: fresh)",
    )
    parser.add_argument(
        "--theme",
        choices=("light", "dark"),
        default="light",
        help="UI color theme: light (white bg / black text) or dark (black bg / white text)",
    )
    parser.add_argument(
        "--baked-start",
        action="store_true",
        help="start with a full-refresh drawn page instead of a clean white Clear() + fresh draw",
    )
    parser.add_argument(
        "--no-keep-analog",
        action="store_true",
        help="disable 0x22=0x0C keep-analog burst mode (power down analog after every frame)",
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

    is_adaptive = (args.profile == "adaptive")
    script_source = PICO_DEMO_TEMPLATE.format(
        auto_demo=args.auto,
        swap_polarity=args.swap_polarity,
        profile="fast" if is_adaptive else args.profile,
        adaptive=is_adaptive,
        baked_profile=args.baked_profile,
        fresh_profile=args.fresh_profile,
        keep_analog=not args.no_keep_analog,
        white_start=not args.baked_start,
        theme=args.theme,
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
