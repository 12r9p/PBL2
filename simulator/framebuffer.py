"""MicroPython-compatible MONO frame buffer used by the SSD1680 simulator."""

from __future__ import annotations


MONO_HLSB, MONO_HMSB, MONO_VLSB, RGB565 = 0, 1, 2, 3
_PLANE_COUNTERS: dict[tuple[int, int], int] = {}

_FONT_5X7 = {
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00110", "00110"),
    ",": ("00000", "00000", "00000", "00000", "00110", "00110", "00100"),
    ":": ("00000", "00110", "00110", "00000", "00110", "00110", "00000"),
    ";": ("00000", "00110", "00110", "00000", "00110", "00110", "00100"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "\\": ("10000", "01000", "01000", "00100", "00010", "00010", "00001"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "=": ("00000", "00000", "11111", "00000", "11111", "00000", "00000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "[": ("01110", "01000", "01000", "01000", "01000", "01000", "01110"),
    "]": ("01110", "00010", "00010", "00010", "00010", "00010", "01110"),
    "'": ("00100", "00100", "00010", "00000", "00000", "00000", "00000"),
    "\"": ("01010", "01010", "00100", "00000", "00000", "00000", "00000"),
    "<": ("00010", "00100", "01000", "10000", "01000", "00100", "00010"),
    ">": ("01000", "00100", "00010", "00001", "00010", "00100", "01000"),
    "*": ("00000", "10101", "01110", "11111", "01110", "10101", "00000"),
    "#": ("01010", "11111", "01010", "01010", "11111", "01010", "00000"),
    "%": ("11001", "11010", "00100", "01000", "10110", "00110", "00000"),
    "&": ("01100", "10010", "10100", "01000", "10101", "10010", "01101"),
    "@": ("01110", "10001", "10111", "10101", "10111", "10000", "01110"),
}


def _plane_for(width: int, height: int) -> str:
    """Pair the black/red buffers created by the Pico firmware."""
    key = (width, height)
    index = _PLANE_COUNTERS.get(key, 0)
    _PLANE_COUNTERS[key] = index + 1
    return "black" if index % 2 == 0 else "red"


class FrameBuffer:
    MONO_HLSB, MONO_HMSB, MONO_VLSB, RGB565 = MONO_HLSB, MONO_HMSB, MONO_VLSB, RGB565

    def __init__(self, buffer=None, width=296, height=152, format=MONO_HLSB, record=None):
        self.width, self.height, self.format = int(width), int(height), int(format)
        self.stride = (self.width + 7) // 8
        size = self.stride * self.height if self.format != MONO_VLSB else self.width * ((self.height + 7) // 8)
        self.buffer = buffer if buffer is not None else bytearray(size)
        self._record = record or (lambda _op: None)
        self._plane = _plane_for(self.width, self.height)

    def _address(self, x, y):
        if self.format == MONO_HLSB:
            return y * self.stride + x // 8, 1 << (x & 7)
        if self.format == MONO_HMSB:
            return y * self.stride + x // 8, 0x80 >> (x & 7)
        if self.format == MONO_VLSB:
            return (y // 8) * self.width + x, 1 << (y & 7)
        raise ValueError("The simulator supports monochrome e-Paper frame buffers only.")

    def _inside(self, x, y):
        return 0 <= x < self.width and 0 <= y < self.height

    def _raw_pixel(self, x, y, color=None):
        if not self._inside(x, y):
            return 0
        offset, mask = self._address(x, y)
        current = self.buffer[offset]
        if color is None:
            return 1 if current & mask else 0
        if int(color) & 1:
            self.buffer[offset] = current | mask
        else:
            self.buffer[offset] = current & ~mask
        return None

    def _overlay(self, op, x=0, y=0, w=None, h=None, **fields):
        if w is None:
            w = self.width
        if h is None:
            h = self.height
        self._record({"op": op, "plane": self._plane, "x": int(x), "y": int(y), "w": int(w), "h": int(h), "physical": self.width == 152 and self.height == 296, **fields})

    def fill(self, color):
        value = 0xFF if int(color) & 1 else 0
        self.buffer[:] = bytes([value]) * len(self.buffer)
        self._overlay("clear")

    def text(self, text, x, y, color=1):
        text, x, y, color = str(text), int(x), int(y), int(color)
        for character_index, character in enumerate(text):
            rows = _FONT_5X7.get(character.upper(), _FONT_5X7["?"])
            left = x + character_index * 8
            for row_index, row in enumerate(rows):
                for column, bit in enumerate(row):
                    if bit == "1":
                        self._raw_pixel(left + column, y + row_index, color)
        self._overlay("text", x, y, max(0, len(text) * 8), 8, text=text, color=color)

    def pixel(self, x, y, color=None):
        x, y = int(x), int(y)
        if color is None:
            return self._raw_pixel(x, y)
        self._raw_pixel(x, y, color)
        return None

    def hline(self, x, y, width, color):
        x, y, width = int(x), int(y), int(width)
        for px in range(max(0, x), min(self.width, x + width)):
            self._raw_pixel(px, y, color)
        self._overlay("clear", x, y, width, 1)

    def vline(self, x, y, height, color):
        x, y, height = int(x), int(y), int(height)
        for py in range(max(0, y), min(self.height, y + height)):
            self._raw_pixel(x, py, color)
        self._overlay("clear", x, y, 1, height)

    def line(self, x1, y1, x2, y2, color):
        x1, y1, x2, y2 = map(int, (x1, y1, x2, y2))
        left, top, right, bottom = min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        sx = 1 if x1 < x2 else -1
        sy = 1 if y1 < y2 else -1
        error = dx - dy
        while True:
            self._raw_pixel(x1, y1, color)
            if x1 == x2 and y1 == y2:
                break
            twice = error * 2
            if twice > -dy:
                error -= dy
                x1 += sx
            if twice < dx:
                error += dx
                y1 += sy
        self._overlay("clear", left, top, right - left + 1, bottom - top + 1)

    def fill_rect(self, x, y, width, height, color):
        x, y, width, height = map(int, (x, y, width, height))
        for py in range(max(0, y), min(self.height, y + height)):
            for px in range(max(0, x), min(self.width, x + width)):
                self._raw_pixel(px, py, color)
        self._overlay("clear", x, y, width, height)

    def rect(self, x, y, width, height, color):
        x, y, width, height = map(int, (x, y, width, height))
        self.hline(x, y, width, color)
        self.hline(x, y + height - 1, width, color)
        self.vline(x, y, height, color)
        self.vline(x + width - 1, y, height, color)

    def scroll(self, dx, dy):
        dx, dy = int(dx), int(dy)
        pixels = [[self._raw_pixel(x, y) for x in range(self.width)] for y in range(self.height)]
        self.fill(0)
        for y in range(self.height):
            for x in range(self.width):
                source_x, source_y = x - dx, y - dy
                if self._inside(source_x, source_y):
                    self._raw_pixel(x, y, pixels[source_y][source_x])

    def blit(self, source, x, y, key=None, palette=None):
        x, y = int(x), int(y)
        for sy in range(source.height):
            for sx in range(source.width):
                color = source.pixel(sx, sy)
                if key is None or color != key:
                    self._raw_pixel(x + sx, y + sy, color)
        self._overlay("clear", x, y, source.width, source.height)
