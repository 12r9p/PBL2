#!/usr/bin/env python3
"""Read Pico USB serial output without sending REPL commands or Ctrl-C."""

import argparse
import sys
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    print("Install mpremote first: .venv/bin/pip install mpremote", file=sys.stderr)
    raise SystemExit(1)


def find_pico_port():
    return next((port.device for port in list_ports.comports() if port.vid == 0x2E8A), None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="USB serial port (detected automatically by default)")
    args = parser.parse_args()
    port = args.port or find_pico_port()
    if not port:
        print("Pico USB serial port not found. Connect it or pass --port explicitly.", file=sys.stderr)
        return 1

    print("Watching {} (read-only; Ctrl-C stops this monitor only).".format(port), flush=True)
    connection = serial.Serial(port=None, baudrate=115200, timeout=0.5)
    connection.port = port
    connection.dtr = False
    connection.rts = False
    try:
        connection.open()
        while True:
            line = connection.readline()
            if line:
                timestamp = time.strftime("%H:%M:%S")
                print("[{}] {}".format(timestamp, line.decode("utf-8", "replace").rstrip()), flush=True)
    except KeyboardInterrupt:
        return 0
    except (OSError, serial.SerialException) as error:
        print("Could not read {}: {}".format(port, error), file=sys.stderr)
        return 1
    finally:
        if connection.is_open:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
