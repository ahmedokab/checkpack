#!/usr/bin/env python3
"""
CheckPack hub: runs on the Raspberry Pi.

  ESP32 receivers --MQTT--> latest RSSI per (receiver, tag)
  MPU-6050 detects the bag being lifted --> classify each tag in/out of bag
  --> compare against the activity's packing list --> buzzer + phone (ntfy) alert

Usage:
  python3 checkpack_hub.py --activity lab            # normal run
  python3 checkpack_hub.py --activity lab --manual   # no MPU: press Enter to simulate a lift
  python3 checkpack_hub.py --debug-accel             # print accelerometer magnitude to tune LIFT_G
"""
import argparse
import json
import os
import threading
import time

import paho.mqtt.client as mqtt
import requests

import config as C


# ---------------------------------------------------------------- RSSI store
latest = {}  # (receiver, mac) -> (pi_receive_time, rssi or None)
latest_lock = threading.Lock()


def on_connect(client, userdata, *args):  # works with paho-mqtt 1.x and 2.x
    client.subscribe(C.MQTT_TOPIC)
    print(f"[mqtt] connected, subscribed to {C.MQTT_TOPIC}")


def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload)
    except ValueError:
        return
    now = time.time()  # stamp on arrival: one clock for all receivers, no ESP32 time sync needed
    with latest_lock:
        for t in d.get("tags", []):
            latest[(d["rx"], t["mac"].lower())] = (now, t.get("rssi"))


def feature_vector(mac, now):
    """One RSSI per receiver, in C.RECEIVERS order. Missing or stale -> MISSING_RSSI."""
    vec = []
    for rx in C.RECEIVERS:
        ts, rssi = latest.get((rx, mac), (0.0, None))
        fresh = rssi is not None and (now - ts) <= C.STALE_S
        vec.append(float(rssi) if fresh else C.MISSING_RSSI)
    return vec


# ---------------------------------------------------------------- classifier
MODEL = None
if os.path.exists(C.MODEL_PATH):
    import joblib

    MODEL = joblib.load(C.MODEL_PATH)
    print(f"[model] loaded {C.MODEL_PATH}")
else:
    print(f"[model] {C.MODEL_PATH} not found, using fallback threshold {C.FALLBACK_IN_BAG_RSSI} dBm")


def in_bag(vec):
    if MODEL is not None:
        return bool(MODEL.predict([vec])[0])
    return max(vec) >= C.FALLBACK_IN_BAG_RSSI


# ---------------------------------------------------------------- alerts
buzzer = None


def init_buzzer():
    global buzzer
    try:
        from gpiozero import Buzzer

        buzzer = Buzzer(C.BUZZER_PIN, active_high=C.BUZZER_ACTIVE_HIGH)
    except Exception as e:  # running off-Pi, or GPIO busy
        print(f"[buzzer] disabled: {e}")


def alert(missing, activity):
    if buzzer is not None:
        buzzer.beep(on_time=0.15, off_time=0.15, n=4, background=True)
    text = f"Missing for {activity}: {', '.join(missing)}"
    try:
        requests.post(C.NTFY_URL, data=text.encode(), headers={"Title": "CheckPack", "Priority": "high"}, timeout=4)
    except requests.RequestException as e:
        print(f"[ntfy] failed (no internet?): {e}")


# ---------------------------------------------------------------- the check
def run_check(activity):
    now = time.time()
    with latest_lock:
        results = {name: feature_vector(mac, now) for mac, name in C.TAGS.items()}
    present = {name for name, vec in results.items() if in_bag(vec)}
    required = set(C.PACKING_LISTS[activity])
    missing = sorted(required - present)

    print(f"\n[check] activity={activity}")
    for name, vec in sorted(results.items()):
        flag = "IN " if name in present else "out"
        req = "*" if name in required else " "
        print(f"  {req} {flag}  {name:<12} " + "  ".join(f"{rx}={v:6.1f}" for rx, v in zip(C.RECEIVERS, vec)))
    if missing:
        print(f"[check] MISSING: {missing}")
        alert(missing, activity)
    else:
        print("[check] all required items present")
    return missing


# ---------------------------------------------------------------- pickup detection
class MPU6050:
    def __init__(self):
        try:
            from smbus2 import SMBus
        except ImportError:  # Raspberry Pi OS ships python3-smbus with the same API
            from smbus import SMBus
        self.bus = SMBus(C.I2C_BUS)
        self.bus.write_byte_data(C.MPU_ADDR, 0x6B, 0x00)  # PWR_MGMT_1: wake up (default range +-2 g)

    def accel_g(self):
        b = self.bus.read_i2c_block_data(C.MPU_ADDR, 0x3B, 6)  # ACCEL_XOUT_H .. ACCEL_ZOUT_L

        def s16(hi, lo):
            v = (hi << 8) | lo
            return v - 65536 if v > 32767 else v

        return [s16(b[i], b[i + 1]) / 16384.0 for i in (0, 2, 4)]  # 16384 LSB/g at +-2 g


def watch_for_lift(on_lift, debug=False):
    """Fire on_lift() once per pickup: the bag must be at rest for REST_S before a lift counts."""
    mpu = MPU6050()
    hits = 0
    last_motion = time.time()
    armed = False
    while True:
        ax, ay, az = mpu.accel_g()
        dev = abs((ax * ax + ay * ay + az * az) ** 0.5 - 1.0)
        if debug:
            print(f"|a|-1g = {dev:.3f}")
        if dev > C.LIFT_G:
            hits += 1
            last_motion = time.time()
        else:
            hits = 0
            if not armed and time.time() - last_motion >= C.REST_S:
                armed = True
                print("[pickup] bag at rest, armed")
        if armed and hits >= C.LIFT_SAMPLES:
            armed = False
            hits = 0
            print("[pickup] LIFT detected")
            on_lift()
        time.sleep(0.02)  # ~50 Hz


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--activity", default="lab", choices=sorted(C.PACKING_LISTS))
    ap.add_argument("--manual", action="store_true", help="press Enter to simulate a lift (no MPU needed)")
    ap.add_argument("--debug-accel", action="store_true", help="print accelerometer readings to tune LIFT_G")
    args = ap.parse_args()

    if args.debug_accel:
        watch_for_lift(lambda: None, debug=True)
        return

    init_buzzer()
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(C.MQTT_HOST, C.MQTT_PORT)
    client.loop_start()

    if args.manual:
        print("Manual mode: press Enter to run a check, Ctrl+C to quit.")
        while True:
            input()
            run_check(args.activity)
    else:
        print(f"Waiting for the bag to be lifted (activity={args.activity}) ...")
        watch_for_lift(lambda: run_check(args.activity))


if __name__ == "__main__":
    main()
