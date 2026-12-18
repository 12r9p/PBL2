"""Small helpers shared by the local Worker launcher and Pico copier."""

import socket
import subprocess


def get_lan_ipv4() -> str:
    """Find the IPv4 address that other devices on this LAN can reach."""
    for interface in ("en0", "en1"):
        try:
            result = subprocess.run(
                ["ipconfig", "getifaddr", interface],
                check=True,
                capture_output=True,
                text=True,
            )
            address = result.stdout.strip()
            if address and not address.startswith("127."):
                return address
        except (OSError, subprocess.CalledProcessError):
            pass

    # UDP connect selects the outbound interface without sending an HTTP request.
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        address = probe.getsockname()[0]
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        probe.close()

    raise RuntimeError("Could not find a LAN IPv4 address. Connect this computer to the same Wi-Fi as the Pico.")
