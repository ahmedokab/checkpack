# CheckPack handoff (from Rohan, Dec 10)

## Where things stand
- **Done:** Phase 0 (setup), Phase 1 (all 3 boards flashed and tested, tag MACs recorded).
- **Code written and tested, ready to run:** Phase 2 (Wi-Fi), Phase 4 (training plus Results tables and charts), Phase 6 (scripted trial plus report).
- **Blocked:** Phase 2 networking. Rohan's building Wi-Fi ("Octave") blocks devices from talking to each other, and his Mint hotspot is IPv6-only. **Your iPhone hotspot (AT&T or Verizon) is the plan.**
- **Your part:** finish Phase 2 with your hotspot, then 3 (collect data), 4 (train), 5 (Pi), 6 (trial). About **4–5.5 h** if nothing goes wrong.
- The full checklist is in `docs/CHECKLIST.md`. Tick boxes as you go and commit.

## Hardware
- **Boards (ESP32-S3):** B1 = `front` pocket, B2 = `side`, B3 = `bottom`. They're labeled with tape.
- **Tags:** T1 `ff:ff:11:9a:4e:a3` = laptop · T2 `ff:ff:11:94:3c:17` = charger · T3 `ff:ff:11:98:43:d6` = calculator · T4 `ff:ff:11:9b:1d:55` = notebook · T5 = your tag (MAC not recorded) · T6 = dead.
- **Tags:** hold the button about 3 s to toggle on/off (it beeps). They often switch on by themselves when a battery goes in. Don't pair them with any app.
- **Packing lists** (in `pi/config.py`): lab = laptop, charger, calculator · lecture = laptop, notebook · exam = calculator, notebook.

## Ground rules
- Work on a branch and open a PR into `main`. Run `git branch --show-current` before committing.
- **Never commit** `esp32/checkpack_receiver/secrets.h` or `pi/config_local.py` (git already ignores both).
- Run every Python script **from inside `pi/`**.
- **Once the boards are mounted in the bag, don't move them.** The model depends on their positions.

---

## One-time laptop setup (~20 min)
```bash
git clone https://github.com/ahmedokab/checkpack.git && cd checkpack
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
brew install mosquitto
printf "listener 1883 0.0.0.0\nallow_anonymous true\n" > ~/checkpack-mosquitto.conf
```
- **ntfy (phone alerts):** get the topic from Rohan privately. Create `pi/config_local.py` containing `NTFY_URL = "https://ntfy.sh/<topic>"`, and subscribe to the topic in the ntfy phone app.
- **Arduino IDE:** Boards Manager → **esp32 by Espressif Systems 3.3.x** (4.0 doesn't exist). Library Manager → **PubSubClient** (Nick O'Leary).
- **Flash settings, every time:** Board **ESP32S3 Dev Module** · Partition Scheme **Huge APP (3MB No OTA/1MB SPIFFS)** · plug into the board's **UART** USB-C port. If an upload fails, hold BOOT, tap RST, and let go of BOOT once "Writing" appears.

## Recommended order
If the Pi is available, **set up its software first** (Phase 5, steps 1–3), so the Pi is the hub from the start and the boards only get flashed once. Otherwise use your laptop as the hub, and re-flash the boards when you switch to the Pi.

---

## Phase 2: get data flowing (30–45 min)
1. **iPhone:** Settings → Personal Hotspot → **Allow Others to Join** and **Maximize Compatibility** ON (that forces 2.4 GHz, which the S3 needs).
2. **Connect the hub (laptop or Pi) to the hotspot** and get its IPv4 address. Mac: `ipconfig getifaddr en0` · Pi: `hostname -I`. **If the Mac prints nothing, the hotspot is IPv6-only and won't work.**
3. Create the secrets file:
   ```bash
   cp esp32/checkpack_receiver/secrets.example.h esp32/checkpack_receiver/secrets.h
   ```
   Then edit it:
   - `WIFI_NETWORKS`: **only** your hotspot, `{"<hotspot name>", "<password>"}`. Don't list Octave.
   - `HUB_HOSTNAME`: `"checkpack"` for the Pi, or the Mac's `scutil --get LocalHostName`.
   - `HUB_IP_FALLBACK`: the IP from step 2, **with commas**, e.g. `(172, 20, 10, 3)`.
4. **Flash all 3 boards.** Open `esp32/checkpack_receiver/checkpack_receiver.ino`. Set line 34 to `RECEIVER_ID "front"` for B1, `"side"` for B2, `"bottom"` for B3, and pick each board's port before uploading. **Put it back to `"front"` afterwards.**
5. **Start the broker and a watcher.** On a laptop: `mosquitto -c ~/checkpack-mosquitto.conf -v`, and in another terminal `mosquitto_sub -t checkpack/rssi -v`. On the Pi, mosquitto already runs as a service, so only the `mosquitto_sub` command is needed.
6. **Check:** you should get **3 messages every 2 s** (front, side, bottom) with numbers for the tags that are on. Board logs: Arduino Serial Monitor at 115200 should show `joined '<hotspot>'` and `MQTT ... OK`.
7. **Mount the boards:** B1 in the front pocket, B2 side, B3 bottom, all facing the same way, the antenna end (black tab) away from cables and metal. Power them from a power bank. **Take photos.**

**If something fails:**
- `Wi-Fi ... FAILED`: wrong hotspot name or password (case-sensitive), or Maximize Compatibility is off.
- `MQTT ... failed (state -2)`: the board can't reach the hub. Check the fallback IP, and that the Mac firewall allows mosquitto. From the hub, `ping <board IP>` (the board prints its IP). No reply means the hotspot isolates devices too.
- `mDNS: could not resolve ... using fallback IP`: normal. Fine as long as MQTT then says OK.
- **If no network works:** there's a backup plan, sending data over USB instead of Wi-Fi. It's about 10 minutes of code; ask Rohan.

## Phase 3: collect data (45–60 min)
Fresh batteries in the tags, then from `pi/`. **All 4 tags at the same position** for each run, about 2.5 min per run:
```bash
python collect.py --position inside     # items spread around the main compartment
python collect.py --position 0.5m
python collect.py --position 1m
python collect.py --position 2m
python collect.py --position beside     # touching the outside of the bag
python collect.py --position hand       # held next to the bag
python collect.py --position pocket     # in your jeans pocket, standing next to the bag
```
- The progress line must show **all 3 receivers**. `!! NO DATA FROM ...` means a board is offline.
- Optional, for a generalization result: repeat the runs in a second room with `--out data_room2.csv`.
- Keep a short log (time, position, notes) and take photos.

## Phase 4: train (10–15 min)
From `pi/`, on the machine that will run the hub (see the Pi note in Phase 5):
```bash
python train.py                                     # random forest, writes results/ and model.joblib
python train.py --model logreg --out results_logreg
python train.py --test-data data_room2.csv --out results_room2   # only if you did the second room
```
`results/train_summary.md` has paper-ready tables: baseline vs. 3 receivers, accuracy by position and by item, the 1/2/3-receiver ablation, and the confusion matrix. There are also 3 PNG charts. **Copy `results/` somewhere safe; each run overwrites it.**

## Phase 5: Pi and lift hardware (1.5–2.5 h)
1. **Raspberry Pi Imager:** Raspberry Pi OS. In its settings, set hostname **checkpack**, turn on SSH, and enter **your hotspot** as the Wi-Fi.
2. From the laptop: `ssh <user>@checkpack.local`, then:
   ```bash
   sudo raspi-config        # Interface Options -> I2C -> enable; then reboot
   sudo apt install -y mosquitto mosquitto-clients python3-paho-mqtt python3-requests python3-gpiozero \
       python3-smbus python3-pandas python3-sklearn python3-joblib python3-matplotlib i2c-tools git
   printf "listener 1883\nallow_anonymous true\n" | sudo tee /etc/mosquitto/conf.d/checkpack.conf
   sudo systemctl restart mosquitto
   git clone https://github.com/ahmedokab/checkpack.git
   ```
   Also create `~/checkpack/pi/config_local.py` with the ntfy topic.
3. **Train on the Pi**, not the laptop. A model trained with the laptop's scikit-learn may not load with the Pi's older version. Copy `data.csv` across (`scp pi/data.csv <user>@checkpack.local:~/checkpack/pi/`) and run `python3 train.py` on the Pi.
4. **Wiring (Pi powered off):**
   - MPU-6050: VCC→pin 1 (3.3V), SDA→pin 3, SCL→pin 5, GND→pin 6. Check: `i2cdetect -y 1` should show `68`.
   - Buzzer (3-pin): VCC→pin 2 (5V), GND→pin 9, I/O→pin 11 (GPIO17). If it buzzes at boot, set `BUZZER_ACTIVE_HIGH = True` in `pi/config.py`.
5. **Tune lift detection:** `python3 checkpack_hub.py --debug-accel`. Lift the bag, then bump the desk. Set `LIFT_G` in `config.py` so a lift goes over it and a bump doesn't.
6. **Test:** `python3 checkpack_hub.py --activity lab`, leave the calculator out and lift. The buzzer should sound and your phone should get a notification.
7. Mount the Pi, MPU, buzzer and power bank in the bag, and take photos for the video's hardware tour.

**If the Pi fights you,** skip it: the laptop with `--manual` produces every Results number except real lift detection.

## Phase 6: scripted trial (45–60 min)
From `pi/` on the hub:
```bash
python3 checkpack_hub.py --activity lab --trial            # with the Pi and MPU
python3 checkpack_hub.py --activity lab --trial --manual   # laptop, press Enter instead of lifting
```
- Each run it tells you how to pack: everything, or "leave out X and put it next to the bag / 0.5 m / 1 m / 2 m away". Press **Enter** if you did exactly that, or type what was actually in the bag. **Wait about 5 s after packing**, then lift.
- Do **20–30 runs**, then Ctrl+C. Then run `python3 trial_report.py`. `results/trial_summary.md` has the decision accuracy, missed alerts, false alarms, wrong-item alerts, latency, and misses by where the item was left.
- **Record your screen and phone during good runs.** That's the demo footage for the video: a correct pack stays silent, a missing item gets the buzzer and a phone alert.
- For the paper: the logged latency starts when the lift is *detected*. Add about 60 ms for detection, or time it from a phone video.

## When you're done
Commit `data.csv`, `trials.csv`, `results*/` and photos on your branch (not `secrets.h` or `config_local.py`), open a PR, and tick the boxes in `docs/CHECKLIST.md`. Phases 7–9 (paper, video, submission) are the whole team's.
