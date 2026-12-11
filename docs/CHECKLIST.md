# CheckPack: project checklist

Step-by-step commands for Phases 2–6 are in [HANDOFF.md](HANDOFF.md). Pick up wherever the last unchecked box is. Tick boxes in this file as you go and commit, so
everyone sees the current state. Deadline: **Sun Dec 13** (confirm on the course page).

**Key facts before you start**
- Boards are **ESP32-S3** (not C5). Arduino core **esp32 by Espressif 3.3.x** (4.0 does not exist).
  Tools → Board **ESP32S3 Dev Module**, Partition Scheme **Huge APP (3MB No OTA/1MB SPIFFS)**.
  Plug into the board's **UART** USB-C port.
- A **laptop works as the hub** (no Pi needed for data/ML). Broker: `mosquitto -c ~/checkpack-mosquitto.conf -v`
  with `listener 1883 0.0.0.0` + `allow_anonymous true`. Python deps: `pip install -r requirements.txt` in a venv.
- Private settings (ntfy topic) go in **`pi/config_local.py`** (git-ignored). Get the topic from Rohan privately.
- **Wi-Fi:** the receivers and the hub laptop must be on the same network, and that network must (1) give IPv4
  addresses (`ipconfig getifaddr en0` prints one), (2) be 2.4 GHz (S3), (3) not isolate clients
  (from the hub, `ping <board IP>` gets replies). Tested so far:
  - Mint/T-Mobile iPhone hotspot: ❌ IPv6-only
  - Rohan's building Wi-Fi "Octave": ❌ client isolation (boards join, get an IP, but MQTT fails with `state -2`)
  - Plan: a teammate's AT&T/Verizon iPhone hotspot with **Maximize Compatibility** on. Put **only** that network
    in `secrets.h` (a board joins the strongest listed network, which could be an isolated one).
- Run hub scripts **from inside `pi/`** (paths are relative).
- Work on a branch, open a PR into `main`.

## Hardware IDs

| Board | Port on Rohan's Mac | Pocket |
|---|---|---|
| B1 | `/dev/cu.usbmodem5D280891961` | front |
| B2 | `/dev/cu.usbmodem5D330845761` | side |
| B3 | `/dev/cu.usbmodem5D280901991` | bottom |

| Tag | MAC | Item | Status |
|---|---|---|---|
| T1 | `ff:ff:11:9a:4e:a3` | laptop | working |
| T2 | `ff:ff:11:94:3c:17` | charger | working |
| T3 | `ff:ff:11:98:43:d6` | calculator | working |
| T4 | `ff:ff:11:9b:1d:55` | notebook | working |
| T5 | TBD | TBD | with Okab, MAC not recorded |
| T6 | n/a | n/a | dead (try a new CR2032) |

---

## Phase 0: Setup ✅
- [x] Repo cloned, branch workflow agreed
- [x] mosquitto + Python venv working on a laptop; pub/sub test passes
- [x] ntfy topic created (`pi/config_local.py`), `checkpack_hub.py --manual` sends a phone alert
- [x] Arduino IDE + esp32 core 3.3.12 + PubSubClient installed
- [x] Firmware ported to core 3.3.x; both sketches compile for S3 and C5
- [x] Network found that gives IPv4 (building Wi-Fi); phone hotspot (Mint) ruled out

## Phase 1: Firmware bring-up ✅
- [x] B1, B2, B3 flashed in discovery mode (empty `TAG_MACS`)
- [x] Tag MACs recorded (table above); MACs stay the same after power-cycle
- [x] Every board sees every working tag
- [x] Boards and tags labeled
- [ ] T5's MAC recorded (Okab)

## Phase 2: End-to-end data path
- [x] Decide which item each tag goes on; fill the Item column above
- [x] Firmware: multi-network Wi-Fi (`WiFiMulti`) + mDNS hub lookup, with `HUB_IP_FALLBACK` as fallback; Wi-Fi credentials in git-ignored `secrets.h`
- [x] Tag MACs in `TAG_MACS` (firmware) and `TAGS` (`pi/config.py`); update `PACKING_LISTS` to real items
- [x] Flash B1/B2/B3 with `RECEIVER_ID` = `front` / `side` / `bottom` (B1 front, B2 side, B3 bottom)
- [x] Boards join Wi-Fi and fall back to `HUB_IP_FALLBACK` when mDNS fails (verified on Octave)
- [ ] Re-flash all 3 with a `secrets.h` that lists only the teammate hotspot + that hub laptop's hostname/IP
- [ ] `mosquitto_sub -t checkpack/rssi -v` shows 3 messages every 2 s with non-null RSSI
- [ ] Receivers mounted in fixed pockets, same orientation, antenna tab clear; **photo taken**. Do not move them after this.

## Phase 3: Data collection
- [ ] Fresh batteries in tags; all tags at the same position per run; run from `pi/`
- [ ] `python collect.py --position inside` (items spread around main compartment)
- [ ] `--position 0.5m`, `1m`, `2m`
- [ ] Hard negatives: `beside` (touching bag outside), `hand` (held next to bag), `pocket` (in someone's pocket near bag)
- [ ] (Optional) second room → `--out data_room2.csv`
- [ ] Run log kept (time, position, notes) + photos

## Phase 4: Train and evaluate
- [x] Code: `train.py` writes precision/recall, confusion matrix, per-position and per-item accuracy, 1/2/3-receiver ablation, PNG charts to `results/` (tested on simulated data)
- [ ] From `pi/`: `python train.py` → copy `results/` somewhere safe (it's overwritten each run)
- [ ] `python train.py --model logreg --out results_logreg`
- [ ] (Optional) `python train.py --test-data data_room2.csv --out results_room2`
- [ ] `model.joblib` produced (the hub loads it automatically from `pi/`)

## Phase 5: Pi and pickup hardware (needs Okab's Pi; skip → laptop + `--manual`)
- [ ] Pi OS, hostname `checkpack`, I2C on, apt packages + mosquitto conf (see README)
- [ ] MPU-6050 wired, `i2cdetect -y 1` shows `68`; buzzer wired, active-low checked
- [ ] `pi/` + `model.joblib` copied; ESP32s pointed at the Pi
- [ ] `--debug-accel` used to tune `LIFT_G`
- [ ] Everything mounted in the bag; photos for the hardware tour

## Phase 6: Trial
- [x] Code: `checkpack_hub.py --trial` (scripted plan per run, truth confirmation, latency, ntfy status → `trials.csv`) and `trial_report.py` (tested with simulated receivers)
- [ ] From `pi/` on the Pi: `python checkpack_hub.py --activity lab --trial` (or `--trial --manual` without the MPU); 20–30 runs. Wait ~5 s after packing before each lift.
- [ ] `python trial_report.py` → `results/trial_summary.md` (misses, false alarms, latency)
- [ ] Note for the paper: logged latency starts when the lift is *detected*; add ~60 ms detection (3 samples at 50 Hz) or measure with a phone video
- [ ] Demo footage recorded during good runs

## Phase 7: Paper
- [ ] Motivation (cost of forgotten items, trackers only locate, 3–5 citations)
- [ ] Technical approach (containment via multiple receivers, features, classifier, lift trigger, system diagram)
- [ ] Implementation (hardware, circuit diagram, firmware: burst scanning, 2 s averaging, null for unheard tags; MQTT; hub; ntfy)
- [ ] Results (baseline vs multi-receiver table, per-position incl. hard negatives, trial misses/false alarms, latency, what went wrong)
- [ ] **Contribution section (mandatory)**
- [ ] Everyone has read the full draft

## Phase 8: Video (≤ 10 min)
- [ ] Script: problem → architecture → hardware tour → live demo (correct pack = silence; missing item = buzzer + phone) → results
- [ ] Voiceover + footage recorded and edited
- [ ] Uploaded; link works for course staff while logged out

## Phase 9: Submit
- [ ] Deadline confirmed on course page
- [ ] Branches merged; README, results, figures in repo
- [ ] Paper + video link submitted

**Never cut:** the 3-receiver vs single-receiver baseline result, and the live missing-item demo.
**Cut first if late:** second room → logreg → Pi lift detection (use `--manual`) → number of trial runs (keep ≥ 15).
