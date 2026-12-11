/*
 * CheckPack receiver firmware
 * Board: ESP32-C5 DevKit -> Arduino board "ESP32C5 Dev Module"
 *        ESP32-S3 DevKit -> Arduino board "ESP32S3 Dev Module" (S3 Wi-Fi is 2.4 GHz only)
 *        Tools -> Partition Scheme -> "Huge APP (3MB No OTA/1MB SPIFFS)" (on the C5, Wi-Fi + BLE overflows the default 1.2 MB)
 * Core:  "esp32 by Espressif Systems" 3.3.x (classic BLEDevice API)
 * Libs:  PubSubClient (Nick O'Leary) from Library Manager
 *
 * What it does, every WINDOW_S (2 s):
 *   1. Passively scans BLE and keeps only the tag MACs listed in TAG_MACS.
 *   2. Averages each tag's RSSI over the window (single readings are noisy).
 *   3. Publishes one JSON message to MQTT topic "checkpack/rssi":
 *      {"rx":"front","seq":12,"tags":[{"mac":"ff:ff:..","rssi":-61.4,"n":9}, ...]}
 *      A tag that was not heard in the window is sent with "rssi":null,"n":0.
 *
 * BLE and Wi-Fi share one radio. The firmware scans in bursts
 * (a blocking 2 s scan) and services MQTT between bursts. The scan window is shorter
 * than the interval, which leaves airtime for Wi-Fi. Leave Wi-Fi modem sleep at
 * its default (on). Turning it off with BLE running is unsupported.
 *
 * DISCOVERY MODE: leave TAG_MACS empty and the board prints every BLE device it
 * hears to Serial. Use this to find your iTags' MACs (they show up named "iTAG").
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiMulti.h>
#include <ESPmDNS.h>
#include <PubSubClient.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

// ===================== PER-BOARD: change before flashing each one =====================
#define RECEIVER_ID "front"  // "front", "side", or "bottom". Must match RECEIVERS in pi/config.py

// ===================== LOCAL CONFIG (git-ignored) =====================
// Wi-Fi networks, hub hostname and fallback hub IP live in secrets.h next to this file.
// First time: copy secrets.example.h to secrets.h and fill it in.
#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Missing secrets.h: copy secrets.example.h to secrets.h (same folder) and fill in your Wi-Fi networks."
#endif

// ===================== SHARED CONFIG =====================
const uint16_t MQTT_PORT = 1883;
const char *MQTT_TOPIC = "checkpack/rssi";

const uint32_t WINDOW_S = 2;       // averaging window = one scan burst (BLEScan::start takes seconds)
const uint16_t SCAN_INTERVAL_MS = 100;
const uint16_t SCAN_WINDOW_MS = 60;  // < interval, leaves radio time for Wi-Fi

// Tag MACs, lowercase, colon-separated. Leave all nullptr for discovery mode.
const int MAX_TAGS = 8;
// Must match TAGS in pi/config.py. Comment them all out to get discovery mode back.
const char *TAG_MACS[MAX_TAGS] = {
  "ff:ff:11:9a:4e:a3",  // T1
  "ff:ff:11:94:3c:17",  // T2
  "ff:ff:11:98:43:d6",  // T3
  "ff:ff:11:9b:1d:55",  // T4
  // "ff:ff:..:..:..:..",  // T5 (Okab's tag, MAC not recorded yet)
  nullptr,
};

// ===================== STATE =====================
WiFiMulti wifiMulti;
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
IPAddress hubIp;
bool mdnsStarted = false;

int numTags = 0;
bool discoveryMode = false;
BLEScan *bleScan = nullptr;

// Per-window accumulators, written from the BLE task, read from loop().
portMUX_TYPE accMux = portMUX_INITIALIZER_UNLOCKED;
int32_t rssiSum[MAX_TAGS];
uint16_t rssiCount[MAX_TAGS];
uint32_t seq = 0;

// ===================== BLE =====================
int tagIndex(const String &mac) {
  for (int i = 0; i < numTags; i++) {
    if (mac.equals(TAG_MACS[i])) return i;
  }
  return -1;
}

// Runs on the BLE host task for every advertisement. Must stay short and non-blocking.
class AdvertCallbacks : public BLEAdvertisedDeviceCallbacks {
  void onResult(BLEAdvertisedDevice dev) override {
    // String(...c_str()) works whether toString() returns String or std::string
    String mac = String(dev.getAddress().toString().c_str());
    mac.toLowerCase();
    int rssi = dev.getRSSI();

    if (discoveryMode) {
      String name = dev.haveName() ? String(dev.getName().c_str()) : String("-");
      Serial.printf("%s  rssi=%4d  name=%s\n", mac.c_str(), rssi, name.c_str());
      return;
    }

    int i = tagIndex(mac);
    if (i < 0) return;  // not one of our tags (phones, earbuds, ...)

    portENTER_CRITICAL(&accMux);
    rssiSum[i] += rssi;
    rssiCount[i]++;
    portEXIT_CRITICAL(&accMux);
  }
};

void resetWindow() {
  portENTER_CRITICAL(&accMux);
  for (int i = 0; i < MAX_TAGS; i++) {
    rssiSum[i] = 0;
    rssiCount[i] = 0;
  }
  portEXIT_CRITICAL(&accMux);
}

// ===================== NETWORK =====================
void ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.print("Wi-Fi: looking for a known network ... ");
  if (wifiMulti.run(15000) != WL_CONNECTED) {  // joins the strongest network listed in secrets.h
    Serial.println("FAILED (none in range? 5 GHz-only? wrong password?)");
    return;
  }
  Serial.printf("OK, joined '%s' as ", WiFi.SSID().c_str());
  Serial.println(WiFi.localIP());
  if (!mdnsStarted) mdnsStarted = MDNS.begin((String("checkpack-") + RECEIVER_ID).c_str());
  hubIp = IPAddress(0, 0, 0, 0);  // new network: find the hub again
}

// Find the hub: mDNS name first (works when the hub's IP changes), then the fallback IP from secrets.h.
bool resolveHub() {
  if (strlen(HUB_HOSTNAME) > 0 && mdnsStarted) {
    IPAddress ip = MDNS.queryHost(HUB_HOSTNAME, 3000);
    if (ip != IPAddress(0, 0, 0, 0)) {
      hubIp = ip;
      Serial.printf("mDNS: hub %s.local at ", HUB_HOSTNAME);
      Serial.println(hubIp);
      return true;
    }
    Serial.printf("mDNS: could not resolve %s.local", HUB_HOSTNAME);
  }
  if (HUB_IP_FALLBACK != IPAddress(0, 0, 0, 0)) {
    hubIp = HUB_IP_FALLBACK;
    Serial.print(" -> using fallback IP ");
    Serial.println(hubIp);
    return true;
  }
  Serial.println(" and no HUB_IP_FALLBACK set");
  return false;
}

void ensureMqtt() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  if (hubIp == IPAddress(0, 0, 0, 0) && !resolveHub()) return;
  mqtt.setServer(hubIp, MQTT_PORT);
  String clientId = String("checkpack-") + RECEIVER_ID;
  Serial.printf("MQTT: connecting as %s ... ", clientId.c_str());
  if (mqtt.connect(clientId.c_str())) {
    Serial.println("OK");
  } else {
    Serial.printf("failed (state %d)\n", mqtt.state());
    hubIp = IPAddress(0, 0, 0, 0);  // re-resolve next time, the Pi's IP may have changed
  }
}

void publishWindow() {
  int32_t sum[MAX_TAGS];
  uint16_t cnt[MAX_TAGS];
  portENTER_CRITICAL(&accMux);
  memcpy(sum, rssiSum, sizeof(sum));
  memcpy(cnt, rssiCount, sizeof(cnt));
  portEXIT_CRITICAL(&accMux);

  String msg = String("{\"rx\":\"") + RECEIVER_ID + "\",\"seq\":" + seq++ + ",\"tags\":[";
  for (int i = 0; i < numTags; i++) {
    if (i) msg += ",";
    msg += String("{\"mac\":\"") + TAG_MACS[i] + "\",\"rssi\":";
    msg += cnt[i] ? String((float)sum[i] / cnt[i], 1) : String("null");
    msg += String(",\"n\":") + cnt[i] + "}";
  }
  msg += "]}";

  Serial.println(msg);
  if (mqtt.connected() && !mqtt.publish(MQTT_TOPIC, msg.c_str())) {
    Serial.println("MQTT: publish failed (message too big? raise setBufferSize)");
  }
}

// ===================== MAIN =====================
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.printf("\nCheckPack receiver '%s'\n", RECEIVER_ID);

  while (numTags < MAX_TAGS && TAG_MACS[numTags] != nullptr) numTags++;
  discoveryMode = (numTags == 0);
  Serial.printf("%d tag(s) configured%s\n", numTags, discoveryMode ? " -> DISCOVERY MODE" : "");

  BLEDevice::init("");
  bleScan = BLEDevice::getScan();
  // wantDuplicates = true: we WANT every advertisement, that's our sample count
  bleScan->setAdvertisedDeviceCallbacks(new AdvertCallbacks(), true);
  // Normal mode is passive: we only need RSSI. Discovery mode scans actively so devices
  // that put their name in the scan response (some iTags do) still show up as "iTAG".
  bleScan->setActiveScan(discoveryMode);
  bleScan->setInterval(SCAN_INTERVAL_MS);
  bleScan->setWindow(SCAN_WINDOW_MS);

  if (!discoveryMode) {
    WiFi.mode(WIFI_STA);
    for (const WifiNetwork &n : WIFI_NETWORKS) wifiMulti.addAP(n.ssid, n.pass);
    ensureWifi();
    mqtt.setBufferSize(1024);
    mqtt.setKeepAlive(30);
  }
}

void loop() {
  if (!discoveryMode) {
    ensureWifi();
    ensureMqtt();
    mqtt.loop();
  }

  resetWindow();
  bleScan->start(WINDOW_S, false);  // blocks for WINDOW_S seconds; callbacks fill the accumulators
  bleScan->clearResults();          // we use the callback counts, not the result list; free the memory

  if (discoveryMode) {
    Serial.println("---- end of scan window ----");
    return;
  }
  publishWindow();
  mqtt.loop();
}
