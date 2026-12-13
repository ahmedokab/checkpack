"""CheckPack settings shared by checkpack_hub.py and collect.py. Edit this file, not the scripts."""

# Tags: MAC (lowercase) -> item name. Fill in from the receivers' discovery-mode output.
TAGS = {
    "ff:ff:11:9a:4e:a3": "brown_box",      # T1
    "ff:ff:11:94:3c:17": "glasses",     # T2
    "ff:ff:11:98:43:d6": "white_box",  # T3
    "ff:ff:11:9b:1d:55": "tissues",    # T4
    # "ff:ff:..:..:..:..": "water_bottle",  # T5 (Okab's tag, MAC not recorded yet)
}

# Receivers: must match RECEIVER_ID in each ESP32's firmware. Order = feature order for the model.
RECEIVERS = ["front", "side", "bottom"]

# Packing lists: activity -> required items (names from TAGS). One list here: every tagged item always
# belongs in the bag. The first list is the default --activity.
# (More lists still work, e.g. "lab": ["brown_box", "glasses", "white_box"]; the dashboard then shows buttons.)
PACKING_LISTS = {
    "bag": ["brown_box", "glasses", "white_box", "tissues"],
}

# MQTT
MQTT_HOST = "localhost"  # broker runs on the Pi itself
MQTT_PORT = 1883
MQTT_TOPIC = "checkpack/rssi"

# Classification
MISSING_RSSI = -100.0      # value used when a receiver didn't hear a tag
STALE_S = 12.0             # keep a receiver's last reading this long (tags are heard in ~1 of 4 2-s windows)
FALLBACK_IN_BAG_RSSI = -65.0  # used only if no trained model exists: in bag if ANY receiver >= this
MODEL_PATH = "model.joblib"   # Rohan's trained classifier; hub uses it automatically if present
IN_BAG_PROB = 0.5          # model probability needed to call a tag "in bag". 0.5 = neutral; lower = more lenient.
                           # A tag no receiver heard is never "in". For a forgiving demo, train with
                           # `train.py --lenient` (items touching the bag count as in; ~1 m+ is out) instead.

# Pickup detection (MPU-6050 on I2C bus 1, address 0x68)
I2C_BUS = 1
MPU_ADDR = 0x68
LIFT_G = 0.25        # |accel| deviating from 1 g by more than this counts as motion
LIFT_SAMPLES = 3     # consecutive motion samples (at 50 Hz) needed to call it a lift
REST_S = 3.0         # bag must be still this long before a new lift can trigger a check

# Alerts
BUZZER_PIN = 17            # BCM numbering (physical pin 11)
BUZZER_ACTIVE_HIGH = False  # most 3-pin buzzer modules sound on LOW; set True if yours buzzes at boot
NTFY_URL = "https://ntfy.sh/checkpack-CHANGE-ME-to-something-unguessable"

# Local overrides: put private values (e.g. NTFY_URL) in pi/config_local.py, which git ignores.
try:
    from config_local import *  # noqa: F401,F403
except ImportError:
    pass
