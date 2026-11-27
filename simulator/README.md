# Pico Python Simulator

`simulator/` is a separate local project alongside `pico/`. It runs CPython-compatible Pico code in a child process and supplies virtual buttons, network responses, MicroPython frame buffers, and an SSD1680 SPI controller model. It uses only Python's standard library.

## Run

From the repository root:

```sh
python3 simulator/server.py
```

Open <http://localhost:8765>.

## Load Pico code

Choose the entry `.py` file and any local `.py` modules it imports. Source code runs on the local computer, so only load code you trust. The simulator automatically uses the repository's `pico/lib/epaper_2in66_b.py`, `epaper_2in66.py`, and `uQR.py` when an uploaded file with the same module name is not present. An uploaded module takes precedence.

The runner intercepts the real e-Paper driver's `machine.Pin` and `machine.SPI` calls. It models the SSD1680's black and red RAM planes, command/data pin, reset, cursor and window registers, partial LUT, activation command, and BUSY period. A full update takes the Waveshare 2.66-B typical value of about 15 seconds. Partial-update phases and timing are decoded from the 159-byte LUT sent by the driver. The virtual display is generated from bytes written to controller RAM, including the firmware's landscape rotation. Buttons are UP, DOWN, LEFT, RIGHT, CENTER, and BOOTSEL.

The panel refresh animation visualizes waveform phases and the old-to-new transition. Its colors, flicker, and timing are a controller-informed approximation: the attached panel's OTP configuration, pigment response, and temperature curve require real hardware measurement for exact reproduction. WASM or Swift would change the execution/rendering platform but would not provide those missing physical measurements, so this project stays in the browser.

The virtual network returns local sample pairing, status, and message data. It never connects to a Worker or external host. The sandbox supplies common MicroPython modules but does not reproduce the Pico's hardware peripherals or every MicroPython behavior. `Stop` ends the current Python process.
