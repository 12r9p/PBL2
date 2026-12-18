import machine
import network
import ntptime
import socket
import ssl
import time
import ubinascii
import ujson

try:
    import config
except ImportError:
    class config:
        WIFI_SSID = ""
        WIFI_PASSWORD = ""
        WORKER_URL = "https://pbl.s-t.work"
        TLS_CA_FILE = "ca.pem"
        LOCAL_DEBUG_HTTP = False
        DEVICE_TOKEN_FILE = "device_token.txt"

from epaper_ui import (
    ActionItem,
    ButtonInput,
    ChoiceItem,
    Display,
    MODE_FAST,
    MODE_QUALITY,
    Menu,
)

DEVICE_TOKEN_FILE = getattr(config, "DEVICE_TOKEN_FILE", "device_token.txt")
# Short interval for bench testing; raise this after the experiment.
TELEMETRY_INTERVAL_MS = 10000
MESSAGE_POLL_INTERVAL_MS = 5000


def connect_wifi(timeout_s=30):
    if not config.WIFI_SSID:
        return False
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
        start = time.ticks_ms()
        while not wlan.isconnected() and time.ticks_diff(time.ticks_ms(), start) < timeout_s * 1000:
            time.sleep_ms(250)
    return wlan.isconnected()


def https_json(method, path, payload=None, token=None):
    """Request JSON over verified HTTPS or explicitly enabled private-LAN HTTP."""
    base = config.WORKER_URL.rstrip("/")
    scheme, separator, remainder = base.partition("://")
    if not separator or scheme not in ("https", "http"):
        raise ValueError("WORKER_URL must use HTTPS")
    authority = remainder.split("/", 1)[0]
    if ":" in authority:
        host, raw_port = authority.rsplit(":", 1)
        port = int(raw_port)
    else:
        host = authority
        port = 443 if scheme == "https" else 80
    local_http = scheme == "http" and getattr(config, "LOCAL_DEBUG_HTTP", False)
    if scheme == "http" and (not local_http or not is_private_ipv4(host)):
        raise ValueError("HTTP is allowed only for explicit private-LAN debugging")
    if scheme == "https" and not host:
        raise ValueError("WORKER_URL is missing a host")
    if not host or port < 1 or port > 65535:
        raise ValueError("WORKER_URL has an invalid host or port")
    address = socket.getaddrinfo(host, port)[0][-1]
    raw = socket.socket()
    raw.settimeout(12)
    try:
        raw.connect(address)
        if scheme == "https":
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.verify_mode = ssl.CERT_REQUIRED
            context.load_verify_locations(config.TLS_CA_FILE)
            conn = context.wrap_socket(raw, server_hostname=host)
        else:
            conn = raw
    except Exception:
        raw.close()
        raise
    body = ujson.dumps(payload).encode() if payload is not None else b""
    headers = "User-Agent: Pico-ePaper/1.0\r\n"
    if token:
        headers += "Authorization: Bearer {}\r\n".format(token)
    if payload is not None:
        headers += "Content-Type: application/json\r\n"
    request = "{} {} HTTP/1.1\r\nHost: {}\r\n{}Content-Length: {}\r\nConnection: close\r\n\r\n".format(
        method, path, authority, headers, len(body)
    ).encode() + body
    try:
        conn.write(request)
        response = b""
        while True:
            part = conn.read(512)
            if not part:
                break
            response += part
    finally:
        conn.close()
    split = response.find(b"\r\n\r\n")
    if split < 0:
        raise OSError("Invalid Worker response")
    status_line = response[:response.find(b"\r\n")]
    status = int(status_line.split(b" ")[1])
    header = response[:split].lower()
    content = response[split + 4:]
    if b"transfer-encoding: chunked" in header:
        decoded = b""
        while content:
            line_end = content.find(b"\r\n")
            if line_end < 0:
                break
            size = int(content[:line_end].split(b";", 1)[0], 16)
            content = content[line_end + 2:]
            if size == 0:
                break
            decoded += content[:size]
            content = content[size + 2:]
        content = decoded
    if status < 200 or status >= 300:
        raise OSError("Worker HTTP {}".format(status))
    return ujson.loads(content)


def is_private_ipv4(host):
    parts = host.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(part < 0 or part > 255 for part in octets):
        return False
    return (
        octets[0] == 10
        or octets[0] == 192 and octets[1] == 168
        or octets[0] == 172 and 16 <= octets[1] <= 31
        or octets[0] == 127
    )


def load_device_token():
    try:
        with open(DEVICE_TOKEN_FILE, "r") as token_file:
            return token_file.read().strip()
    except OSError:
        return ""


def save_device_token(token):
    with open(DEVICE_TOKEN_FILE, "w") as token_file:
        token_file.write(token)


def remove_device_token():
    try:
        import os
        os.remove(DEVICE_TOKEN_FILE)
    except OSError:
        pass


def device_id():
    return ubinascii.hexlify(machine.unique_id()).decode()


def request_pairing():
    pairing = https_json("POST", "/api/device/pair/start", {"device_id": device_id()})
    save_device_token(pairing["device_token"])
    return pairing["device_token"], pairing["claim_url"]


def refresh_pairing(token):
    pairing = https_json("POST", "/api/device/pair/refresh", token=token)
    return pairing["claim_url"]


def draw_pairing(display, claim_url, status="スマホでQRを読取"):
    display.show_qr(
        "PAIR DEVICE",
        claim_url,
        [status, "One-time code: 10 min", "CENTER: refresh code"],
        clean=True,
    )


def poll_display_message(display, token, last_updated_at):
    path = "/api/device/message"
    if last_updated_at:
        path += "?since=" + last_updated_at
    message = https_json("GET", path, token=token)
    if message.get("unchanged"):
        return last_updated_at
    updated_at = message.get("updated_at")
    if not updated_at or updated_at == last_updated_at:
        return last_updated_at
    text = message.get("message", "") or ""
    black_bitmap = message.get("bitmap_black")
    red_bitmap = message.get("bitmap_red")
    if black_bitmap and red_bitmap:
        display.show_bitmap(black_bitmap, red_bitmap, clean=True)
    else:
        display.show_text("Worker message", [str(text)[:35], "Message received"], clean=True)
    try:
        https_json("POST", "/api/device/message/ack", {"updated_at": updated_at}, token=token)
    except Exception as exc:
        print("Message display acknowledgement failed:", exc)
    return updated_at


def main():
    print("Starting Pico e-Paper Cloud")
    display = Display(mode=MODE_FAST)
    inputs = ButtonInput()

    display.show_text("Pico e-Paper", ["Landscape mode", "Connecting Wi-Fi..."])
    wifi_ok = connect_wifi()
    print("Wi-Fi connected:", wifi_ok)

    state = {
        "token": "",
        "claim_url": "",
        "paired": False,
        "last_message_updated": "",
        "last_message_poll": time.ticks_ms(),
    }

    def fetch_message():
        if not (wifi_ok and state["token"]):
            return
        try:
            prev = state["last_message_updated"]
            state["last_message_updated"] = poll_display_message(display, state["token"], prev)
            state["last_message_poll"] = time.ticks_ms()
            if state["last_message_updated"] != prev:
                menu.hide()
        except Exception as exc:
            print("Worker request failed:", exc)
            display.show_text("Worker error", [str(exc)[:34]])
            menu.hide()

    def show_status():
        wlan = network.WLAN(network.STA_IF)
        if wlan.isconnected():
            display.show_text(
                "Device status",
                ["Wi-Fi connected", "RSSI: {} dBm".format(wlan.status("rssi")), "Open pbl.s-t.work"],
                footer="UP/DOWN/LEFT: Menu",
                clean=True,
            )
        else:
            display.show_text("Device status", ["Wi-Fi disconnected"], footer="UP/DOWN/LEFT: Menu", clean=True)

    def show_home():
        display.show_text(
            "DEVICE CONNECTED",
            ["Open pbl.s-t.work", "CENTER: get message", "UP/DOWN: open menu"],
            clean=True,
        )

    def on_refresh_mode(value):
        mode = MODE_FAST if value == "FAST" else MODE_QUALITY
        display.set_mode(mode)
        print("Refresh mode:", mode)

    menu = Menu(
        display,
        title="Pico e-Paper",
        items=[
            ActionItem("Get message", tag="[Get]", on_select=fetch_message),
            ActionItem("Device status", tag="[Info]", on_select=show_status),
            ActionItem("Return to home", tag="[Home]", on_select=show_home),
            ChoiceItem("Refresh mode", ["FAST", "Quality"], value="FAST", on_change=on_refresh_mode),
            ActionItem("Clean screen", tag="[Run]", on_select=display.force_clean),
        ],
    )

    if not wifi_ok:
        display.show_text("Wi-Fi setup", ["Set SSID/PASS in pico/.env", "Then run copy_to_pico.py"])
    else:
        try:
            ntptime.settime()
            state["token"] = load_device_token()
            if state["token"]:
                pair_state = https_json("GET", "/api/device/pair/status", token=state["token"])
                state["paired"] = pair_state.get("paired", False)
                if not state["paired"]:
                    state["claim_url"] = refresh_pairing(state["token"])
            else:
                state["token"], state["claim_url"] = request_pairing()
                state["paired"] = False
            if state["paired"]:
                menu.show()
            else:
                draw_pairing(display, state["claim_url"])
        except Exception as exc:
            print("Worker setup failed:", exc)
            state["token"] = load_device_token()
            display.show_text("Worker unavailable", [str(exc)[:34], "Check Wi-Fi / ca.pem"])

    last_send = time.ticks_ms()
    last_pair_check = time.ticks_ms()
    last_pair_refresh = time.ticks_ms()
    last_pair_attempt = time.ticks_ms()
    state["last_message_poll"] = time.ticks_ms()
    print("Device state: wifi={}, token={}, paired={}".format(wifi_ok, bool(state["token"]), state["paired"]))

    try:
        while True:
            now = time.ticks_ms()
            if wifi_ok and not state["token"] and time.ticks_diff(now, last_pair_attempt) >= 10000:
                last_pair_attempt = now
                try:
                    print("Pairing request started")
                    state["token"], state["claim_url"] = request_pairing()
                    state["paired"] = False
                    last_pair_refresh = time.ticks_ms()
                    draw_pairing(display, state["claim_url"])
                    print("Pairing QR ready")
                except Exception as exc:
                    print("Pairing request failed:", exc)

            keys = inputs.poll()
            if keys:
                normalized = ["CENTER" if k == "BOOTSEL" else k for k in keys]
                if not state["paired"]:
                    if "CENTER" in normalized and wifi_ok and state["token"]:
                        try:
                            state["claim_url"] = refresh_pairing(state["token"])
                            last_pair_refresh = time.ticks_ms()
                            draw_pairing(display, state["claim_url"])
                        except Exception as exc:
                            print("Worker request failed:", exc)
                            display.show_text("Worker error", [str(exc)[:34]])
                elif menu.visible:
                    menu.handle_keys(normalized)
                else:
                    if any(k in ("UP", "DOWN", "LEFT") for k in normalized):
                        menu.show(clean=True)
                    elif "CENTER" in normalized:
                        fetch_message()

            display.tick()

            now = time.ticks_ms()
            if wifi_ok and state["token"] and not state["paired"] and time.ticks_diff(now, last_pair_check) > 10000:
                last_pair_check = now
                try:
                    pair_state = https_json("GET", "/api/device/pair/status", token=state["token"])
                    if pair_state.get("paired") and not state["paired"]:
                        state["paired"] = True
                        menu.show(clean=True)
                    elif not pair_state.get("paired") and time.ticks_diff(now, last_pair_refresh) > 540000:
                        state["claim_url"] = refresh_pairing(state["token"])
                        last_pair_refresh = now
                        draw_pairing(display, state["claim_url"], "QR renewed - scan again")
                except Exception as exc:
                    if "401" in str(exc):
                        remove_device_token()
                        try:
                            state["token"], state["claim_url"] = request_pairing()
                            state["paired"] = False
                            last_pair_refresh = now
                            draw_pairing(display, state["claim_url"], "New pairing QR")
                        except Exception as retry_exc:
                            print("Re-pair failed:", retry_exc)

            if (
                wifi_ok
                and state["token"]
                and state["paired"]
                and time.ticks_diff(now, state["last_message_poll"]) > MESSAGE_POLL_INTERVAL_MS
            ):
                state["last_message_poll"] = now
                try:
                    print("Message poll started")
                    prev = state["last_message_updated"]
                    state["last_message_updated"] = poll_display_message(display, state["token"], prev)
                    if state["last_message_updated"] != prev:
                        menu.hide()
                except Exception as exc:
                    print("Message polling failed:", exc)

            if wifi_ok and state["token"] and time.ticks_diff(now, last_send) > TELEMETRY_INTERVAL_MS:
                try:
                    print("Telemetry update started")
                    https_json("POST", "/api/device/telemetry", {
                        "uptime_s": time.ticks_ms() // 1000,
                        "buttons": inputs.raw_states(),
                        "rssi": network.WLAN(network.STA_IF).status("rssi"),
                    }, token=state["token"])
                except Exception as exc:
                    print("Telemetry failed:", exc)
                last_send = now

            time.sleep_ms(2)
    finally:
        inputs.stop()
        display.sleep()


main()
