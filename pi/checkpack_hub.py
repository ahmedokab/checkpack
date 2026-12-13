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
  python3 checkpack_hub.py --activity lab --trial    # scripted trial: logs every run to trials.csv
  python3 checkpack_hub.py --activity lab --trial --manual   # same, Enter instead of a real lift

Trial mode (Phase 6): before each run the hub tells you how to pack the bag (all required
items, or one left out at a given spot), you confirm what you actually did, then you lift.
Each run is appended to trials.csv; summarize with trial_report.py.
"""
import argparse
import csv
import json
import os
import random
import threading
import time

import paho.mqtt.client as mqtt
import requests

import config as C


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
            # Keep the last real reading; an empty window must not wipe it. Tags are only heard in
            # ~1 of 4 windows, so overwriting with None made in-bag items look missing. STALE_S
            # ages a reading out instead.
            if t.get("rssi") is not None:
                latest[(d["rx"], t["mac"].lower())] = (now, t["rssi"])


def feature_vector(mac, now):
    """One RSSI per receiver, in C.RECEIVERS order. Missing or stale -> MISSING_RSSI."""
    vec = []
    for rx in C.RECEIVERS:
        ts, rssi = latest.get((rx, mac), (0.0, None))
        fresh = rssi is not None and (now - ts) <= C.STALE_S
        vec.append(float(rssi) if fresh else C.MISSING_RSSI)
    return vec


MODEL = None
if os.path.exists(C.MODEL_PATH):
    import joblib

    MODEL = joblib.load(C.MODEL_PATH)
    print(f"[model] loaded {C.MODEL_PATH}")
else:
    print(f"[model] {C.MODEL_PATH} not found, using fallback threshold {C.FALLBACK_IN_BAG_RSSI} dBm")


def in_bag_prob(vec):
    """Probability the tag is in the bag (model), or 1/0 from the fallback threshold."""
    if max(vec) <= C.MISSING_RSSI:  # no receiver heard it within STALE_S: never "in bag"
        return 0.0
    if MODEL is not None:
        return float(MODEL.predict_proba([vec])[0][list(MODEL.classes_).index(1)])
    return 1.0 if max(vec) >= C.FALLBACK_IN_BAG_RSSI else 0.0


def in_bag(vec):
    return in_bag_prob(vec) >= getattr(C, "IN_BAG_PROB", 0.5)


buzzer = None


def init_buzzer():
    global buzzer
    try:
        from gpiozero import Buzzer

        buzzer = Buzzer(C.BUZZER_PIN, active_high=C.BUZZER_ACTIVE_HIGH)
    except Exception as e:  # running off-Pi, or GPIO busy
        print(f"[buzzer] disabled: {e}")


def alert(missing, activity):
    """Buzz and send the phone notification. Returns True if ntfy accepted it."""
    if buzzer is not None:
        buzzer.beep(on_time=0.15, off_time=0.15, n=4, background=True)
    names = ", ".join(m.replace("_", " ") for m in missing)
    text = f"Missing from your bag: {names}" if len(C.PACKING_LISTS) < 2 else f"Missing for {activity}: {names}"
    try:
        r = requests.post(C.NTFY_URL, data=text.encode(), headers={"Title": "CheckPack", "Priority": "high"}, timeout=4)
        if not r.ok:
            print(f"[ntfy] HTTP {r.status_code}")
        return r.ok
    except requests.RequestException as e:
        print(f"[ntfy] failed (no internet?): {e}")
        return False


def run_check(activity, t_lift=None):
    """Classify every tag, alert if a required item is missing. Returns a dict for trial logging."""
    t_lift = t_lift or time.time()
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
        print(f"  {req} {flag}  {name:<12} p_in={in_bag_prob(vec):.2f}  "
              + "  ".join(f"{rx}={v:6.1f}" for rx, v in zip(C.RECEIVERS, vec)))
    t_classified = time.time()
    ntfy_ok = None
    if missing:
        print(f"[check] MISSING: {missing}")
        ntfy_ok = alert(missing, activity)
    else:
        print("[check] all required items present")
    t_done = time.time()
    return {"present": sorted(present), "missing": missing, "vectors": results, "ntfy_ok": ntfy_ok,
            "classify_ms": round((t_classified - t_lift) * 1000), "alert_ms": round((t_done - t_lift) * 1000)}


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


class LiftDetector:
    """wait() returns once per pickup: the bag must be at rest for REST_S before a lift counts."""

    def __init__(self, debug=False):
        self.mpu = MPU6050()
        self.debug = debug

    def wait(self):
        hits, last_motion, armed = 0, time.time(), False
        while True:
            ax, ay, az = self.mpu.accel_g()
            dev = abs((ax * ax + ay * ay + az * az) ** 0.5 - 1.0)
            if self.debug:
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
                print("[pickup] LIFT detected")
                return time.time()
            time.sleep(0.02)  # ~50 Hz


def watch_for_lift(on_lift, debug=False):
    det = LiftDetector(debug)
    while True:
        det.wait()
        on_lift()


TRIAL_FIELDS = ["trial", "time", "activity", "mode", "scenario", "left_out", "left_out_spot",
                "required", "true_in_bag", "pred_in_bag", "true_missing", "pred_missing",
                "alert", "decision_correct", "missed_items", "false_alarm_items",
                "classify_ms", "alert_ms", "ntfy_ok", "rssi"]
# Where a left-out item goes. The deployed model is trained with `train.py --lenient`, which counts an
# item touching the bag as packed, so "left out" means ~1 m or more. Add back "next to the bag (touching it)"
# and "on the desk ~0.5 m away" if you deploy the strict model.
LEFT_OUT_SPOTS = ["~1 m away", "~2 m away"]


def ask_items(prompt, default):
    """Read a comma list of item names or numbers; Enter keeps the default."""
    names = sorted(C.TAGS.values())
    while True:
        raw = input(prompt).strip()
        if not raw:
            return set(default)
        picked = set()
        for tok in (t.strip() for t in raw.split(",") if t.strip()):
            if tok.isdigit() and 1 <= int(tok) <= len(names):
                picked.add(names[int(tok) - 1])
            elif tok in names:
                picked.add(tok)
            else:
                picked = None
                break
        if picked is not None:
            return picked
        print("  ? use numbers or names from the list, comma-separated")


def trial_loop(activity, manual, path="trials.csv"):
    required = sorted(C.PACKING_LISTS[activity])
    names = sorted(C.TAGS.values())
    detector = None if manual else LiftDetector()
    new = not os.path.exists(path)
    f = open(path, "a", newline="")
    w = csv.DictWriter(f, fieldnames=TRIAL_FIELDS)
    if new:
        w.writeheader()
    n = 0
    print(f"\nTRIAL MODE: activity={activity}, required={required}. Logging to {path}. Ctrl+C to stop.")
    print("Items: " + ", ".join(f"{i}={nm}" for i, nm in enumerate(names, 1)))
    while True:
        n += 1
        # Scripted plan: about half the runs pack everything, half leave one required item out.
        if random.random() < 0.5:
            scenario, left_out, spot = "complete", "", ""
            print(f"\n--- Run {n}: pack ALL required items {required} into the bag")
        else:
            scenario, left_out, spot = "missing", random.choice(required), random.choice(LEFT_OUT_SPOTS)
            print(f"\n--- Run {n}: pack required items EXCEPT '{left_out}'; put it {spot}")
        planned = set(required) - {left_out}
        true_in = ask_items(f"    Items actually IN the bag (Enter = {sorted(planned)}): ", planned)

        print(f"    Wait ~{C.STALE_S:.0f} s after packing (old readings take that long to age out) before the lift.")
        if manual:
            input("    Press Enter to simulate the lift ... ")
            t_lift = time.time()
        else:
            print("    Put the bag down, let it rest, then lift it.")
            t_lift = detector.wait()
        r = run_check(activity, t_lift)

        pred_in = set(r["present"])
        true_missing = sorted(set(required) - true_in)
        if left_out and left_out not in true_missing:  # operator overrode the plan: log what really happened
            left_out, spot = "", ""
        scenario = "missing" if true_missing else "complete"
        pred_missing = r["missing"]
        alert_fired = bool(pred_missing)
        row = {
            "trial": n, "time": f"{t_lift:.3f}", "activity": activity, "mode": "manual" if manual else "lift",
            "scenario": scenario, "left_out": left_out, "left_out_spot": spot,
            "required": ";".join(required), "true_in_bag": ";".join(sorted(true_in)),
            "pred_in_bag": ";".join(sorted(pred_in)), "true_missing": ";".join(true_missing),
            "pred_missing": ";".join(pred_missing), "alert": int(alert_fired),
            "decision_correct": int(alert_fired == bool(true_missing)),
            "missed_items": ";".join(sorted(set(true_missing) - set(pred_missing))),
            "false_alarm_items": ";".join(sorted(set(pred_missing) - set(true_missing))),
            "classify_ms": r["classify_ms"], "alert_ms": r["alert_ms"],
            "ntfy_ok": "" if r["ntfy_ok"] is None else int(r["ntfy_ok"]),
            "rssi": json.dumps(r["vectors"]),
        }
        w.writerow(row)
        f.flush()
        verdict = "correct" if row["decision_correct"] else "WRONG"
        print(f"    logged run {n}: truth missing={true_missing}, predicted missing={pred_missing} -> {verdict}, "
              f"lift-to-alert {r['alert_ms']} ms")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--activity", default=next(iter(C.PACKING_LISTS)), choices=sorted(C.PACKING_LISTS))
    ap.add_argument("--manual", action="store_true", help="press Enter to simulate a lift (no MPU needed)")
    ap.add_argument("--debug-accel", action="store_true", help="print accelerometer readings to tune LIFT_G")
    ap.add_argument("--trial", action="store_true", help="scripted trial: log every run to trials.csv")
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

    if args.trial:
        time.sleep(3)  # let a couple of RSSI windows arrive before the first run
        trial_loop(args.activity, args.manual)
    elif args.manual:
        print("Manual mode: press Enter to run a check, Ctrl+C to quit.")
        while True:
            input()
            run_check(args.activity)
    else:
        print(f"Waiting for the bag to be lifted (activity={args.activity}) ...")
        watch_for_lift(lambda: run_check(args.activity))


if __name__ == "__main__":
    main()
