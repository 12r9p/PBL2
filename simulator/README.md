# Pico Python Simulator

`simulator/` is a separate local project alongside `pico/`. It runs CPython-compatible Pico code in a child process and supplies virtual buttons, network responses, MicroPython frame buffers, and an SSD1680 SPI controller model. It uses only Python's standard library.

## Run

From the repository root:

```sh
python3 simulator/server.py
```

Open <http://localhost:8765>.

## MCP development tools

The stdio MCP server uses only the Python standard library and starts the local Web UI server automatically if it is not already running. Add it to the MCP host configuration:

```toml
[mcp_servers.pico_simulator]
command = "python3"
args = ["/path/to/PBL/simulator/mcp_server.py"]
```

Available tools:

- `simulator_status` and `simulator_get_logs`
- `simulator_set_device_state` for Wi-Fi, pairing, location, and test message
- `simulator_run` and `simulator_stop`
- `simulator_set_button` and `simulator_press_button`
- `simulator_screenshot`, which returns the panel as an MCP PNG image

Set `PICO_SIMULATOR_API` if the Web UI server runs at a non-default address. Local API requests use the user agent `OpenAI File Downloader, XaiImageApiFetch/1.0`.

## Load Pico code

Choose the entry `.py` file and any local `.py` modules it imports. Source code runs on the local computer, so only load code you trust. The simulator automatically uses the repository's `pico/lib/epaper_2in66_b.py`, `epaper_2in66.py`, and `uQR.py` when an uploaded file with the same module name is not present. An uploaded module takes precedence.

The runner intercepts the real e-Paper driver's `machine.Pin` and `machine.SPI` calls. It models the SSD1680's black and red RAM planes, command/data pin, reset, cursor and window registers, partial LUT, activation command, and BUSY period. A full update takes the Waveshare 2.66-B typical value of about 15 seconds. Partial-update phases and timing are decoded from the 159-byte LUT sent by the driver. The virtual display is generated from bytes written to controller RAM, including the firmware's landscape rotation. `framebuf.text()` rasterizes printable ASCII into the RAM planes, so text remains visible through later updates; the compact built-in font uses a 5×7 glyph approximation. Buttons are UP, DOWN, LEFT, RIGHT, CENTER, and BOOTSEL.

The panel refresh animation visualizes waveform phases and the old-to-new transition. Its colors, flicker, and timing are a controller-informed approximation: the attached panel's OTP configuration, pigment response, and temperature curve require real hardware measurement for exact reproduction. WASM or Swift would change the execution/rendering platform but would not provide those missing physical measurements, so this project stays in the browser.

The virtual network returns local sample pairing, status, and message data. It never connects to a Worker or external host. The sandbox supplies common MicroPython modules but does not reproduce the Pico's hardware peripherals or every MicroPython behavior. `Stop` ends the current Python process.
