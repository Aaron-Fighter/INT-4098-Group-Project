# StepMate AIM

StepMate AIM is a classroom delivery activity built for the INT 4098 Group Project. Students plan a route for a VEX AIM robot, using spoken and on-screen cues as they guide a barrel delivery.

[Quick start](#quick-start) · [Troubleshooting](docs/troubleshooting/README.md)

## Scenario task map

![Campus task map with a barrel pickup spot beside the equipment room, a delivery station in the opposite corner, and an open area for placing AprilTags and physical obstacles](docs/scenario-task-map.png)

[Download the A3 print map (PDF)](Scenario%20Task%20Map.pdf). Print in landscape at 100% scale.

## User flow

![The teacher sets a goal and starts AIM. The learner shows the barrel, arranges AprilTags, and taps AIM. The robot delivers at Tag 0. Verified deliveries count toward the reward goal.](User%20Flow.png)

## System overview

![AIM sends robot evidence to the Windows dashboard over Wi-Fi. The NodeMCU reports infrared sensor status and receives reward commands over USB serial.](System%20Functional%20Block%20Diagram.png)

## Quick start

**Hardware:** VEX AIM and its blue barrel, AprilTags 0–4, a Windows x64 PC with Wi-Fi, USB data cables, a NodeMCU 1.0 (ESP-12E), an active-low digital infrared sensor, and a servo-driven reward gate with an external servo power supply.

**Software:** Install [Miniconda](https://www.anaconda.com/docs/getting-started/installation), VEXcode AIM, and [Arduino IDE](https://www.arduino.cc/en/software) before joining AIM’s Wi-Fi access point.

### 1. Set up the Conda environment

Open `desktop_app` inside the folder containing this README. Copy its full path from File Explorer and replace `<DESKTOP_APP_FOLDER>` below. Keep the quotes and run these commands in **Miniconda Prompt**.

```bat
cd /d "<DESKTOP_APP_FOLDER>"
conda env create -f environment.yml
conda activate aim-trial
python -m pip install -r requirements.txt
```

If `aim-trial` already exists, skip the creation command. Run the install command from `desktop_app` so pip can find the bundled VEX library.

### 2. Wire and program the NodeMCU

1. Follow the [wiring and power instructions](firmware/receiving_zone_ir/README.md#hardware-connections). Align the infrared sensor with the barrel’s landing position.
2. In Arduino IDE, add `https://arduino.esp8266.com/stable/package_esp8266com_index.json` under **Additional Boards Manager URLs**. Install **esp8266 by ESP8266 Community 3.1.2**.
3. Select **NodeMCU 1.0 (ESP-12E Module)** and the board’s USB serial port. Upload [receiving_zone_ir.ino](firmware/receiving_zone_ir/receiving_zone_ir.ino).
4. At **115200 baud**, verify `ZONE CLEAR` with the area empty and `ZONE OCCUPIED` when the barrel is in place. Close Serial Monitor to free the port.

### 3. Upload the AIM images and audio

Connect AIM by USB and stop any running program. In the VEXcode AIM **Control Panel**, upload the [direction images to IMAGE1–3](vex_aim/images/README.md#required-slot-mapping) and [voice clips to SOUND1–8](vex_aim/sounds/README.md#slot-mapping). Then open [INT4098.aimpython](vex_aim/INT4098.aimpython), retain its vision configuration, and download it to a program slot.

### 4. Connect AIM and start the dashboard

Enable **Settings > Radio > Access Point** on AIM. Connect the PC to the robot’s Wi-Fi and leave the NodeMCU connected over USB. Double-click [start_dashboard.bat](start_dashboard.bat) or run the following from Miniconda Prompt.

```bat
conda activate aim-trial
cd /d "<DESKTOP_APP_FOLDER>"
python -u routine_app_v3_3_trial.py
```

In **Smart Routine Assistant**, select **NodeMCU port**, set **Reward goal** to **1** for the first test, and select **Save settings**. Confirm AIM is connected and wait for **Area clear**.

### 5. Run the first delivery

Start with Tag **0** facing the approaching robot at the receiving area. Keep AIM still during calibration, then follow the user flow above and confirm that the dashboard adds one point and the gate cycles.

For a route with turns, use **1 or 2** for a 90° left turn, **3 or 4** for a 90° right turn, and **0** to unload. Use each ID once per run. Use the robot’s touchscreen or its Stop control to halt transport.

## More documentation

[Robot program logic](vex_aim/README.md) · [Receiving-zone firmware](firmware/receiving_zone_ir/README.md) · [Bundled VEX library](desktop_app/README_UPSTREAM.md)
