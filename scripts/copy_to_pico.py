#!/usr/bin/env python3
"""Copy the Pico application and, optionally, private Wi-Fi settings to the board."""

import argparse
import ast
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from local_debug_network import get_lan_ipv4

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / "pico" / ".env"
FILES = (
    (ROOT / "pico" / "lib" / "epaper_2in66_b.py", "epaper_2in66_b.py"),
    (ROOT / "pico" / "lib" / "jp_font.py", "jp_font.py"),
    (ROOT / "pico" / "lib" / "epaper_ui.py", "epaper_ui.py"),
    (ROOT / "pico" / "lib" / "epaper_lab.py", "epaper_lab.py"),
    (ROOT / "pico" / "lib" / "uQR.py", "uQR.py"),
    (ROOT / "pico" / "main.py", "main.py"),
    (ROOT / "pico" / "ca.pem", "ca.pem"),
)
LEGACY_PICO_FILES = (
    "kb_demo.py",
    "epaper_2in66.py",
    "demo_settings_ui.py",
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


def run(command: list[str], env: dict[str, str] | None = None) -> None:
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        msg = "USB copy failed; check the Pico USB connection and mpremote installation"
        if detail:
            msg += "\n" + detail
        raise RuntimeError(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-only", action="store_true", help="copy Python/CA files without creating config.py")
    parser.add_argument(
        "--keep-pairing",
        action="store_true",
        help="preserve the production device token when restoring the normal config",
    )
    parser.add_argument(
        "--local-debug",
        action="store_true",
        help="configure the Pico for the local Worker at the LAN IP on port 8790",
    )
    parser.add_argument("--local-port", type=int, default=8790, help="local Worker port used with --local-debug")
    args = parser.parse_args()

    if args.code_only and (args.local_debug or args.keep_pairing):
        parser.error("--code-only cannot be combined with --local-debug or --keep-pairing")
    if args.local_debug and args.keep_pairing:
        parser.error("--local-debug always resets its separate local pairing token")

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
        local_debug = args.local_debug
        token_file = "device_token.txt"
        if local_debug:
            if not 1 <= args.local_port <= 65535:
                parser.error("--local-port must be between 1 and 65535")
            try:
                lan_ip = get_lan_ipv4()
            except RuntimeError as error:
                print(str(error), file=sys.stderr)
                return 1
            worker_url = "http://{}:{}".format(lan_ip, args.local_port)
            token_file = "device_token.local.txt"
        if not ssid or not password:
            print("WIFI_SSID and WIFI_PASSWORD must be set in pico/.env.", file=sys.stderr)
            return 1
        if local_debug:
            if not worker_url.startswith("http://"):
                print("Local debug Worker must use HTTP on the private LAN.", file=sys.stderr)
                return 1
        elif not worker_url.startswith("https://"):
            print("WORKER_URL must use HTTPS.", file=sys.stderr)
            return 1
        config = (
            "WIFI_SSID = " + repr(ssid) + "\n"
            "WIFI_PASSWORD = " + repr(password) + "\n"
            "WORKER_URL = " + repr(worker_url) + "\n"
            "TLS_CA_FILE = 'ca.pem'\n"
            "LOCAL_DEBUG_HTTP = " + repr(local_debug) + "\n"
            "DEVICE_TOKEN_FILE = " + repr(token_file) + "\n"
        )

    try:
        mpremote_cmd, env = find_mpremote()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1

    for source, _ in FILES:
        if not source.is_file():
            print("Required Pico file is missing:", source.relative_to(ROOT), file=sys.stderr)
            return 1

    try:
        total = len(FILES)
        for idx, (source, destination) in enumerate(FILES, 1):
            print("[{}/{}] Copying {}...".format(idx, total, destination), flush=True)
            run(mpremote_cmd + ["connect", "auto", "fs", "cp", str(source), ":" + destination], env=env)

        # Clean up legacy / temporary scripts on the Pico flash
        cleanup_py = (
            "import os\n"
            "for f in {!r}:\n"
            " try:\n  os.remove(f)\n"
            " except OSError:\n  pass\n"
        ).format(LEGACY_PICO_FILES)
        run(mpremote_cmd + ["connect", "auto", "exec", cleanup_py], env=env)

        if config is not None:
            print("Writing config.py...", flush=True)
            with tempfile.TemporaryDirectory(prefix="pico-config-") as directory:
                config_path = Path(directory) / "config.py"
                config_path.write_text(config, encoding="utf-8")
                config_path.chmod(0o600)
                run(mpremote_cmd + ["connect", "auto", "fs", "cp", str(config_path), ":config.py"], env=env)

            # Reset only this environment's token so local and production pairing
            # can coexist on the Pico.
            token_file = "device_token.local.txt" if args.local_debug else "device_token.txt"
            if not args.keep_pairing:
                run(
                    mpremote_cmd + [
                        "connect",
                        "auto",
                        "exec",
                        "import os\ntry:\n os.remove({!r})\nexcept OSError:\n pass".format(token_file),
                    ],
                    env=env,
                )

        print("Resetting Pico...", flush=True)
        run(mpremote_cmd + ["connect", "auto", "reset"], env=env)
    except (OSError, ValueError, RuntimeError, SyntaxError) as error:
        print(str(error), file=sys.stderr)
        return 1

    if args.code_only:
        print("Pico Python files copied. Add pico/.env and run this script again to configure Wi-Fi.")
    elif args.local_debug:
        print("Pico configured for the local Worker. Its production pairing token was kept separate.")
    elif args.keep_pairing:
        print("Pico production configuration restored. Saved production pairing was kept.")
    else:
        print("Pico files and private Wi-Fi config copied. Saved pairing cleared; scan the new QR after Wi-Fi connects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
