# CheckPack code

```
esp32/checkpack_receiver/   firmware for the 3 in-bag receivers (BLE scan -> RSSI avg -> MQTT)
esp32/checkpack_fake_tag/   turns a spare ESP32 into a stand-in tag for testing before the iTags arrive
pi/config.py                ALL settings: tag MACs, receiver names, packing lists, pins, ntfy URL
pi/checkpack_hub.py         runtime: MQTT in, lift detection, classify, buzzer + phone alert
pi/collect.py               records labeled RSSI data to data.csv
pi/train.py                 trains the classifier, compares it to the single-receiver baseline, saves model.joblib
```

## Network

The receivers and the hub must be on the same Wi-Fi. List every usable network in
`esp32/checkpack_receiver/secrets.h` (copy `secrets.example.h`; it's git-ignored); each board joins
the strongest one in range. A network must give out **IPv4** addresses (Mint/T-Mobile iPhone
hotspots don't), be **2.4 GHz** (ESP32-S3), use a plain password (no web login), and let devices
reach each other.

The ESP32s find the hub by mDNS name (`HUB_HOSTNAME` in `secrets.h`: `checkpack` for the Pi, or
the Mac's `scutil --get LocalHostName`). If that fails, they use `HUB_IP_FALLBACK`.

## Pi setup (once)

```bash
sudo raspi-config        # System Options -> Hostname -> "checkpack"; Interface Options -> I2C -> enable
sudo reboot

sudo apt install -y mosquitto mosquitto-clients python3-paho-mqtt python3-requests \
                    python3-gpiozero python3-smbus python3-pandas python3-sklearn python3-joblib python3-matplotlib i2c-tools
printf "listener 1883\nallow_anonymous true\n" | sudo tee /etc/mosquitto/conf.d/checkpack.conf
sudo systemctl restart mosquitto

i2cdetect -y 1           # should show 68 (the MPU-6050)
```

Phone alerts: install the **ntfy** app, subscribe to the topic at the end of `NTFY_URL` in
`pi/config.py` (change it to something unguessable first).

## ESP32 setup

1. Arduino IDE -> Boards Manager -> **esp32 by Espressif Systems 3.3.x** (3.3 is the first release with ESP32-C5 support). Board: **ESP32C5 Dev Module** (or **ESP32S3 Dev Module** for an S3 board; S3 Wi-Fi is 2.4 GHz only), and Tools -> Partition Scheme -> **Huge APP (3MB No OTA/1MB SPIFFS)** (the receiver doesn't fit the default partition).
2. Library Manager -> **PubSubClient** by Nick O'Leary.
3. Copy `esp32/checkpack_receiver/secrets.example.h` to `secrets.h` and fill in your networks and hub.
   In `checkpack_receiver.ino`, set `RECEIVER_ID` to `front`, `side`, or `bottom` **before flashing each board**.

## Order of operations

1. **Find tag MACs:** flash a receiver with `TAG_MACS` left empty (discovery mode). Open
   Serial Monitor at 115200 and power on one tag at a time. iTags show up named `iTAG`.
   Copy each MAC into `TAG_MACS` (firmware) and `TAGS` (`pi/config.py`).
2. **Check the pipeline:** on the Pi run `mosquitto_sub -t checkpack/rssi -v`. You should see
   one JSON message per receiver every 2 s.
3. **Collect data:** put all tags at one position, then run
   `python3 collect.py --position inside` (then `0.5m`, `1m`, `2m`). Each run takes about 2.5 min.
4. **Train:** `python3 train.py` prints baseline vs. multi-receiver accuracy, precision/recall, accuracy by
   position, a 1/2/3-receiver ablation, and saves `model.joblib`. Tables and figures go to `results/`.
   `--test-data data_room2.csv` adds a train-on-one-room, test-on-another result.
5. **Run:** `python3 checkpack_hub.py --activity lab`. Lift the bag to trigger a check.
   - `--manual` lets you test without the MPU (press Enter to run a check).
   - `--debug-accel` prints accelerometer values so you can tune `LIFT_G`.
6. **Trial:** `python3 checkpack_hub.py --activity lab --trial` (add `--manual` without the MPU). Each run it
   tells you how to pack (everything, or one item left out at a given spot), you confirm, then lift.
   Runs go to `trials.csv`; `python3 trial_report.py` writes misses, false alarms and latency to `results/trial_summary.md`.

Keep the receivers in the **same pockets** from step 3 onward. If you move them, the trained model is no longer valid.
