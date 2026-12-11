// Copy this file to secrets.h (same folder) and fill it in. secrets.h is git-ignored,
// so passwords never reach GitHub. Every receiver board is flashed with the same secrets.h.
#pragma once

struct WifiNetwork {
  const char *ssid;
  const char *pass;
};

// Every network the receivers may use. Each board joins the strongest one in range.
// Requirements: gives out IPv4 addresses, 2.4 GHz (ESP32-S3), plain password login (no web portal),
// and devices can reach each other. Mint/T-Mobile iPhone hotspots fail the IPv4 rule.
const WifiNetwork WIFI_NETWORKS[] = {
  {"Building-WiFi-Name", "building-password"},
  // {"Teammate iPhone", "hotspot-password"},
};

// Hub (the computer running mosquitto), found by its mDNS/Bonjour name, without ".local".
//   Mac:  run `scutil --get LocalHostName`      Pi: "checkpack"
const char *HUB_HOSTNAME = "Rohans-MacBook-Pro-70";

// Used if the mDNS lookup fails (common on managed building Wi-Fi). The hub's IPv4 address
// (Mac: `ipconfig getifaddr en0`). Leave 0,0,0,0 to rely on mDNS only.
IPAddress HUB_IP_FALLBACK(0, 0, 0, 0);
