import time
import network
from machine import Pin
import ujson
import socket
import ssl
import ntptime

try:
    import config
except ImportError:
    class config:
        WIFI_SSID = "Air"
        WIFI_PASSWORD = "st23091tk"
        WORKER_URL = ""
        DEVICE_TOKEN = ""
        TLS_CA_FILE = "ca.pem"

from epaper_2in66_b import EPD_2in66_B

BUTTON_PINS = {
    "UP": 14,
    "DOWN": 15,
    "LEFT": 16,
    "RIGHT": 17,
    "CENTER": 18,
}
buttons = {name: Pin(pin, Pin.IN, Pin.PULL_UP) for name, pin in BUTTON_PINS.items()}
led = Pin("LED", Pin.OUT)


def connect_wifi(timeout_s=20):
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


def https_json(method, path, payload=None):
    """Small HTTPS client. Certificate verification is required for Worker calls."""
    base = config.WORKER_URL.rstrip("/")
    if not base.startswith("https://") or not config.DEVICE_TOKEN:
        return None
    host = base[8:].split("/", 1)[0]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.verify_mode = ssl.CERT_REQUIRED
    if not config.TLS_CA_FILE:
        raise ValueError("TLS_CA_FILE must point to a trusted root certificate")
    context.load_verify_locations(config.TLS_CA_FILE)
    raw = socket.socket()
    raw.settimeout(10)
    raw.connect((host, 443))
    conn = context.wrap_socket(raw, server_hostname=host)
    body = ujson.dumps(payload) if payload is not None else ""
    headers = "Authorization: Bearer {}\r\n".format(config.DEVICE_TOKEN)
    if payload is not None:
        headers += "Content-Type: application/json\r\n"
    request = "{} {} HTTP/1.1\r\nHost: {}\r\n{}Content-Length: {}\r\nConnection: close\r\n\r\n{}".format(
        method, path, host, headers, len(body), body
    )
    conn.write(request.encode())
    response = b""
    while True:
        part = conn.read(512)
        if not part:
            break
        response += part
    conn.close()
    split = response.find(b"\r\n\r\n")
    if split < 0:
        return None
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
    return ujson.loads(content)


def render(epd, title, lines=()):
    black = epd.imageblack
    red = epd.imagered
    black.fill(0xff)
    red.fill(0xff)
    black.text("Pico 2 W / ePaper", 4, 8, 0x00)
    black.hline(4, 27, 144, 0x00)
    red.text(str(title)[:18], 4, 38, 0x00)
    for index, line in enumerate(lines[:6]):
        black.text(str(line)[:18], 4, 66 + index * 22, 0x00)
    epd.display()


def button_pressed():
    for name, pin in buttons.items():
        if pin.value() == 0:
            time.sleep_ms(25)
            if pin.value() == 0:
                while pin.value() == 0:
                    time.sleep_ms(10)
                return name
    return None


def main():
    print("Booting Pico 2 W e-Paper demo")
    epd = EPD_2in66_B()
    render(epd, "Display test OK", ["Buttons: GP14-18", "Connecting Wi-Fi..."])
    wifi_ok = connect_wifi()
    print("Wi-Fi connected:", wifi_ok)
    if wifi_ok and config.WORKER_URL and config.DEVICE_TOKEN:
        try:
            ntptime.settime()
            print("Clock synchronized for HTTPS certificate checks")
        except Exception as exc:
            print("Clock sync failed:", exc)
    render(epd, "Ready", ["Wi-Fi: " + ("OK" if wifi_ok else "offline"), "Press any direction", "CENTER = refresh"])
    last_send = time.ticks_ms()
    while True:
        key = button_pressed()
        if key:
            led.toggle()
            print("BUTTON", key)
            render(epd, "Button: " + key, ["Wi-Fi: " + ("OK" if network.WLAN(network.STA_IF).isconnected() else "offline"), "CENTER checks Worker"])
            if key == "CENTER" and wifi_ok and config.WORKER_URL and config.DEVICE_TOKEN:
                try:
                    result = https_json("GET", "/api/device/message")
                    text = result.get("message", "(empty)") if result else "No response"
                    render(epd, "Worker message", [text])
                except Exception as exc:
                    print("Worker request failed:", exc)
                    render(epd, "Worker error", [str(exc)[:35]])
        if wifi_ok and config.WORKER_URL and config.DEVICE_TOKEN and time.ticks_diff(time.ticks_ms(), last_send) > 60000:
            try:
                https_json("POST", "/api/device/telemetry", {
                    "uptime_s": time.ticks_ms() // 1000,
                    "buttons": {name: pin.value() for name, pin in buttons.items()},
                    "rssi": network.WLAN(network.STA_IF).status("rssi"),
                })
            except Exception as exc:
                print("Telemetry failed:", exc)
            last_send = time.ticks_ms()
        time.sleep_ms(20)


main()
