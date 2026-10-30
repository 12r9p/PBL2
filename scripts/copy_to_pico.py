#!/usr/bin/env python3
"""Copy the Pico application and, optionally, private Wi-Fi settings to the board."""

import argparse
import ast
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / "pico" / ".env"
FILES = (
    (ROOT / "pico" / "lib" / "epaper_2in66_b.py", "epaper_2in66_b.py"),
    (ROOT / "pico" / "lib" / "uQR.py", "uQR.py"),
    (ROOT / "pico" / "main.py", "main.py"),
    (ROOT / "pico" / "ca.pem", "ca.pem"),
)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError("Expected KEY=value in pico/.env")
        key, value = key.strip(), value.strip()
        if value[:1] in ("'", '"'):
            parsed = ast.literal_eval(value)
            if not isinstance(parsed, str):
                raise ValueError("Environment values must be strings")
            value = parsed
        values[key] = value
    return values


def run(command: list[str]) -> None:
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError("USB copy failed; check the Pico USB connection and mpremote installation")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-only", action="store_true", help="copy Python/CA files without creating config.py")
    args = parser.parse_args()

    config = None
    if not args.code_only:
        if not ENV_FILE.is_file():
            print("Create pico/.env from pico/.env.example and enter Wi-Fi details first.", file=sys.stderr)
            return 1
        try:
            values = read_env(ENV_FILE)
        except (OSError, ValueError, SyntaxError):
            print("Could not read pico/.env. Use KEY=value lines with quoted values if needed.", file=sys.stderr)
            return 1
        ssid = values.get("WIFI_SSID", "")
        password = values.get("WIFI_PASSWORD", "")
        worker_url = values.get("WORKER_URL", "https://pbl.s-t.work").rstrip("/")
        if not ssid or not password:
            print("WIFI_SSID and WIFI_PASSWORD must be set in pico/.env.", file=sys.stderr)
            return 1
        if not worker_url.startswith("https://"):
            print("WORKER_URL must use HTTPS.", file=sys.stderr)
            return 1
        config = (
            "WIFI_SSID = " + repr(ssid) + "\n"
            "WIFI_PASSWORD = " + repr(password) + "\n"
            "WORKER_URL = " + repr(worker_url) + "\n"
            "TLS_CA_FILE = 'ca.pem'\n"
        )

    mpremote = ROOT / ".venv" / "bin" / "mpremote"
    if not mpremote.exists():
        installed = shutil.which("mpremote")
        if not installed:
            print("mpremote not found. Install it with: python3 -m pip install mpremote", file=sys.stderr)
            return 1
        mpremote = Path(installed)

    for source, _ in FILES:
        if not source.is_file():
            print("Required Pico file is missing:", source.relative_to(ROOT), file=sys.stderr)
            return 1

    try:
        for source, destination in FILES:
            run([str(mpremote), "connect", "auto", "fs", "cp", str(source), ":" + destination])

        if config is not None:
            with tempfile.TemporaryDirectory(prefix="pico-config-") as directory:
                config_path = Path(directory) / "config.py"
                config_path.write_text(config, encoding="utf-8")
                config_path.chmod(0o600)
                run([str(mpremote), "connect", "auto", "fs", "cp", str(config_path), ":config.py"])

            # A full setup creates a fresh device token and QR pairing. Keep the
            # token for --code-only updates so they do not require re-pairing.
            run([
                str(mpremote),
                "connect",
                "auto",
                "exec",
                "import os\ntry:\n os.remove('device_token.txt')\nexcept OSError:\n pass",
            ])

        run([str(mpremote), "connect", "auto", "reset"])
    except (OSError, ValueError, RuntimeError, SyntaxError) as error:
        print(str(error), file=sys.stderr)
        return 1

    if args.code_only:
        print("Pico Python files copied. Add pico/.env and run this script again to configure Wi-Fi.")
    else:
        print("Pico files and private Wi-Fi config copied. Saved pairing cleared; scan the new QR after Wi-Fi connects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
