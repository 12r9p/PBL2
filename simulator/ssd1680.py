"""SPI-level model for the SSD1680 controller in the 2.66-inch B panel."""

from __future__ import annotations

import base64
import time


WIDTH, HEIGHT = 152, 296
BYTES_PER_ROW = WIDTH // 8
FRAME_BYTES = BYTES_PER_ROW * HEIGHT
FULL_REFRESH_SECONDS = 15.0  # Waveshare's typical full-refresh specification.


def waveform_phases(lut: bytes) -> tuple[list[dict], float]:
    """Decode the SSD1680 159-byte waveform table into its 48 phase timings."""
    if len(lut) < 150:
        return [], 1.2

    phases = []
    total = 0.0
    for group in range(12):
        table = lut[60 + group * 7: 67 + group * 7] if group < 3 else lut[81 + (group - 3) * 7: 88 + (group - 3) * 7]
        if len(table) != 7:
            return [], 1.2
        frame_rate_code = (lut[144 + group // 2] >> (4 if group % 2 == 0 else 0)) & 0x07
        # SSD1680 FR[n] (3-bit): 0 is slowest (~10Hz), 7 is fastest (~120Hz).
        frame_hz = (10.0, 20.0, 30.0, 42.0, 55.0, 75.0, 100.0, 125.0)[frame_rate_code]
        tp_a, tp_b, sr_ab, tp_c, tp_d, sr_cd, repeat = table
        repeat += 1
        for phase_name, frames, state_repeats in (
            ("A", tp_a, sr_ab + 1),
            ("B", tp_b, sr_ab + 1),
            ("C", tp_c, sr_cd + 1),
            ("D", tp_d, sr_cd + 1),
        ):
            duration = frames * state_repeats * repeat / frame_hz
            if duration <= 0:
                continue
            total += duration
            address = (0 if group < 12 else 0)  # VS bytes are packed by LUT then group.
            levels = []
            for lut_index in range(5):
                phase_byte = lut[lut_index * 12 + group]
                shift = 6 - (ord(phase_name) - ord("A")) * 2
                levels.append((phase_byte >> shift) & 0x03)
            phases.append({
                "group": group,
                "phase": phase_name,
                "frames": frames * state_repeats * repeat,
                "frame_hz": frame_hz,
                "duration_ms": round(duration * 1000),
                "levels": levels,
            })
    return phases, max(total, 0.12)


class SSD1680:
    def __init__(self, emit_frame, take_commands):
        self.emit_frame = emit_frame
        self.take_commands = take_commands
        # Controller RAM stores the bytes that arrive over SPI matching SSD1680 polarity:
        # 0x24 B/W RAM: 1 = white, 0 = black; 0x26 Red RAM: 1 = red, 0 = no red.
        self.ram_black = bytearray(b"\xff" * FRAME_BYTES)
        self.ram_red = bytearray(FRAME_BYTES)
        self.visible_black = bytearray(b"\xff" * FRAME_BYTES)
        self.visible_red = bytearray(FRAME_BYTES)
        self.reset()

    def reset(self):
        self.command = None
        self.data = []
        self.window_x0, self.window_x1 = 0, BYTES_PER_ROW - 1
        self.window_y0, self.window_y1 = 0, HEIGHT - 1
        self.cursor_x, self.cursor_y = 0, 0
        self.write_x0, self.write_y0 = 0, 0
        self.write_width, self.write_height = BYTES_PER_ROW, HEIGHT
        self.write_count = 0
        self.write_plane = None
        self.dirty_planes: set[str] = set()
        self.partial_lut = bytearray()
        self.update_control = 0xFF
        self.partial_enabled = False
        self.busy_until = 0.0
        self.pending_visible = None

    def _window(self):
        x0 = max(0, min(BYTES_PER_ROW - 1, self.window_x0))
        x1 = max(x0, min(BYTES_PER_ROW - 1, self.window_x1))
        y0 = max(0, min(HEIGHT - 1, self.window_y0))
        y1 = max(y0, min(HEIGHT - 1, self.window_y1))
        return x0, y0, x1, y1

    def command_write(self, value):
        self.command = int(value) & 0xFF
        self.data = []
        if self.command == 0x12:
            self.reset()
            self.command = 0x12
        elif self.command == 0x32:
            self.partial_lut.clear()
        elif self.command == 0x24:
            self.write_plane = "black"
            self._begin_write()
        elif self.command == 0x26:
            self.write_plane = "red"
            self._begin_write()
        elif self.command == 0x20:
            self._activate()

    def _begin_write(self):
        x0, y0, x1, y1 = self._window()
        self.write_x0, self.write_y0 = x0, y0
        self.write_width, self.write_height = x1 - x0 + 1, y1 - y0 + 1
        self.cursor_x = max(x0, min(x1, self.cursor_x))
        self.cursor_y = max(y0, min(y1, self.cursor_y))
        self.write_count = 0

    def data_write(self, value):
        value = int(value) & 0xFF
        command = self.command
        self.data.append(value)
        if command == 0x44 and len(self.data) >= 2:
            self.window_x0, self.window_x1 = self.data[0], self.data[1]
        elif command == 0x45 and len(self.data) >= 4:
            self.window_y0 = self.data[0] | (self.data[1] << 8)
            self.window_y1 = self.data[2] | (self.data[3] << 8)
        elif command == 0x4E:
            self.cursor_x = value
        elif command == 0x4F and len(self.data) >= 2:
            self.cursor_y = self.data[0] | (self.data[1] << 8)
        elif command == 0x32:
            self.partial_lut.append(value)
        elif command == 0x22:
            self.update_control = value
        elif command in (0x24, 0x26):
            self._write_ram(value)

    def _write_ram(self, value):
        if self.write_plane not in ("black", "red"):
            return
        x0, y0, x1, y1 = self._window()
        if self.cursor_x > x1 or self.cursor_y > y1:
            self.cursor_x, self.cursor_y = x0, y0
            self.write_count = 0
        offset = self.cursor_y * BYTES_PER_ROW + self.cursor_x
        target = self.ram_black if self.write_plane == "black" else self.ram_red
        target[offset] = value
        self.dirty_planes.add(self.write_plane)
        self.write_count += 1
        self.cursor_x += 1
        if self.cursor_x > x1:
            self.cursor_x = x0
            self.cursor_y += 1
            if self.cursor_y > y1:
                self.cursor_y = y0

    def spi_write(self, payload, dc):
        for value in bytes(payload):
            if dc:
                self.data_write(value)
            else:
                self.command_write(value)
        return len(payload)

    def _activate(self):
        # Bit 2 (0x04) of Display Update Control 2 (0x22) starts the display sequence.
        # Sequences such as 0xC0 (clock + analog power-up only) do not refresh the panel.
        if not (self.update_control & 0x04):
            return
        if not self.dirty_planes:
            return
        x0, y0, x1, y1 = self._window()
        region = [x0 * 8, y0, min(WIDTH, (x1 + 1) * 8) - x0 * 8, y1 - y0 + 1]
        # Display Mode 2 (bit 3) using the custom 0x32 LUT (bit 4 == 0, no OTP reload).
        fast = (
            not (self.update_control & 0x10)
            and bool(self.update_control & 0x08)
            and len(self.partial_lut) >= 150
        )
        if fast:
            phases, duration = waveform_phases(bytes(self.partial_lut))
        else:
            phases, duration = [], FULL_REFRESH_SECONDS
            region = [0, 0, WIDTH, HEIGHT]

        new_black = bytearray(self.ram_black)
        # In Display Mode 2, RAM 0x26 holds the previous B/W baseline rather than red pigment.
        new_red = bytearray(self.visible_red) if fast else bytearray(self.ram_red)
        old_black, old_red = self.visible_black, self.visible_red
        self.pending_visible = (new_black, new_red)
        self.busy_until = time.monotonic() + duration
        mode = "fast" if fast else "full"
        # Convert SSD1680 B/W RAM (1=white, 0=black) to UI ink mask (1=ink, 0=paper).
        ink_new = bytes((~b) & 0xFF for b in new_black)
        ink_old = bytes((~b) & 0xFF for b in old_black)
        self.emit_frame({
            "type": "frame",
            "mode": mode,
            "partial": fast and region != [0, 0, WIDTH, HEIGHT],
            "region": region,
            "width": WIDTH,
            "height": HEIGHT,
            "duration_ms": round(duration * 1000),
            "phases": phases,
            "black": base64.b64encode(ink_new).decode("ascii"),
            "red": base64.b64encode(new_red).decode("ascii"),
            "old_black": base64.b64encode(ink_old).decode("ascii"),
            "old_red": base64.b64encode(old_red).decode("ascii"),
            "commands": self.take_commands(),
        })
        self.dirty_planes.clear()

    def is_busy(self):
        if self.busy_until and time.monotonic() >= self.busy_until:
            if self.pending_visible is not None:
                self.visible_black, self.visible_red = self.pending_visible
                self.pending_visible = None
            self.busy_until = 0.0
        return time.monotonic() < self.busy_until
