"""Standalone BLE RSSI experiment for Pico 2 W (MicroPython).

Run from Thonny without replacing the existing e-Paper main.py.
"""

TARGET_NAME = b"M5_BEACON_01"
_IRQ_SCAN_RESULT = 5

N = 10                 # Moving average: last 10 received samples
RSSI_MAX = 0
RSSI_MIN = -100
THRESHOLD = -92        # dBm (inclusive)
EXIT_TIME = 15000      # ms
MAX_RX_GAP = 3000      # ms; provisional maximum gap between packets


def get_name(payload):
    """Return the local name from a valid BLE advertising payload."""
    i = 0
    while i < len(payload):
        length = payload[i]
        if length == 0 or i + length + 1 > len(payload):
            break
        end = i + length + 1
        ad_type = payload[i + 1]
        if ad_type == 0x09 or ad_type == 0x08:
            return bytes(payload[i + 2:end])
        i = end
    return None


class PresenceDetector:
    """Track received samples; an absent packet is not a weak measurement."""

    def __init__(self, ticks_diff):
        self.ticks_diff = ticks_diff
        self.status = None
        self.weak_since = None
        self.last_rx = None
        self.rssi_list = []

    def update(self, rssi, now):
        """Return (moving_average, event, status_changed)."""
        if self.last_rx is not None:
            if self.ticks_diff(now, self.last_rx) > MAX_RX_GAP:
                self.weak_since = None
        self.last_rx = now

        self.rssi_list.append(rssi)
        if len(self.rssi_list) > N:
            self.rssi_list.pop(0)
        average = sum(self.rssi_list) / len(self.rssi_list)

        previous_status = self.status
        event = None

        if rssi <= THRESHOLD:
            if self.status != "退出":
                if self.weak_since is None:
                    self.weak_since = now
                    event = "weak_started"
                if self.ticks_diff(now, self.weak_since) >= EXIT_TIME:
                    self.status = "退出"
                    self.weak_since = None
        else:
            if self.weak_since is not None:
                event = "weak_cancelled"
            self.weak_since = None
            self.status = "在室"

        return average, event, self.status != previous_status


def run():
    import bluetooth
    import time

    detector = PresenceDetector(time.ticks_diff)
    ble = bluetooth.BLE()
    ble.active(True)

    def bt_irq(event, data):
        if event != _IRQ_SCAN_RESULT:
            return
        addr_type, addr, adv_type, rssi, adv_data = data
        if get_name(adv_data) != TARGET_NAME:
            return

        average, notice, changed = detector.update(rssi, time.ticks_ms())
        if notice == "weak_started":
            print("【退出判定開始】電波強度低下")
        elif notice == "weak_cancelled":
            print("【退出判定解除】電波強度回復")
        if changed:
            print("【所在判定】先生は" + detector.status + "しています")

        # Keep these labels unchanged for the Thonny Plotter.
        print(
            "RSSI:", rssi,
            "Average:", round(average, 2),
            "MAX:", RSSI_MAX,
            "MIN:", RSSI_MIN,
            "Threshold:", THRESHOLD,
        )

    ble.irq(bt_irq)
    print("BLE scanner started")
    # Continuous passive scan, 100 ms interval/window (microseconds).
    ble.gap_scan(0, 100000, 100000, False)
    try:
        while True:
            time.sleep_ms(100)
    except KeyboardInterrupt:
        pass
    finally:
        ble.gap_scan(None)
        ble.active(False)


if __name__ == "__main__":
    run()
