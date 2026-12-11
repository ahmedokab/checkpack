/*
 * CheckPack stand-in tag: makes a spare ESP32 act like an iTag until the real
 * tags arrive. It advertises every 100 ms from the board's fixed BLE MAC, which
 * it prints to Serial. Paste that MAC into TAG_MACS in checkpack_receiver.ino.
 *
 * Use it to test the pipeline only. Do not collect training data with it: its
 * transmit power and antenna differ from the iTags, so the RSSI won't match.
 *
 * Core: "esp32 by Espressif Systems" 3.3.x (classic BLEDevice API)
 */

#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEAdvertising.h>

void setup() {
  Serial.begin(115200);
  delay(500);

  BLEDevice::init("CP-TEST");
  BLEAdvertising *adv = BLEDevice::getAdvertising();
  adv->setMinInterval(160);  // units of 0.625 ms -> 100 ms
  adv->setMaxInterval(160);
  BLEDevice::startAdvertising();
}

void loop() {
  String mac = String(BLEDevice::getAddress().toString().c_str());
  mac.toLowerCase();
  Serial.printf("Fake tag advertising as CP-TEST, MAC = %s\n", mac.c_str());
  delay(5000);
}
