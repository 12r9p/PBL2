import framebuf
import machine
import network
import ntptime
import rp2
import socket
import ssl
import time
import ujson
import ubinascii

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

from epaper_2in66_b import EPD_2in66_B
from uQR import ERROR_CORRECT_M, QRCode

BUTTON_PINS = {
    "UP": 14,
    "DOWN": 15,
    "LEFT": 16,
    "RIGHT": 17,
    "CENTER": 18,
}
LANDSCAPE_WIDTH = 296
LANDSCAPE_HEIGHT = 152
MENU_ITEMS = ("Get message", "Device status", "Return to home", "Refresh mode")
REFRESH_QUALITY = "quality"
REFRESH_FAST = "fast"
refresh_mode = REFRESH_QUALITY
DEVICE_TOKEN_FILE = getattr(config, "DEVICE_TOKEN_FILE", "device_token.txt")
# Short interval for bench testing; raise this after the experiment.
TELEMETRY_INTERVAL_MS = 10000
MESSAGE_POLL_INTERVAL_MS = 5000
BOOTSEL_CHECK_INTERVAL_MS = 50
buttons = {name: machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP) for name, pin in BUTTON_PINS.items()}
led = machine.Pin("LED", machine.Pin.OUT)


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


def landscape_buffer():
    buffer = bytearray(LANDSCAPE_WIDTH * LANDSCAPE_HEIGHT // 8)
    return buffer, framebuf.FrameBuffer(buffer, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT, framebuf.MONO_HLSB)


def render(epd, title, lines=(), qr_payload=None):
    black_buffer, black = landscape_buffer()
    red_buffer, red = landscape_buffer()
    black.fill(0xff)
    red.fill(0xff)

    use_fast_refresh = refresh_mode == REFRESH_FAST and not qr_payload
    if qr_payload:
        red.text(str(title)[:16], 6, 10, 0x00)
        black.hline(6, 28, 128, 0x00)
        for index, line in enumerate(lines[:5]):
            black.text(str(line)[:16], 6, 42 + index * 18, 0x00)
        qr = QRCode(error_correction=ERROR_CORRECT_M, border=4)
        qr.add_data(qr_payload)
        matrix = qr.get_matrix()
        scale = max(1, min(3, 144 // len(matrix)))
        qr_size = len(matrix) * scale
        qr_x = LANDSCAPE_WIDTH - qr_size - 4
        qr_y = (LANDSCAPE_HEIGHT - qr_size) // 2
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    black.fill_rect(qr_x + x * scale, qr_y + y * scale, scale, scale, 0x00)
    else:
        if use_fast_refresh:
            black.text(str(title)[:35], 6, 10, 0x00)
        else:
            red.text(str(title)[:35], 6, 10, 0x00)
        black.hline(6, 29, LANDSCAPE_WIDTH - 12, 0x00)
        for index, line in enumerate(lines[:6]):
            black.text(str(line)[:35], 6, 42 + index * 18, 0x00)

    # The panel controller stores pixels in portrait orientation. Rotate the
    # landscape framebuffer so the physical panel reads left-to-right when held wide.
    for y in range(LANDSCAPE_HEIGHT):
        target_x = LANDSCAPE_HEIGHT - 1 - y
        for x in range(LANDSCAPE_WIDTH):
            target_y = x
            epd.imageblack.pixel(target_x, target_y, black.pixel(x, y))
            epd.imagered.pixel(target_x, target_y, red.pixel(x, y))
    if use_fast_refresh:
        epd.display_fast()
    else:
        epd.display()


def render_message_bitmap(epd, black_encoded, red_encoded):
    black_buffer = bytearray(ubinascii.a2b_base64(black_encoded))
    red_buffer = bytearray(ubinascii.a2b_base64(red_encoded))
    expected_size = LANDSCAPE_WIDTH * LANDSCAPE_HEIGHT // 8
    if len(black_buffer) != expected_size or len(red_buffer) != expected_size:
        raise ValueError("Invalid message bitmap size")
    black = framebuf.FrameBuffer(black_buffer, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT, framebuf.MONO_HLSB)
    red = framebuf.FrameBuffer(red_buffer, LANDSCAPE_WIDTH, LANDSCAPE_HEIGHT, framebuf.MONO_HLSB)
    for y in range(LANDSCAPE_HEIGHT):
        target_x = LANDSCAPE_HEIGHT - 1 - y
        for x in range(LANDSCAPE_WIDTH):
            target_y = x
            epd.imageblack.pixel(target_x, target_y, black.pixel(x, y))
            epd.imagered.pixel(target_x, target_y, red.pixel(x, y))
    if refresh_mode == REFRESH_FAST and not any(value != 0xff for value in red_buffer):
        epd.display_fast()
    else:
        epd.display()


def draw_menu_item(epd, index, selected):
    y = 38 + index * 24
    epd.fill_rect(8, y, LANDSCAPE_WIDTH - 16, 18, 0x00 if selected else 0xff)
    if index == 3:
        label = "Refresh: FAST" if refresh_mode == REFRESH_FAST else "Refresh: Quality"
    else:
        label = MENU_ITEMS[index]
    epd.text(label, 18, y + 5, 0xff if selected else 0x00)


def render_menu(epd, selected):
    global menu_frame
    black_buffer, black = landscape_buffer()
    red_buffer, red = landscape_buffer()
    black.fill(0xff)
    red.fill(0xff)
    if refresh_mode == REFRESH_FAST:
        black.text("Pico e-Paper / FAST", 6, 10, 0x00)
    else:
        red.text("Pico e-Paper", 6, 10, 0x00)
    black.hline(6, 29, LANDSCAPE_WIDTH - 12, 0x00)
    for index in range(len(MENU_ITEMS)):
        draw_menu_item(black, index, index == selected)
    black.text("UP/DOWN: select  CENTER: open", 6, 137, 0x00)
    for y in range(LANDSCAPE_HEIGHT):
        target_x = LANDSCAPE_HEIGHT - 1 - y
        for x in range(LANDSCAPE_WIDTH):
            epd.imageblack.pixel(target_x, x, black.pixel(x, y))
            epd.imagered.pixel(target_x, x, red.pixel(x, y))
    menu_frame = black
    if refresh_mode == REFRESH_FAST:
        epd.display_fast()
    else:
        epd.display()


def update_menu_selection(epd, previous, selected):
    global menu_frame
    draw_menu_item(menu_frame, previous, False)
    draw_menu_item(menu_frame, selected, True)
    first_y = 38 + min(previous, selected) * 24
    last_y = 38 + max(previous, selected) * 24 + 18
    for y in range(first_y, last_y):
        target_x = LANDSCAPE_HEIGHT - 1 - y
        for x in range(8, LANDSCAPE_WIDTH - 8):
            epd.imageblack.pixel(target_x, x, menu_frame.pixel(x, y))

    # Landscape rows map to a narrow physical X band across the panel's Y axis.
    physical_x = LANDSCAPE_HEIGHT - last_y
    if refresh_mode == REFRESH_FAST:
        epd.display_partial(physical_x, 8, last_y - first_y, LANDSCAPE_WIDTH - 16)
    else:
        render_menu(epd, selected)


def button_pressed():
    for name, pin in buttons.items():
        if pin.value() == 0:
            time.sleep_ms(25)
            if pin.value() == 0:
                while pin.value() == 0:
                    time.sleep_ms(10)
                return name
    return None


def device_id():
    return ubinascii.hexlify(machine.unique_id()).decode()


def request_pairing():
    pairing = https_json("POST", "/api/device/pair/start", {"device_id": device_id()})
    save_device_token(pairing["device_token"])
    return pairing["device_token"], pairing["claim_url"]


def refresh_pairing(token):
    pairing = https_json("POST", "/api/device/pair/refresh", token=token)
    return pairing["claim_url"]


def draw_pairing(epd, claim_url, status="スマホでQRを読取"):
    render(epd, "PAIR DEVICE", [status, "One-time code: 10 min", "CENTER: refresh code"], claim_url)


def poll_display_message(epd, token, last_updated_at):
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
        render_message_bitmap(epd, black_bitmap, red_bitmap)
    else:
        render(epd, "Worker message", [str(text)[:35], "Message received"])
    try:
        https_json("POST", "/api/device/message/ack", {"updated_at": updated_at}, token=token)
    except Exception as exc:
        print("Message display acknowledgement failed:", exc)
    return updated_at


def main():
    global refresh_mode
    print("Starting Pico e-Paper Cloud")
    epd = EPD_2in66_B()
    render(epd, "Pico e-Paper", ["Landscape mode", "Connecting Wi-Fi..."])
    wifi_ok = connect_wifi()
    print("Wi-Fi connected:", wifi_ok)
    token = ""
    claim_url = ""
    paired = False
    menu_selected = 0
    menu_visible = False
    if not wifi_ok:
        render(epd, "Wi-Fi setup", ["Set SSID/PASS in pico/.env", "Then run copy_to_pico.py"])
    else:
        try:
            ntptime.settime()
            token = load_device_token()
            if token:
                state = https_json("GET", "/api/device/pair/status", token=token)
                claim_url = ""
                paired = state.get("paired", False)
                if not paired:
                    claim_url = refresh_pairing(token)
            else:
                token, claim_url = request_pairing()
                paired = False
            if paired:
                menu_visible = True
                render_menu(epd, menu_selected)
            else:
                draw_pairing(epd, claim_url)
        except Exception as exc:
            print("Worker setup failed:", exc)
            token = load_device_token()
            render(epd, "Worker unavailable", [str(exc)[:34], "Check Wi-Fi / ca.pem"])

    last_send = time.ticks_ms()
    last_pair_check = time.ticks_ms()
    last_pair_refresh = time.ticks_ms()
    last_pair_attempt = time.ticks_ms()
    last_message_poll = time.ticks_ms()
    last_bootsel_check = time.ticks_ms()
    bootsel_was_pressed = False
    bootsel_enabled = hasattr(rp2, "bootsel_button")
    last_message_updated = ""
    print("Device state: wifi={}, token={}, paired={}".format(wifi_ok, bool(token), paired))
    while True:
        now = time.ticks_ms()
        if wifi_ok and not token and time.ticks_diff(now, last_pair_attempt) >= 10000:
            last_pair_attempt = now
            try:
                print("Pairing request started")
                token, claim_url = request_pairing()
                paired = False
                last_pair_refresh = time.ticks_ms()
                draw_pairing(epd, claim_url)
                print("Pairing QR ready")
            except Exception as exc:
                print("Pairing request failed:", exc)

        now = time.ticks_ms()
        bootsel_event = False
        if bootsel_enabled and time.ticks_diff(now, last_bootsel_check) >= BOOTSEL_CHECK_INTERVAL_MS:
            last_bootsel_check = now
            try:
                bootsel_is_pressed = bool(rp2.bootsel_button())
                bootsel_event = bootsel_is_pressed and not bootsel_was_pressed
                bootsel_was_pressed = bootsel_is_pressed
            except Exception as exc:
                print("BOOTSEL read failed:", exc)
                bootsel_enabled = False

        key = button_pressed()
        if key or bootsel_event:
            led.toggle()
            if paired and key in ("UP", "DOWN"):
                if not menu_visible:
                    menu_visible = True
                    render_menu(epd, menu_selected)
                else:
                    previous = menu_selected
                    delta = -1 if key == "UP" else 1
                    menu_selected = (menu_selected + delta) % len(MENU_ITEMS)
                    update_menu_selection(epd, previous, menu_selected)
            elif paired and key == "LEFT":
                menu_visible = True
                render_menu(epd, menu_selected)
            elif (key == "CENTER" or bootsel_event) and wifi_ok and token:
                try:
                    if not paired:
                        claim_url = refresh_pairing(token)
                        last_pair_refresh = time.ticks_ms()
                        draw_pairing(epd, claim_url)
                    elif menu_visible and menu_selected == 3:
                        refresh_mode = REFRESH_FAST if refresh_mode == REFRESH_QUALITY else REFRESH_QUALITY
                        print("Refresh mode:", refresh_mode)
                        render_menu(epd, menu_selected)
                    elif menu_visible and menu_selected == 1:
                        wlan = network.WLAN(network.STA_IF)
                        if wlan.isconnected():
                            render(epd, "Device status", ["Wi-Fi connected", "RSSI: {} dBm".format(wlan.status("rssi")), "Open pbl.s-t.work"])
                        else:
                            render(epd, "Device status", ["Wi-Fi disconnected"])
                        menu_visible = False
                    elif menu_visible and menu_selected == 2:
                        render(epd, "DEVICE CONNECTED", ["Open pbl.s-t.work", "CENTER: get message", "UP/DOWN: open menu"])
                        menu_visible = False
                    else:
                        previous_message_updated = last_message_updated
                        last_message_updated = poll_display_message(epd, token, last_message_updated)
                        last_message_poll = time.ticks_ms()
                        if last_message_updated != previous_message_updated:
                            menu_visible = False
                except Exception as exc:
                    print("Worker request failed:", exc)
                    render(epd, "Worker error", [str(exc)[:34]])
                    menu_visible = False

        now = time.ticks_ms()
        if wifi_ok and token and not paired and time.ticks_diff(now, last_pair_check) > 10000:
            last_pair_check = now
            try:
                state = https_json("GET", "/api/device/pair/status", token=token)
                if state.get("paired") and not paired:
                    paired = True
                    menu_visible = True
                    menu_selected = 0
                    render_menu(epd, menu_selected)
                elif not state.get("paired") and not paired and time.ticks_diff(now, last_pair_refresh) > 540000:
                    claim_url = refresh_pairing(token)
                    last_pair_refresh = now
                    draw_pairing(epd, claim_url, "QR renewed - scan again")
            except Exception as exc:
                if "401" in str(exc):
                    remove_device_token()
                    try:
                        token, claim_url = request_pairing()
                        paired = False
                        last_pair_refresh = now
                        draw_pairing(epd, claim_url, "New pairing QR")
                    except Exception as retry_exc:
                        print("Re-pair failed:", retry_exc)

        if wifi_ok and token and paired and time.ticks_diff(now, last_message_poll) > MESSAGE_POLL_INTERVAL_MS:
            last_message_poll = now
            try:
                print("Message poll started")
                previous_message_updated = last_message_updated
                last_message_updated = poll_display_message(epd, token, last_message_updated)
                if last_message_updated != previous_message_updated:
                    menu_visible = False
            except Exception as exc:
                print("Message polling failed:", exc)

        if wifi_ok and token and time.ticks_diff(now, last_send) > TELEMETRY_INTERVAL_MS:
            try:
                print("Telemetry update started")
                https_json("POST", "/api/device/telemetry", {
                    "uptime_s": time.ticks_ms() // 1000,
                    "buttons": {name: pin.value() for name, pin in buttons.items()},
                    "rssi": network.WLAN(network.STA_IF).status("rssi"),
                }, token=token)
            except Exception as exc:
                print("Telemetry failed:", exc)
            last_send = now
        time.sleep_ms(20)


main()
