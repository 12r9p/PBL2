# Pico Python Simulator

An independent local project for running Pico-style Python against virtual buttons and an e-Paper display. It does not import the firmware project or access physical USB, GPIO, SPI, network, or display hardware.

## Run

From the repository root:

```sh
python3 simulator/server.py
```

Open <http://localhost:8765>. The app uses only the Python standard library.

## Load and run Pico code

Use **.py を読み込む** to choose the entry file and any local modules it imports. Select the entry file, then press **Run**. The Python source executes in a child Python process with simulator shims for MicroPython's `machine`, `framebuf`, `network`, `rp2`, `time`, and the project's Waveshare e-Paper driver module names. Use the controls on the left to press the five-way switch and BOOTSEL while the program is running. **Stop** terminates the current Python process.

The virtual network responds only with local sample pairing, status, and message data. It never connects to a Worker or external host. Modules outside the simulator shims and a small standard-library allowlist are unavailable.

The runner accepts CPython-compatible Python source. Full display calls redraw the entire virtual panel; `display_partial(x, y, width, height)` refreshes the corresponding rotated area. `display_fast()` and partial updates use a shorter flash animation (about 0.18 seconds full and 0.12 seconds partial); standard updates take about 0.8 seconds. MicroPython-only syntax, native extensions, exact font rasterization, SPI timings, and the panel's physical refresh waveform are not emulated. The generated pairing QR is only a visual placeholder and cannot be scanned.

Only load code you trust. The simulator runs Python source on the local computer.
