#!/usr/bin/env python3
"""
Labeled RSSI collection for training/evaluating the in-bag classifier.

Put ALL tags at the same position, then run one recording per position:
  python3 collect.py --position inside --seconds 150
  python3 collect.py --position 0.5m   --seconds 150
  python3 collect.py --position 1m     --seconds 150
  python3 collect.py --position 2m     --seconds 150

Rows are appended to data.csv (one row per receiver x tag x 2-second window):
  pi_time, position, in_bag, receiver, mac, item, rssi, n, seq
rssi is empty when a receiver didn't hear the tag in that window (n = 0).
"""
import argparse
import csv
import json
import os
import threading
import time
from collections import Counter

import paho.mqtt.client as mqtt

import config as C


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--position", required=True, help='e.g. "inside", "0.5m", "1m", "2m"')
    ap.add_argument("--seconds", type=float, default=150)
    ap.add_argument("--out", default="data.csv")
    ap.add_argument("--note", default="", help="free text, e.g. 'bag on desk, person nearby'")
    args = ap.parse_args()

    in_bag = 1 if args.position.lower() == "inside" else 0
    new_file = not os.path.exists(args.out)
    f = open(args.out, "a", newline="")
    w = csv.writer(f)
    if new_file:
        w.writerow(["pi_time", "position", "in_bag", "receiver", "mac", "item", "rssi", "n", "seq", "note"])

    windows = Counter()  # receiver -> windows received (liveness check)
    lock = threading.Lock()  # MQTT thread writes rows, main thread flushes

    def on_connect(client, userdata, *a):
        client.subscribe(C.MQTT_TOPIC)

    def on_message(client, userdata, msg):
        d = json.loads(msg.payload)
        now = time.time()
        with lock:
            windows[d["rx"]] += 1
            for t in d["tags"]:
                mac = t["mac"].lower()
                w.writerow([f"{now:.3f}", args.position, in_bag, d["rx"], mac, C.TAGS.get(mac, "?"),
                            "" if t["rssi"] is None else t["rssi"], t["n"], d["seq"], args.note])

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        client = mqtt.Client()
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(C.MQTT_HOST, C.MQTT_PORT)
    client.loop_start()

    print(f"Recording position={args.position} for {args.seconds:.0f}s -> {args.out}")
    t_end = time.time() + args.seconds
    while time.time() < t_end:
        time.sleep(5)
        with lock:
            f.flush()
        missing = [rx for rx in C.RECEIVERS if windows[rx] == 0]
        print(f"  {t_end - time.time():5.0f}s left  windows per receiver: {dict(windows)}"
              + (f"  !! NO DATA FROM {missing}" if missing else ""))
    client.loop_stop()
    with lock:
        f.close()
    print("Done.")


if __name__ == "__main__":
    main()
