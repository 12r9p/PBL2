#include <M5Unified.h>
#include <BLEDevice.h>
#include <BLEAdvertising.h>

const char* DEVICE_NAME = "M5_BEACON_01";
// BLE Advertising interval units: 0.625 ms. 320 = 200 ms.
const uint16_t ADV_INTERVAL = 320;

void setup() {
    auto cfg = M5.config();
    M5.begin(cfg);
    Serial.begin(115200);

    M5.Display.setRotation(1);
    M5.Display.setTextSize(1);
    M5.Display.fillScreen(TFT_BLACK);
    M5.Display.setTextColor(TFT_WHITE);

    BLEDevice::init(DEVICE_NAME);

    BLEAdvertising* advertising = BLEDevice::getAdvertising();
    BLEAdvertisementData advData;
    advData.setFlags(0x06);
    advData.setName(DEVICE_NAME);

    advertising->setAdvertisementData(advData);
    advertising->setScanResponse(false);
    advertising->setAdvertisementType(ADV_TYPE_NONCONN_IND);
    advertising->setMinInterval(ADV_INTERVAL);
    advertising->setMaxInterval(ADV_INTERVAL);
    advertising->start();

    M5.Display.setCursor(5, 5);
    M5.Display.println("BLE BEACON");
    M5.Display.println("");
    M5.Display.println(DEVICE_NAME);
    M5.Display.println("");
    M5.Display.setTextColor(TFT_GREEN);
    M5.Display.println("TRANSMITTING");
    Serial.println("BLE Advertising Started");
}

void loop() {
    // Advertising is performed continuously by the Bluetooth stack.
    delay(1000);
}
