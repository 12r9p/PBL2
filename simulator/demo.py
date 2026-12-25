"""Example Pico-style program for the simulator's Run button."""

import machine
import time
from epaper_2in66_b import EPD_2in66_B

WIDTH, HEIGHT = 296, 152
BUTTON_PINS = {"UP": 14, "DOWN": 15, "LEFT": 16, "RIGHT": 17, "CENTER": 18}
buttons = {name: machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP) for name, pin in BUTTON_PINS.items()}
epd = EPD_2in66_B()
selected = 0
items = ["Button simulator", "Press a direction", "CENTER to select"]


def draw():
    epd.fill_rect(0, 0, WIDTH, HEIGHT, 0xFF)
    epd.text("Pico Python", 8, 18, 0xF800)
    epd.hline(8, 27, WIDTH - 16, 0)
    for index, item in enumerate(items):
        y = 43 + index * 27
        epd.fill_rect(8, y, WIDTH - 16, 20, 0 if index == selected else 0xFF)
        epd.text(item, 16, y + 6, 0xFF if index == selected else 0)
    epd.text("UP/DOWN select  CENTER confirm", 8, 137, 0)
    epd.display()


draw()
while True:
    for name, pin in buttons.items():
        if pin.value() == 0:
            print("button:", name)
            if name == "UP":
                selected = (selected - 1) % len(items)
            if name == "DOWN":
                selected = (selected + 1) % len(items)
            if name == "CENTER":
                items[1] = "Selected: " + str(selected + 1)
            draw()
            while pin.value() == 0:
                time.sleep_ms(10)
    time.sleep_ms(20)
