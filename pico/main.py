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
    ButtonInput,
    Display,
    MODE_FAST,
)
from epaper_lab import create_product_ui

DEVICE_TOKEN_FILE = getattr(config, "DEVICE_TOKEN_FILE", "device_token.txt")
TELEMETRY_INTERVAL_MS = 10000


def start_wifi_async():
    """Start Wi-Fi association non-blockingly without stalling boot or UI input."""
    if not config.WIFI_SSID:
        return None
    try:
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        if not wlan.isconnected():
            wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
        return wlan
    except Exception as exc:
        print("Wi-Fi start failed:", exc)
        return None


def is_wifi_connected(wlan):
    if wlan is None:
        return False
    try:
        return bool(wlan.isconnected())
    except Exception:
        return False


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
    raw.settimeout(5)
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
        "端末ペアリング",
        claim_url,
        [status, "有効期限: 10分", "決定: QRを再発行"],
        clean=True,
    )


def poll_display_message(display, token, last_updated_at, cache=None):
    path = "/api/device/message"
    if last_updated_at:
        path += "?since=" + last_updated_at
    message = https_json("GET", path, token=token)
    if message.get("unchanged"):
        return last_updated_at
    updated_at = message.get("updated_at")
    if not updated_at or updated_at == last_updated_at:
        return last_updated_at
    location = (message.get("location") or "").strip()
    text = (message.get("message") or "").strip()
    black_bitmap = message.get("bitmap_black")
    red_bitmap = message.get("bitmap_red")
    if cache is not None:
        cache["black"] = black_bitmap
        cache["red"] = red_bitmap
        cache["location"] = location
        cache["text"] = text
        cache["updated_at"] = updated_at
    if black_bitmap and red_bitmap:
        display.show_bitmap(black_bitmap, red_bitmap, clean=True)
    else:
        display.show_teacher_board(
            location,
            text,
            updated_at=updated_at,
            clean=True,
        )
    try:
        https_json("POST", "/api/device/message/ack", {"updated_at": updated_at}, token=token)
    except Exception as exc:
        print("Message display acknowledgement failed:", exc)
    return updated_at


def main():
    print("Starting Pico e-Paper Cloud")
    boot_ms = time.ticks_ms()
    display = Display(mode=MODE_FAST)
    inputs = ButtonInput()

    state = {
        "wlan": None,
        "wifi_ok": False,
        "net_initialized": False,
        "token": load_device_token(),
        "claim_url": "",
        "paired": False,
        "last_message_updated": "",
        "last_message_poll": time.ticks_ms(),
        "screen": "home",   # "home", "menu", "overlay", "sleeping"
        "alert_active": False,
        "last_input_ms": time.ticks_ms(),
        "home_entered_ms": time.ticks_ms(),
        "home_needs_full_clean": True,
        "last_msg": {"black": None, "red": None, "location": "", "text": "", "updated_at": ""},
    }

    def clear_alert_border():
        if state["alert_active"]:
            display.set_border("white")
            state["alert_active"] = False

    def trigger_alert_border():
        if ui_state["cfg"].get("alert_border", True):
            display.set_border("red")
            state["alert_active"] = True

    def show_home(clean=False, force_full=False):
        state["screen"] = "home"
        msg = state["last_msg"]
        if msg["black"] and msg["red"]:
            display.show_bitmap(msg["black"], msg["red"], force_full=force_full, clean=clean)
        elif msg["location"] or msg["text"]:
            display.show_teacher_board(
                msg["location"],
                msg["text"],
                updated_at=msg["updated_at"],
                force_full=force_full,
                clean=clean,
            )
        elif not state["wifi_ok"]:
            if not config.WIFI_SSID:
                offline_msg = "pico/.env にWi-Fi設定を記入してください。"
            else:
                offline_msg = "Wi-Fiに接続できていません。接続を待機しています。"
            display.show_teacher_board(
                "Wi-Fi未接続",
                offline_msg,
                force_full=force_full,
                clean=clean,
            )
        elif not state["paired"] and state["claim_url"]:
            draw_pairing(display, state["claim_url"])
        else:
            display.show_teacher_board(
                "接続済み",
                "pbl.s-t.work から現在地とメッセージを登録してください。",
                force_full=force_full,
                clean=clean,
            )
        state["home_entered_ms"] = time.ticks_ms()
        state["home_needs_full_clean"] = not force_full

    def sync_worker_on_connect():
        """Run once when Wi-Fi becomes available (non-fatal on any error)."""
        state["net_initialized"] = True
        try:
            ntptime.settime()
        except Exception as ntp_exc:
            print("NTP sync skipped:", ntp_exc)
        try:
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
                try:
                    prev = state["last_message_updated"]
                    state["last_message_updated"] = poll_display_message(
                        display, state["token"], prev, cache=state["last_msg"]
                    )
                    if state["last_message_updated"] != prev:
                        state["screen"] = "home"
                        state["home_entered_ms"] = time.ticks_ms()
                        state["home_needs_full_clean"] = True
                    elif not nav.visible:
                        show_home(clean=False)
                except Exception as init_msg_exc:
                    print("Initial message fetch failed:", init_msg_exc)
                    if not nav.visible:
                        show_home(clean=False)
            elif not nav.visible:
                draw_pairing(display, state["claim_url"])
        except Exception as exc:
            print("Worker setup failed:", exc)
            state["token"] = load_device_token()
            if not nav.visible:
                show_home(clean=False)

    def fetch_message():
        state["wifi_ok"] = is_wifi_connected(state["wlan"])
        if not state["wifi_ok"]:
            # Kick a non-blocking reconnect attempt and stay responsive on Home
            if state["wlan"] is None:
                state["wlan"] = start_wifi_async()
            show_home(clean=False)
            return
        if not state["net_initialized"]:
            sync_worker_on_connect()
            return
        if not state["token"]:
            show_home(clean=False)
            return
        try:
            prev = state["last_message_updated"]
            state["last_message_updated"] = poll_display_message(
                display, state["token"], prev, cache=state["last_msg"]
            )
            state["last_message_poll"] = time.ticks_ms()
            if state["last_message_updated"] != prev:
                nav.close()
                state["screen"] = "home"
                state["home_entered_ms"] = time.ticks_ms()
                state["home_needs_full_clean"] = True
                trigger_alert_border()
            elif not nav.visible:
                show_home(clean=False)
        except Exception as exc:
            print("Worker request failed:", exc)
            nav.close()
            state["screen"] = "overlay"
            display.show_text("通信エラー", [str(exc)[:34]], footer="左/決定: 戻る")

    def get_system_info():
        wlan = state["wlan"]
        if is_wifi_connected(wlan):
            ip = wlan.ifconfig()[0] if hasattr(wlan, "ifconfig") else "?"
            rssi = wlan.status("rssi")
            return [
                "Wi-Fi: {} ({}dBm)".format(ip, rssi),
                "登録状態: {}".format("ペアリング済み" if state["paired"] else "未登録"),
            ]
        return ["Wi-Fi: 未接続", "登録状態: {}".format("ペアリング済み" if state["paired"] else "未登録")]

    def show_status():
        ui_state["show_info"]()

    def repair_qr():
        clear_alert_border()
        nav.close()
        if not is_wifi_connected(state["wlan"]):
            state["screen"] = "overlay"
            display.show_text("QR再ペアリング", ["Wi-Fiに接続されていません"], footer="左/決定: 戻る")
            return
        try:
            remove_device_token()
            state["token"], state["claim_url"] = request_pairing()
            state["paired"] = False
            state["screen"] = "home"
            draw_pairing(display, state["claim_url"], "新しいQRを発行")
        except Exception as exc:
            print("Re-pair failed:", exc)
            state["screen"] = "overlay"
            display.show_text("再ペアリング失敗", [str(exc)[:34]], footer="左/決定: 戻る")

    def apply_quick_status(loc, msg, border_mode):
        state["last_msg"]["black"] = None
        state["last_msg"]["red"] = None
        state["last_msg"]["location"] = loc
        state["last_msg"]["text"] = msg
        state["last_msg"]["updated_at"] = ""
        show_home(clean=False, force_full=False)
        if border_mode and border_mode != "hiz":
            display.set_border(border_mode)
            state["alert_active"] = (border_mode == "red")

    # 1. Load saved settings (rotation, theme, speed, LED, etc.) BEFORE drawing logo
    nav, ui_state = create_product_ui(
        display,
        inputs=inputs,
        callbacks={
            "boot_ms": boot_ms,
            "on_home": lambda: show_home(clean=False),
            "on_sync": fetch_message,
            "on_quick_status": apply_quick_status,
            "on_status": show_status,
            "on_repair_qr": repair_qr,
            "get_system_info": get_system_info,
        },
    )

    # 2. Kick off non-blocking Wi-Fi association in background, then show boot logo immediately
    state["wlan"] = start_wifi_async()
    display.show_boot_logo(
        title="教員the room",
        subtitle="Teacher Location Board",
        status="起動しています...",
        fast_boot=True,
    )

    # Brief responsive pause on boot logo (~1.2s; any button press skips immediately)
    logo_start = time.ticks_ms()
    early_keys = []
    while time.ticks_diff(time.ticks_ms(), logo_start) < 1200:
        early_keys = inputs.poll()
        if early_keys:
            break
        display.tick()
        time.sleep_ms(10)

    # 3. Proceed directly to Home without ever blocking on Wi-Fi!
    state["wifi_ok"] = is_wifi_connected(state["wlan"])
    print("Wi-Fi connected:", state["wifi_ok"])
    if state["wifi_ok"]:
        sync_worker_on_connect()
    else:
        show_home(clean=False)

    last_send = time.ticks_ms()
    last_pair_check = time.ticks_ms()
    last_pair_refresh = time.ticks_ms()
    last_pair_attempt = time.ticks_ms()
    last_wifi_retry = time.ticks_ms()
    state["last_message_poll"] = time.ticks_ms()
    print("Device state: wifi={}, token={}, paired={}".format(state["wifi_ok"], bool(state["token"]), state["paired"]))

    try:
        while True:
            now = time.ticks_ms()

            # Non-blocking Wi-Fi status monitor (never blocks UI or menu navigation)
            now_wifi = is_wifi_connected(state["wlan"])
            if now_wifi != state["wifi_ok"]:
                state["wifi_ok"] = now_wifi
                print("Wi-Fi state changed:", now_wifi)
                if now_wifi and not nav.visible:
                    sync_worker_on_connect()
                elif not now_wifi:
                    state["net_initialized"] = False
                    if state["screen"] == "home" and not nav.visible:
                        show_home(clean=False)
            elif (
                not now_wifi
                and config.WIFI_SSID
                and not nav.visible
                and time.ticks_diff(now, last_wifi_retry) >= 15000
            ):
                last_wifi_retry = now
                state["wlan"] = start_wifi_async()

            if (
                state["wifi_ok"]
                and not nav.visible
                and not state["token"]
                and time.ticks_diff(now, last_pair_attempt) >= 10000
            ):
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

            keys = early_keys if early_keys else inputs.poll()
            early_keys = []
            if keys:
                state["last_input_ms"] = time.ticks_ms()
                normalized = ["CENTER" if k == "BOOTSEL" else k for k in keys]
                if state["screen"] == "sleeping":
                    state["screen"] = "home"
                    show_home(clean=False)
                elif nav.visible:
                    if "LONG_CENTER" in normalized:
                        nav.push(ui_state["menus"]["quick_status"])
                    else:
                        nav.handle_keys(normalized)
                        if not nav.visible and state["screen"] == "menu":
                            state["screen"] = "overlay"
                elif state["screen"] == "overlay":
                    if "LONG_LEFT" in normalized:
                        nav.close()
                        show_home(clean=False)
                    elif any(k in ("LEFT", "CENTER", "UP", "DOWN") for k in normalized):
                        if nav.depth > 0:
                            state["screen"] = "menu"
                            nav.reshow(clean=True)
                        else:
                            show_home(clean=False)
                elif state["wifi_ok"] and not state["paired"] and state["claim_url"]:
                    if "CENTER" in normalized and state["token"]:
                        try:
                            state["claim_url"] = refresh_pairing(state["token"])
                            last_pair_refresh = time.ticks_ms()
                            draw_pairing(display, state["claim_url"])
                        except Exception as exc:
                            print("Worker request failed:", exc)
                            state["screen"] = "overlay"
                            display.show_text("通信エラー", [str(exc)[:34]], footer="左/決定: 戻る")
                    else:
                        state["screen"] = "menu"
                        nav.open(clean=False, reset_cursor=True)
                else:
                    # Level 0: Home / Message Board (works identically online or offline!)
                    if "LONG_CENTER" in normalized:
                        show_home(force_full=True)
                    elif "LONG_LEFT" in normalized:
                        clear_alert_border()
                        state["screen"] = "menu"
                        nav.open(clean=False, reset_cursor=True)
                        nav.push(ui_state["menus"]["quick_status"])
                    elif "CENTER" in normalized:
                        if state["alert_active"]:
                            clear_alert_border()
                        else:
                            fetch_message()
                    else:
                        clear_alert_border()
                        state["screen"] = "menu"
                        nav.open(clean=False, reset_cursor=True)

            # Home 1-minute auto 20s full refresh (draws crisp zero-ghosting final board once)
            clean_s = ui_state["cfg"].get("home_full_clean_s", 60)
            if (
                clean_s > 0
                and state["screen"] == "home"
                and not nav.visible
                and state["home_needs_full_clean"]
                and not display.is_busy()
                and time.ticks_diff(time.ticks_ms(), state["home_entered_ms"]) >= clean_s * 1000
            ):
                print("Home 20s full clean refresh triggered after {}s.".format(clean_s))
                show_home(force_full=True)

            # Honor Auto Sleep when idle on Home
            auto_s = ui_state["cfg"].get("auto_sleep_s", 0)
            if (
                auto_s > 0
                and state["screen"] == "home"
                and not nav.visible
                and not display.is_busy()
                and time.ticks_diff(time.ticks_ms(), state["last_input_ms"]) >= auto_s * 1000
            ):
                display.sleep()
                state["screen"] = "sleeping"

            display.tick()

            now = time.ticks_ms()
            if (
                state["wifi_ok"]
                and not nav.visible
                and state["token"]
                and not state["paired"]
                and time.ticks_diff(now, last_pair_check) > 10000
            ):
                last_pair_check = now
                try:
                    pair_state = https_json("GET", "/api/device/pair/status", token=state["token"])
                    if pair_state.get("paired") and not state["paired"]:
                        state["paired"] = True
                        fetch_message()
                    elif not pair_state.get("paired") and time.ticks_diff(now, last_pair_refresh) > 540000:
                        state["claim_url"] = refresh_pairing(state["token"])
                        last_pair_refresh = now
                        draw_pairing(display, state["claim_url"], "QRを更新しました")
                except Exception as exc:
                    if "401" in str(exc):
                        remove_device_token()
                        try:
                            state["token"], state["claim_url"] = request_pairing()
                            state["paired"] = False
                            last_pair_refresh = now
                            draw_pairing(display, state["claim_url"], "新しいQRを発行")
                        except Exception as retry_exc:
                            print("Re-pair failed:", retry_exc)

            poll_ms = max(5000, int(ui_state["cfg"].get("poll_s", 5)) * 1000)
            if (
                state["wifi_ok"]
                and state["token"]
                and state["paired"]
                and not nav.visible
                and time.ticks_diff(now, state["last_message_poll"]) > poll_ms
            ):
                state["last_message_poll"] = now
                try:
                    print("Message poll started")
                    prev = state["last_message_updated"]
                    state["last_message_updated"] = poll_display_message(
                        display, state["token"], prev, cache=state["last_msg"]
                    )
                    if state["last_message_updated"] != prev:
                        nav.close()
                        state["screen"] = "home"
                        state["home_entered_ms"] = time.ticks_ms()
                        state["home_needs_full_clean"] = True
                        trigger_alert_border()
                except Exception as exc:
                    print("Message polling failed:", exc)

            if (
                state["wifi_ok"]
                and not nav.visible
                and state["token"]
                and time.ticks_diff(now, last_send) > TELEMETRY_INTERVAL_MS
            ):
                try:
                    print("Telemetry update started")
                    https_json("POST", "/api/device/telemetry", {
                        "uptime_s": time.ticks_ms() // 1000,
                        "buttons": inputs.raw_states(),
                        "rssi": state["wlan"].status("rssi") if state["wlan"] is not None else 0,
                    }, token=state["token"])
                except Exception as exc:
                    print("Telemetry failed:", exc)
                last_send = now

            time.sleep_ms(2)
    finally:
        inputs.stop()
        display.sleep()


main()
