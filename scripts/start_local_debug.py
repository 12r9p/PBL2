#!/usr/bin/env python3
"""Start an isolated local Worker/D1 environment reachable by the Pico on Wi-Fi."""

import argparse
import subprocess
import sys
from pathlib import Path

from local_debug_network import get_lan_ipv4

ROOT = Path(__file__).resolve().parents[1]
WRANGLER = ROOT / "node_modules" / ".bin" / "wrangler"
PERSIST = ROOT / ".wrangler" / "local-debug"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8790, help="Worker port (default: 8790)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not WRANGLER.is_file():
        print("Dependencies are missing. Run npm install first.", file=sys.stderr)
        return 1
    try:
        lan_ip = get_lan_ipv4()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1

    PERSIST.mkdir(parents=True, exist_ok=True)
    base = [str(WRANGLER), "--local", "--persist-to", str(PERSIST)]
    migration = subprocess.run(
        base + ["d1", "migrations", "apply", "pico-epaper-db"],
        cwd=ROOT,
    )
    if migration.returncode:
        return migration.returncode

    print("\nLocal debug Worker (local D1 only):")
    print("  Browser on this computer: http://localhost:{}/".format(args.port))
    print("  Browser / Pico LAN URL:  http://{}:{}/".format(lan_ip, args.port))
    print("  Persistent local D1:     {}".format(PERSIST.relative_to(ROOT)))
    print("\nUse `python3 scripts/copy_to_pico.py --local-debug --local-port {}` to switch the Pico.\n".format(args.port))

    command = base + [
        "dev",
        "--ip",
        "0.0.0.0",
        "--port",
        str(args.port),
        "--infer-origin-from-routes",
        "false",
    ]
    try:
        return subprocess.run(command, cwd=ROOT).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
