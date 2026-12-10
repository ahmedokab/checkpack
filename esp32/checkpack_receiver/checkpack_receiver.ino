/*
 * CheckPack receiver firmware
 * Board: any ESP32 with BLE (tested target: ESP32-S3, Arduino board "ESP32S3 Dev Module")
 * Core:  "esp32 by Espressif Systems" 4.0.x (uses the new <BLE.h> API)
 * Libs:  PubSubClient (Nick O'Leary) from Library Manager
 *
 * What it does, every WINDOW_MS:
 *   1. Passively scans BLE and keeps only the tag MACs listed in TAG_MACS.
 *   2. Averages each tag's RSSI over the window (single readings are noisy).
 *   3. Publishes one JSON message to MQTT topic "checkpack/rssi":
 *      {"rx":"front","seq":12,"tags":[{"mac":"ff:ff:..","rssi":-61.4,"n":9}, ...]}
 *      A tag that was not heard in the window is sent with "rssi":null,"n":0.
 *
 * BLE and Wi-Fi share one radio. The firmware scans in bursts
 * (startBlocking) and services MQTT between bursts. The scan window is shorter
 * than the interval, which leaves airtime for Wi-Fi. Leave Wi-Fi modem sleep at
 * its default (on). Turning it off with BLE running is unsupported.
 *
 * DISCOVERY MODE: leave TAG_MACS empty and the board prints every BLE device it
 * hears to Serial. Use this to find your iTags' MACs (they show up named "iTAG").
 */

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <PubSubClient.h>
#include <BLE.h>

// ===================== PER-BOARD: change before flashing each one =====================
#define RECEIVER_ID "front"  // "front", "side", or "bottom". Must match RECEIVERS in pi/config.py

// ===================== SHARED CONFIG =====================
const char *WIFI_SSID = "CheckPack";   // the phone hotspot everyone joins
const char *WIFI_PASS = "changeme123";
const char *HUB_HOSTNAME = "checkpack";  // Pi hostname, resolved as checkpack.local via mDNS
IPAddress HUB_IP_OVERRIDE(0, 0, 0, 0);    // set to the Pi's IP if mDNS doesn't work on your network
const uint16_t MQTT_PORT = 1883;
const char *MQTT_TOPIC = "checkpack/rssi";

const uint32_t WINDOW_MS = 2000;   // averaging window = one scan burst
const uint16_t SCAN_INTERVAL_MS = 100;
const uint16_t SCAN_WINDOW_MS = 60;  // < interval, leaves radio time for Wi-Fi

// Tag MACs, lowercase, colon-separated. Leave all nullptr for discovery mode.
const int MAX_TAGS = 8;
const char *TAG_MACS[MAX_TAGS] = {
  // "ff:ff:60:25:2e:ff",  // laptop
  // "ff:ff:c0:1f:9b:b5",  // charger
  nullptr,
};

// ===================== STATE =====================
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
IPAddress hubIp;

int numTags = 0;
bool discoveryMode = false;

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
void onAdvert(const BLEAdvertisedDevice &dev) {
  String mac = dev.getAddress().toString();  // lowercase by default
  int8_t rssi = dev.getRSSI();

  if (discoveryMode) {
    Serial.printf("%s  rssi=%4d  name=%s\n", mac.c_str(), rssi,
                  dev.haveName() ? dev.getName().c_str() : "-");
    return;
  }

  int i = tagIndex(mac);
  if (i < 0) return;  // not one of our tags (phones, earbuds, ...)

  portENTER_CRITICAL(&accMux);
  rssiSum[i] += rssi;
  rssiCount[i]++;
  portEXIT_CRITICAL(&accMux);
}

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
  Serial.printf("Wi-Fi: connecting to %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
    delay(250);
    Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED ? " OK " : " FAILED");
  if (WiFi.status() == WL_CONNECTED) Serial.println(WiFi.localIP());
}

bool resolveHub() {
  if (HUB_IP_OVERRIDE != IPAddress(0, 0, 0, 0)) {
    hubIp = HUB_IP_OVERRIDE;
    return true;
  }
  IPAddress ip = MDNS.queryHost(HUB_HOSTNAME, 3000);
  if (ip == IPAddress(0, 0, 0, 0)) {
    Serial.printf("mDNS: could not resolve %s.local\n", HUB_HOSTNAME);
    return false;
  }
  hubIp = ip;
  Serial.print("mDNS: hub at ");
  Serial.println(hubIp);
  return true;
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

  BTStatus st = BLE.begin("");
  if (!st) {
    Serial.printf("BLE init failed: %s\n", st.toString());
    while (true) delay(1000);
  }
  BLEScan scan = BLE.getScan();
  scan.setActiveScan(false);         // passive: we only need RSSI, no scan responses
  scan.setInterval(SCAN_INTERVAL_MS);
  scan.setWindow(SCAN_WINDOW_MS);
  scan.setFilterDuplicates(false);   // we WANT every advertisement, that's our sample count
  scan.onResult(onAdvert);

  if (!discoveryMode) {
    ensureWifi();
    MDNS.begin((String("checkpack-") + RECEIVER_ID).c_str());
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
  BLEScan scan = BLE.getScan();
  scan.startBlocking(WINDOW_MS);
  scan.clearResults();  // we use the callback counts, not the result list; free the memory

  if (discoveryMode) {
    Serial.println("---- end of scan window ----");
    return;
  }
  publishWindow();
  mqtt.loop();
}
