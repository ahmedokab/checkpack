/*
 * CheckPack stand-in tag: makes a spare ESP32 act like an iTag until the real
 * tags arrive. It advertises every 100 ms from the board's fixed BLE MAC, which
 * it prints to Serial. Paste that MAC into TAG_MACS in checkpack_receiver.ino.
 *
 * Use it to test the pipeline only. Do not collect training data with it: its
 * transmit power and antenna differ from the iTags, so the RSSI won't match.
 *
 * Core: "esp32 by Espressif Systems" 4.0.x
 */

#include <Arduino.h>
#include <BLE.h>

void setup() {
  Serial.begin(115200);
  delay(500);

  BTStatus st = BLE.begin("CP-TEST");
  if (!st) {
    Serial.printf("BLE init failed: %s\n", st.toString());
    while (true) delay(1000);
  }

  BLEAdvertising adv = BLE.getAdvertising();
  adv.setName("CP-TEST");
  adv.setInterval(100, 100);  // ms
  st = adv.start();           // 0 = advertise forever
  if (!st) Serial.printf("Advertising failed: %s\n", st.toString());
}

void loop() {
  Serial.printf("Fake tag advertising as CP-TEST, MAC = %s\n", BLE.getAddress().toString().c_str());
  delay(5000);
}
